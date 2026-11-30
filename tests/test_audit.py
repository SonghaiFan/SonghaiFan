import base64
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('repository_audit', ROOT / 'scripts/audit.py')
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)

EXAMPLE = '/repos/SonghaiFan/audit-example'
RUN = '/actions/workflows/ci.yml/runs?branch=main&status=completed&per_page=1'
TREE = '/git/trees/main?recursive=1'


def repo(name='audit-example', topics=(), **fields):
    return {
        'name': name, 'topics': list(topics), 'private': False,
        'fork': False, 'archived': False, 'description': 'Example description',
        'default_branch': 'main', 'has_pages': True, 'homepage': '',
        'has_wiki': True, 'has_projects': True, **fields,
    }


def error(path, status=404, headers=None):
    return audit.GitHubAPIError('GET', path, status, 'Example endpoint error', headers or {})


def blob(content):
    return {'encoding': 'base64', 'content': base64.b64encode(content.encode()).decode()}


def tree(*paths):
    return {
        'truncated': False,
        'tree': [
            {'path': path, 'sha': f'file{index}', 'type': 'blob', 'mode': '100644'}
            for index, path in enumerate(paths)
        ],
    }


class FakeClient:
    def __init__(self, repos=(), responses=None):
        self.repos = repos
        self.responses = responses or {}
        self.requests = []

    def list_repos(self, owner):
        return self.repos

    def request(self, method, path):
        if method != 'GET':
            raise AssertionError(f'Unexpected write request: {method}')
        self.requests.append(path)
        value = self.responses[path] if path in self.responses else error(path)
        if isinstance(value, Exception):
            raise value
        return value


class AuditTests(unittest.TestCase):
    def example_client(self):
        return FakeClient([repo(topics=['frank-series'])], {
            EXAMPLE: {
                'delete_branch_on_merge': False,
                'security_and_analysis': {
                    'secret_scanning': {'status': 'enabled'},
                    'secret_scanning_push_protection': {'status': 'disabled'},
                },
            },
            EXAMPLE + TREE: tree('README.md', 'README.zh-CN.md', 'LICENSE', '.github/workflows/ci.yml'),
            EXAMPLE + '/git/blobs/file0': blob(
                '# Example\n\n<!-- series-footer:start -->\n<!-- series-footer:end -->\n'
                '<p align="right">Signature</p>\n'
            ),
            EXAMPLE + '/git/blobs/file3': blob('on: [push, pull_request]\njobs:\n  ci:\n    steps:\n      - run: npm test'),
            EXAMPLE + RUN: {'workflow_runs': [{'conclusion': 'failure'}]},
            EXAMPLE + '/vulnerability-alerts': None,
        })

    def test_classification_is_topic_driven_and_hub_is_implicit_infrastructure(self):
        for name, topics, result in (
            ('audit-example', ['other-series', 'series-badge-api'], 'series'),
            ('audit-example', ['series-footer-only'], 'unclassified'),
            ('audit-example', ['songhai-infra'], 'infra'),
            ('audit-example', ['songhai-exception'], 'exception'),
            ('audit-example', ['frank-series', 'songhai-exception'], 'conflict'),
            ('audit-example', ['frank-series', 'frankie-series'], 'conflict'),
            ('audit-example', ['songhai-infra', 'songhai-exception'], 'conflict'),
            ('songhaifan', [], 'infra'),
            ('songhaifan', ['songhai-infra'], 'infra'),
            ('songhaifan', ['frank-series'], 'conflict'),
        ):
            with self.subTest(name=name, topics=topics):
                self.assertEqual(audit.classify(repo(name, topics)), result)

    def test_required_and_recommended_checks_have_distinct_outcomes(self):
        client = self.example_client()
        rows = audit.audit(client)
        checks = rows[0]['checks']
        for rule in ('public', 'not_fork', 'description', 'main', 'readme', 'license', 'footer',
                     'ci_workflow', 'secret_scanning', 'dependabot_alerts'):
            self.assertEqual(checks[rule], {'level': 'required', 'status': 'pass'}, rule)
        for rule in ('single_readme', 'ci_run', 'secret_scanning_push_protection'):
            self.assertEqual(checks[rule], {'level': 'required', 'status': 'fail'}, rule)
        for rule in ('brand_icon', 'pages_website', 'delete_branch', 'wiki_disabled', 'projects_disabled'):
            self.assertEqual(checks[rule], {'level': 'recommended', 'status': 'warning'}, rule)
        self.assertEqual(checks['signature'], {'level': 'recommended', 'status': 'pass'})
        self.assertIn(EXAMPLE + RUN, client.requests)

    def test_workflow_detection_checks_trigger_and_steps_and_excludes_deployments(self):
        examples = (
            ('ci.yml', 'on: push\njobs:\n  tests:\n    steps:\n      - run: go test ./...', True),
            ('ci.yml', '"on":\n  pull_request:\n    branches: [main]\njobs:\n  build:\n    steps:\n      - name: Build\n        run: |\n          cd app\n          pnpm run build', True),
            ('ci.yml', 'on: {push: {}, workflow_dispatch: {}}\njobs:\n  build:\n    steps:\n      - run: cargo build', True),
            ('ci.yml', 'on:\n  - push\n  - pull_request\njobs:\n  test:\n    steps:\n      - run: pytest', True),
            ('ci.yml', 'on:\n- push\njobs:\n  test:\n    steps:\n      - run: pip install pytest && python -m pytest', True),
            ('ci.yml', 'on: push\njobs:\n  install:\n    steps:\n      - run: pip install pytest', False),
            ('ci.yml', 'on: push\njobs:\n  example:\n    steps:\n      - run: echo "Run npm test locally"', False),
            ('ci.yml', 'on:\n  workflow_dispatch:\n    inputs:\n      push:\njobs:\n  build:\n    steps:\n      - run: npm run build', False),
            ('ci.yml', 'on: pull_request_target\njobs:\n  tests:\n    steps:\n      - run: npm test', False),
            ('ci.yml', 'on: [push]\njobs:\n  release:\n    steps:\n      - run: npm run build\n      - uses: actions/deploy-pages@v4', False),
            ('pages.yml', 'on: push\njobs:\n  deploy:\n    steps:\n      - run: npm run build', False),
            ('ci.yml', 'name: Sync series footer\non: push\njobs:\n  sync:\n    steps:\n      - run: npm test', False),
            ('ci.yml', 'on: push\njobs:\n  check:\n    uses: owner/repo/.github/workflows/check.yml@main', None),
        )
        for path, source, expected in examples:
            with self.subTest(source=source):
                self.assertIs(audit.is_ci_workflow(path, source), expected)

    def test_permission_errors_are_unknown_and_other_repositories_are_audited(self):
        client = FakeClient([
            repo(topics=['frankie-series']),
            repo('infra-example', ['songhai-infra'], private=True),
            repo('archived-example', archived=True),
        ], {
            EXAMPLE: error(EXAMPLE, 403),
            EXAMPLE + TREE: error(EXAMPLE + TREE),
            EXAMPLE + '/vulnerability-alerts': error(EXAMPLE + '/vulnerability-alerts'),
        })
        rows = {row['name']: row['checks'] for row in audit.audit(client)}
        self.assertNotIn('archived-example', rows)
        checks = rows['audit-example']
        for rule in ('readme', 'single_readme', 'footer', 'ci_workflow', 'ci_run', 'secret_scanning',
                     'secret_scanning_push_protection', 'dependabot_alerts', 'brand_icon', 'delete_branch'):
            self.assertEqual(checks[rule]['status'], 'unknown', rule)
        self.assertEqual(rows['infra-example'], {
            'category': {'level': 'required', 'status': 'pass'},
            'description': {'level': 'required', 'status': 'pass'},
        })
        self.assertEqual(len(client.requests), 3)

    def test_404_for_dependabot_requires_verified_admin_with_oauth_repo_scope(self):
        endpoint = EXAMPLE + '/vulnerability-alerts'
        for status, headers, is_admin, expected in (
            (404, {}, True, None),
            (404, {'X-OAuth-Scopes': 'read:org, repo'}, False, None),
            (403, {'X-OAuth-Scopes': 'repo'}, True, None),
            (404, {'X-OAuth-Scopes': 'repo'}, True, False),
        ):
            with self.subTest(status=status, headers=headers, is_admin=is_admin):
                client = FakeClient(responses={endpoint: error(endpoint, status, headers)})
                self.assertIs(
                    audit.dependabot_enabled(client, EXAMPLE, {'permissions': {'admin': is_admin}}),
                    expected,
                )

    def test_exception_security_is_advisory_and_public_infra_security_is_required(self):
        details = {'security_and_analysis': {'secret_scanning': {'status': 'disabled'}}}
        for topic, level, status in (
            ('songhai-exception', 'recommended', 'warning'),
            ('songhai-infra', 'required', 'fail'),
        ):
            with self.subTest(topic=topic):
                client = FakeClient([repo(topics=[topic])], {EXAMPLE: details})
                checks = audit.audit(client)[0]['checks']
                self.assertEqual(checks['secret_scanning'], {'level': level, 'status': status})
                self.assertEqual(checks['dependabot_alerts'], {'level': level, 'status': 'unknown'})
                self.assertEqual('description' in checks, topic == 'songhai-infra')
                self.assertNotIn('readme', checks)

    def test_public_safe_cli_writes_aggregates_and_hides_private_identity(self):
        name = 'fake-confidential-repo-8672'
        private_url = f'https://github.com/SonghaiFan/{name}'
        secret_description = 'Synthetic confidential description'
        client = FakeClient([
            repo(name, ['confidential-series'], private=True, html_url=private_url,
                 description=secret_description),
            repo('audit-example'),
        ], {
            f'/repos/SonghaiFan/{name}': RuntimeError(f'Error reading {private_url}'),
        })
        stdout, stderr = io.StringIO(), io.StringIO()
        with TemporaryDirectory() as temp, redirect_stdout(stdout), redirect_stderr(stderr):
            with patch.object(audit, 'GitHubClient', return_value=client), patch.dict('os.environ', {'GH_TOKEN': 'fake'}):
                self.assertEqual(audit.main(['--output-dir', temp, '--public-safe']), 0)
                public_json = (Path(temp) / 'audit.json').read_text()
                public_md = (Path(temp) / 'audit.md').read_text()
                self.assertEqual(audit.main(['--output-dir', temp, '--fail-on', 'required']), 1)
                local_json = (Path(temp) / 'audit.json').read_text()

        for private_value in (name, private_url, secret_description, 'confidential-series'):
            self.assertNotIn(private_value, public_json + public_md + stdout.getvalue() + stderr.getvalue())
        self.assertIn(name, local_json)
        payload = json.loads(public_json)
        self.assertEqual(payload['summary']['repositories'], 2)
        self.assertEqual([row['name'] for row in payload['repositories']], ['audit-example'])
        self.assertEqual(payload['private_aggregates']['series']['repositories'], 1)
        self.assertEqual(payload['private_aggregates']['series']['checks']['public']['fail'], 1)


if __name__ == '__main__':
    unittest.main()

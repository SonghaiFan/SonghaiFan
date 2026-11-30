#!/usr/bin/env python3
"""Audit SonghaiFan repositories with read-only GitHub API requests."""
import argparse
import base64
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
from urllib.error import URLError
from urllib.parse import quote, urlencode

OWNER = 'SonghaiFan'
HUB = 'SonghaiFan'

_spec = importlib.util.spec_from_file_location(
    'sync_series', Path(__file__).with_name('sync-series.py')
)
_sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sync)
GitHubClient = _sync.GitHubClient
GitHubAPIError = _sync.GitHubAPIError

API_ERRORS = (RuntimeError, URLError, OSError, ValueError)
RULES = {
    'category': 'Assign one category or move the repository to Frankfsh',
    'repository_audit': 'Repository checks could not be completed',
    'description': 'Repository description',
    'public': 'Public visibility',
    'not_fork': 'Independent repository',
    'main': 'Default branch is main',
    'readme': 'README.md',
    'single_readme': 'Single README.md without split README.zh-CN.md / README_zh.md',
    'license': 'LICENSE file',
    'footer': 'Series footer markers',
    'ci_workflow': 'Push or pull request test/build workflow',
    'ci_run': 'Latest completed CI on the default branch',
    'secret_scanning': 'Secret scanning enabled',
    'secret_scanning_push_protection': 'Push protection enabled',
    'dependabot_alerts': 'Dependabot alerts enabled',
    'brand_icon': '.github/brand/icon.svg',
    'pages_website': 'Website URL set for GitHub Pages',
    'signature': 'Right-aligned signature at the end of README.md',
    'delete_branch': 'Delete branches after merge',
    'wiki_disabled': 'Wiki disabled',
    'projects_disabled': 'Projects disabled',
}
STATUSES = ('pass', 'fail', 'warning', 'unknown')
RECOMMENDED = {
    'brand_icon', 'pages_website', 'signature', 'delete_branch', 'wiki_disabled', 'projects_disabled',
}


def classify(repo):
    topics = set(repo.get('topics') or [])
    categories = [topic for topic in topics if topic.endswith('-series')]
    if 'songhai-infra' in topics or repo['name'].casefold() == HUB.casefold():
        categories.append('infra')
    if 'songhai-exception' in topics:
        categories.append('exception')
    if len(categories) > 1:
        return 'conflict'
    if not categories:
        return 'unclassified'
    return 'series' if categories[0].endswith('-series') else categories[0]


def get(client, path):
    try:
        return client.request('GET', path)
    except API_ERRORS:
        return None


def bool_field(data, key, expected=True):
    value = data.get(key)
    return value == expected if isinstance(value, bool) else None


def setting_enabled(settings, key):
    status = (settings.get(key) or {}).get('status')
    return status == 'enabled' if status in {'enabled', 'disabled'} else None


def dependabot_enabled(client, endpoint, details):
    try:
        client.request('GET', f'{endpoint}/vulnerability-alerts')
        return True  # 204 confirms alerts are enabled.
    except GitHubAPIError as err:
        # A classic token with repo scope from a confirmed repo admin can read
        # this setting. For installation tokens, 404 is ambiguous.
        scopes = {scope.strip() for scope in (err.headers or {}).get('X-OAuth-Scopes', '').split(',')}
        if err.status == 404 and 'repo' in scopes and (details.get('permissions') or {}).get('admin') is True:
            return False
        return None
    except API_ERRORS:
        return None


def security_checks(client, endpoint, details):
    settings = details.get('security_and_analysis') or {}
    return {
        'secret_scanning': setting_enabled(settings, 'secret_scanning'),
        'secret_scanning_push_protection': setting_enabled(settings, 'secret_scanning_push_protection'),
        'dependabot_alerts': dependabot_enabled(client, endpoint, details),
    }


# GitHub Actions YAML is inspected without dependencies. Recognize common
# explicit commands in run steps and defer on reusable jobs we cannot inspect.
TRIGGER = re.compile(r"""^(?:"on"|'on'|on)[ \t]*:[ \t]*(.*)$""", re.MULTILINE)
EVENT = r"""['"]?(?:push|pull_request)['"]?"""
RUN_STEP = re.compile(r'^([ \t]*)-[ \t]*run:[ \t]*(.*)$|^([ \t]+)run:[ \t]*(.*)$')
CI_COMMAND = re.compile(
    r'(?:[A-Za-z_][\w]*=\S+\s+)*(?:(?:uv run|poetry run|pipenv run|npx|pnpm exec)\s+)?(?:'
    r'(?:npm|pnpm|yarn|bun|deno)\s+(?:run\s+)?(?:test|build)(?=[:\s]|$)'
    r'|(?:pytest|vitest|jest|tox|nox|ctest)(?=\s|$)'
    r'|(?:go|cargo|swift|dotnet|make|just|task|flutter)\s+(?:test|build)\b'
    r'|(?:playwright|(?:\./)?gradlew|mvn|gradle)\s+(?:test|build|check|verify|package)\b'
    r'|(?:docker(?: buildx)? build|cmake --build|node --test)\b'
    r'|python[\d.]* -m (?:build|pytest|unittest)\b'
    r'|xcodebuild(?:\s+\S+)*\s+(?:build|test|archive)(?=\s|$)'
    r'|(?:bash\s+)?\./scripts/(?:test|build)(?=[.\s]|$)'
    r')',
    re.IGNORECASE,
)
DEPLOY_WORKFLOW = re.compile(
    r'(?im)^\s*(?:-\s*)?uses:\s*["\x27]?(?:'
    r'actions/(?:deploy-pages|upload-pages-artifact)|peaceiris/actions-gh-pages|'
    r'JamesIves/github-pages-deploy-action|[^\s]+/series-footer)@'
)
DEPLOY_NAME = re.compile(r'(?:^|[ ._-])(?:pages|(?:sync[ ._-]+series|series[ ._-]+footer))(?:$|[ ._-])', re.I)


def workflow_triggers_ci(document):
    trigger = TRIGGER.search(document)
    if not trigger:
        return None if not re.search(r'^jobs\s*:', document, re.MULTILINE) else False
    value = trigger.group(1).split('#', 1)[0].strip()
    block = re.split(r'(?m)^[^\s#\-]', document[trigger.end():], maxsplit=1)[0]
    block = '\n'.join(line.split('#', 1)[0] for line in block.splitlines() if line.strip())
    if value.startswith('['):
        return bool(re.search(rf'(?:\[|,)\s*{EVENT}\s*(?=,|\])', value + '\n' + block))
    if value.startswith('{'):
        return bool(re.search(rf'(?:{{|,)\s*{EVENT}\s*:', value + '\n' + block))
    if value:
        return True if re.fullmatch(EVENT, value) else (None if value.startswith(('*', '&', '!')) else False)
    lines = [line for line in block.splitlines() if line.strip()]
    if not lines:
        return False
    indent = min(len(line) - len(line.lstrip()) for line in lines)
    entries = [line.strip() for line in lines if line[indent:].strip() and not line[indent].isspace()]
    return any(re.match(rf'{EVENT}\s*:|^-\s*{EVENT}\s*$', line) for line in entries)


def runs_ci(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|')
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return False
    segment = []
    for word in words + [';']:
        if word in {';', '&&', '||', '|', '&'}:
            if CI_COMMAND.match(' '.join(segment)):
                return True
            segment = []
        else:
            segment.append(word)
    return False


def is_ci_workflow(path, document):
    name = re.search(r'(?m)^name\s*:\s*(.*)$', document)
    if DEPLOY_NAME.search(Path(path).stem) or (name and DEPLOY_NAME.search(name.group(1))):
        return False
    if DEPLOY_WORKFLOW.search(document):
        return False
    triggered = workflow_triggers_ci(document)
    if triggered is not True:
        return triggered

    lines = document.splitlines()
    for index, line in enumerate(lines):
        step = RUN_STEP.match(line)
        if not step:
            continue
        indent, command = (step.group(1, 2) if step[1] is not None else step.group(3, 4))
        if command.startswith(('|', '>')):
            body = []
            # A list item has "- " between the indent and the run key.
            key_indent = len(indent) + (2 if step[1] is not None else 0)
            for following in lines[index + 1:]:
                if following.strip() and len(following) - len(following.lstrip()) <= key_indent:
                    break
                body.append(following.strip())
            command = '\n'.join(body)
        if any(runs_ci(line) for line in command.splitlines()):
            return True
    if re.search(r'^\s*uses:\s*\S*\.github/workflows/', document, re.MULTILINE):
        return None
    return False


def read_blob(client, endpoint, entry):
    if not entry:
        return None
    blob = get(client, f'{endpoint}/git/blobs/{entry["sha"]}')
    if not isinstance(blob, dict) or blob.get('encoding') != 'base64':
        return None
    try:
        return base64.b64decode(blob['content']).decode('utf-8-sig')
    except (KeyError, ValueError):
        return None


def ci_checks(client, endpoint, branch, entries):
    if entries is None:
        return {'ci_workflow': None, 'ci_run': None}

    workflows = []
    unreadable = False
    for path, entry in entries.items():
        if not re.fullmatch(r'\.github/workflows/[^/]+\.ya?ml', path):
            continue
        document = read_blob(client, endpoint, entry)
        qualifies = is_ci_workflow(path, document) if document is not None else None
        if qualifies:
            workflows.append(path)
        elif qualifies is None:
            unreadable = True
    if not workflows:
        return {'ci_workflow': None if unreadable else False, 'ci_run': None}

    results = []
    query = urlencode({'branch': branch, 'status': 'completed', 'per_page': 1})
    for path in workflows:
        filename = quote(Path(path).name, safe='')
        data = get(client, f'{endpoint}/actions/workflows/{filename}/runs?{query}')
        runs = data.get('workflow_runs') if isinstance(data, dict) else None
        if runs is None:
            results.append(None)
        elif not runs:
            results.append(False)
        else:
            conclusion = runs[0].get('conclusion')
            results.append(conclusion in {'success', 'neutral', 'skipped'} if conclusion else None)
    status = False if False in results else (None if unreadable or None in results else True)
    return {'ci_workflow': True, 'ci_run': status}


def series_checks(client, endpoint, repo, details):
    branch = repo.get('default_branch')
    tree = get(client, f'{endpoint}/git/trees/{quote(branch, safe="")}?recursive=1') if branch else None
    entries = None
    if isinstance(tree, dict) and not tree.get('truncated') and isinstance(tree.get('tree'), list):
        entries = {
            item['path']: item for item in tree['tree']
            if item.get('type') == 'blob' and item.get('mode') in {'100644', '100755'}
        }
    readme = read_blob(client, endpoint, entries.get('README.md')) if entries else None
    markers = ('<!-- series-footer:start -->', '<!-- series-footer:end -->')
    has_pages = bool_field(repo, 'has_pages')
    checks = {
        'public': bool_field(repo, 'private', False),
        'not_fork': bool_field(repo, 'fork', False),
        'main': branch == 'main' if branch else None,
        'readme': 'README.md' in entries if entries is not None else None,
        'single_readme': not any(path in entries for path in ('README.zh-CN.md', 'README_zh.md')) if entries is not None else None,
        'license': any(path in entries for path in ('LICENSE', 'LICENSE.md', 'LICENSE.txt')) if entries is not None else None,
        'footer': (
            all(readme.count(marker) == 1 for marker in markers) and readme.index(markers[0]) < readme.index(markers[1])
            if readme is not None else (False if entries is not None and 'README.md' not in entries else None)
        ),
        'brand_icon': '.github/brand/icon.svg' in entries if entries is not None else None,
        'signature': (
            bool(re.search(r"""<p\s+align=["']right["']\s*>(?:(?!</p>)[\s\S])+</p>\s*$""", readme, re.I))
            if readme is not None else (False if entries is not None and 'README.md' not in entries else None)
        ),
        'delete_branch': bool_field(details, 'delete_branch_on_merge'),
        'wiki_disabled': bool_field(repo, 'has_wiki', False),
        'projects_disabled': bool_field(repo, 'has_projects', False),
    }
    if has_pages is not False:
        checks['pages_website'] = bool((repo.get('homepage') or '').strip()) if has_pages else None
    checks.update(ci_checks(client, endpoint, branch, entries))
    return checks


def audit_repo(client, repo):
    category = classify(repo)
    private = repo.get('private') is not False
    values = {'category': category not in {'unclassified', 'conflict'}}
    if values['category']:
        endpoint = f'/repos/{OWNER}/{quote(repo["name"], safe="")}'
        details = get(client, endpoint) if category == 'series' or not private or category == 'exception' else None
        details = details if isinstance(details, dict) else {}
        private = private or details.get('private') is True
        metadata = {**repo, **details}
        if category in {'series', 'infra'}:
            values['description'] = bool((metadata.get('description') or '').strip()) if 'description' in metadata else None
        if category == 'series':
            values.update(series_checks(client, endpoint, metadata, details))
        if category != 'infra' or not private:
            values.update(security_checks(client, endpoint, details))
    checks = {}
    for rule, value in values.items():
        advisory = rule in RECOMMENDED or (category == 'exception' and rule != 'category')
        if value is None:
            status = 'unknown'
        elif value:
            status = 'pass'
        else:
            status = 'warning' if advisory else 'fail'
        checks[rule] = {'level': 'recommended' if advisory else 'required', 'status': status}
    return {
        'name': repo['name'],
        'private': private,
        'category': category,
        'checks': checks,
    }


def audit(client):
    repos = [repo for repo in client.list_repos(OWNER) if not repo.get('archived')]

    def inspect(repo):
        try:
            return audit_repo(client, repo)
        except (API_ERRORS + (KeyError, TypeError, AttributeError)):
            return {
                'name': repo['name'],
                'private': repo.get('private') is not False,
                'category': classify(repo),
                'checks': {'repository_audit': {'level': 'required', 'status': 'unknown'}},
            }

    with ThreadPoolExecutor(max_workers=6) as pool:
        return sorted(pool.map(inspect, repos), key=lambda repo: repo['name'].casefold())


def counts(items):
    counter = Counter(items)
    return {status: counter[status] for status in STATUSES}


def report(rows, public_safe):
    summary = {
        'repositories': len(rows),
        'categories': dict(Counter(row['category'] for row in rows)),
        'checks': counts(check['status'] for row in rows for check in row['checks'].values()),
    }
    private = defaultdict(list)
    if public_safe:
        for row in rows:
            if row['private']:
                private[row['category']].append(row)
    return {
        'summary': summary,
        'repositories': [row for row in rows if not public_safe or not row['private']],
        'private_aggregates': {
            category: {
                'repositories': len(members),
                'checks': {
                    rule: counts(
                        row['checks'][rule]['status'] for row in members if rule in row['checks']
                    )
                    for rule in RULES if any(rule in row['checks'] for row in members)
                },
            }
            for category, members in sorted(private.items())
        },
    }


def markdown(data):
    summary = data['summary']
    lines = ['# Repository audit', '', f'{summary["repositories"]} active repositories.', '']
    lines.append(', '.join(f'{count} {category}' for category, count in sorted(summary['categories'].items())) + '.')
    lines.append(', '.join(f'{count} {status}' for status, count in summary['checks'].items()) + ' checks.')
    lines += ['', 'Unknown means the check could not be verified.']
    lines += ['', '## Findings', '']
    for row in data['repositories']:
        findings = defaultdict(list)
        for rule, check in row['checks'].items():
            if check['status'] != 'pass':
                label = 'Multiple category topics' if rule == 'category' and row['category'] == 'conflict' else RULES[rule]
                findings[check['status']].append(label)
        if findings:
            lines.append(f'- `{row["name"]}` ({row["category"]})')
            for status, labels in findings.items():
                lines.append(f'  - {status.title()} — {"; ".join(labels)}')
    if lines[-1] == '':
        lines.append('No individual findings.')
    for category, aggregate in data['private_aggregates'].items():
        lines += [
            '',
            f'## Private {category} repositories ({aggregate["repositories"]})',
            '',
            '| Rule | Pass | Fail | Warning | Unknown |',
            '| --- | ---: | ---: | ---: | ---: |',
        ]
        for rule, statuses in aggregate['checks'].items():
            label = 'Multiple category topics' if rule == 'category' and category == 'conflict' else RULES[rule]
            lines.append(f'| {label} | ' + ' | '.join(str(statuses[status]) for status in STATUSES) + ' |')
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=Path('audit-output'))
    parser.add_argument('--public-safe', action='store_true')
    parser.add_argument('--fail-on', choices=('none', 'required'), default='none')
    args = parser.parse_args(argv)

    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if not token:
        parser.exit(1, 'Missing GH_TOKEN or GITHUB_TOKEN.\n')
    try:
        data = report(audit(GitHubClient(token)), args.public_safe)
    except API_ERRORS:
        parser.exit(1, 'Could not inventory repositories.\n')

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / 'audit.md').write_text(markdown(data), encoding='utf-8')
    (args.output_dir / 'audit.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    summary = data['summary']
    print(f'Audited {summary["repositories"]} active repositories: {json.dumps(summary["checks"])}.')
    return int(args.fail_on == 'required' and summary['checks']['fail'] > 0)


if __name__ == '__main__':
    raise SystemExit(main())

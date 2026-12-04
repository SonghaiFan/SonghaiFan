from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

def _load(name, rel_path):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

sync = _load('sync_series', 'scripts/sync-series.py')
pages = _load('pages_footer', 'scripts/pages_footer.py')

RAW_SYMBOL_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><circle cx="128" cy="128" r="64" fill="#111"/></svg>'
RAW_SYMBOL_DARK_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><circle cx="128" cy="128" r="64" fill="#fff"/></svg>'
FRAMED_TILE_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><rect x="0" y="0" width="256" height="256" rx="56" fill="#2244aa"/><circle cx="128" cy="128" r="40" fill="#fff"/></svg>'


class FakeClient:
    def __init__(self, files):
        self.files = files  # {(repo, path): bytes}
        self.commits = []

    def list_dir(self, owner, repo, path, ref):
        prefix = f'{path}/' if path else ''
        seen = set()
        entries = []
        for (r, p) in self.files:
            if r != repo or not p.startswith(prefix):
                continue
            rest = p[len(prefix):]
            name = rest.split('/', 1)[0]
            if name and name not in seen:
                seen.add(name)
                entries.append({'name': name})
        return entries

    def get_file(self, owner, repo, path, ref):
        return self.files.get((repo, path))

    def commit_files(self, owner, repo, branch, files, message):
        self.commits.append((repo, branch, files, message))
        return 'abc1234deadbeef'


class SyncSeriesTests(unittest.TestCase):
    def _sample_repos(self):
        return [
            {
                'name': 'frank-old',
                'created_at': '2024-01-01T00:00:00Z',
                'default_branch': 'main',
                'private': False,
                'fork': False,
                'archived': False,
                'homepage': 'https://old.songhai.site',
                'html_url': 'https://github.com/SonghaiFan/frank-old',
                'topics': ['frank-series'],
            },
            {
                'name': 'frank-text',
                'created_at': '2025-01-01T00:00:00Z',
                'default_branch': 'main',
                'private': False,
                'fork': False,
                'archived': False,
                'homepage': '',
                'html_url': 'https://github.com/SonghaiFan/frank-text',
                'topics': ['frank-series'],
            },
            {
                'name': 'tool-new',
                'created_at': '2026-06-01T00:00:00Z',
                'default_branch': 'main',
                'private': False,
                'fork': False,
                'archived': False,
                'homepage': 'https://tool-new.songhai.site',
                'html_url': 'https://github.com/SonghaiFan/tool-new',
                'topics': ['franklin-series'],
            },
            {
                'name': 'tool-old',
                'created_at': '2026-01-01T00:00:00Z',
                'default_branch': 'main',
                'private': False,
                'fork': False,
                'archived': False,
                'homepage': 'https://songhaifan.github.io/tool-old/',
                'html_url': 'https://github.com/SonghaiFan/tool-old',
                'topics': ['franklin-series'],
            },
            {
                'name': 'tool-fork',
                'created_at': '2026-03-01T00:00:00Z',
                'default_branch': 'master',
                'private': False,
                'fork': True,
                'archived': False,
                'homepage': 'https://upstream.example.com',
                'html_url': 'https://github.com/SonghaiFan/tool-fork',
                'topics': ['franklin-series'],
            },
            {
                'name': 'tool-skill',
                'created_at': '2026-04-01T00:00:00Z',
                'default_branch': 'main',
                'private': True,
                'fork': False,
                'archived': False,
                'homepage': None,
                'html_url': 'https://github.com/SonghaiFan/tool-skill',
                'topics': ['franklin-series', 'series-footer-only'],
            },
            {
                'name': 'frankie-play',
                'created_at': '2025-05-01T00:00:00Z',
                'default_branch': 'main',
                'private': False,
                'fork': False,
                'archived': False,
                'homepage': 'https://songhaifan.github.io/frankie-play/',
                'html_url': 'https://github.com/SonghaiFan/frankie-play',
                'topics': ['frankie-series', 'series-badge-api'],
            },
            {
                'name': 'unrelated-repo',
                'created_at': '2026-01-01T00:00:00Z',
                'default_branch': 'main',
                'private': False,
                'fork': False,
                'archived': False,
                'homepage': '',
                'html_url': 'https://github.com/SonghaiFan/unrelated-repo',
                'topics': ['python'],
            },
        ]

    def test_discovery_orders_chronologically_and_builds_all_variants(self):
        client = FakeClient({
            ('frank-old', '.github/brand/icon.svg'): FRAMED_TILE_SVG,
            ('tool-old', '.github/brand/icon.svg'): FRAMED_TILE_SVG,
            ('tool-new', '.github/brand/icon.svg'): RAW_SYMBOL_SVG,
            ('tool-new', '.github/brand/icon-dark.svg'): RAW_SYMBOL_DARK_SVG,
            ('frankie-play', '.github/brand/icon.svg'): RAW_SYMBOL_SVG,
        })
        grouped, items, app_files, series_files = sync.build_series_data(
            client, 'SonghaiFan', self._sample_repos(), {}
        )

        # Chronological ordering for franklin: tool-old (Jan) before tool-new (Jun)
        franklin_icons, franklin_texts = items['franklin']
        self.assertEqual([i['repo'] for i in franklin_icons], ['tool-old', 'tool-new'])
        # Franklin repositories use their GitHub repo URLs.
        self.assertEqual(franklin_icons[0]['href'], 'https://github.com/SonghaiFan/tool-old')
        self.assertEqual(franklin_icons[1]['href'], 'https://github.com/SonghaiFan/tool-new')
        # Dark variant auto-detected for .github/brand/icon.svg + icon-dark.svg
        self.assertEqual(franklin_icons[1]['dark_alias'], 'tool-new-dark')
        # Fork goes into text row with SonghaiFan repo URL (not upstream homepage)
        self.assertEqual([(t['repo'], t['href']) for t in franklin_texts], [
            ('tool-fork', 'https://github.com/SonghaiFan/tool-fork')
        ])
        # series-footer-only repo stays in grouped push targets but not in banner items
        self.assertIn('tool-skill', [r['name'] for r in grouped['franklin']])
        self.assertNotIn('tool-skill', [i['repo'] for i in franklin_icons])

        # Badge from topic works without overrides
        frankie_icons, _ = items['frankie']
        self.assertEqual(frankie_icons[0]['title'], 'Frankie Play · API')
        self.assertIn('>API<', series_files['assets/series/frankie-play.svg'])

        # Auto framing: framed SVG is kept as-is, raw symbol gets rx="56" frame
        self.assertEqual(series_files['assets/series/tool-old.svg'].count('rx="56"'), 1)
        self.assertIn('rx="56"', series_files['assets/series/tool-new.svg'])
        self.assertTrue(any(p.startswith('assets/apps/tool-new-dark-') for p in app_files))

    def test_untagged_repo_never_enters_series_outputs_or_push_targets(self):
        repos = self._sample_repos()
        untagged = next(repo for repo in repos if repo['name'] == 'frankie-play')
        # Keep the series non-empty so the empty-series guard stays out of the way.
        repos.append({
            **untagged, 'name': 'frankie-kept', 'homepage': '',
            'html_url': 'https://github.com/SonghaiFan/frankie-kept', 'topics': ['frankie-series'],
        })
        untagged['topics'] = ['series-badge-api']
        untagged['homepage'] = 'https://untagged.example.com'
        client = FakeClient({
            (untagged['name'], '.github/brand/icon.svg'): RAW_SYMBOL_SVG,
            (untagged['name'], 'README.md'): b'# Untagged example\n',
            ('frank-old', '.github/brand/icon.svg'): RAW_SYMBOL_SVG,
            ('frank-old', 'README.md'): b'# Tagged example\n',
        })
        overrides = {untagged['name']: {'id': 'untagged-tile', 'name': 'Untagged Example'}}
        grouped, items, app_files, series_files = sync.build_series_data(
            client, 'SonghaiFan', repos, overrides
        )
        self.assertEqual([repo['name'] for repo in grouped['frankie']], ['frankie-kept'])
        rendered = [str(app_files), str(series_files)]
        for series, (icons, links) in items.items():
            self.assertNotIn(untagged, grouped[series])
            rendered.append(sync.render_profile_block(series, icons, links))
            rendered.append(sync.render_footer_html(series, icons, links, 'SonghaiFan', 'SonghaiFan'))
        self.assertTrue(app_files)
        self.assertTrue(series_files)
        for marker in (untagged['name'], untagged['homepage'], 'Untagged Example', 'untagged-tile'):
            self.assertNotIn(marker, '\n'.join(rendered))

        with redirect_stdout(io.StringIO()):
            sync.push_repos(client, 'SonghaiFan', repos, overrides)
        self.assertEqual([commit[0] for commit in client.commits], ['frank-old'])

    def test_sync_refuses_to_empty_a_series(self):
        repos = [repo for repo in self._sample_repos() if repo['name'] != 'frankie-play']
        with self.assertRaisesRegex(RuntimeError, 'frankie'):
            sync.build_series_data(FakeClient({}), 'SonghaiFan', repos, {})

    def test_private_series_repo_identity_stays_out_of_hub_and_sync_logs(self):
        repos = self._sample_repos()
        private = next(repo for repo in repos if repo['name'] == 'tool-old')
        private['private'] = True
        client = FakeClient({
            (private['name'], '.github/brand/icon.svg'): RAW_SYMBOL_SVG,
            (private['name'], 'README.md'): b'# Example\n',
        })
        _, items, app_files, series_files = sync.build_series_data(client, 'SonghaiFan', repos, {})
        for output in (items, app_files, series_files):
            self.assertNotIn(private['name'], str(output))
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            sync.push_repos(client, 'SonghaiFan', repos, {}, dry_run=True)
            with self.assertRaises(SystemExit):
                client.commit_files = lambda *_: self.fail(f'Error containing {private["name"]}')
                sync.push_repos(client, 'SonghaiFan', repos, {})
        self.assertIn('[private repository]', stdout.getvalue())
        self.assertIn('[private repository]', stderr.getvalue())
        self.assertNotIn(private['name'], stdout.getvalue() + stderr.getvalue())

    def test_rendered_footer_works_with_pages_footer_renderer(self):
        client = FakeClient({
            ('frank-old', '.github/brand/icon.svg'): FRAMED_TILE_SVG,
            ('tool-old', '.github/brand/icon.svg'): FRAMED_TILE_SVG,
            ('tool-new', '.github/brand/icon.svg'): RAW_SYMBOL_SVG,
            ('tool-new', '.github/brand/icon-dark.svg'): RAW_SYMBOL_DARK_SVG,
            ('frankie-play', '.github/brand/icon.svg'): RAW_SYMBOL_SVG,
        })
        _, items, _, _ = sync.build_series_data(client, 'SonghaiFan', self._sample_repos(), {})
        footer = sync.render_footer_html('franklin', *items['franklin'], 'SonghaiFan', 'SonghaiFan')
        self.assertIn('<picture data-monochrome="tool-new">', footer)
        self.assertIn('Tool Fork', footer)
        legacy_page = '<html><body><nav id="series-footer">old</nav></body></html>'
        rendered_page = pages.render(legacy_page, footer, 'franklin')
        self.assertEqual(pages.icons(rendered_page), pages.icons(footer, template=True))

    def test_profile_readme_update_is_idempotent(self):
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        block = sync.render_profile_block(
            'franklin',
            [{'id': 'leftopen', 'name': 'LeftOpen', 'title': 'LeftOpen',
              'description': 'Native macOS menu bar app for localhost ports.',
              'href': 'https://github.com/SonghaiFan/leftopen',
              'repo_url': 'https://github.com/SonghaiFan/leftopen',
              'live_url': 'https://leftopen.songhai.site/',
              'app_path': 'assets/apps/leftopen-12345678.svg'}],
            [{'id': 'tool-fork', 'name': 'Tool Fork', 'title': 'Tool Fork',
              'href': 'https://github.com/SonghaiFan/tool-fork'}],
        )
        first = sync.update_profile_readme(readme, 'franklin', block)
        second = sync.update_profile_readme(first, 'franklin', block)
        self.assertEqual(first, second)
        # Franklin profile_text_links is False, so fork link is omitted from Profile README
        self.assertNotIn('[Tool Fork]', first)
        self.assertIn('assets/apps/leftopen-12345678.svg', first)
        self.assertIn('**[LeftOpen](https://github.com/SonghaiFan/leftopen)** — Native macOS menu bar app for localhost ports.', first)
        self.assertNotIn('[Live]', first)

        # Nested child items render indented under their parent repo
        frank_block = sync.render_profile_block(
            'frank',
            [{'id': 'cytocausal', 'repo': 'cytocausal', 'name': 'cytocausal', 'title': 'cytocausal',
              'description': 'Causal graph interface.', 'href': 'https://cytocausal.songhai.site',
              'repo_url': 'https://github.com/SonghaiFan/cytocausal',
              'live_url': 'https://cytocausal.songhai.site',
              'app_path': 'assets/apps/cytocausal-12345678.svg'}],
            [{'id': 'access', 'repo': 'access', 'name': 'Access', 'title': 'Access',
              'description': 'ACCESS benchmark explorer.', 'href': 'https://github.com/SonghaiFan/access',
              'repo_url': 'https://github.com/SonghaiFan/access',
              'live_url': 'https://access.songhai.site', 'parent': 'cytocausal'}],
        )
        self.assertIn('\n  - **[Access](https://github.com/SonghaiFan/access)**', frank_block)

    def test_case_studies_are_profile_links_only(self):
        case_studies = [
            {'id': repo, 'repo': repo, 'name': repo.title(),
             'href': f'https://github.com/SonghaiFan/{repo}', 'parent': 'cytocausal',
             'show_in_footer': False}
            for repo in ('access', 'perspectiva')
        ]
        cytocausal = {'id': 'cytocausal', 'repo': 'cytocausal', 'name': 'cytocausal',
                      'title': 'cytocausal', 'alias': 'cytocausal',
                      'href': 'https://github.com/SonghaiFan/cytocausal'}
        profile = sync.render_profile_block('frank', [cytocausal], case_studies)
        footer = sync.render_footer_html('frank', [cytocausal], case_studies, 'SonghaiFan', 'SonghaiFan')
        self.assertIn(cytocausal['href'], footer)
        for item in case_studies:
            self.assertIn(f'\n  - **[{item["name"]}]({item["href"]})**', profile)
            self.assertNotIn(item['href'], footer)

    def test_push_skips_forks_and_commits_once_per_changed_repo(self):
        client = FakeClient({
            ('tool-new', 'README.md'): b'# Tool New\n\nHello.\n',
            ('tool-new', 'README.zh-CN.md'): b'# Tool New\n\n\xe4\xbd\xa0\xe5\xa5\xbd\xe3\x80\x82\n',
            ('tool-fork', 'README.md'): b'# Fork\n',
            ('tool-skill', 'README.md'): b'# Skill\n',
            ('frank-old', 'README.md'): b'# Frank\n',
            ('frankie-play', 'README.md'): b'# Frankie\n',
        })
        sync.push_repos(client, 'SonghaiFan', self._sample_repos(), {}, dry_run=False)
        pushed = {repo: files for repo, _, files, _ in client.commits}
        self.assertNotIn('tool-fork', pushed)
        self.assertIn('tool-new', pushed)
        self.assertEqual(sorted(pushed['tool-new']), ['README.md', 'README.zh-CN.md'])
        self.assertIn('tool-skill', pushed)
        self.assertIn('<!-- series-footer:start -->', pushed['tool-skill']['README.md'])

    def test_commit_files_sets_explicit_owner_author_and_committer(self):
        client = sync.GitHubClient('fake-token')
        calls = []

        def fake_request(method, path, payload=None, allow_404=False):
            calls.append((method, path, payload))
            if path.endswith('/git/ref/heads/main'):
                return {'object': {'sha': 'head123'}}
            if path.endswith('/git/commits/head123'):
                return {'tree': {'sha': 'tree123'}}
            if path.endswith('/git/blobs'):
                return {'sha': 'blob123'}
            if path.endswith('/git/trees'):
                return {'sha': 'newtree123'}
            if path.endswith('/git/commits'):
                return {'sha': 'newcommit123'}
            return {}

        client.request = fake_request
        sha = client.commit_files('SonghaiFan', 'example', 'main', {'README.md': 'hi'}, 'docs: sync')
        self.assertEqual(sha, 'newcommit123')
        commit_payload = next(p for m, path, p in calls if m == 'POST' and path.endswith('/git/commits'))
        self.assertEqual(commit_payload['author']['name'], sync.DEFAULT_COMMIT_NAME)
        self.assertEqual(commit_payload['author']['email'], sync.DEFAULT_COMMIT_EMAIL)
        self.assertEqual(commit_payload['committer']['name'], sync.DEFAULT_COMMIT_NAME)
        self.assertEqual(commit_payload['committer']['email'], sync.DEFAULT_COMMIT_EMAIL)

    def test_prerendered_icon_composer_png_pairs_take_precedence_and_render_picture(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            pre_dir = Path(tmp)
            light_png = b'\x89PNG\r\n\x1a\nLIGHT'
            dark_png = b'\x89PNG\r\n\x1a\nDARK'
            (pre_dir / 'frankie-play-light.png').write_bytes(light_png)
            (pre_dir / 'frankie-play-dark.png').write_bytes(dark_png)

            client = FakeClient({
                ('frank-old', '.github/brand/icon.svg'): FRAMED_TILE_SVG,
                ('tool-old', '.github/brand/icon.svg'): FRAMED_TILE_SVG,
            })
            overrides = {'frankie-play': {'alias': 'frankie-play-badge'}}
            _, items, app_files, series_files = sync.build_series_data(
                client, 'SonghaiFan', self._sample_repos(), overrides, prerendered_dir=pre_dir
            )
            frankie_icons, _ = items['frankie']
            self.assertEqual(len(frankie_icons), 1)
            item = frankie_icons[0]
            self.assertEqual(item['ext'], 'png')
            self.assertEqual(item['alias'], 'frankie-play-badge')
            self.assertEqual(item['dark_alias'], 'frankie-play-badge-dark')
            self.assertEqual(series_files['assets/series/frankie-play-badge.png'], light_png)
            self.assertEqual(series_files['assets/series/frankie-play-badge-dark.png'], dark_png)
            self.assertTrue(item['app_path'].endswith('.png'))
            self.assertTrue(item['dark_app_path'].endswith('.png'))
            self.assertEqual(app_files[item['app_path']], light_png)
            self.assertEqual(app_files[item['dark_app_path']], dark_png)

            footer = sync.render_footer_html('frankie', *items['frankie'], 'SonghaiFan', 'SonghaiFan')
            self.assertIn('<picture data-monochrome="frankie-play">', footer)
            self.assertIn('assets/series/frankie-play-badge-dark.png', footer)
            self.assertIn('assets/series/frankie-play-badge.png', footer)
            rendered_page = pages.render('<html><body><nav id="series-footer">old</nav></body></html>', footer, 'frankie')
            self.assertEqual(pages.icons(rendered_page), pages.icons(footer, template=True))


if __name__ == '__main__':
    unittest.main()

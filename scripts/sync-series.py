#!/usr/bin/env python3
"""Zero-config hub sync for Frank, Franklin, and Frankie series (stdlib only).

Discovers repositories by GitHub topic (`frank-series`, `franklin-series`,
`frankie-series`), fetches public brand SVGs directly via the GitHub API,
renders `assets/apps/`, `assets/series/`,
`assets/footers/*.html`, and Profile `README.md`, then pushes updated banners
to every non-fork series repository in a single atomic commit per repository.
"""
import argparse
import base64
import concurrent.futures
import copy
from datetime import datetime, timezone
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = 'http://www.w3.org/2000/svg'
ET.register_namespace('', NS)

SERIES = {
    'frank': {
        'topic': 'frank-series',
        'label': 'Frank series',
        'link_preference': 'repo',
        'profile_text_links': True,
    },
    'franklin': {
        'topic': 'franklin-series',
        'label': 'Franklin series',
        'link_preference': 'repo',
        'profile_text_links': False,
    },
    'frankie': {
        'topic': 'frankie-series',
        'label': 'Frankie series',
        'link_preference': 'repo',
        'profile_text_links': False,
    },
}

README_CANDIDATES = ('README.md', 'README.zh-CN.md', 'README_zh.md')
RAW_SERIES_BASE = 'https://raw.githubusercontent.com/{owner}/{hub}/main/assets/series'
PRERENDERED_DIR = ROOT / 'assets/icon-composer/rendered'
DEFAULT_COMMIT_NAME = 'Songhai'
DEFAULT_COMMIT_EMAIL = '95398822+SonghaiFan@users.noreply.github.com'


def _load_apply_footer():
    spec = importlib.util.spec_from_file_location(
        'apply_series_footer', ROOT / 'scripts/apply-series-footer.py'
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.apply


class GitHubAPIError(RuntimeError):
    def __init__(self, method, path, status, body, headers):
        super().__init__(f'GitHub API {method} {path} failed ({status}): {body}')
        self.status = status
        self.headers = headers


class GitHubClient:
    """Minimal GitHub REST client using stdlib only."""

    def __init__(self, token, api_base='https://api.github.com'):
        self.token = token
        self.api_base = api_base.rstrip('/')

    def request(self, method, path, payload=None, allow_404=False):
        url = path if path.startswith('http') else f'{self.api_base}{path}'
        headers = {
            'Accept': 'application/vnd.github+json',
            'User-Agent': 'SonghaiFan-series-hub-sync',
            'X-GitHub-Api-Version': '2022-11-28',
        }
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        data = None
        if payload is not None:
            data = json.dumps(payload).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        for attempt in range(3):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
                    raw = resp.read()
                    return json.loads(raw.decode('utf-8')) if raw else None
            except urllib.error.HTTPError as err:
                if allow_404 and err.code == 404:
                    return None
                body = err.read().decode('utf-8', errors='replace')
                if err.code in {500, 502, 503, 504} and attempt < 2:
                    time.sleep(2 ** attempt)
                    continue
                raise GitHubAPIError(method, path, err.code, body, err.headers) from err

    def list_repos(self, owner):
        """List all public & private repos owned by `owner`.

        Uses `/installation/repositories` for GitHub App installation tokens,
        falling back to `/user/repos?affiliation=owner` for user tokens / PATs.
        """
        repos = []
        try:
            page = 1
            while True:
                data = self.request('GET', f'/installation/repositories?per_page=100&page={page}')
                batch = data.get('repositories', [])
                repos.extend(batch)
                if len(batch) < 100:
                    break
                page += 1
        except GitHubAPIError as err:
            if err.status not in (403, 404):
                raise
            repos = []
            page = 1
            while True:
                batch = self.request('GET', f'/user/repos?affiliation=owner&per_page=100&page={page}')
                repos.extend(batch)
                if len(batch) < 100:
                    break
                page += 1
        return [r for r in repos if r.get('owner', {}).get('login', '').lower() == owner.lower()]

    def list_dir(self, owner, repo, path, ref):
        encoded = urllib.parse.quote(path, safe='/')
        suffix = f'/{encoded}' if encoded else ''
        data = self.request(
            'GET',
            f'/repos/{owner}/{repo}/contents{suffix}?ref={urllib.parse.quote(ref, safe="")}',
            allow_404=True,
        )
        return data if isinstance(data, list) else []

    def get_file(self, owner, repo, path, ref):
        encoded = urllib.parse.quote(path, safe='/')
        data = self.request(
            'GET',
            f'/repos/{owner}/{repo}/contents/{encoded}?ref={urllib.parse.quote(ref, safe="")}',
            allow_404=True,
        )
        if not isinstance(data, dict) or data.get('type') != 'file':
            return None
        if data.get('encoding') == 'base64' and 'content' in data:
            return base64.b64decode(data['content'])
        if data.get('download_url'):
            req = urllib.request.Request(
                data['download_url'],
                headers={'Authorization': f'Bearer {self.token}', 'User-Agent': 'SonghaiFan-series-hub-sync'}
                if self.token
                else {'User-Agent': 'SonghaiFan-series-hub-sync'},
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                return resp.read(2_000_001)
        return None

    def commit_files(self, owner, repo, branch, files, message):
        """Commit multiple files to `branch` in a single atomic commit."""
        ref_path = f'/repos/{owner}/{repo}/git/ref/heads/{urllib.parse.quote(branch, safe="/")}'
        head_sha = self.request('GET', ref_path)['object']['sha']
        base_tree_sha = self.request('GET', f'/repos/{owner}/{repo}/git/commits/{head_sha}')['tree']['sha']
        tree_entries = []
        for path, content in files.items():
            blob = self.request(
                'POST',
                f'/repos/{owner}/{repo}/git/blobs',
                {'content': content, 'encoding': 'utf-8'},
            )
            tree_entries.append({'path': path, 'mode': '100644', 'type': 'blob', 'sha': blob['sha']})
        new_tree = self.request(
            'POST',
            f'/repos/{owner}/{repo}/git/trees',
            {'base_tree': base_tree_sha, 'tree': tree_entries},
        )
        identity = {
            'name': os.environ.get('SERIES_COMMIT_NAME', DEFAULT_COMMIT_NAME),
            'email': os.environ.get('SERIES_COMMIT_EMAIL', DEFAULT_COMMIT_EMAIL),
            'date': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        }
        new_commit = self.request(
            'POST',
            f'/repos/{owner}/{repo}/git/commits',
            {
                'message': message,
                'tree': new_tree['sha'],
                'parents': [head_sha],
                'author': identity,
                'committer': identity,
            },
        )
        self.request(
            'PATCH',
            f'/repos/{owner}/{repo}/git/refs/heads/{urllib.parse.quote(branch, safe="/")}',
            {'sha': new_commit['sha']},
        )
        return new_commit['sha']


# --- SVG tiling (preserved from sync-logos.py + auto mode) ---

def _svg_el(tag, attrs):
    return ET.Element(f'{{{NS}}}{tag}', attrs)


def parse_svg(raw_bytes):
    if len(raw_bytes) > 2_000_000:
        raise ValueError('SVG exceeds 2 MB')
    root = ET.fromstring(raw_bytes)
    if root.tag != f'{{{NS}}}svg':
        raise ValueError('Expected an SVG document')
    return root


def _is_already_framed(source):
    """Detect whether an SVG already has a full-bleed rounded tile background."""
    vb = (source.get('viewBox') or '').replace(',', ' ').split()
    vw = float(vb[2]) if len(vb) == 4 else float(re.sub(r'[^0-9.]', '', source.get('width', '256') or '256') or 256)
    vh = float(vb[3]) if len(vb) == 4 else float(re.sub(r'[^0-9.]', '', source.get('height', '256') or '256') or 256)
    for child in source:
        if child.tag != f'{{{NS}}}rect':
            continue
        rx = float(re.sub(r'[^0-9.]', '', child.get('rx', '0') or '0') or 0)
        ry = float(re.sub(r'[^0-9.]', '', child.get('ry', '0') or '0') or 0)
        w = float(re.sub(r'[^0-9.]', '', child.get('width', '0') or '0') or 0)
        h = float(re.sub(r'[^0-9.]', '', child.get('height', '0') or '0') or 0)
        if (rx > 0 or ry > 0) and w >= vw * 0.85 and h >= vh * 0.85:
            return True
    return False


def tile_svg(source, mode):
    if mode == 'auto':
        mode = 'series' if _is_already_framed(source) else 'icon'
    if mode == 'board':
        board = copy.deepcopy(next(el for el in source if el.tag == f'{{{NS}}}svg'))
        board.attrib.update(viewBox='48 48 416 418', width='256', height='256')
        board.attrib.pop('x', None)
        board.attrib.pop('y', None)
        return board
    if mode == 'series':
        return copy.deepcopy(source)
    source = copy.deepcopy(source)
    if mode == 'mirrored-icon':
        source = next(el for el in source if el.tag == f'{{{NS}}}svg')
    fill = 'none'
    background = next(
        (
            el
            for el in source
            if el.tag == f'{{{NS}}}rect' and el.get('width') == '256' and el.get('height') == '256'
        ),
        None,
    )
    if background is not None:
        fill = background.get('fill', 'none')
        source.remove(background)
    paths = list(source.iter(f'{{{NS}}}path'))
    if mode == 'poker' and len(paths) > 1 and paths[0].get('d', '').startswith('M2.042,7.5'):
        fill = re.search(r'fill:([^;]+)', paths[1].get('style', '')).group(1)
        for old in paths[:2]:
            next(parent for parent in source.iter() if old in list(parent)).remove(old)
    if mode == 'list' and paths and paths[0].get('d', '').startswith('M63.792 35'):
        mark = paths[0]
        fill = mark.get('fill')
        mark.set('d', mark.get('d').split('Z', 1)[1])
        mark.set('fill', '#ffffff')
    root = _svg_el('svg', {'viewBox': '0 0 256 256', 'width': '256', 'height': '256'})
    frame = {'x': '0', 'y': '0', 'width': '256', 'height': '256', 'rx': '56', 'fill': fill}
    if fill == 'none':
        frame.update(
            x='2',
            y='2',
            width='252',
            height='252',
            stroke='#888888',
            **{'stroke-opacity': '0.32', 'stroke-width': '4'},
        )
    root.append(_svg_el('rect', frame))
    source.attrib.update(x='24', y='24', width='208', height='208')
    root.append(source)
    return root


def render_tile(item_id, source_root, mode, badge=None):
    root = tile_svg(source_root, mode)
    if badge:
        if badge not in {'iOS', 'API'}:
            raise ValueError(f'Unsupported badge: {badge}')
        root.append(
            _svg_el(
                'rect',
                {
                    'x': '126',
                    'y': '180',
                    'width': '126',
                    'height': '72',
                    'rx': '20',
                    'fill': '#242424',
                    'stroke': '#ffffff',
                    'stroke-width': '5',
                },
            )
        )
        label = _svg_el(
            'text',
            {
                'x': '189',
                'y': '228',
                'text-anchor': 'middle',
                'font-family': 'Arial, Helvetica, sans-serif',
                'font-size': '42',
                'font-weight': '700',
                'fill': '#ffffff',
            },
        )
        label.text = badge
        root.append(label)
    content = '\n'.join(line.rstrip() for line in ET.tostring(root, encoding='unicode').splitlines()) + '\n'
    digest = hashlib.sha256(content.encode('utf-8')).hexdigest()[:8]
    return f'assets/apps/{item_id}-{digest}.svg', content


# --- Discovery & resolution ---

def default_display_name(repo_name):
    return ' '.join(part.capitalize() for part in re.split(r'[-_]+', repo_name) if part)


def resolve_href(repo, series_cfg, override, is_text_only=False):
    if 'href' in override:
        return override['href']
    if repo.get('fork'):
        return repo['html_url']
    if repo.get('private'):
        return None
    if is_text_only or series_cfg['link_preference'] == 'repo':
        return repo['html_url']
    homepage = (repo.get('homepage') or '').strip()
    return homepage or repo['html_url']


def resolve_badge(topics, override):
    if 'badge' in override:
        return override['badge']
    if 'series-badge-api' in topics:
        return 'API'
    if 'series-badge-ios' in topics:
        return 'iOS'
    return None


def discover_series(repos, overrides):
    """Group repositories by series topic, sorted chronologically by created_at."""
    grouped = {name: [] for name in SERIES}
    for repo in repos:
        if repo.get('archived'):
            continue
        topics = set(repo.get('topics') or [])
        matched = [name for name, cfg in SERIES.items() if cfg['topic'] in topics]
        if not matched:
            continue
        if len(matched) > 1:
            label = repo['name'] if repo.get('private') is False else '[private repository]'
            raise ValueError(f'Repository {label} matches multiple series topics: {matched}')
        grouped[matched[0]].append(repo)

    for series_name in grouped:
        grouped[series_name].sort(
            key=lambda r: (
                overrides.get(r['name'], {}).get('sort_key', r.get('created_at', '')),
                r['name'],
            )
        )
    return grouped


def fetch_repo_icon(client, owner, repo, repos_by_name, override):
    """Auto-detect and fetch light (and optional dark) SVG for a repo.

    Priority:
      1. Repo's own `.github/brand/icon.svg` (+ optional `icon-dark.svg`)
      2. Explicit `icon_path` (and optional `icon_repo`) in overrides
      3. Repo's own `.github/brand/icon-light.svg`
      4. Repo's own `.github/brand/series/<id>.svg` or `<repo>.svg`
    """
    repo_name = repo['name']
    branch = repo['default_branch']
    item_id = override.get('id', repo_name)

    brand_entries = {e['name'] for e in client.list_dir(owner, repo_name, '.github/brand', branch)}

    # 1. New zero-config convention: .github/brand/icon.svg
    if 'icon.svg' in brand_entries:
        light_bytes = client.get_file(owner, repo_name, '.github/brand/icon.svg', branch)
        dark_bytes = None
        if 'icon-dark.svg' in brand_entries:
            candidate = client.get_file(owner, repo_name, '.github/brand/icon-dark.svg', branch)
            if candidate and candidate != light_bytes:
                dark_bytes = candidate
        return light_bytes, dark_bytes, override.get('mode', 'auto')

    # 2. Explicit legacy override (icon_repo / icon_path)
    if override.get('icon_path') or override.get('icon_repo'):
        src_repo_name = override.get('icon_repo', repo_name)
        src_repo = repos_by_name.get(src_repo_name)
        if src_repo is None:
            return None, None, None
        src_branch = src_repo['default_branch']
        src_path = override.get('icon_path', '.github/brand/icon-light.svg')
        light_bytes = client.get_file(owner, src_repo_name, src_path, src_branch)
        if not light_bytes:
            raise ValueError(f'Configured icon not found: {src_repo_name}/{src_path}@{src_branch}')
        dark_bytes = None
        if override.get('dark_icon'):
            dark_bytes = client.get_file(owner, src_repo_name, '.github/brand/icon-dark.svg', src_branch)
        default_mode = 'series' if '/series/' in src_path else 'icon'
        return light_bytes, dark_bytes, override.get('mode', default_mode)

    # 3. Legacy frankie convention: .github/brand/icon-light.svg
    if 'icon-light.svg' in brand_entries:
        light_bytes = client.get_file(owner, repo_name, '.github/brand/icon-light.svg', branch)
        dark_bytes = None
        if override.get('dark_icon') and 'icon-dark.svg' in brand_entries:
            candidate = client.get_file(owner, repo_name, '.github/brand/icon-dark.svg', branch)
            if candidate and candidate != light_bytes:
                dark_bytes = candidate
        return light_bytes, dark_bytes, override.get('mode', 'icon')

    # 4. Legacy frank / franklin convention: .github/brand/series/<id>.svg
    if 'series' in brand_entries:
        series_entries = {e['name'] for e in client.list_dir(owner, repo_name, '.github/brand/series', branch)}
        for candidate_name in dict.fromkeys([f'{item_id}.svg', f'{repo_name}.svg']):
            if candidate_name in series_entries:
                light_bytes = client.get_file(
                    owner, repo_name, f'.github/brand/series/{candidate_name}', branch
                )
                return light_bytes, None, override.get('mode', 'series')

    return None, None, None


# --- Rendering ---

def shorten_description(text, max_len=130):
    cleaned = re.sub(r':[a-z0-9_+-]+:', '', text or '')
    cleaned = ' '.join(cleaned.split()).strip()
    if not cleaned:
        return ''
    if len(cleaned) > max_len:
        match = re.search(r'(?<!\b[A-Z])[.!?](?:\s|$)', cleaned)
        if match and match.end() >= 25:
            cleaned = cleaned[:match.end()].strip()
    if cleaned and cleaned[-1] not in '.!?。！？':
        cleaned += '.'
    return cleaned


def resolve_live_url(repo, override):
    if repo.get('fork'):
        return None
    candidate = (
        override.get('live_url')
        or override.get('href')
        or (repo.get('homepage') or '').strip()
    )
    if not candidate:
        return None
    repo_url = (repo.get('html_url') or '').rstrip('/')
    if candidate.rstrip('/') == repo_url:
        return None
    return candidate


def _render_icon_entry(item, src, dark_src=None, href=None, size=32, align=None):
    alt = html.escape(item['name'], quote=True)
    title = html.escape(item['title'], quote=True)
    align_attr = f' align="{align}"' if align else ''
    img = (
        f'<img src="{html.escape(src, quote=True)}" width="{size}" height="{size}"'
        f'{align_attr} alt="{alt}" title="{title}" />'
    )
    if dark_src:
        item_id = html.escape(item['id'], quote=True)
        inner = (
            f'<picture data-monochrome="{item_id}">'
            f'<source media="(prefers-color-scheme: dark)" srcset="{html.escape(dark_src, quote=True)}">'
            f'{img}</picture>'
        )
    else:
        inner = img
    if href:
        return f'<a href="{html.escape(href, quote=True)}">{inner}</a>'
    return inner


def render_footer_html(series_name, icon_items, text_items, owner, hub_repo):
    raw_base = RAW_SERIES_BASE.format(owner=owner, hub=hub_repo)
    label = SERIES[series_name]['label']
    lines = ['<!-- series-footer:start -->', '']
    if icon_items:
        lines.append('<p align="center">')
        rendered = []
        for item in icon_items:
            ext = item.get('ext', 'svg')
            src = f'{raw_base}/{item["alias"]}.{ext}'
            dark_src = f'{raw_base}/{item["dark_alias"]}.{ext}' if item.get('dark_alias') else None
            rendered.append(_render_icon_entry(item, src, dark_src, href=item['href']))
        for idx, entry in enumerate(rendered):
            prefix = '' if idx == 0 else '  '
            suffix = '&nbsp;' if idx < len(rendered) - 1 else ''
            lines.append(f'{prefix}{entry}{suffix}')
        lines.append('</p>')
        lines.append('')
    if text_items:
        links = [
            f'<a href="{html.escape(item["href"], quote=True)}">{html.escape(item["name"])}</a>'
            for item in text_items
            if item['href'] and item.get('show_in_footer', True)
        ]
        if links:
            lines.append(f'<p align="center">{" · ".join(links)}</p>')
            lines.append('')
    lines.append(
        f'<p align="center"><sub>{html.escape(label)} · Made by '
        f'<a href="https://github.com/{html.escape(owner, quote=True)}">Songhai Fan</a></sub></p>'
    )
    lines.append('')
    lines.append('<!-- series-footer:end -->')
    return '\n'.join(lines) + '\n'


def _format_profile_row(item, include_icon=True, indent=''):
    repo_url = item.get('repo_url', item['href'])
    parts = []
    if include_icon and item.get('app_path'):
        icon_html = _render_icon_entry(
            item,
            item['app_path'],
            item.get('dark_app_path'),
            href=repo_url,
            size=20,
            align='absmiddle',
        )
        parts.append(f'{icon_html}&nbsp;')
    if repo_url:
        parts.append(f'**[{item["name"]}]({repo_url})**')
    else:
        parts.append(f'**{item["name"]}**')
    line = ' '.join(parts)
    if item.get('description'):
        line += f' — {item["description"]}'
    return f'{indent}- {line}'


def render_profile_block(series_name, icon_items, text_items):
    start = f'<!-- series-profile:{series_name}:start -->'
    end = f'<!-- series-profile:{series_name}:end -->'
    children_by_parent = {}
    top_text_items = []
    if SERIES[series_name]['profile_text_links'] and text_items:
        parent_repos = {item.get('repo') for item in icon_items if item.get('repo')}
        for item in text_items:
            if not (item.get('repo_url') or item.get('href')):
                continue
            parent = item.get('parent')
            if parent and parent in parent_repos:
                children_by_parent.setdefault(parent, []).append(item)
            else:
                top_text_items.append(item)

    lines = [start]
    for item in icon_items:
        lines.append(_format_profile_row(item, include_icon=True))
        for child in children_by_parent.get(item.get('repo'), []):
            lines.append(_format_profile_row(child, include_icon=False, indent='  '))
    for item in top_text_items:
        lines.append(_format_profile_row(item, include_icon=False))
    lines.append(end)
    return '\n'.join(lines)


def update_profile_readme(readme_text, series_name, block):
    start = f'<!-- series-profile:{series_name}:start -->'
    end = f'<!-- series-profile:{series_name}:end -->'
    if readme_text.count(start) != 1 or readme_text.count(end) != 1:
        raise ValueError(f'Expected single profile markers for {series_name} in README.md')
    pattern = re.escape(start) + r'[\s\S]*?' + re.escape(end)
    return re.sub(pattern, lambda _: block, readme_text, count=1)


# --- Hub sync & child repo push ---

def load_prerendered_icon(prerendered_dir, item_id):
    """Return (light_png_bytes, dark_png_bytes_or_none) if a pre-rendered Icon Composer PNG exists."""
    if not prerendered_dir:
        return None, None
    light_path = prerendered_dir / f'{item_id}-light.png'
    if not light_path.is_file():
        return None, None
    dark_path = prerendered_dir / f'{item_id}-dark.png'
    dark_bytes = dark_path.read_bytes() if dark_path.is_file() else None
    return light_path.read_bytes(), dark_bytes


def build_series_data(client, owner, repos, overrides, prerendered_dir=PRERENDERED_DIR):
    grouped = discover_series(repos, overrides)
    public_repos = {r['name']: r for r in repos if r.get('private') is False}

    # Safety guard: refuse to wipe a series if discovery returns nothing
    missing = [
        name for name, items in grouped.items()
        if not any(repo['name'] in public_repos for repo in items)
    ]
    if missing:
        raise RuntimeError(
            f'Discovered 0 public repositories for series {missing}. '
            'Add the corresponding *-series GitHub topics before running sync.'
        )

    prerendered_icons = {}
    icon_jobs = []
    for series_name, series_repos in grouped.items():
        for repo in series_repos:
            if repo['name'] not in public_repos:
                continue
            topics = set(repo.get('topics') or [])
            if 'series-footer-only' in topics or 'series-text' in topics or repo.get('fork'):
                continue
            override = overrides.get(repo['name'], {})
            item_id = override.get('id', repo['name'])
            pre_light, pre_dark = load_prerendered_icon(prerendered_dir, item_id)
            if pre_light is not None:
                prerendered_icons[repo['name']] = (pre_light, pre_dark)
            else:
                icon_jobs.append((series_name, repo, override))

    def _fetch(job):
        series_name, repo, override = job
        return repo['name'], fetch_repo_icon(client, owner, repo, public_repos, override)

    fetched_icons = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for repo_name, result in pool.map(_fetch, icon_jobs):
            fetched_icons[repo_name] = result

    all_app_files = {}
    all_series_files = {}
    series_items = {}

    for series_name, series_repos in grouped.items():
        cfg = SERIES[series_name]
        icon_items = []
        text_items = []
        for repo in series_repos:
            if repo['name'] not in public_repos:
                continue
            topics = set(repo.get('topics') or [])
            if 'series-footer-only' in topics:
                continue
            override = overrides.get(repo['name'], {})
            item_id = override.get('id', repo['name'])
            name = override.get('name', default_display_name(repo['name']))
            badge = resolve_badge(topics, override)
            default_title = f'{name} · {badge}' if badge and not name.endswith(badge) else name
            title = override.get('title', default_title)

            description = shorten_description(
                override.get('description', repo.get('description') or '')
            )
            live_url = resolve_live_url(repo, override)
            extra_links = override.get('extra_links') or []

            pre_light, pre_dark = prerendered_icons.get(repo['name'], (None, None))
            light_bytes, dark_bytes, mode = fetched_icons.get(repo['name'], (None, None, None))
            if pre_light is not None and not repo.get('fork') and 'series-text' not in topics:
                alias = override.get('alias', item_id)
                digest = hashlib.sha256(pre_light).hexdigest()[:8]
                app_path = f'assets/apps/{item_id}-{digest}.png'
                all_app_files[app_path] = pre_light
                all_series_files[f'assets/series/{alias}.png'] = pre_light

                dark_app_path = None
                dark_alias = None
                if pre_dark is not None:
                    dark_digest = hashlib.sha256(pre_dark).hexdigest()[:8]
                    dark_app_path = f'assets/apps/{item_id}-dark-{dark_digest}.png'
                    dark_alias = f'{alias}-dark'
                    all_app_files[dark_app_path] = pre_dark
                    all_series_files[f'assets/series/{dark_alias}.png'] = pre_dark

                icon_items.append(
                    {
                        'id': item_id,
                        'repo': repo['name'],
                        'name': name,
                        'title': title,
                        'description': description,
                        'href': resolve_href(repo, cfg, override, is_text_only=False),
                        'repo_url': repo['html_url'],
                        'live_url': live_url,
                        'extra_links': extra_links,
                        'app_path': app_path,
                        'alias': alias,
                        'dark_app_path': dark_app_path,
                        'dark_alias': dark_alias,
                        'ext': 'png',
                    }
                )
            elif light_bytes and not repo.get('fork') and 'series-text' not in topics:
                app_path, content = render_tile(item_id, parse_svg(light_bytes), mode, badge=badge)
                alias = override.get('alias', item_id)
                all_app_files[app_path] = content
                all_series_files[f'assets/series/{alias}.svg'] = content

                dark_app_path = None
                dark_alias = None
                if dark_bytes:
                    dark_id = f'{item_id}-dark'
                    dark_app_path, dark_content = render_tile(
                        dark_id, parse_svg(dark_bytes), mode, badge=badge
                    )
                    dark_alias = f'{alias}-dark'
                    all_app_files[dark_app_path] = dark_content
                    all_series_files[f'assets/series/{dark_alias}.svg'] = dark_content

                icon_items.append(
                    {
                        'id': item_id,
                        'repo': repo['name'],
                        'name': name,
                        'title': title,
                        'description': description,
                        'href': resolve_href(repo, cfg, override, is_text_only=False),
                        'repo_url': repo['html_url'],
                        'live_url': live_url,
                        'extra_links': extra_links,
                        'app_path': app_path,
                        'alias': alias,
                        'dark_app_path': dark_app_path,
                        'dark_alias': dark_alias,
                        'ext': 'svg',
                    }
                )
            else:
                href = resolve_href(repo, cfg, override, is_text_only=True)
                if href:
                    text_items.append(
                        {
                            'id': item_id,
                            'repo': repo['name'],
                            'name': name,
                            'title': title,
                            'description': description,
                            'href': href,
                            'repo_url': repo['html_url'],
                            'live_url': live_url,
                            'extra_links': extra_links,
                            'parent': override.get('parent'),
                            'show_in_footer': override.get('show_in_footer', True),
                        }
                    )
        series_items[series_name] = (icon_items, text_items)

    return grouped, series_items, all_app_files, all_series_files


def sync_hub(client, owner, hub_repo, repos, overrides, dry_run=False):
    grouped, series_items, all_app_files, all_series_files = build_series_data(
        client, owner, repos, overrides
    )
    readme_path = ROOT / 'README.md'
    readme_before = readme_path.read_text(encoding='utf-8')
    readme_after = readme_before

    footer_outputs = {}
    for series_name in SERIES:
        icon_items, text_items = series_items[series_name]
        footer_html = render_footer_html(series_name, icon_items, text_items, owner, hub_repo)
        footer_outputs[ROOT / 'assets/footers' / f'{series_name}.html'] = footer_html
        profile_block = render_profile_block(series_name, icon_items, text_items)
        readme_after = update_profile_readme(readme_after, series_name, profile_block)

    if dry_run:
        print('[dry-run] Hub summary:')
        for series_name in SERIES:
            icons, texts = series_items[series_name]
            targets = [r['name'] for r in grouped[series_name] if not r.get('fork')]
            print(
                f'  {series_name:8s}: {len(icons)} icons, {len(texts)} text links, '
                f'{len(targets)} push targets'
            )
            print('    icons:', ', '.join(f"{i['repo']}({i['name']})" for i in icons))
            if texts:
                print('    text :', ', '.join(f"{t['repo']}({t['name']})" for t in texts))
        for path, content in footer_outputs.items():
            changed = (not path.exists()) or (path.read_text(encoding='utf-8') != content)
            print(f'  {path.relative_to(ROOT)}: {"CHANGED" if changed else "unchanged"}')
        print(f'  README.md: {"CHANGED" if readme_after != readme_before else "unchanged"}')
        return grouped

    def _write_asset(rel_path, content):
        target = ROOT / rel_path
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding='utf-8')

    apps_dir = ROOT / 'assets/apps'
    apps_dir.mkdir(parents=True, exist_ok=True)
    for rel_path, content in all_app_files.items():
        _write_asset(rel_path, content)
    for pattern in ('*.svg', '*.png'):
        for old in apps_dir.glob(pattern):
            if old.relative_to(ROOT).as_posix() not in all_app_files:
                old.unlink()

    series_dir = ROOT / 'assets/series'
    series_dir.mkdir(parents=True, exist_ok=True)
    for rel_path, content in all_series_files.items():
        _write_asset(rel_path, content)
    for pattern in ('*.svg', '*.png'):
        for old in series_dir.glob(pattern):
            if old.relative_to(ROOT).as_posix() not in all_series_files:
                old.unlink()

    for path, content in footer_outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    if readme_after != readme_before:
        readme_path.write_text(readme_after, encoding='utf-8')

    print(
        f'Hub synced: {len(all_app_files)} app tiles, '
        f'{len(all_series_files)} series aliases, {len(footer_outputs)} footers.'
    )
    return grouped


def push_repos(client, owner, repos, overrides, dry_run=False):
    apply_footer = _load_apply_footer()
    grouped = discover_series(repos, overrides)
    renderer_bytes = (ROOT / 'scripts/pages_footer.py').read_bytes()

    banners = {
        series_name: (ROOT / 'assets/footers' / f'{series_name}.html').read_text(encoding='utf-8').strip()
        for series_name in SERIES
    }

    failures = []
    updated_count = 0

    for series_name, series_repos in grouped.items():
        banner = banners[series_name]
        expected_revision = hashlib.sha256(renderer_bytes + banner.encode('utf-8')).hexdigest() + '\n'

        for repo in series_repos:
            if repo.get('fork') or repo.get('archived'):
                continue
            repo_name = repo['name']
            branch = repo['default_branch']
            public = repo.get('private') is False
            label = f'{repo_name}@{branch}' if public else '[private repository]'
            try:
                root_entries = {e['name'] for e in client.list_dir(owner, repo_name, '', branch)}
                changes = {}
                for readme_name in README_CANDIDATES:
                    if readme_name not in root_entries:
                        continue
                    raw = client.get_file(owner, repo_name, readme_name, branch)
                    if raw is None:
                        continue
                    before = raw.decode('utf-8')
                    after = apply_footer(before, banner)
                    if after != before:
                        changes[readme_name] = after

                if '.github' in root_entries:
                    pages_raw = client.get_file(owner, repo_name, '.github/workflows/pages.yml', branch)
                    if pages_raw and b'SonghaiFan/SonghaiFan/.github/actions/series-footer@' in pages_raw:
                        ver_raw = client.get_file(owner, repo_name, '.github/series-footer.version', branch)
                        current_ver = ver_raw.decode('utf-8') if ver_raw is not None else None
                        if current_ver != expected_revision:
                            changes['.github/series-footer.version'] = expected_revision

                if not changes:
                    continue

                updated_count += 1
                file_list = ', '.join(sorted(changes))
                if dry_run:
                    print(f'[dry-run] Would push {series_name}/{label}: {file_list}')
                else:
                    sha = client.commit_files(
                        owner, repo_name, branch, changes, 'docs: sync shared series footer'
                    )
                    revision = f' ({sha[:7]})' if public else ''
                    print(f'Pushed {series_name}/{label}{revision}: {file_list}')
            except Exception as err:
                failures.append(label)
                # Error text can name the repository, so it is shown for public ones only.
                status = f' (HTTP {err.status})' if isinstance(err, GitHubAPIError) else ''
                detail = f': {err}' if public else status
                print(f'ERROR syncing {label}{detail}', file=sys.stderr)

    print(f'Repo push summary: {updated_count} repo(s) {"would update" if dry_run else "updated"}, {len(failures)} error(s).')
    if failures:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description='Sync Frank/Franklin/Frankie series banners from hub.')
    parser.add_argument('--owner', default=os.environ.get('SERIES_OWNER', 'SonghaiFan'))
    parser.add_argument('--hub-repo', default=os.environ.get('SERIES_HUB_REPO', 'SonghaiFan'))
    parser.add_argument('--sync-hub', action='store_true', help='Update hub assets, footers, and Profile README')
    parser.add_argument('--push-repos', action='store_true', help='Push updated banners to child repositories')
    parser.add_argument('--dry-run', action='store_true', help='Preview changes without writing files or pushing')
    args = parser.parse_args()

    if not args.sync_hub and not args.push_repos:
        args.sync_hub = True
        args.push_repos = True

    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if not token:
        raise SystemExit('Missing GH_TOKEN or GITHUB_TOKEN environment variable')

    overrides_path = ROOT / 'scripts/series-overrides.json'
    overrides = json.loads(overrides_path.read_text(encoding='utf-8')) if overrides_path.exists() else {}

    client = GitHubClient(token)
    try:
        repos = client.list_repos(args.owner)
        if args.sync_hub:
            sync_hub(client, args.owner, args.hub_repo, repos, overrides, dry_run=args.dry_run)
        if args.push_repos:
            push_repos(client, args.owner, repos, overrides, dry_run=args.dry_run)
    except GitHubAPIError as err:
        # The API path and response body may name a private repository.
        raise SystemExit(f'Series sync failed (HTTP {err.status}).') from None
    except (RuntimeError, ValueError) as err:
        # Raised by this script about public repositories only.
        raise SystemExit(f'Series sync failed: {err}') from None


if __name__ == '__main__':
    main()

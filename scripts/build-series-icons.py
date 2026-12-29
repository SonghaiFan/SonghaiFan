#!/usr/bin/env python3
"""Build Apple Icon Composer (.icon) bundles and optimized Light/Dark PNGs for all series
(Frank, Franklin, and Frankie — 28 icons total).

Usage:
  # Full rebuild from local repos + render with Apple ictool:
  python3 scripts/build-series-icons.py

  # Re-render PNGs after manually tweaking any .icon bundle in Icon Composer.app:
  python3 scripts/build-series-icons.py --render-only
"""
import argparse
import concurrent.futures
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
from PIL import Image, ImageCms, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BUNDLES_DIR = ROOT / 'assets/icon-composer/bundles'
RENDERED_DIR = ROOT / 'assets/icon-composer/rendered'
SERIES_SRC_DIR = ROOT / 'assets/series'
DEFAULT_DEV_ROOT = ROOT.parent
API_BADGE_IDS = {'frankie-owspace-api', 'frankie-tarot-api'}
OUTPUT_SIZE = 128  # 4x Retina for 32px footer icons


def find_ictool() -> str:
    candidates = [
        '/Applications/Xcode.app/Contents/Applications/Icon Composer.app/Contents/Executables/ictool',
        '/Applications/Icon Composer.app/Contents/Executables/ictool',
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    found = shutil.which('ictool')
    if found:
        return found
    raise SystemExit('Apple Icon Composer ictool not found. Install Xcode 26+ or Icon Composer.app on macOS.')


def strip_ns(svg_text: str) -> str:
    s = svg_text.replace('ns0:', '').replace('xmlns:ns0=', 'xmlns=')
    s = re.sub(r'\s+xmlns:ns\d+="[^"]+"', '', s)
    s = re.sub(r'\s+ns\d+:[a-zA-Z_-]+="[^"]+"', '', s)
    return re.sub(r'<\?xml[^?]*\?>', '', s).strip()


def wrap_svg(inner: str, viewbox: str = '0 0 256 256') -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" '
        f'viewBox="{viewbox}">{inner}</svg>'
    )


def srgb(r: int, g: int, b: int) -> str:
    return f'extended-srgb:{r/255.0:.5f},{g/255.0:.5f},{b/255.0:.5f},1.00000'


def read_series_svg(name: str, fallback_paths: list[Path]) -> str:
    """Read raw SVG from assets/series/<name>.svg if still present, else from local dev repo."""
    candidates = [SERIES_SRC_DIR / f'{name}.svg', *fallback_paths]
    for p in candidates:
        if p.is_file():
            return strip_ns(p.read_text(encoding='utf-8'))
    raise FileNotFoundError(f'Source SVG for {name} not found in {candidates}')


def inner_nested_svg(svg_text: str) -> tuple[str, str]:
    """Extract (viewBox, inner_markup) from an inner <svg ...>...</svg> inside a framed tile."""
    m = re.search(r'<svg[^>]*>.*?<svg([^>]*)>(.*)</svg>\s*</svg>', svg_text, re.S)
    if m:
        attrs, inner = m.group(1), m.group(2)
        vb_m = re.search(r'viewBox="([^"]+)"', attrs)
        vb = vb_m.group(1) if vb_m else '0 0 256 256'
        return vb, inner.strip()
    m = re.search(r'<svg([^>]*)>(.*)</svg>', svg_text, re.S)
    assert m, 'Invalid SVG'
    attrs, inner = m.group(1), m.group(2)
    vb_m = re.search(r'viewBox="([^"]+)"', attrs)
    vb = vb_m.group(1) if vb_m else '0 0 256 256'
    return vb, inner.strip()


# ======================== FRANK SERIES (6) ========================

def build_frank_specs(dev_root: Path) -> list[dict]:
    frank = dev_root / 'frank'
    light_default = 'system-light'
    dark_default = 'system-dark'
    specs = []

    # 1. ttng (narrative-graph)
    s = read_series_svg('ttng', [frank / 'narrative-graph/.github/brand/series/ttng.svg'])
    vb, inner = inner_nested_svg(s)
    ttng_dark = (
        inner.replace('#4e79a7', '#6BA0D6')
        .replace('#f28e2b', '#FFA040')
        .replace('#1a1a1a', '#F4F4F5')
    )
    specs.append({
        'id': 'ttng',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(inner, viewbox=vb),
        'svg_dark': wrap_svg(ttng_dark, viewbox=vb),
        'scale': 0.74, 'glass': True,
    })

    # 2. cytocausal
    s = read_series_svg('cytocausal', [frank / 'cytocausal/.github/brand/icon.svg', frank / 'cytocausal/.github/brand/icon-light.svg'])
    vb, inner = inner_nested_svg(s)
    cyto_dark = inner.replace('#8A6A0E', '#C49A24').replace('#20201B', '#FCD34D')
    specs.append({
        'id': 'cytocausal',
        'fill_light': {'automatic-gradient': srgb(251, 201, 43)},
        'fill_dark': dark_default,
        'svg_light': wrap_svg(inner, viewbox=vb),
        'svg_dark': wrap_svg(cyto_dark, viewbox=vb),
        'scale': 0.88, 'glass': True,
    })

    # 3. aethel
    s = read_series_svg('aethel', [frank / 'aethel/.github/brand/icon.svg', frank / 'aethel/.github/brand/icon-light.svg'])
    vb, inner = inner_nested_svg(s)
    specs.append({
        'id': 'aethel',
        'fill_light': {'automatic-gradient': srgb(24, 24, 26)},
        'fill_dark': dark_default,
        'svg_light': wrap_svg(inner, viewbox=vb),
        'svg_dark': wrap_svg(inner, viewbox=vb),
        'scale': 0.84, 'glass': True,
    })

    # 4. visdelta
    s = read_series_svg('visdelta', [frank / 'visdelta/.github/brand/icon.svg', frank / 'visdelta/.github/brand/icon-light.svg'])
    vb, inner = inner_nested_svg(s)
    # Original viewBox="12 44 232 167" -> center inside 232x232 square: y starts at 44 - (232-167)/2 = 11.5
    vis_dark = (
        inner.replace('#4269d0', '#638BF5')
        .replace('#ff725c', '#FF8570')
        .replace('#efb118', '#F7C331')
    )
    specs.append({
        'id': 'visdelta',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(inner, viewbox='12 11.5 232 232'),
        'svg_dark': wrap_svg(vis_dark, viewbox='12 11.5 232 232'),
        'scale': 0.72, 'glass': True,
    })

    # 5. syuze
    s = read_series_svg('syuze', [frank / 'syuze/.github/brand/icon.svg', frank / 'syuze/.github/brand/icon-light.svg'])
    vb, inner = inner_nested_svg(s)
    syuze_dark = inner.replace('#1f1e1b', '#F4F1EA')
    specs.append({
        'id': 'syuze',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(inner, viewbox=vb),
        'svg_dark': wrap_svg(syuze_dark, viewbox=vb),
        'scale': 0.56, 'glass': True,
    })

    # 6. news-metro
    s = read_series_svg('news-metro', [frank / 'news-metro/.github/brand/icon.svg', frank / 'news-metro/.github/brand/icon-light.svg'])
    vb, inner = inner_nested_svg(s)
    nm_dark = inner.replace('#0101fd', '#5B7CFF').replace('#111111', '#F4F4F5')
    specs.append({
        'id': 'news-metro',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(inner, viewbox=vb),
        'svg_dark': wrap_svg(nm_dark, viewbox=vb),
        'scale': 0.58, 'glass': True,
    })

    return specs


# ======================== FRANKLIN SERIES (8) ========================

def build_franklin_specs(dev_root: Path) -> list[dict]:
    franklin = dev_root / 'franklin'
    light_default = 'system-light'
    dark_default = 'system-dark'
    specs = []

    # 7. her-os
    s = read_series_svg('her-os', [franklin / 'leftopen/.github/brand/series/her-os.svg'])
    vb, inner = inner_nested_svg(s)
    inner = re.sub(r'<title[^>]*>.*?</title>', '', inner, flags=re.S).strip()
    her_dark = inner.replace('#1B0906', '#FFD9B3')
    specs.append({
        'id': 'her-os',
        'fill_light': {'automatic-gradient': srgb(255, 232, 209)},
        'fill_dark': dark_default,
        'svg_light': wrap_svg(inner, viewbox=vb),
        'svg_dark': wrap_svg(her_dark, viewbox=vb),
        'scale': 0.78, 'glass': True,
    })

    # 8. leftopen
    s = read_series_svg('leftopen', [franklin / 'leftopen/.github/brand/icon.svg', franklin / 'leftopen/.github/brand/icon-light.svg'])
    vb, inner = inner_nested_svg(s)
    # Original viewBox="0 0 33 55" -> center in 55x55 square: x starts at -(55-33)/2 = -11
    leftopen_dark = (
        inner.replace('id="door-back"', 'id="door-back" data-x="1"')
        .replace('style="fill:#211811;fill-rule:nonzero;"', 'style="fill:#343230;fill-rule:nonzero;"')
        .replace('style="fill:#fff;fill-rule:nonzero;"', 'style="fill:#F4F2ED;fill-rule:nonzero;"')
        .replace('r="1.644" style="fill:#211811;"', 'r="1.644" style="fill:#1C1917;"')
        .replace('style="fill:#211811;"', 'style="fill:#F4F2ED;"')
    )
    specs.append({
        'id': 'leftopen',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(inner, viewbox='-11 0 55 55'),
        'svg_dark': wrap_svg(leftopen_dark, viewbox='-11 0 55 55'),
        'scale': 0.70, 'glass': True,
    })

    # AI off day keeps its editable Icon Composer layers in the app repo.
    layers = franklin / 'ai-off-day/Resources/AppIcon.icon/Assets'
    if not layers.is_dir():
        layers = BUNDLES_DIR / 'ai-off-day.icon/Assets'
    composer = json.loads((layers.parent / 'icon.json').read_text(encoding='utf-8'))
    group = composer['groups'][0]
    specs.append({
        'id': 'ai-off-day',
        'fill_light': composer['fill-specializations'][0]['value'],
        'fill_dark': composer['fill-specializations'][1]['value'],
        'svg_light': (layers / 'mark-light.svg').read_text(encoding='utf-8'),
        'svg_dark': (layers / 'mark-dark.svg').read_text(encoding='utf-8'),
        'scale': group['layers'][0]['position']['scale'],
        'glass': group['layers'][0]['glass'],
        'shadow': group['shadow']['opacity'],
    })

    # 9. token-flow
    s = read_series_svg('token-flow', [franklin / 'token-flow/.github/brand/icon.svg'])
    vb, inner = inner_nested_svg(s)
    paths = re.findall(r'<path[^>]+/>', inner)
    # paths[0] is white backing, paths[1] is the #020202 compound cutout silhouette
    tf_path = paths[1] if len(paths) >= 2 else paths[0]
    tf_light = re.sub(r'fill="[^"]+"', 'fill="#141414"', tf_path)
    tf_dark = re.sub(r'fill="[^"]+"', 'fill="#F4F4F5"', tf_path)
    specs.append({
        'id': 'token-flow',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(tf_light, viewbox=vb),
        'svg_dark': wrap_svg(tf_dark, viewbox=vb),
        'scale': 0.72, 'glass': True,
    })

    # 10. aboard (minimal relief lowercase 'a' + small walnut marker tray)
    s = read_series_svg('aboard', [franklin / 'leftopen/.github/brand/series/aboard.svg'])
    a_match = re.search(r'<path d="(M112 44[^"]+)"[^>]+/>', s)
    assert a_match, 'Expected relief "a" path in aboard.svg'
    a_d = a_match.group(1)
    # Build clean centered 'a' + bottom marker tray in 256x256
    aboard_light = (
        f'<g transform="translate(128 114) scale(0.74) translate(-130 -130)">'
        f'<path d="{a_d}" fill="#9AA5B1" fill-rule="evenodd"/>'
        f'</g>'
        f'<rect x="92" y="210" width="72" height="16" rx="4" fill="#3B2A1B"/>'
    )
    aboard_dark = (
        f'<g transform="translate(128 114) scale(0.74) translate(-130 -130)">'
        f'<path d="{a_d}" fill="#D0D8E2" fill-rule="evenodd"/>'
        f'</g>'
        f'<rect x="92" y="210" width="72" height="16" rx="4" fill="#9E734E"/>'
    )
    specs.append({
        'id': 'aboard',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(aboard_light),
        'svg_dark': wrap_svg(aboard_dark),
        'scale': 0.84, 'glass': True,
    })

    # 11. roc (roc-ui)
    s = read_series_svg('roc', [franklin / 'roc-ui/.github/brand/series/roc.svg'])
    vb, inner = inner_nested_svg(s)
    inner = re.sub(r'<title[^>]*>.*?</title>', '', inner, flags=re.S).strip()
    roc_light = inner.replace('#252525', '#1F1F1F')
    roc_dark = inner.replace('#252525', '#F4F4F5')
    specs.append({
        'id': 'roc',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(roc_light, viewbox=vb),
        'svg_dark': wrap_svg(roc_dark, viewbox=vb),
        'scale': 0.68, 'glass': True,
    })

    # 12. structured-text
    s = read_series_svg('structured-text', [franklin / 'structured-text/.github/brand/icon.svg'])
    vb, inner = inner_nested_svg(s)
    paths = re.findall(r'<path[^>]+/>', inner)
    st_path = paths[1] if len(paths) >= 2 else paths[0]
    st_light = re.sub(r'fill="[^"]+"', 'fill="#141414"', st_path)
    st_dark = re.sub(r'fill="[^"]+"', 'fill="#F4F4F5"', st_path)
    specs.append({
        'id': 'structured-text',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(st_light, viewbox=vb),
        'svg_dark': wrap_svg(st_dark, viewbox=vb),
        'scale': 0.72, 'glass': True,
    })

    # 13. tasty-text
    s = read_series_svg('tasty-text', [franklin / 'tasty-text/.github/brand/icon.svg'])
    vb, inner = inner_nested_svg(s)
    # Original viewBox="0 0 1001 901" -> center in 1001x1001 square: y starts at -50
    tasty_light = f'<g fill="#141414">{inner}</g>'
    tasty_dark = (
        f'<g fill="#F4F4F5">'
        + inner.replace('style="fill:rgb(253,253,253);"', 'style="fill:#181B1E;"')
        .replace('style="fill:rgb(1,1,1);"', 'style="fill:#F4F4F5;"')
        .replace('style="fill:rgb(2,2,2);"', 'style="fill:#F4F4F5;"')
        .replace('style="fill:rgb(99,99,99);"', 'style="fill:#A1A1AA;"')
        + '</g>'
    )
    specs.append({
        'id': 'tasty-text',
        'fill_light': light_default,
        'fill_dark': dark_default,
        'svg_light': wrap_svg(tasty_light, viewbox='0 -50 1001 1001'),
        'svg_dark': wrap_svg(tasty_dark, viewbox='0 -50 1001 1001'),
        'scale': 0.76, 'glass': False,
    })

    return specs


# ======================== FRANKIE SERIES (15) ========================

def extract_poker_svg(frankie_root: Path, color: str) -> str:
    s = strip_ns((frankie_root / 'frankie-poker/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    groups = re.findall(r'<g transform="matrix\([^"]+\)">\s*<path[^>]+/>\s*</g>', s)
    inner = '\n'.join(groups[2:5])
    inner = re.sub(r'style="fill:rgb\([^)]+\);?"', f'fill="{color}"', inner)
    return wrap_svg(f'<g transform="translate(-1237.42,-1611.393353)">{inner}</g>', viewbox='0 0 484 469')


def extract_dictionary_svg(frankie_root: Path, dark: bool) -> str:
    s = strip_ns((frankie_root / 'frankie-dictionary/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    m = re.search(r'<svg width="184" height="212" viewBox="0 0 534 564"[^>]*>(.*)</svg>\s*</svg>', s, re.S)
    assert m
    inner = m.group(1)
    if dark:
        inner = (
            inner.replace('rgb(32,32,32)', 'rgb(48,52,62)')
            .replace('rgb(32,32,31)', 'rgb(48,52,62)')
            .replace('rgb(31,31,30)', 'rgb(48,52,62)')
            .replace('rgb(33,33,32)', 'rgb(48,52,62)')
            .replace('rgb(85,85,83)', 'rgb(118,125,140)')
            .replace('rgb(170,170,167)', 'rgb(200,206,220)')
            .replace('rgb(169,169,166)', 'rgb(200,206,220)')
            .replace('rgb(211,211,207)', 'rgb(236,240,248)')
        )
    return wrap_svg(f'<g transform="translate(15,0)">{inner}</g>', viewbox='0 0 564 564')


def extract_list_bullets_svg(frankie_root: Path, color: str) -> str:
    s = strip_ns((frankie_root / 'frankie-list/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    d = re.search(r'd="([^"]+)"', s).group(1)
    subpaths = re.findall(r'M[^M]+', d)
    return wrap_svg(
        f'<g transform="translate(5.25,1)"><path d="{"".join(subpaths[1:])}" fill="{color}" fill-rule="nonzero"/></g>'
    )


def extract_onitama_svg(frankie_root: Path, color: str) -> str:
    s = strip_ns((frankie_root / 'frankie-onitama/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    paths = [re.sub(r'fill="[^"]+"', f'fill="{color}"', p) for p in re.findall(r'<path[^>]+/>', s)]
    return wrap_svg('\n'.join(paths))


def extract_werewolf_svg(frankie_root: Path, color: str) -> str:
    s = strip_ns((frankie_root / 'frankie-werewolf/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    p = re.search(r'<path[^>]+/>', s).group(0)
    p = re.sub(r'fill="[^"]+"', f'fill="{color}" stroke="{color}" stroke-width="2.2"', p)
    return wrap_svg(f'<g transform="translate(-3,0)">{p}</g>')


def extract_brain_svg(frankie_root: Path, color: str) -> str:
    s = strip_ns((frankie_root / 'frankie-brain/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    p = re.search(r'<path[^>]+/>', s).group(0)
    p = re.sub(r'fill="[^"]+"', f'fill="{color}"', p)
    return wrap_svg(p)


def extract_mbti_svg(frankie_root: Path, dark: bool) -> str:
    s = strip_ns((frankie_root / 'frankie-mbti/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    inner = '\n'.join(re.findall(r'<path[^>]+/>', s))
    if dark:
        inner = (
            inner.replace('#A463F2', '#B784FA')
            .replace('#6CC5B0', '#76D7C0')
            .replace('#97BBF5', '#A6C8FF')
            .replace('#EFB118', '#F7C331')
        )
    return wrap_svg(inner)


def extract_cards_svg(frankie_root: Path, dark: bool) -> str:
    s = strip_ns((frankie_root / 'frankie-cards/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    inner = re.search(r'<svg[^>]*>(.*)</svg>', s, re.S).group(1)
    if dark:
        inner = inner.replace('#9CA283', '#B8C09E').replace('#9AB1CC', '#B2CBE6')
    return wrap_svg(inner, viewbox='28 25 202 202')


def extract_tarot_svg(frankie_root: Path) -> str:
    source = frankie_root / 'frankie-tarot-api/examples/web/.github/brand/icon-light.svg'
    s = strip_ns(source.read_text(encoding='utf-8'))
    m = re.search(r'<svg viewBox="28 34 300 477"[^>]*>(.*)</svg>\s*</svg>\s*</svg>', s, re.S)
    assert m
    return wrap_svg(m.group(1), viewbox='-60.5 34 477 477')


def extract_owspace_svg(color: str) -> str:
    inner = f'''
  <defs>
    <mask id="ow-cut">
      <rect width="256" height="256" fill="#FFFFFF"/>
      <g transform="matrix(.88 0 0 .88 -15.5 -24.5)" fill="#000000">
        <path d="M151 111L166 145L185 224L160 153ZM185 232L281 237V241H185Z"/>
      </g>
    </mask>
  </defs>
  <g transform="matrix(.88 0 0 .88 -15.5 -24.5)" fill="{color}" mask="url(#ow-cut)">
    <path d="M45 66H149V97H45ZM182 66H281V98H182Z"/>
    <path d="M45 100L151 104L281 101V272H185V281H149V272H45V239H149V232H45V162L252 149L45 152Z"/>
  </g>'''
    return wrap_svg(inner)


def extract_guitar_svg(frankie_root: Path, dark: bool) -> str:
    s = strip_ns((frankie_root / 'frankie-guitar/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    after_defs = s.split('</defs>')[1]
    tuners = re.search(r'<path id="six-tuners"[^>]+/>', after_defs).group(0)
    headstock = re.search(r'<path id="wood-headstock"[^>]+/>', after_defs).group(0)
    if dark:
        tuners = re.sub(r'fill="[^"]+"', 'fill="#F6D292"', tuners)
        headstock = re.sub(r'fill="[^"]+"', 'fill="#D18A52"', headstock)
    else:
        tuners = re.sub(r'fill="[^"]+"', 'fill="#B88952"', tuners)
        headstock = re.sub(r'fill="[^"]+"', 'fill="#422616"', headstock)
    return wrap_svg(tuners + '\n' + headstock)


def extract_genart_svg(frankie_root: Path, color: str) -> str:
    s = strip_ns((frankie_root / 'frankie-generative-art/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    p = re.search(r'<path[^>]+/>', s).group(0)
    p = re.sub(r'style="fill:rgb\([^)]+\);"', f'fill="{color}"', p)
    return wrap_svg(f'<g transform="translate(-6069.47146,-4490.496171)">{p}</g>', viewbox='0 0 2132 2132')


def extract_stocks_svg(frankie_root: Path, dark: bool) -> str:
    s = strip_ns((frankie_root / 'frankie-stocks/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    inner = '\n'.join(re.findall(r'<path[^>]+/>', s))
    if dark:
        inner = (
            inner.replace('#157a47', '#34d399')
            .replace('#6aa88a', '#6ee7b7')
            .replace('#b2cdbd', '#a7f3d0')
            .replace('#c23429', '#f87171')
            .replace('#d47b72', '#fca5a5')
            .replace('#e5b6b0', '#fecaca')
        )
    return wrap_svg(inner)


def extract_goal_svg(frankie_root: Path, dark: bool) -> str:
    src = frankie_root / f"frankie-goal/.github/brand/icon-{'dark' if dark else 'light'}.svg"
    s = strip_ns(src.read_text(encoding='utf-8'))
    inner = '\n'.join(re.findall(r'<path[^>]+/>', s))
    if dark:
        inner = inner.replace('fill="#D7282F"', 'fill="#F4434A"')
    return wrap_svg(inner)


def build_frankie_specs(dev_root: Path) -> list[dict]:
    frankie_root = dev_root / 'frankie'
    light_default = 'system-light'
    dark_default = 'system-dark'
    tarot_svg = extract_tarot_svg(frankie_root)

    return [
        {
            'id': 'frankie-dictionary',
            'fill_light': {'automatic-gradient': srgb(26, 22, 175)},
            'fill_dark': dark_default,
            'svg_light': extract_dictionary_svg(frankie_root, dark=False),
            'svg_dark': extract_dictionary_svg(frankie_root, dark=True),
            'scale': 0.74, 'dy': -14, 'glass': False,
        },
        {
            'id': 'frankie-mbti',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_mbti_svg(frankie_root, dark=False),
            'svg_dark': extract_mbti_svg(frankie_root, dark=True),
            'scale': 0.72, 'glass': True,
        },
        {
            'id': 'frankie-cards',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_cards_svg(frankie_root, dark=False),
            'svg_dark': extract_cards_svg(frankie_root, dark=True),
            'scale': 0.76, 'glass': True,
        },
        {
            'id': 'frankie-onitama',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_onitama_svg(frankie_root, '#D92626'),
            'svg_dark': extract_onitama_svg(frankie_root, '#F87171'),
            'scale': 0.72, 'glass': True,
        },
        {
            'id': 'frankie-tarot',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': tarot_svg,
            'svg_dark': tarot_svg,
            'scale': 0.80, 'glass': True,
        },
        {
            'id': 'frankie-owspace-api',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_owspace_svg('#18181B'),
            'svg_dark': extract_owspace_svg('#F4F4F5'),
            'scale': 0.70, 'glass': True,
        },
        {
            'id': 'frankie-poker',
            'fill_light': {'automatic-gradient': srgb(46, 122, 86)},
            'fill_dark': dark_default,
            'svg_light': extract_poker_svg(frankie_root, '#F8F7F0'),
            'svg_dark': extract_poker_svg(frankie_root, '#4ADE80'),
            'scale': 0.96, 'dy': 10, 'glass': True,
        },
        {
            'id': 'frankie-werewolf',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_werewolf_svg(frankie_root, '#4F46E5'),
            'svg_dark': extract_werewolf_svg(frankie_root, '#818CF8'),
            'scale': 0.68, 'glass': True,
        },
        {
            'id': 'frankie-guitar',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_guitar_svg(frankie_root, dark=False),
            'svg_dark': extract_guitar_svg(frankie_root, dark=True),
            'scale': 0.80, 'glass': True,
        },
        {
            'id': 'frankie-generative-art',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_genart_svg(frankie_root, '#18181B'),
            'svg_dark': extract_genart_svg(frankie_root, '#E5E7EB'),
            'scale': 0.62, 'glass': False,
        },
        {
            'id': 'frankie-brain',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_brain_svg(frankie_root, '#0038C4'),
            'svg_dark': extract_brain_svg(frankie_root, '#60A5FA'),
            'scale': 0.78, 'glass': True,
        },
        {
            'id': 'frankie-list',
            'fill_light': {'automatic-gradient': srgb(16, 62, 200)},
            'fill_dark': dark_default,
            'svg_light': extract_list_bullets_svg(frankie_root, '#FFFFFF'),
            'svg_dark': extract_list_bullets_svg(frankie_root, '#60A5FA'),
            'scale': 1.00, 'glass': True,
        },
        {
            'id': 'frankie-stocks',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_stocks_svg(frankie_root, dark=False),
            'svg_dark': extract_stocks_svg(frankie_root, dark=True),
            'scale': 0.70, 'glass': True,
        },
        {
            'id': 'frankie-tarot-api',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': tarot_svg,
            'svg_dark': tarot_svg,
            'scale': 0.80, 'glass': True,
        },
        {
            'id': 'frankie-goal',
            'fill_light': light_default,
            'fill_dark': dark_default,
            'svg_light': extract_goal_svg(frankie_root, dark=False),
            'svg_dark': extract_goal_svg(frankie_root, dark=True),
            'scale': 0.78, 'glass': True,
        },
    ]


# ======================== BUNDLE WRITER & ICTOOL RENDERER ========================

def write_icon_bundle(spec: dict) -> Path:
    bundle = BUNDLES_DIR / f"{spec['id']}.icon"
    assets = bundle / 'Assets'
    assets.mkdir(parents=True, exist_ok=True)

    (assets / 'mark-light.svg').write_text(spec['svg_light'], encoding='utf-8')
    same_fg = spec['svg_light'] == spec['svg_dark']
    if not same_fg:
        (assets / 'mark-dark.svg').write_text(spec['svg_dark'], encoding='utf-8')
    elif (assets / 'mark-dark.svg').exists():
        (assets / 'mark-dark.svg').unlink()

    pos = {'scale': spec['scale'], 'translation-in-points': [spec.get('dx', 0), spec.get('dy', 0)]}
    glass = spec.get('glass', True)

    if same_fg:
        layers = [
            {
                'glass': glass,
                'image-name': 'mark-light.svg',
                'name': 'mark',
                'position': pos,
            }
        ]
    else:
        layers = [
            {
                'glass': glass,
                'image-name': 'mark-light.svg',
                'name': 'mark-light',
                'hidden-specializations': [
                    {'value': False},
                    {'appearance': 'dark', 'value': True},
                ],
                'position': pos,
            },
            {
                'glass': glass,
                'image-name': 'mark-dark.svg',
                'name': 'mark-dark',
                'hidden-specializations': [
                    {'value': True},
                    {'appearance': 'dark', 'value': False},
                ],
                'position': pos,
            },
        ]

    doc = {
        'fill-specializations': [
            {'value': spec['fill_light']},
            {'appearance': 'dark', 'value': spec['fill_dark']},
        ],
        'groups': [
            {
                'layers': layers,
                'shadow': {'kind': 'neutral', 'opacity': spec.get('shadow', 0.5)},
                'specular': True,
            }
        ],
        'supported-platforms': {
            'circles': ['watchOS'],
            'squares': 'shared',
        },
    }
    (bundle / 'icon.json').write_text(json.dumps(doc, indent=2) + '\n', encoding='utf-8')
    return bundle


def convert_to_srgb(img: Image.Image) -> Image.Image:
    icc = img.info.get('icc_profile')
    rgba = img.convert('RGBA')
    if icc:
        src_prof = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        dst_prof = ImageCms.createProfile('sRGB')
        rgba = ImageCms.profileToProfile(rgba, src_prof, dst_prof, outputMode='RGBA')
    return rgba


def overlay_api_badge(base: Image.Image, dark: bool) -> Image.Image:
    w, h = base.size
    ss = 4
    ow, oh = w * ss, h * ss
    overlay = Image.new('RGBA', (ow, oh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    scale = w / 256.0
    bw, bh = int(124 * scale * ss), int(72 * scale * ss)
    margin = int(4 * scale * ss)
    x1, y1 = ow - margin, oh - margin
    x0, y0 = x1 - bw, y1 - bh
    radius = int(20 * scale * ss)

    if dark:
        fill_col = (24, 28, 34, 245)
        stroke_col = (180, 192, 208, 220)
        text_col = (255, 255, 255, 255)
    else:
        fill_col = (24, 24, 27, 248)
        stroke_col = (255, 255, 255, 255)
        text_col = (255, 255, 255, 255)

    shadow_pad = int(3 * scale * ss)
    draw.rounded_rectangle(
        [x0, y0 + shadow_pad, x1, y1 + shadow_pad],
        radius=radius,
        fill=(0, 0, 0, 95 if dark else 60),
    )
    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius,
        fill=fill_col,
        outline=stroke_col,
        width=int(6 * scale * ss),
    )

    font_size = int(38 * scale * ss)
    font = None
    for fp in [
        '/System/Library/Fonts/SFNS.ttf',
        '/System/Library/Fonts/HelveticaNeue.ttc',
        '/System/Library/Fonts/Helvetica.ttc',
    ]:
        if Path(fp).exists():
            try:
                idx = 1 if fp.endswith('HelveticaNeue.ttc') else 0
                font = ImageFont.truetype(fp, font_size, index=idx)
                break
            except Exception:
                continue
    if font is None:
        font = ImageFont.load_default()

    draw.text(((x0 + x1) / 2, (y0 + y1) / 2), 'API', font=font, fill=text_col, anchor='mm')
    badge = overlay.resize((w, h), Image.Resampling.LANCZOS)
    return Image.alpha_composite(base, badge)


def render_bundle(ictool: str, bundle: Path) -> tuple[str, int, int]:
    item_id = bundle.stem
    sizes = {}
    for mode, rendition in (('light', 'Default'), ('dark', 'Dark')):
        tmp_png = RENDERED_DIR / f'.{item_id}-{mode}.raw.png'
        out_png = RENDERED_DIR / f'{item_id}-{mode}.png'
        cmd = [
            ictool,
            str(bundle),
            '--export-image',
            '--output-file',
            str(tmp_png),
            '--platform',
            'iOS',
            '--rendition',
            rendition,
            '--width',
            '128',
            '--height',
            '128',
            '--scale',
            '2',
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f'ictool failed for {item_id} ({rendition}): {res.stdout} {res.stderr}')

        img = convert_to_srgb(Image.open(tmp_png))
        tmp_png.unlink(missing_ok=True)
        if item_id in API_BADGE_IDS:
            img = overlay_api_badge(img, dark=(mode == 'dark'))
        if img.size != (OUTPUT_SIZE, OUTPUT_SIZE):
            img = img.resize((OUTPUT_SIZE, OUTPUT_SIZE), Image.Resampling.LANCZOS)
        img.save(out_png, format='PNG', optimize=True, compress_level=9)
        sizes[mode] = out_png.stat().st_size
    return item_id, sizes['light'], sizes['dark']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dev-root', type=Path, default=DEFAULT_DEV_ROOT)
    parser.add_argument('--render-only', action='store_true', help='Render existing .icon bundles without regenerating them')
    args = parser.parse_args()

    ictool = find_ictool()
    BUNDLES_DIR.mkdir(parents=True, exist_ok=True)
    RENDERED_DIR.mkdir(parents=True, exist_ok=True)

    if args.render_only:
        bundles = sorted(BUNDLES_DIR.glob('*.icon'))
        if not bundles:
            raise SystemExit(f'No .icon bundles found in {BUNDLES_DIR}')
    else:
        specs = (
            build_frank_specs(args.dev_root)
            + build_franklin_specs(args.dev_root)
            + build_frankie_specs(args.dev_root)
        )
        bundles = [write_icon_bundle(sp) for sp in specs]

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda b: render_bundle(ictool, b), bundles))

    total_bytes = sum(l + d for _, l, d in results)
    for item_id, l_sz, d_sz in results:
        print(f'  {item_id:24s} light={l_sz/1024:5.1f} KB  dark={d_sz/1024:5.1f} KB')
    print(f'Built {len(results)} .icon bundles and {len(results)*2} optimized {OUTPUT_SIZE}x{OUTPUT_SIZE} sRGB PNGs ({total_bytes/1024:.1f} KB total).')


if __name__ == '__main__':
    main()

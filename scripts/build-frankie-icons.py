#!/usr/bin/env python3
"""Build Apple Icon Composer (.icon) bundles and optimized Light/Dark PNGs for the Frankie series.

Usage:
  # Full rebuild from local ../frankie repos + render with Apple ictool:
  python3 scripts/build-frankie-icons.py

  # Re-render PNGs after manually tweaking any .icon bundle in Icon Composer.app:
  python3 scripts/build-frankie-icons.py --render-only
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
DEFAULT_FRANKIE_ROOT = ROOT.parent / 'frankie'
API_BADGE_IDS = {'frankie-owspace-api', 'frankie-tarot-api'}
OUTPUT_SIZE = 128  # 4x Retina for 32px footer icons, crisp & lightweight (~10-15 KB)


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
    return re.sub(r'<\?xml[^?]*\?>', '', s).strip()


def wrap_svg(inner: str, viewbox: str = '0 0 256 256') -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" '
        f'viewBox="{viewbox}">{inner}</svg>'
    )


def srgb(r: int, g: int, b: int) -> str:
    return f'extended-srgb:{r/255.0:.5f},{g/255.0:.5f},{b/255.0:.5f},1.00000'


def extract_poker_svg(frankie_root: Path, color: str) -> str:
    s = strip_ns((frankie_root / 'frankie-poker/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    groups = re.findall(r'<g transform="matrix\([^"]+\)">\s*<path[^>]+/>\s*</g>', s)
    inner = '\n'.join(groups[2:5])
    inner = re.sub(r'style="fill:rgb\([^)]+\);?"', f'fill="{color}"', inner)
    return wrap_svg(f'<g transform="translate(-1237.42,-1611.393353)">{inner}</g>', viewbox='0 0 484 469')


def extract_dictionary_svg(frankie_root: Path, dark: bool) -> str:
    s = strip_ns((frankie_root / 'frankie-dictionary/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    m = re.search(r'<svg width="184" height="212" viewBox="0 0 534 564"[^>]*>(.*)</svg>\s*</svg>', s, re.S)
    assert m, 'Expected inner portrait SVG in frankie-dictionary'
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
    s = strip_ns((frankie_root / 'frankie-tarot/.github/brand/icon-light.svg').read_text(encoding='utf-8'))
    m = re.search(r'<svg viewBox="28 34 300 477"[^>]*>(.*)</svg>\s*</svg>\s*</svg>', s, re.S)
    assert m, 'Expected inner Aura card SVG in frankie-tarot'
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
                'shadow': {'kind': 'neutral', 'opacity': spec.get('shadow', 0.36)},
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


def generate_bundles(frankie_root: Path) -> list[Path]:
    light_neutral = {'automatic-gradient': srgb(242, 244, 248)}
    dark_system = 'system-dark'
    tarot_svg = extract_tarot_svg(frankie_root)

    specs = [
        {
            'id': 'frankie-dictionary',
            'fill_light': {'automatic-gradient': srgb(26, 22, 175)},
            'fill_dark': dark_system,
            'svg_light': extract_dictionary_svg(frankie_root, dark=False),
            'svg_dark': extract_dictionary_svg(frankie_root, dark=True),
            'scale': 0.74, 'dy': -14, 'glass': False, 'shadow': 0.42,
        },
        {
            'id': 'frankie-mbti',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_mbti_svg(frankie_root, dark=False),
            'svg_dark': extract_mbti_svg(frankie_root, dark=True),
            'scale': 0.72, 'glass': True,
        },
        {
            'id': 'frankie-cards',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_cards_svg(frankie_root, dark=False),
            'svg_dark': extract_cards_svg(frankie_root, dark=True),
            'scale': 0.76, 'glass': True,
        },
        {
            'id': 'frankie-onitama',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_onitama_svg(frankie_root, '#D92626'),
            'svg_dark': extract_onitama_svg(frankie_root, '#F87171'),
            'scale': 0.72, 'glass': True,
        },
        {
            'id': 'frankie-tarot',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': tarot_svg,
            'svg_dark': tarot_svg,
            'scale': 0.80, 'glass': True,
        },
        {
            'id': 'frankie-owspace-api',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_owspace_svg('#18181B'),
            'svg_dark': extract_owspace_svg('#F4F4F5'),
            'scale': 0.70, 'glass': True,
        },
        {
            'id': 'frankie-poker',
            'fill_light': {'automatic-gradient': srgb(46, 122, 86)},
            'fill_dark': dark_system,
            'svg_light': extract_poker_svg(frankie_root, '#F8F7F0'),
            'svg_dark': extract_poker_svg(frankie_root, '#4ADE80'),
            'scale': 0.96, 'dy': 10, 'glass': True,
        },
        {
            'id': 'frankie-werewolf',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_werewolf_svg(frankie_root, '#4F46E5'),
            'svg_dark': extract_werewolf_svg(frankie_root, '#818CF8'),
            'scale': 0.68, 'glass': True,
        },
        {
            'id': 'frankie-guitar',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_guitar_svg(frankie_root, dark=False),
            'svg_dark': extract_guitar_svg(frankie_root, dark=True),
            'scale': 0.80, 'glass': True,
        },
        {
            'id': 'frankie-generative-art',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_genart_svg(frankie_root, '#18181B'),
            'svg_dark': extract_genart_svg(frankie_root, '#E5E7EB'),
            'scale': 0.62, 'glass': False, 'shadow': 0.25,
        },
        {
            'id': 'frankie-brain',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_brain_svg(frankie_root, '#0038C4'),
            'svg_dark': extract_brain_svg(frankie_root, '#60A5FA'),
            'scale': 0.78, 'glass': True,
        },
        {
            'id': 'frankie-list',
            'fill_light': {'automatic-gradient': srgb(16, 62, 200)},
            'fill_dark': dark_system,
            'svg_light': extract_list_bullets_svg(frankie_root, '#FFFFFF'),
            'svg_dark': extract_list_bullets_svg(frankie_root, '#60A5FA'),
            'scale': 1.00, 'glass': True,
        },
        {
            'id': 'frankie-stocks',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_stocks_svg(frankie_root, dark=False),
            'svg_dark': extract_stocks_svg(frankie_root, dark=True),
            'scale': 0.70, 'glass': True,
        },
        {
            'id': 'frankie-tarot-api',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': tarot_svg,
            'svg_dark': tarot_svg,
            'scale': 0.80, 'glass': True,
        },
        {
            'id': 'frankie-goal',
            'fill_light': light_neutral,
            'fill_dark': dark_system,
            'svg_light': extract_goal_svg(frankie_root, dark=False),
            'svg_dark': extract_goal_svg(frankie_root, dark=True),
            'scale': 0.78, 'glass': True,
        },
    ]
    return [write_icon_bundle(sp) for sp in specs]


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
    parser.add_argument('--frankie-root', type=Path, default=DEFAULT_FRANKIE_ROOT)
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
        bundles = generate_bundles(args.frankie_root)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda b: render_bundle(ictool, b), bundles))

    total_bytes = sum(l + d for _, l, d in results)
    for item_id, l_sz, d_sz in results:
        print(f'  {item_id:24s} light={l_sz/1024:5.1f} KB  dark={d_sz/1024:5.1f} KB')
    print(f'Built {len(results)} .icon bundles and {len(results)*2} optimized {OUTPUT_SIZE}x{OUTPUT_SIZE} sRGB PNGs ({total_bytes/1024:.1f} KB total).')


if __name__ == '__main__':
    main()

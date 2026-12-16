#!/usr/bin/env python3
"""Vector icon pipeline for the menu's value icons (the ones that sit on black rows and on the purple
selection bar).

The firmware swaps images when a menu row is selected: the row's value icon is drawn from a "value"
image on black, and from a "selected" image on the indigo bar (e.g. 20M: 1525 / 1527, Quality: 1449 / 344,
ISO: 2152 / 653). Both show the same glyph. This pipeline keeps ONE vector drawing per glyph and renders
both images from it, each anti-aliased against the background it is drawn on (the firmware uses a hard
colour key, no alpha blending, so edges must be pre-blended).

  icon_pipeline.py vectorize            original raster glyphs -> work/icons/svg/NNNN.svg + manifest.json
  icon_pipeline.py sheet OUT.png        review sheet of the whole vector pool (white on grey, 3x)
  icon_pipeline.py render SKIN_DIR      write the black and purple variants into SKIN_DIR/images/

SVGs are plain: one white <path> with fill-rule evenodd, viewBox = the icon's pixel size, no background.
Hand-edit any of them (or replace one) and re-run `render`; a file listed in manifest 'locked' is never
re-traced by `vectorize`.
"""
import json, os, re, sys, colorsys
import numpy as np
import potrace
from PIL import Image, ImageChops, ImageDraw

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
ORIG = os.path.join(ROOT, 'work', 'orig_skin')
POOL = os.path.join(ROOT, 'work', 'icons')
KEY = (255, 0, 255)
WHITE = (243, 244, 249)
BLACK = (0, 0, 0)
PURPLE = (103, 88, 245)
SS = 8                                  # supersampling for anti-aliasing


def lum(c):
    return (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255


def is_blue(p):
    h, s, v = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
    return 170 <= h * 360 <= 250 and s > 0.3 and v > 0.25


def is_white(p):
    h, s, v = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
    return s < 0.2 and lum(p[:3]) > 0.62


# ---------------------------------------------------------------- pairing
def value_icons():
    """Keyed icons (<= 80x60) with a lot of blue: selected variants (white glyph, blue edge) and
    value variants (blue glyph)."""
    m = json.load(open(os.path.join(ORIG, 'manifest.json')))
    sel, val = {}, {}
    for i, e in enumerate(m['images']):
        if e['w'] > 80 or e['h'] > 60:
            continue
        im = Image.open(f'{ORIG}/images/{i:04d}.png').convert('RGBA')
        px = list(im.get_flattened_data())
        if not any(p[:3] == KEY for p in px):
            continue
        op = [p for p in px if p[:3] != KEY and p[3] > 0]
        if not op or sum(map(is_blue, op)) / len(op) < 0.3:
            continue
        if sum(map(is_white, op)) / len(op) >= 0.2:
            sel[i] = glyph_mask(im, 'white')
        else:
            val[i] = glyph_mask(im, 'blue')
    return sel, val


def glyph_mask(im, kind):
    """Soft glyph coverage 0..1 per pixel, using the original's own anti-aliasing:
    'white' (selected variants): white = 1, blue edge/text = 0; 'blue' (value variants): blue = 1."""
    px = im.load(); w, h = im.size
    a = np.zeros((h, w), dtype=float)
    for y in range(h):
        for x in range(w):
            p = px[x, y]
            if p[:3] == KEY or p[3] == 0:
                continue
            hh, ss, vv = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
            if kind == 'white':
                a[y, x] = max(0.0, min(1.0, (1 - ss) * vv * 1.15 - 0.05))
            else:
                a[y, x] = max(0.0, min(1.0, ss * vv * 1.3)) if 150 <= hh * 360 <= 260 else 0.0
    return a


def pixel_textured(a):
    """True for glyphs with 1-px pixel textures (the quality icons' checker): those are traced
    pixel-exact; everything else is traced from a smooth 4x upscale."""
    b = a > 0.5
    iso = 0
    h, w = b.shape
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            n = [b[y - 1, x], b[y + 1, x], b[y, x - 1], b[y, x + 1]]
            if all(v != b[y, x] for v in n):
                iso += 1
    return iso >= 12


def pair(sel, val):
    pairs, used = [], set()
    for s, sm in sel.items():
        best, bv = 0, None
        for v, vm in val.items():
            if vm.shape != sm.shape:
                continue
            sm_b, vm_b = sm > 0.5, vm > 0.5
            u = np.logical_or(sm_b, vm_b).sum()
            sm, vm = sm_b, vm_b
            sc = np.logical_and(sm, vm).sum() / u if u else 0
            sc = float(sc)
            if sc > best:
                best, bv = sc, v
        if best >= 0.6:
            pairs.append({'selected': s, 'value': bv, 'iou': round(float(best), 3)})
            used.add(bv)
        else:
            pairs.append({'selected': s, 'value': None})
    return pairs          # value icons without a selected (purple) twin are not part of the pool


# ---------------------------------------------------------------- vectorize
UP = 4


def trace(soft):
    """Soft coverage -> SVG path data in pixel units.
    Smooth glyphs: bicubic 4x upscale of the coverage, threshold 0.5, potrace (corners and curves
    recovered from the original anti-aliasing). Pixel-textured glyphs: exact pixel edges, no smoothing."""
    h, w = soft.shape
    pixel = pixel_textured(soft)
    img = Image.fromarray((soft * 255).astype(np.uint8), 'L')
    big = img.resize((w * UP, h * UP), Image.NEAREST if pixel else Image.BICUBIC)
    mask = np.pad(np.array(big) >= 128, UP)
    bm = potrace.Bitmap(~mask)                       # potracer traces False as ink
    path = bm.trace(turdsize=2 if not pixel else 0, turnpolicy=potrace.POTRACE_TURNPOLICY_MINORITY,
                    alphamax=0.0 if pixel else 1.0, opticurve=not pixel, opttolerance=0.2)
    f = lambda pt: (f'{(pt.x - UP) / UP:.2f},{(pt.y - UP) / UP:.2f}')
    d = []
    for curve in path:
        d.append('M' + f(curve.start_point))
        for seg in curve.segments:
            if seg.is_corner:
                d.append('L' + f(seg.c) + 'L' + f(seg.end_point))
            else:
                d.append('C' + f(seg.c1) + ' ' + f(seg.c2) + ' ' + f(seg.end_point))
        d.append('Z')
    return ''.join(d)


def write_svg(path, w, h, d):
    open(path, 'w').write(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">\n'
        f'  <path fill="#F3F4F9" fill-rule="evenodd" d="{d}"/>\n</svg>\n')


def vectorize():
    os.makedirs(f'{POOL}/svg', exist_ok=True)
    mpath = f'{POOL}/manifest.json'
    old = json.load(open(mpath)) if os.path.exists(mpath) else {}
    locked = set(old.get('locked', []))
    sel, val = value_icons()
    pairs = pair(sel, val)
    designs = []
    for p in pairs:
        src = p['selected'] if p['selected'] is not None else p['value']
        mask = sel[src] if p['selected'] is not None else val[src]
        name = f'{src:04d}'
        h, w = mask.shape
        svg = f'{POOL}/svg/{name}.svg'
        if name not in locked or not os.path.exists(svg):
            write_svg(svg, w, h, trace(mask))
        designs.append({'name': name, 'w': w, 'h': h, **p})
    json.dump({'designs': designs, 'locked': sorted(locked)}, open(mpath, 'w'), indent=1)
    np_ = sum(1 for d in designs if d['selected'] is not None and d['value'] is not None)
    print(f'{len(designs)} vector designs ({np_} black/purple pairs) -> {POOL}/svg')


# ---------------------------------------------------------------- render
NUM = re.compile(r'-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?')


def parse_path(d):
    """SVG path subset (absolute M, L, H, V, C, Q, Z: what the tracer and fontTools' SVGPathPen
    write) -> list of closed polylines."""
    polys, cur, pos = [], [], (0.0, 0.0)
    def bez(pts, n=16):
        out = []
        for k in range(1, n + 1):
            t = k / n
            q = list(pts)
            while len(q) > 1:
                q = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(q, q[1:])]
            out.append(q[0])
        return out
    for cmd, args in re.findall(r'([MLHVCQZ])([^MLHVCQZ]*)', d):
        v = [float(x) for x in NUM.findall(args)]
        if cmd == 'M':
            if cur: polys.append(cur)
            pos = (v[0], v[1]); cur = [pos]
            for i in range(2, len(v) - 1, 2):              # implicit lineto after moveto
                pos = (v[i], v[i + 1]); cur.append(pos)
        elif cmd == 'L':
            for i in range(0, len(v) - 1, 2):
                pos = (v[i], v[i + 1]); cur.append(pos)
        elif cmd == 'H':
            for x in v:
                pos = (x, pos[1]); cur.append(pos)
        elif cmd == 'V':
            for y in v:
                pos = (pos[0], y); cur.append(pos)
        elif cmd == 'C':
            for i in range(0, len(v) - 5, 6):
                p1, p2, p3 = (v[i], v[i + 1]), (v[i + 2], v[i + 3]), (v[i + 4], v[i + 5])
                cur.extend(bez([pos, p1, p2, p3])); pos = p3
        elif cmd == 'Q':
            for i in range(0, len(v) - 3, 4):
                p1, p2 = (v[i], v[i + 1]), (v[i + 2], v[i + 3])
                cur.extend(bez([pos, p1, p2], 10)); pos = p2
        elif cmd == 'Z':
            if cur: polys.append(cur)
            cur = []
    if cur: polys.append(cur)
    return polys


def coverage(svg_path):
    s = open(svg_path).read()
    w, h = (int(float(x)) for x in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', s).groups())
    mask = Image.new('1', (w * SS, h * SS), 0)
    for d in re.findall(r'\sd="([^"]+)"', s):
        for poly in parse_path(d):
            if len(poly) < 3:
                continue
            t = Image.new('1', mask.size, 0)
            ImageDraw.Draw(t).polygon([(x * SS, y * SS) for x, y in poly], fill=1)
            mask = ImageChops.logical_xor(mask, t)            # even-odd fill
    return mask.convert('L').resize((w, h), Image.BOX)        # area coverage 0..255 = anti-aliasing


def composite(cov, bg, fg=WHITE, cut=10):
    w, h = cov.size; c = cov.load()
    out = Image.new('RGBA', (w, h)); o = out.load()
    for y in range(h):
        for x in range(w):
            a = c[x, y]
            if a < cut:
                o[x, y] = KEY + (255,)
            else:
                k = a / 255
                o[x, y] = tuple(round(b + (f - b) * k) for b, f in zip(bg, fg)) + (255,)
    return out


def svg_for(name):
    t = f'{POOL}/tweaks/{name}.svg'
    return t if os.path.exists(t) else f'{POOL}/svg/{name}.svg'


def render(skin_dir):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import restyle_parts
    hand = set(restyle_parts.build_parts({'accent': PURPLE}, 'skin'))   # hand-drawn parts win
    man = json.load(open(f'{POOL}/manifest.json'))
    n = 0
    for dsg in man['designs']:
        if dsg['selected'] in hand or dsg['value'] in hand:
            continue
        cov = coverage(svg_for(dsg['name']))
        if dsg['value'] is not None:
            composite(cov, BLACK).save(f"{skin_dir}/images/{dsg['value']:04d}.png"); n += 1
        if dsg['selected'] is not None:
            composite(cov, PURPLE).save(f"{skin_dir}/images/{dsg['selected']:04d}.png"); n += 1
    print(f'rendered {n} images from {len(man["designs"])} vector designs into {skin_dir}')


def sheet(dst, scale=3, cols=12, first=0, count=10**6):
    man = json.load(open(f'{POOL}/manifest.json'))
    ds = man['designs'][first:first + count]
    cw, ch = 72 * scale + 8, 55 * scale + 20
    rows = (len(ds) + cols - 1) // cols
    out = Image.new('RGB', (cols * cw, rows * ch), (58, 60, 68)); dr = ImageDraw.Draw(out)
    for k, dsg in enumerate(ds):
        cov = coverage(svg_for(dsg['name']))
        big = cov.resize((cov.size[0] * scale, cov.size[1] * scale), Image.NEAREST)
        x0, y0 = (k % cols) * cw, (k // cols) * ch
        out.paste(Image.new('RGB', big.size, WHITE), (x0 + 4, y0 + 2), big)
        tag = f"{dsg['name']}" + ('' if dsg['value'] is None or dsg['selected'] is None else '*')
        dr.text((x0 + 4, y0 + ch - 16), tag, fill=(255, 220, 0))
    out.save(dst)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'vectorize': vectorize()
    elif cmd == 'render': render(sys.argv[2])
    elif cmd == 'sheet': sheet(sys.argv[2], *(int(x) for x in sys.argv[3:]))
    else: sys.exit(__doc__)

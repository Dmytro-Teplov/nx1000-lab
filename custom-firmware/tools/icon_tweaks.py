#!/usr/bin/env python3
"""Hand tweaks for the vector icon pool: same composition, cleaner type.

Writes work/icons/tweaks/NNNN.svg, which icon_pipeline.py renders instead of the traced
work/icons/svg/NNNN.svg. A tweak keeps chosen subpaths of the traced drawing (frames, symbols) and sets
text as vector outlines from Atkinson Hyperlegible Bold (the UI font), so letters are no longer
pixel-font traces.

  icon_tweaks.py          (re)write every tweak below
"""
import os, re
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
POOL = os.path.join(ROOT, 'work', 'icons')
FONT = os.path.join(ROOT, 'fonts', 'AtkinsonHyperlegible-Bold.ttf')
_font = TTFont(FONT)
_gs = _font.getGlyphSet()
_cmap = _font.getBestCmap()
CAP = _font['OS/2'].sCapHeight                 # 668 units


def text_path(text, cap_px, x, baseline, align='left', tracking=0.0):
    """SVG path data for `text`, capital height `cap_px` pixels, baseline at y=`baseline`.
    align: 'left' (x = left edge), 'right' (x = right edge) or 'center'. tracking: extra px between letters."""
    s = cap_px / CAP
    hm = _font['hmtx']
    adv = [hm[_cmap[ord(c)]][0] * s for c in text]
    # tight width: from the first glyph's ink to the last glyph's ink
    width = sum(adv) + tracking * (len(text) - 1)
    x0 = x - width if align == 'right' else x - width / 2 if align == 'center' else x
    out = []
    cx = x0
    for c, a in zip(text, adv):
        g = _cmap[ord(c)]
        pen = SVGPathPen(_gs)
        _gs[g].draw(TransformPen(pen, (s, 0, 0, -s, cx, baseline)))
        out.append(pen.getCommands())
        cx += a + tracking
    return ''.join(out)


def subpaths(name):
    s = open(f'{POOL}/svg/{name}.svg').read()
    d = re.search(r'\sd="([^"]+)"', s).group(1)
    w, h = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', s).groups()
    return re.findall(r'M[^M]*', d), int(float(w)), int(float(h))


def write(name, w, h, d):
    os.makedirs(f'{POOL}/tweaks', exist_ok=True)
    open(f'{POOL}/tweaks/{name}.svg', 'w').write(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">\n'
        f'  <!-- tweak: traced frame kept, text set in Atkinson Hyperlegible Bold -->\n'
        f'  <path fill="#F3F4F9" fill-rule="evenodd" d="{d}"/>\n</svg>\n')


def raw_family():
    """RAW quality icons: corner-bracket frame, 'RAW' upper left, quality letter(s) lower right.
    The original's big letter overlapped the W; here RAW sits above it."""
    for name, letter in (('0354', 'SF'), ('1059', 'F'), ('1062', 'N')):
        subs, w, h = subpaths(name)
        frame = subs[0]                                       # [13-58 x 9-45] bracket frame
        d = frame + text_path('RAW', 9.5, 18.5, 27.5, tracking=0.6) \
                  + text_path(letter, 14.5, 59.0, 45.0, align='right', tracking=0.4)
        write(name, w, h, d)
    subs, w, h = subpaths('0351')                             # plain RAW: double frame, centred text
    d = subs[0] + subs[1] + text_path('RAW', 11.0, 35.5, 32.5, align='center', tracking=0.6)
    write('0351', w, h, d)


if __name__ == '__main__':
    raw_family()
    print('tweaks written to', f'{POOL}/tweaks')

#!/usr/bin/env python3
"""Restyle unpacked NX1000 skin images (skin_tool.py unpack) into a flatter, modern look.

  restyle.py SRC_DIR DST_DIR [--palette NAME] [--only 100-200,305] [--sheet before_after.png]

SRC_DIR / DST_DIR are skin_tool.py folders (images/NNNN.png + manifest.json + text/); DST_DIR is
created as a copy of SRC_DIR with restyled images, ready for skin_tool.py pack.

Per image:
  1. classify: 'photo' (thumbnails / illustrations with many hues) is left alone,
     everything else is restyled;
  2. flatten: pixels are grouped into regions of smoothly varying colour (a gradient is one region,
     an outline or a text stroke is its own region); every large region becomes one flat colour,
     its own average, so bevels, sheens and gradients disappear while shapes stay crisp;
  3. recolour: neutral colours keep their lightness (text drawn on top by the firmware in fixed
     colours stays readable) on a cool neutral ramp; saturated colours move to the palette's
     colour of the nearest hue family (the old blue/cyan selection colour -> the accent).
The magenta colour key (FF00FF) and alpha are preserved exactly.
Per-image overrides live in OVERRIDES (index -> 'skip' or a function).
"""
import argparse, colorsys, json, os, shutil, sys
from collections import deque
from PIL import Image

KEY = (255, 0, 255)

PALETTES = {
    # from custom-firmware/reference_menu.png
    'reference': dict(accent=(103, 88, 245), accent_hi=(163, 155, 248), green=(52, 211, 153), red=(248, 113, 113),
                      yellow=(250, 204, 21), orange=(251, 146, 60), cool=4),
    # accent: selection / highlight; accent_hi: light tint for "selected" icons on dark backgrounds
    'teal':   dict(accent=(15, 139, 128), accent_hi=(94, 234, 212), green=(34, 197, 94), red=(239, 68, 68),
                   yellow=(250, 204, 21), orange=(249, 115, 22), cool=10),
    'indigo': dict(accent=(84, 80, 224), accent_hi=(165, 180, 252), green=(34, 197, 94), red=(239, 68, 68),
                   yellow=(250, 204, 21), orange=(249, 115, 22), cool=12),
    'coral':  dict(accent=(226, 85, 43), accent_hi=(253, 186, 140), green=(34, 197, 94), red=(220, 38, 38),
                   yellow=(250, 204, 21), orange=(251, 146, 60), cool=6),
}

# Images whose colours carry meaning (colour charts, swatches, RGB/hue bars, WB shift labels): untouched.
SEMANTIC = {129, 130, 131, 132, 494, 495, 496, 497, 498, 515, 516, 517, 518, 552, 561, 564, 567, 680, 807,
            1557, 1558, 1559, 1560}
OVERRIDES = {'skin': {i: 'skip' for i in SEMANTIC}, 'network_skin': {}}
FRAME_ONLY = {(90, 110),             # photo / illustration tiles: recolour only the selection frame
              (106, 104), (111, 112)} # third-party and Samsung app logos: keep the logo, recolour the frame
SKIP_SIZES = {(230, 230)}           # music disc artwork
# Rounded dark tiles / panels with an outline or a cyan glow (Fn panel, EV/ISO strips, sub-menus):
# rebuilt as filled rounded boxes, no outline; selected (glowing) ones are filled with the accent.
# value strips (shutter / aperture selectors): flat tile + a white centre line instead of glow + pointer
INDICATOR_STRIPS = {'skin': {1693, 1741, 1742, 1743}, 'network_skin': set()}
TILES = {'skin': {18, 86, 504, 569, 573, 717, 755, 821, 989, 990, 991, 992, 1083, 1084, 1110, 1266, 1267, 1519,
                  1529, 1693, 1734, 1735, 1736, 1737, 1738, 1739, 1740, 1741, 1742, 1743, 1785, 1786, 1849, 1850,
                  1852, 2405, 2411, 2639, 505, 721,
                  1268, 2555, 2556},                       # selected (flat blue) and dark option tiles
         'network_skin': {7, 16, 49, 50, 53, 878, 879, 877, 880, 881, 882}}


def lum(c):
    return (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255


def classify(im):
    px = [p for p in im.get_flattened_data() if p[3] > 0 and p[:3] != KEY]
    if not px:
        return 'empty'
    hues = set()
    sat = 0
    for r, g, b, a in px[::3]:
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s > 0.35 and v > 0.25:
            sat += 1
            hues.add(int(h * 12))
    ncol = len(set(px))
    w, h = im.size
    if len(hues) >= 5 and sat > len(px[::3]) * 0.15 and ncol > 400 and w * h > 2500:
        return 'photo'
    return 'ui'


def flatten(im, step=0.045, min_region=24):
    """Merge smooth gradients into flat regions (BFS over neighbours with small colour steps)."""
    w, h = im.size
    px = im.load()
    lab = [[-1] * w for _ in range(h)]
    regions = []
    for y0 in range(h):
        for x0 in range(w):
            if lab[y0][x0] >= 0:
                continue
            p0 = px[x0, y0]
            if p0[3] == 0 or p0[:3] == KEY:
                lab[y0][x0] = -2
                continue
            rid = len(regions)
            members = []
            q = deque([(x0, y0)])
            lab[y0][x0] = rid
            while q:
                x, y = q.popleft()
                members.append((x, y))
                c = px[x, y]
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx < w and 0 <= ny < h and lab[ny][nx] == -1:
                        n = px[nx, ny]
                        if n[3] == 0 or n[:3] == KEY:
                            continue
                        if abs(n[3] - c[3]) > 40:
                            continue
                        if max(abs(n[0] - c[0]), abs(n[1] - c[1]), abs(n[2] - c[2])) <= step * 255:
                            lab[ny][nx] = rid
                            q.append((nx, ny))
            regions.append(members)
    out = im.copy()
    op = out.load()
    for members in regions:
        if len(members) < min_region:
            continue
        n = len(members)
        r = sum(px[x, y][0] for x, y in members) // n
        g = sum(px[x, y][1] for x, y in members) // n
        b = sum(px[x, y][2] for x, y in members) // n
        for x, y in members:
            op[x, y] = (r, g, b, px[x, y][3])
    return out


def recolour(c, pal, alpha=255, small=False, blue_fill=False, white_fill=False):
    r, g, b = c
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    L = lum(c)
    hd0 = h * 360
    if s < 0.22 or v < 0.12 or (170 <= hd0 <= 250 and (L < 0.16 or alpha < 128 or s < 0.4)):   # dark navy = neutral background
        # neutral: same lightness; dark greys get a slight cool tint, light ones stay pure
        k = L * 255
        d = pal['cool'] * (1 - L) ** 2
        return tuple(max(0, min(255, round(x))) for x in (k - d, k, k + 1.6 * d))
    if not (170 <= hd0 <= 250) and (s < 0.45 or v < 0.45):
        return c                                     # muted material colours (wood, film, paper) keep their hue
    hd = h * 360
    if 170 <= hd <= 250:                         # old blue / cyan accent
        if white_fill:                               # menu value icon: white, so it reads on the indigo bar too
            k = min(1.0, L / 0.42)
            return tuple(round(x * k) for x in (243, 244, 249))
        if blue_fill:                                # blue is the icon's main colour: solid accent
            base = pal['accent']
        else:                                        # details on small icons / light blues: light accent
            base = pal['accent_hi'] if (L > 0.55 or small) else pal['accent']
    elif 75 <= hd < 170:
        base = pal['green']
    elif hd < 18 or hd >= 330:
        base = pal['red']
    elif 18 <= hd < 42:
        base = pal['orange']
    elif 42 <= hd < 75:
        base = pal['yellow']
    else:                                         # purple / pink
        base = pal['accent']
    # keep roughly the original lightness so contrast with code-drawn text holds
    bl = lum(base)
    if bl > 0:
        f = 0.55 + 0.45 * (L / bl)
        f = max(0.6, min(1.35, f))
        base = tuple(max(0, min(255, round(x * f))) for x in base)
    return base


def frame_only(im, pal, margin=7):
    out = im.copy(); px = out.load(); w, h = im.size
    for y in range(h):
        for x in range(w):
            if min(x, y, w - 1 - x, h - 1 - y) >= margin:
                continue
            p = px[x, y]
            if p[3] == 0 or p[:3] == KEY:
                continue
            hh, ss, vv = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
            if 170 <= hh * 360 <= 250 and ss >= 0.4:      # selection glow -> crisp 3-px accent border
                d = min(x, y, w - 1 - x, h - 1 - y)
                px[x, y] = (KEY + (255,)) if d < 4 else (pal['accent'] + (255,))
    return out


def keycap_from(im, pal):
    """Glossy 84x47 key cap -> outlined flat cap; the light glyph is lifted out of the original."""
    import restyle_parts as P
    cap, d = P.canvas(*im.size)
    P.rrect(d, (3, 5, im.size[0] - 3, im.size[1] - 5), 9, outline=P.REF['keycap'] + (255,), width=int(2.2 * P.SS))
    cap = P.finish(cap)
    src = im.convert('RGBA').load(); out = cap.load(); w, h = im.size
    for y in range(7, h - 7):
        row = sorted(lum(src[x, y][:3]) for x in range(6, w - 6) if src[x, y][:3] != KEY and src[x, y][3] > 0)
        bg = row[len(row) // 2] if row else 0           # the cap's own (gloss) shade on this row
        for x in range(6, w - 6):
            r, g, b, a = src[x, y]
            if (r, g, b) == KEY or a == 0:
                continue
            hh, ss, vv = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            if ss > 0.4 and vv > 0.4:                   # coloured glyph (e.g. a green dot)
                out[x, y] = recolour((r, g, b), pal) + (255,)
                continue
            dL = lum((r, g, b)) - bg                    # how much brighter than the cap around it
            if dL < 0.12:
                continue
            target = P.REF['text'] if dL > 0.45 else P.REF['dim']
            k = min(1, (dL - 0.12) / 0.2)
            out[x, y] = tuple(round(c * k) for c in target) + (255,)
    return cap


def tile_from(im, pal, centre_line=False):
    """Outlined / glowing rounded tile -> filled rounded box (grey, or accent when it glowed) + its content."""
    import restyle_parts as P
    src = im.convert('RGBA'); sp = src.load(); w, h = src.size
    pts = [(x, y) for y in range(h) for x in range(w) if sp[x, y][3] > 0 and sp[x, y][:3] != KEY]
    if not pts:
        return src
    x0 = min(p[0] for p in pts); x1 = max(p[0] for p in pts); y0 = min(p[1] for p in pts); y1 = max(p[1] for p in pts)
    ring = [sp[x, y] for x, y in pts if min(x - x0, y - y0, x1 - x, y1 - y) < 4]
    def blue(p):
        hh, ss, vv = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
        return 170 <= hh * 360 <= 250 and ss > 0.45 and vv > 0.45
    selected = sum(map(blue, ring)) > len(ring) * 0.3
    inner = [lum(sp[x, y][:3]) for x, y in pts if min(x - x0, y - y0, x1 - x, y1 - y) >= 6]
    light = bool(inner) and sorted(inner)[len(inner) // 2] > 0.28
    fill = pal['accent'] if selected else (P.REF['tile_light'] if light else P.REF['tile'])
    cv, d = P.canvas(w, h)
    r = max(4, min(12, (y1 - y0) // 4))
    P.rrect(d, (x0 + 1, y0 + 1, x1, y1), r, fill=fill + (255,))
    out = P.finish(cv)
    op = out.load()
    if centre_line:
        # value strip: the old centre glow, pointer and tick ruler are replaced by one white line
        # -> now a small white dot centred above the numbers the firmware draws in the middle
        cx = (x0 + x1 + 1) / 2
        cy = y0 + (y1 - y0) * 0.2
        r = 2.6
        for y in range(int(cy - r - 2), int(cy + r + 3)):
            for x in range(int(cx - r - 2), int(cx + r + 3)):
                if op[x, y][:3] == KEY:
                    continue
                cov = 0                                   # 4x4 supersampled coverage of the dot
                for sy in range(4):
                    for sx in range(4):
                        if (x + (sx + 0.5) / 4 - cx) ** 2 + (y + (sy + 0.5) / 4 - cy) ** 2 <= r * r:
                            cov += 1
                if cov:
                    k = cov / 16
                    op[x, y] = tuple(round(f + (t - f) * k) for f, t in zip(fill, P.REF['text'])) + (255,)
        return out
    # content: pixels clearly brighter than the tile around them on their row, or coloured (pointer);
    # the outer band (old outline / glow and its inner highlight) is never content
    m = 12 if selected else 7
    for y in range(y0 + m, y1 - m + 1):
        row = sorted(lum(sp[x, y][:3]) for x in range(x0 + m, x1 - m + 1) if sp[x, y][:3] != KEY and sp[x, y][3] > 0)
        if not row:
            continue
        bg = row[len(row) // 2]
        for x in range(x0 + m, x1 - m + 1):
            p = sp[x, y]
            if p[:3] == KEY or p[3] == 0 or op[x, y][:3] == KEY:
                continue
            hh, ss, vv = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
            if ss > 0.45 and vv > 0.45 and not (170 <= hh * 360 <= 250):
                op[x, y] = recolour(p[:3], pal) + (255,)
                continue
            dL = lum(p[:3]) - bg
            if dL < 0.1:
                continue
            target = P.REF['text'] if dL > 0.35 else P.REF['dim']
            k = min(1, (dL - 0.1) / 0.2)
            op[x, y] = tuple(round(f + (t - f) * k) for f, t in zip(fill, target)) + (255,)
    return out


def halo_mask(im):
    """Outline ring around a keyed icon: dark (or, for selected icons, blue) pixels reached from the
    colour key within 3 pixels. Returns (set of pixels, selected) or (None, False) when removing it would
    eat the icon (all-dark icons, icons without a ring)."""
    src = im.convert('RGBA'); sp = src.load(); w, h = src.size
    def ringlike(p):
        hh, ss, vv = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
        return (lum(p[:3]) < 0.22 and ss < 0.35) or (170 <= hh * 360 <= 250 and ss > 0.35 and vv > 0.35)
    def keyed(x, y):
        return sp[x, y][:3] == KEY or sp[x, y][3] == 0
    # transparent area connected to the image border = outside of the icon (holes inside are not)
    outside = set(); oq = deque()
    for x in range(w):
        for y in (0, h - 1):
            if keyed(x, y) and (x, y) not in outside: outside.add((x, y)); oq.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if keyed(x, y) and (x, y) not in outside: outside.add((x, y)); oq.append((x, y))
    while oq:
        x, y = oq.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in outside and keyed(nx, ny):
                outside.add((nx, ny)); oq.append((nx, ny))
    q = deque(); depth = {}
    for y in range(h):
        for x in range(w):
            if (x, y) in outside:
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in depth:
                        p = sp[nx, ny]
                        if p[:3] != KEY and p[3] > 0 and ringlike(p):
                            depth[(nx, ny)] = 1; q.append((nx, ny))
    while q:
        x, y = q.popleft()
        if depth[(x, y)] >= 3:
            continue
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in depth:
                p = sp[nx, ny]
                if p[:3] != KEY and p[3] > 0 and ringlike(p):
                    depth[(nx, ny)] = depth[(x, y)] + 1; q.append((nx, ny))
    ring = set(depth)
    opaque = [(x, y) for y in range(h) for x in range(w) if sp[x, y][:3] != KEY and sp[x, y][3] > 0]
    rest = [lum(sp[x, y][:3]) for x, y in opaque if (x, y) not in ring]
    if not ring or len(rest) < 0.3 * len(opaque):
        return None, False
    blue_ring = sum(1 for xy in ring if lum(sp[xy][:3]) >= 0.22) > len(ring) * 0.5
    ring_L = sorted(lum(sp[xy][:3]) for xy in ring)[len(ring) // 2]
    rest_L = sorted(rest)[len(rest) // 2]
    if not blue_ring and rest_L < ring_L + 0.15:
        return None, False
    if blue_ring and rest_L < 0.6:                 # blue-filled icon, not a blue ring around a light glyph
        return None, False
    return ring, blue_ring


def strip_halo(orig, out, pal):
    ring, selected = halo_mask(orig)
    if not ring:
        return out
    out = out.copy(); op = out.load()
    for xy in ring:
        op[xy] = KEY + (255,)
    w, h = out.size
    rest = [lum(op[x, y][:3]) for y in range(h) for x in range(w) if op[x, y][:3] != KEY and op[x, y][3] > 0]
    if not selected and rest and sorted(rest)[len(rest) // 2] < 0.35:
        # dimmed (unavailable) icon: without its outline the dark glyph would vanish on black ->
        # readable mid grey, keeping its own light/dark detail
        lo, hi = (72, 76, 86), (128, 132, 144)
        for y in range(h):
            for x in range(w):
                p = op[x, y]
                if p[:3] != KEY and p[3] > 0:
                    k = max(0.0, min(1.0, lum(p[:3]) / 0.45))
                    op[x, y] = tuple(round(a + (b - a) * k) for a, b in zip(lo, hi)) + (p[3],)
    if selected:                                   # the ring was the 'selected' cue: tint the glyph instead
        w, h = out.size
        for y in range(h):
            for x in range(w):
                p = op[x, y]
                if p[:3] != KEY and p[3] > 0 and lum(p[:3]) > 0.5:
                    hh, ss, vv = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
                    if ss < 0.25:
                        op[x, y] = pal['accent_hi'] + (p[3],)
    return out


def is_glossy_cap(im):
    if im.size != (84, 47):
        return False
    px = im.convert('RGBA').load()
    pts = [px[x, y] for x, y in ((9, 23), (74, 23), (20, 10), (63, 10), (20, 37), (63, 37))]
    dark = sum(1 for p in pts if p[:3] != KEY and p[3] > 0 and lum(p[:3]) < 0.35)
    return dark >= 5


WHITE_FILL = {'skin': {11, 12, 13}, 'network_skin': {283, 284, 285, 308, 309, 310}}   # battery level bars


INK = (22, 23, 27)
WHITE = (243, 244, 249)


def value_tone(c, ink_blue):
    """Menu value icons: two tones that read on black and on the indigo selection bar."""
    hh, ss, vv = colorsys.rgb_to_hsv(c[0] / 255, c[1] / 255, c[2] / 255)
    L = lum(c)
    blue = 170 <= hh * 360 <= 250 and ss > 0.3
    if blue:
        # a blue pixel's own lightness decides how far it goes (anti-aliased edges blend)
        k = min(1.0, max(0.0, (vv - 0.25) / 0.45))
        target = INK if ink_blue else WHITE
        base = WHITE if ink_blue else INK
        return tuple(round(b + (t - b) * k) for b, t in zip(base, target))
    if ink_blue:                                    # neutral: light stays white, dark stays ink
        k = min(1.0, max(0.0, (L - 0.2) / 0.5))
        return tuple(round(i + (w - i) * k) for i, w in zip(INK, WHITE))
    return INK                                      # details on a blue silhouette: ink cut-outs


def defringe(out, passes=40, dark=0.42):
    """Light icons were anti-aliased against black: their outer edge pixels are blended dark, which shows
    as a dark jagged rim on any lighter background (the indigo selection bar). Peel dark pixels that
    touch transparency, repeatedly: every dark area connected to a transparent pixel goes (rims, and the
    dark gap between stacked digits and their box). Dark text enclosed by white (inside a box) stays.
    Only for light icons."""
    out = out.copy(); px = out.load(); w, h = out.size
    def keyed(x, y):
        p = px[x, y]
        return p[:3] == KEY or p[3] == 0
    body = [lum(px[x, y][:3]) for y in range(h) for x in range(w) if not keyed(x, y)]
    if not body or sorted(body)[len(body) // 2] < 0.6:
        return out
    for _ in range(passes):
        outside = set(); q = deque()
        for x in range(w):
            for y in (0, h - 1):
                if keyed(x, y): outside.add((x, y)); q.append((x, y))
        for y in range(h):
            for x in (0, w - 1):
                if keyed(x, y) and (x, y) not in outside: outside.add((x, y)); q.append((x, y))
        while q:
            x, y = q.popleft()
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in outside and keyed(nx, ny):
                    outside.add((nx, ny)); q.append((nx, ny))
        peel = []
        for y in range(h):
            for x in range(w):
                if keyed(x, y) or lum(px[x, y][:3]) >= dark:
                    continue
                # any transparent neighbour: the outside, or a hole inside a glyph (the '0' in '720')
                if any(keyed(nx, ny) for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
                       if 0 <= nx < w and 0 <= ny < h):
                    peel.append((x, y))
        if not peel:
            break
        for xy in peel:
            px[xy] = KEY + (255,)
    return out


def restyle(im, pal, tile=False, strip=False, force_white=False):
    im = im.convert('RGBA')
    if strip:
        return tile_from(im, pal, centre_line=True), 'strip'
    if tile:
        return tile_from(im, pal), 'tile'
    if im.size in SKIP_SIZES:
        return im, 'kept'
    if im.size in FRAME_ONLY:
        return frame_only(im, pal), 'frame'
    if is_glossy_cap(im):
        return keycap_from(im, pal), 'keycap'
    if classify(im) != 'ui':
        return im, 'kept'
    flat = flatten(im)
    out = flat.copy()
    op, fp = out.load(), flat.load()
    w, h = im.size
    cache = {}
    # light accent for blue details on small icons; solid accent when blue is the icon's main fill
    opaque = [p for p in flat.get_flattened_data() if p[3] > 0 and p[:3] != KEY]
    def is_blue(p):
        hh, ss, vv = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
        return 170 <= hh * 360 <= 250 and ss >= 0.4 and vv > 0.3
    blue_share = sum(map(is_blue, opaque)) / max(1, len(opaque))
    small = w <= 80 and h <= 60 and blue_share < 0.3
    blue_fill = w <= 80 and h <= 60 and blue_share >= 0.3
    # blue-filled icons on the colour key are the menu's value icons (shown on the selection bar)
    white_fill = force_white or (blue_fill and any(p[:3] == KEY for p in im.get_flattened_data()))
    # two kinds of 'value' icon: white glyphs with blue edges / blue text in white boxes (keep the white,
    # blue becomes dark ink), or blue silhouettes with small light details (blue becomes white)
    def is_white(p):
        hh, ss, vv = colorsys.rgb_to_hsv(p[0] / 255, p[1] / 255, p[2] / 255)
        return ss < 0.2 and lum(p[:3]) > 0.7
    white_share = sum(map(is_white, opaque)) / max(1, len(opaque))
    ink_blue = white_fill and not force_white and white_share >= 0.2
    for y in range(h):
        for x in range(w):
            p = fp[x, y]
            if p[3] == 0 or p[:3] == KEY:
                continue
            c = p[:3] + (p[3] < 128,)
            if c not in cache:
                cache[c] = value_tone(p[:3], ink_blue) if white_fill and not force_white else \
                    recolour(p[:3], pal, p[3], small, blue_fill, white_fill)
            op[x, y] = cache[c] + (p[3],)
    w, h = im.size
    if w <= 128 and h <= 128 and not white_fill and any(p[:3] == KEY for p in im.get_flattened_data()):
        out = strip_halo(im, out, pal)              # (value icons have no outline halo to strip)
    if w <= 128 and h <= 128 and any(p[:3] == KEY for p in out.get_flattened_data()):
        out = defringe(out)
    return out, 'restyled'


def parse_only(s, n):
    if not s:
        return range(n)
    out = []
    for part in s.split(','):
        a, _, b = part.partition('-')
        out += range(int(a), int(b or a) + 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src'); ap.add_argument('dst')
    ap.add_argument('--palette', default='teal', choices=PALETTES)
    ap.add_argument('--only')
    ap.add_argument('--parts', action='store_true', help='use the hand-drawn replacements in restyle_parts.py')
    ap.add_argument('--skin', default='skin', choices=('skin', 'network_skin'),
                    help='which file the folder came from: per-image overrides and parts are by index')
    a = ap.parse_args()
    pal = PALETTES[a.palette]
    import restyle_parts
    parts = restyle_parts.build_parts(pal, a.skin) if a.parts else {}
    overrides = OVERRIDES[a.skin]
    if not os.path.exists(a.dst):
        shutil.copytree(a.src, a.dst)
    m = json.load(open(f'{a.src}/manifest.json'))
    stats = {}
    for i in parse_only(a.only, len(m['images'])):
        im = Image.open(f'{a.src}/images/{i:04d}.png')
        ov = overrides.get(i)
        if i in parts:
            res, kind = parts[i](im), 'hand-drawn'
        elif ov == 'skip':
            res, kind = im, 'skip'
        elif callable(ov):
            res, kind = ov(im, pal), 'override'
        else:
            res, kind = restyle(im, pal, tile=i in TILES[a.skin], strip=i in INDICATOR_STRIPS[a.skin],
                                force_white=i in WHITE_FILL[a.skin])
        res.save(f'{a.dst}/images/{i:04d}.png')
        stats[kind] = stats.get(kind, 0) + 1
    print(stats)


if __name__ == '__main__':
    main()

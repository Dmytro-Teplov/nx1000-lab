"""Hand-drawn replacements for specific skin.bin images (restyle.py uses PARTS[index](orig_image, pal)).

Style reference: custom-firmware/reference_menu.png (flat dark, indigo accent, rounded cards, outline icons).
Everything is drawn at SS x size and scaled down for clean anti-aliased edges. Fully transparent pixels
are written as the magenta key (255,0,255) like the originals; edge pixels carry partial alpha.
"""
import math, os
from PIL import Image, ImageDraw, ImageFont

SS = 4
REF = dict(tile=(50, 53, 62), tile_light=(64, 68, 79), bg=(0, 0, 0), card=(42, 45, 53), accent=(103, 88, 245), divider=(53, 54, 57),
           icon=(213, 215, 222), dim=(149, 153, 166), text=(243, 244, 249), value=(163, 155, 248),
           keycap=(110, 113, 122))
FONT = os.path.join(os.path.dirname(__file__), '..', 'work', 'orig_skin', 'font.otf')   # the camera's own font


def canvas(w, h, fill=(0, 0, 0, 0)):
    im = Image.new('RGBA', (w * SS, h * SS), fill)
    return im, ImageDraw.Draw(im)


def finish(im, keyed=True, under=(0, 0, 0)):
    """Downscale; the firmware draws these with the magenta colour key and no alpha blending, so
    edge pixels are pre-blended onto the colour they will sit on (black menu background)."""
    w, h = im.size[0] // SS, im.size[1] // SS
    im = im.resize((w, h), Image.LANCZOS)
    if keyed:
        px = im.load()
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if a < 24:
                    px[x, y] = (255, 0, 255, 255)
                elif a < 255:
                    k = a / 255
                    px[x, y] = tuple(round(c * k + u * (1 - k)) for c, u in zip((r, g, b), under)) + (255,)
    return im


def font(px):
    return ImageFont.truetype(FONT, px * SS)


def rrect(d, box, r, **kw):
    d.rounded_rectangle([v * SS for v in box], radius=r * SS, **kw)


# ---------------- bars and cards ----------------
def flat_bar(w, h, color, line=None, line_y=None, inset=0):
    im, d = canvas(w, h, color + (255,))
    if line:
        d.rectangle([inset * SS, line_y * SS, (w - inset) * SS - 1, (line_y + 1) * SS - 1], fill=line + (255,))
    return finish(im, keyed=False)


def selection_bar(w, h, pal):
    im, d = canvas(w, h)
    rrect(d, (12, 3, w - 12, h - 3), 10, fill=pal['accent'] + (255,))
    return finish(im)


def tab_card(w, h, pal, x0=None, x1=None):
    """Active-tab card. The tab's icon, page numbers and label span about x=62..225 of skin.bin's
    295-pixel image, so the card hugs that instead of filling the whole image."""
    im, d = canvas(w, h)
    x0 = 44 if x0 is None else x0
    x1 = w - 52 if x1 is None else x1
    rrect(d, (x0, 6, x1, h - 6), 14, fill=REF['card'] + (255,))
    return finish(im)


def page_square(w, h, pal):
    im, d = canvas(w, h)
    rrect(d, (2, 2, w - 2, h - 2), 9, fill=pal['accent'] + (255,))
    return finish(im)


def digit(ch, w, h):
    im, d = canvas(w, h)
    f = font(24)
    d.text((w * SS / 2, h * SS / 2 + SS), ch, font=f, fill=REF['text'] + (255,), anchor='mm')
    return finish(im, under=REF['card'])           # the page digits sit on the tab card


def keycap(label, w, h):
    im, d = canvas(w, h)
    rrect(d, (3, 5, w - 3, h - 5), 9, outline=REF['keycap'] + (255,), width=int(2.2 * SS))
    f = font(16 if len(label) > 4 else 20 if len(label) > 2 else 22)
    d.text((w * SS / 2, h * SS / 2 + SS), label, font=f, fill=REF['text'] + (255,), anchor='mm')
    return finish(im)


# ---------------- outline icons (72x55 canvas) ----------------
STROKE = 2.8
ICON_SCALE = 1.22


def icon(draw_fn, w=72, h=55, color=None):
    # draw on a smaller virtual canvas so the fixed-size shapes come out ICON_SCALE larger
    vw, vh = round(w / ICON_SCALE), round(h / ICON_SCALE)
    im, d = canvas(vw, vh)
    draw_fn(d, (color or REF['icon']) + (255,), vw * SS / 2, vh * SS / 2, STROKE / ICON_SCALE * SS)
    im = im.resize((w * SS, h * SS), Image.LANCZOS)
    return finish(im)


def _camera(d, c, cx, cy, s):
    u = SS
    rrect(d, ((cx / u) - 17, (cy / u) - 9, (cx / u) + 17, (cy / u) + 13), 4, outline=c, width=int(s))
    d.line([(cx - 9 * u, cy - 9 * u), (cx - 6 * u, cy - 14 * u), (cx + 6 * u, cy - 14 * u), (cx + 9 * u, cy - 9 * u)],
           fill=c, width=int(s), joint='curve')
    r = 6.5 * u
    d.ellipse([cx - r, cy + 2 * u - r, cx + r, cy + 2 * u + r], outline=c, width=int(s))


def _movie(d, c, cx, cy, s):
    u = SS
    rrect(d, ((cx / u) - 18, (cy / u) - 10, (cx / u) + 6, (cy / u) + 10), 4, outline=c, width=int(s))
    d.line([(cx + 6 * u, cy - 3 * u), (cx + 17 * u, cy - 9 * u), (cx + 17 * u, cy + 9 * u), (cx + 6 * u, cy + 3 * u)],
           fill=c, width=int(s), joint='curve')


def _person(d, c, cx, cy, s):
    u = SS
    r = 7 * u
    d.ellipse([cx - r, cy - 15 * u, cx + r, cy - 15 * u + 2 * r], outline=c, width=int(s))
    d.arc([cx - 15 * u, cy + 2 * u, cx + 15 * u, cy + 30 * u], 180, 360, fill=c, width=int(s))
    d.line([(cx - 15 * u, cy + 16 * u), (cx + 15 * u, cy + 16 * u)], fill=c, width=int(s))


def _settings(d, c, cx, cy, s):
    u = SS
    R = 14 * u
    for k in range(10):                                  # dashed ring
        a0 = k * 36 + 6
        d.arc([cx - R, cy - R, cx + R, cy + R], a0, a0 + 22, fill=c, width=int(s))
    r = 5 * u
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=int(s))


def _target(d, c, cx, cy, s):
    u = SS
    R = 12 * u
    d.ellipse([cx - R, cy - R, cx + R, cy + R], outline=c, width=int(s))
    r = 4 * u
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=int(s))
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
        d.line([(cx + dx * 9 * u, cy + dy * 9 * u), (cx + dx * 17 * u, cy + dy * 17 * u)], fill=c, width=int(s))


def build_parts(pal, skin='skin'):
    """index -> function(original image) -> new image (indices are per skin file)"""
    batt = {i: (lambda im, lv=lv: battery_pill(lv, *im.size)) for i, lv in BATTERY[skin].items()}
    batt.update({i: popup_panel for i in POPUPS[skin]})
    if skin != 'skin':
        return {**NETWORK_PARTS(pal), **batt}
    return {**batt,
        1: lambda im: flat_bar(640, 56, REF['bg'], REF['divider'], 55, 14),
        42: lambda im: flat_bar(640, 58, REF['bg'], REF['divider'], 0, 0),
        50: lambda im: keycap('Fn', 84, 47),
        51: lambda im: keycap('MENU', 84, 47),
        52: lambda im: keycap('OK', 84, 47),
        1617: lambda im: keycap('CUSTOM', 84, 47),
        **{i: dpad_cap for i in (509, 510, 511, 512, 513, 514, 1127, 1128, 1129)},
        2496: lambda im: dial_strip(),
        **{i: (lambda im: dial_tile(im, pal)) for i in (1270, 1272, 1275, 1277, 1279, 1281, 1283, 1810, 2483, 2563)},
        **{i: dial_ghost for i in (1271, 1273, 1274, 1276, 1278, 1280, 1282, 1284, 1811, 2482)},
        583: lambda im: selection_bar(640, 55, pal),
        **{i: flat_white for i in (885, 886, 887, 892, 893)},     # menu header: original shapes, flat white
        888: lambda im: digit('1', 37, 37),
        889: lambda im: digit('2', 37, 37),
        890: lambda im: digit('3', 37, 37),
        891: lambda im: page_square(37, 37, pal),
        1330: lambda im: tab_card(295, 95, pal),
        1668: lambda im: flat_bar(640, 95, REF['bg'], REF['divider'], 93, 14),
    }


def dpad_cap(orig, w=84, h=47):
    """D-pad key cap: outlined cap, four flat arrows (white = lit in the original, dim = unlit), centre ring."""
    src = orig.convert('RGBA').load()
    def lit(cx, cy):
        return max(sum(src[x, y][:3]) / 765 for x in range(cx - 3, cx + 4) for y in range(cy - 3, cy + 4)) > 0.7
    im, d = canvas(w, h)
    rrect(d, (3, 5, w - 3, h - 5), 9, outline=REF['keycap'] + (255,), width=int(2.2 * SS))
    u = SS
    tri = {'up': ((42, 11), [(42, 6.5), (36.5, 12.5), (47.5, 12.5)]),
           'down': ((42, 36), [(42, 40.5), (36.5, 34.5), (47.5, 34.5)]),
           'left': ((29, 23), [(24.5, 23.5), (31, 18), (31, 29)]),
           'right': ((55, 23), [(59.5, 23.5), (53, 18), (53, 29)])}
    for (cx, cy), pts in tri.values():
        col = REF['text'] if lit(cx, cy) else (90, 94, 104)
        d.polygon([(x * u, y * u) for x, y in pts], fill=col + (255,))
    r = 3.6 * u
    d.ellipse([42 * u - r, 23.5 * u - r, 42 * u + r, 23.5 * u + r], outline=(90, 94, 104, 255), width=int(1.6 * u))
    return finish(im)


def _play(d, c, cx, cy, s):
    u = SS
    rrect(d, ((cx / u) - 17, (cy / u) - 12, (cx / u) + 17, (cy / u) + 12), 5, outline=c, width=int(s))
    d.polygon([(cx - 5 * u, cy - 7 * u), (cx - 5 * u, cy + 7 * u), (cx + 7 * u, cy)], fill=c)


def _multi_play(d, c, cx, cy, s):
    u = SS
    rrect(d, ((cx / u) - 14, (cy / u) - 13, (cx / u) + 18, (cy / u) + 9), 4, outline=c, width=int(s))
    d.line([(cx - 18 * u, cy - 8 * u), (cx - 18 * u, cy + 13 * u), (cx + 12 * u, cy + 13 * u)], fill=c, width=int(s))
    d.polygon([(cx - 2 * u, cy - 8 * u), (cx - 2 * u, cy + 4 * u), (cx + 8 * u, cy - 2 * u)], fill=c)


def _globe(d, c, cx, cy, s):
    u = SS
    R = 14 * u
    d.ellipse([cx - R, cy - R, cx + R, cy + R], outline=c, width=int(s))
    d.ellipse([cx - 6 * u, cy - R, cx + 6 * u, cy + R], outline=c, width=int(s))
    d.line([(cx - R, cy), (cx + R, cy)], fill=c, width=int(s))


def _cloud(d, c, cx, cy, s):
    u = SS
    w = int(s)
    d.arc([cx - 18 * u, cy - 4 * u, cx - 4 * u, cy + 10 * u], 90, 270, fill=c, width=w)
    d.arc([cx - 11 * u, cy - 13 * u, cx + 7 * u, cy + 5 * u], 180, 330, fill=c, width=w)
    d.arc([cx + 1 * u, cy - 7 * u, cx + 17 * u, cy + 10 * u], 250, 90, fill=c, width=w)
    d.line([(cx - 11 * u, cy + 10 * u), (cx + 9 * u, cy + 10 * u)], fill=c, width=w)


def NETWORK_PARTS(pal):
    """network_skin.bin: its own copy of the menu chrome (same shapes as skin.bin's)."""
    return {
        10: lambda im: flat_bar(640, 58, REF['bg'], REF['divider'], 0, 0),
        11: lambda im: keycap('Fn', 84, 47),
        12: lambda im: keycap('MENU', 84, 47),
        13: lambda im: keycap('OK', 84, 47),
        845: lambda im: flat_bar(640, 95, REF['bg'], REF['divider'], 93, 14),
        846: lambda im: tab_card(295, 95, pal),
        847: lambda im: tab_card(327, 95, pal, 48, 279),
        **{i: flat_white for i in range(848, 858)},
        858: lambda im: page_square(37, 37, pal),
        859: lambda im: digit('1', 37, 37),
        860: lambda im: digit('2', 37, 37),
        861: lambda im: digit('3', 37, 37),
        862: lambda im: digit('4', 37, 37),
    }


# ---------------- mode-dial guide strip ----------------
def dial_strip(w=640, h=67):
    """Silver cylinder -> flat dark card across the top of the screen."""
    im, d = canvas(w, h)
    rrect(d, (10, 4, w - 10, h - 5), 14, fill=REF['card'] + (255,))
    return finish(im)


def dial_tile(orig, pal):
    """Current mode: white tile with a black glyph -> indigo rounded tile with a white glyph."""
    src = orig.convert('RGBA'); w, h = src.size
    im, d = canvas(w, h)
    rrect(d, (3, 3, w - 3, h - 3), 11, fill=pal['accent'] + (255,))
    tile = finish(im, under=REF['card'])
    sp, tp = src.load(), tile.load()
    for y in range(4, h - 4):
        for x in range(4, w - 4):
            r, g, b, a = sp[x, y]
            L = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
            k = max(0.0, min(1.0, (0.8 - L) / 0.55))     # dark glyph in the original
            if k > 0 and tp[x, y][:3] != (255, 0, 255):
                base = tp[x, y][:3]
                tp[x, y] = tuple(round(bc + (tc - bc) * k) for bc, tc in zip(base, REF['text'])) + (255,)
    return tile


def dial_ghost(orig):
    """Neighbouring modes: dark grey glyph (made for the silver strip) -> dim grey on the dark card."""
    src = orig.convert('RGBA'); out = src.copy(); px = out.load(); w, h = src.size
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if (r, g, b) == (255, 0, 255) or a == 0:
                continue
            L = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
            k = max(0.35, min(1.0, 1.15 - L))           # darker originals = stronger glyph strokes
            px[x, y] = tuple(round(u + (c - u) * k) for c, u in zip(REF['dim'], REF['card'])) + (255,)
    return out


def flat_white(orig):
    """Original (3D) icon -> flat white glyph: shading flattened, outline ring dropped, dark inner
    details left as holes (they show the black menu background)."""
    import restyle as R
    ring, _ = R.halo_mask(orig)
    src = orig.convert('RGBA'); out = src.copy(); sp, op = src.load(), out.load(); w, h = src.size
    for y in range(h):
        for x in range(w):
            p = sp[x, y]
            if p[:3] == (255, 0, 255) or p[3] == 0 or (ring and (x, y) in ring):
                op[x, y] = (255, 0, 255, 255)
                continue
            L = R.lum(p[:3])
            k = max(0.0, min(1.0, (L - 0.22) / 0.33))   # light body -> white, dark details -> black
            if k < 0.08:
                op[x, y] = (255, 0, 255, 255)
            else:
                op[x, y] = tuple(round(c * k) for c in REF['text']) + (255,)
    return out


# ---------------- battery ----------------
RED = (248, 113, 113)


def battery_pill(level, w, h):
    """Battery as a pill: rounded outline, one continuous charge bar (level 0-3 thirds, or 'low')."""
    low = level == 'low'
    line = RED if low else (197, 200, 209)
    fillc = RED if low else REF['text']
    frac = 0.15 if low else level / 3
    im, d = canvas(w, h)
    top, bot = (h - 18) / 2, (h + 18) / 2               # 18-px tall pill, centred
    rrect(d, (3, top, w - 3, bot), 9, outline=line + (255,), width=int(2 * SS))
    if frac > 0:
        # inner capsule clipped to the charge fraction (left-anchored, keeps the round left end)
        mask, md = canvas(w, h)
        rrect(md, (6, top + 3, w - 6, bot - 3), 6, fill=(255, 255, 255, 255))
        cut = 6 + (w - 12) * frac
        md.rectangle([cut * SS, 0, w * SS, h * SS], fill=(0, 0, 0, 0))
        fill_layer = Image.new('RGBA', mask.size, fillc + (255,))
        fill_layer.putalpha(mask.getchannel('A'))
        im.alpha_composite(fill_layer)
    return finish(im)


BATTERY = {'skin': {10: 0, 11: 1, 12: 2, 13: 3, 14: 'low'},
           'network_skin': {2: 0, 3: 1, 4: 2, 5: 3, 6: 'low', 93: 3, 94: 2, 95: 1,
                            283: 3, 284: 2, 285: 1, 286: 0, 287: 'low',
                            308: 3, 309: 2, 310: 1, 311: 0, 312: 'low'}}


# ---------------- popups / dialogs ----------------
def popup_panel(orig, radius=18):
    """Outlined dialog panel -> flat rounded panel, no outline, larger radius. Dark help popups keep
    their translucency (the firmware blends their alpha); a title divider line is kept as a hairline."""
    src = orig.convert('RGBA'); sp = src.load(); w, h = src.size
    cx, cy = w // 2, h // 2 + 10
    inner = sp[cx, cy]
    light = sum(inner[:3]) / 3 > 128
    alpha = inner[3]
    fill = (231, 233, 237) if light else REF['card']
    line = (204, 207, 214) if light else (62, 66, 76)
    # title divider: a row in the upper half, away from the frame, much lighter/darker than the body
    div = None
    for y in range(20, h // 2):
        row = [sp[x, y] for x in range(w // 4, 3 * w // 4, 7)]
        if all(abs(sum(p[:3]) / 3 - sum(inner[:3]) / 3) > 50 for p in row) and \
           all(abs(sum(sp[x, y + 3][:3]) / 3 - sum(inner[:3]) / 3) < 40 for x in range(w // 4, 3 * w // 4, 7)):
            div = y
            break
    im, d = canvas(w, h)
    rrect(d, (1, 1, w - 1, h - 1), radius, fill=fill + (alpha,))
    if div is not None:
        d.rectangle([18 * SS, div * SS, (w - 18) * SS - 1, (div + 1) * SS - 1], fill=line + (alpha,))
    w2, h2 = w, h
    out = im.resize((w2, h2), Image.LANCZOS)
    px = out.load()
    for y in range(h2):
        for x in range(w2):
            if px[x, y][3] < 10:
                px[x, y] = (255, 0, 255, 255)           # outside the rounded panel: colour key
    return out


POPUPS = {'skin': [1083, 1951, 2375, 2376, 2377, 2378, 2545, 2565, 2620, 2621],
          'network_skin': [70, 80, 81, 82, 83, 134, 137, 151, 177, 201, 664, 770, 816, 830, 1208]}

#!/usr/bin/env python3
"""Before/after contact sheet: compare_sheet.py ORIG_DIR NEW_DIR out.png FIRST COUNT [cols]
Each cell shows the original (left) and the restyled image (right) on a checkerboard, magenta keyed out."""
import json, sys
from PIL import Image, ImageDraw

def keyed(im):
    im = im.convert('RGBA'); px = im.load()
    for y in range(im.size[1]):
        for x in range(im.size[0]):
            if px[x, y][:3] == (255, 0, 255): px[x, y] = (0, 0, 0, 0)
    return im

def main():
    o, n, dst, first, count = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
    cols = int(sys.argv[6]) if len(sys.argv) > 6 else 6
    m = json.load(open(f'{o}/manifest.json'))
    ids = list(range(first, min(first + count, len(m['images']))))
    half, ch = 104, 100
    cw = half * 2 + 8
    rows = (len(ids) + cols - 1) // cols
    out = Image.new('RGBA', (cols * cw, rows * (ch + 16)), (40, 42, 48, 255))
    dr = ImageDraw.Draw(out)
    for k, i in enumerate(ids):
        x0, y0 = (k % cols) * cw, (k // cols) * (ch + 16)
        for j, d in enumerate((o, n)):
            im = keyed(Image.open(f'{d}/images/{i:04d}.png'))
            w, h = im.size
            im.thumbnail((half - 4, ch - 4))
            bx = x0 + 2 + j * half
            for cy in range(0, ch - 4, 8):
                for cx in range(0, half - 4, 8):
                    c = (70, 72, 80, 255) if (cx // 8 + cy // 8) % 2 else (55, 57, 64, 255)
                    dr.rectangle([bx + cx, y0 + 2 + cy, bx + cx + 7, y0 + 9 + cy], fill=c)
            out.alpha_composite(im, (bx, y0 + 2))
        dr.text((x0 + 4, y0 + ch + 1), f'{i}  {w}x{h}', fill=(255, 230, 0, 255))
    out.save(dst)

main()

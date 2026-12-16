#!/usr/bin/env python3
"""Tile screenshots into one labelled image. Usage: contact_sheet.py OUT.png COLS IMG[=label] ..."""
import sys
from PIL import Image, ImageDraw
out, cols, items = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
w, h, pad = 320, 240, 22
rows = -(-len(items) // cols)
sheet = Image.new('RGB', (cols * w, rows * (h + pad)), (40, 40, 40))
d = ImageDraw.Draw(sheet)
for i, it in enumerate(items):
    path, _, label = it.partition('=')
    im = Image.open(path).convert('RGB').resize((w, h))
    x, y = (i % cols) * w, (i // cols) * (h + pad)
    sheet.paste(im, (x, y + pad))
    d.text((x + 6, y + 5), label or path, fill=(255, 220, 0))
sheet.save(out)

"""parts_sheet.py DIR out.png IDX... : images at full size, labelled, on a green background."""
import sys
from PIL import Image, ImageDraw
d, dst, ids = sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3:]]
rows = [(Image.open(f'{d}/images/{i:04d}.png').convert('RGBA'), i) for i in ids]
W = max(660, max(im.size[0] for im, _ in rows) + 20); H = sum(im.size[1] + 18 for im, _ in rows)
out = Image.new('RGBA', (W, H), (40, 110, 40, 255)); dr = ImageDraw.Draw(out); y = 0
for im, i in rows:
    dr.text((2, y), f'{i} {im.size[0]}x{im.size[1]}', fill=(255, 255, 0, 255)); out.alpha_composite(im, (10, y + 14)); y += im.size[1] + 18
out.save(dst)

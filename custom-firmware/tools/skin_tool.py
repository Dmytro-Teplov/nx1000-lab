#!/usr/bin/env python3
"""Unpack / repack the NX1000 UI skin (skin.bin, network_skin.bin, hdmi_skin*.bin from nx1000.Rom).

  skin_tool.py unpack skin.bin DIR      -> DIR/images/NNNN.png, DIR/text/NN.txt, DIR/font.otf, DIR/manifest.json
  skin_tool.py pack   DIR new_skin.bin  -> rebuilds images + text from DIR (other sections copied unchanged)
  skin_tool.py sheet  DIR out.png [FIRST [COUNT]]   -> contact sheet of images with their numbers

Edit the PNGs (keep each image's size) or the text files, then pack. Images and strings that were
not changed are copied byte for byte, so packing an untouched folder gives back the original file.

File layout (little-endian):
  header  u32 0x24, u32 0x13, u32 2, u32 section_offset[6]
  sec 0   images.  9-word header (0x28, 0, 0x20, 1024, 480, 3 colour keys, group count=1),
          group offset list; group: u32 size, u32 count, u32 offset[count] (from the offset list),
          entries 4-aligned: u32 w, u32 h, u32 size, u16 type, u16 index, pixels
            type 1/3: per row: 0xFF, u16 row_bytes (incl. these 3), runs until row end:
                        c & 0x80: (c & 0x7F) literal RGBA pixels follow
                        else:      c copies of the next RGBA pixel
                      then 0xFE, padding to 4 bytes        (type 1 = colour-keyed, 3 = alpha)
            type 2:   raw RGBA, w*h*4
  sec 1   UI strings: u32 0x148, 0, 0x70, 0xDC, u32 language count (22), u32 table_offset[22],
          0xBAADF00D, character lists; table: u32 size, u32 count, then count x (u32 bytes, UTF-16LE
          NUL-terminated, padded to 4 with 0xAB)
  sec 2   the UI font: u32 length at +0x10, TrueType file at +0x14
  sec 3-5 screen layouts and lookup tables (copied as is)
"""
import json, os, struct, sys
from PIL import Image

LANG_GUESS = None   # names are filled from string 1 of each table ("Smart Auto" etc. is not a language name)


def u32(d, o): return struct.unpack_from('<I', d, o)[0]


# ---------- images ----------
def decode_entry(d, p):
    w, h, size, typ, idx = struct.unpack_from('<IIIHH', d, p)
    if typ == 2:
        return w, h, size, typ, idx, bytes(d[p + 16:p + 16 + w * h * 4])
    out = bytearray(); q = p + 16
    for _ in range(h):
        assert d[q] == 0xFF, f'row marker missing at {q:#x}'
        end = q + struct.unpack_from('<H', d, q + 1)[0]; r = q + 3; n = 0
        while r < end:
            c = d[r]; r += 1
            if c & 0x80:
                k = c & 0x7F; out += d[r:r + 4 * k]; r += 4 * k
            else:
                k = c; out += d[r:r + 4] * k; r += 4
            n += k
        assert n == w, f'row width {n} != {w} at {q:#x}'
        q = end
    assert d[q] == 0xFE, f'end marker missing at {q:#x}'
    return w, h, size, typ, idx, bytes(out)


def encode_entry(w, h, typ, idx, px):
    if typ == 2:
        body = bytes(px)
    else:
        body = bytearray()
        for y in range(h):
            row = [px[(y * w + x) * 4:(y * w + x) * 4 + 4] for x in range(w)]
            rb = bytearray(); x = 0; lit = []
            def flush():
                while lit:
                    chunk = lit[:0x7F]; del lit[:0x7F]
                    rb.append(0x80 | len(chunk)); rb.extend(b''.join(chunk))
            while x < w:
                k = 1
                while x + k < w and k < 0x7F and row[x + k] == row[x]:
                    k += 1
                if k >= 2:
                    flush(); rb.append(k); rb.extend(row[x]); x += k
                else:
                    lit.append(row[x]); x += 1
            flush()
            body += b'\xff' + struct.pack('<H', len(rb) + 3) + rb
        body += b'\xfe'
        body += b'\0' * (-len(body) % 4)
    return struct.pack('<IIIHH', w, h, 16 + len(body), typ, idx) + body


# ---------- strings ----------
def parse_table(d, p):
    size, count = struct.unpack_from('<II', d, p); q = p + 8; out = []
    for _ in range(count):
        n = u32(d, q); s = d[q + 4:q + 4 + n].decode('utf-16le')
        out.append(s.split('\0', 1)[0]); q += 4 + n
    assert q == p + size, (hex(q), hex(p + size))
    return out


def build_table(strings):
    body = bytearray()
    for s in strings:
        b = s.encode('utf-16le') + b'\0\0'
        b += b'\xab' * (-len(b) % 4)
        body += struct.pack('<I', len(b)) + b
    return struct.pack('<II', 8 + len(body), len(strings)) + body


def esc(s): return s.replace('\\', '\\\\').replace('\n', '\\n').replace('\t', '\\t').replace('\r', '\\r')


def unesc(s):
    out = []; i = 0
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s):
            out.append({'n': '\n', 't': '\t', 'r': '\r', '\\': '\\'}.get(s[i + 1], s[i + 1])); i += 2
        else:
            out.append(s[i]); i += 1
    return ''.join(out)


# ---------- container ----------
def sections(d):
    hdr = struct.unpack_from('<9I', d, 0)
    offs = list(hdr[3:9]) + [len(d)]
    return hdr, [(offs[i], offs[i + 1]) for i in range(6)]


def read_images(d, s0):
    ngroups = u32(d, s0 + 0x20); assert ngroups == 1
    g = s0 + u32(d, s0 + 0x24)
    count = u32(d, g + 4); tbl = g + 8
    return g, [tbl + u32(d, tbl + 4 * i) for i in range(count)]


def unpack(src, out):
    d = open(src, 'rb').read()
    hdr, secs = sections(d)
    os.makedirs(f'{out}/images', exist_ok=True); os.makedirs(f'{out}/text', exist_ok=True)
    g, ptrs = read_images(d, secs[0][0])
    index = []
    for i, p in enumerate(ptrs):
        w, h, size, typ, idx, px = decode_entry(d, p)
        Image.frombytes('RGBA', (w, h), px).save(f'{out}/images/{i:04d}.png')
        index.append({'w': w, 'h': h, 'type': typ})
    s1 = secs[1][0]; nl = u32(d, s1 + 0x10)
    tabs = [parse_table(d, s1 + u32(d, s1 + 0x14 + 4 * i)) for i in range(nl)]
    for li, t in enumerate(tabs):
        with open(f'{out}/text/{li:02d}.txt', 'w', encoding='utf-8') as f:
            for si, s in enumerate(t):
                f.write(f'{si}\t{esc(s)}\n')
    s2 = secs[2][0]
    flen = u32(d, s2 + 0x10)                       # sfnt (TrueType) file at +0x14, length at +0x10
    open(f'{out}/font.otf', 'wb').write(d[s2 + 0x14:s2 + 0x14 + flen])
    # 'source' is relative to the unpacked folder, so the folder can be moved together with the skin file
    json.dump({'source': os.path.relpath(src, out), 'images': index, 'languages': nl,
               'language_samples': [t[1] if len(t) > 1 else '' for t in tabs]},
              open(f'{out}/manifest.json', 'w'), indent=1, ensure_ascii=False)
    print(f'{len(ptrs)} images, {nl} languages x {len(tabs[0])} strings, font {u32(d, s2 + 0x10):,} bytes -> {out}')


def pack(src_dir, dst):
    m = json.load(open(f'{src_dir}/manifest.json', encoding='utf-8'))
    d = open(os.path.join(src_dir, m['source']), 'rb').read()   # relative to src_dir (absolute also works)
    hdr, secs = sections(d)
    # section 0
    s0, e0 = secs[0]
    g, ptrs = read_images(d, s0)
    entries, changed = [], 0
    for i, p in enumerate(ptrs):
        w, h, size, typ, idx, px = decode_entry(d, p)
        im = Image.open(f'{src_dir}/images/{i:04d}.png').convert('RGBA')
        if im.size != (w, h):
            sys.exit(f'images/{i:04d}.png is {im.size[0]}x{im.size[1]}, must stay {w}x{h}')
        new = im.tobytes()
        if new == px:
            entries.append(d[p:p + size])
        else:
            entries.append(encode_entry(w, h, typ, idx, new)); changed += 1
    tbl = bytearray(); data = bytearray(); base = 4 * len(entries)
    for e in entries:
        tbl += struct.pack('<I', base + len(data)); data += e
    group = struct.pack('<II', 8 + len(tbl) + len(data), len(entries)) + tbl + data
    sec0 = d[s0:g] + group
    # section 1
    s1, e1 = secs[1]; nl = u32(d, s1 + 0x10)
    hsize = u32(d, s1)
    tables, tchanged = [], 0
    for li in range(nl):
        p = s1 + u32(d, s1 + 0x14 + 4 * li)
        orig = parse_table(d, p)
        new = list(orig)
        for line in open(f'{src_dir}/text/{li:02d}.txt', encoding='utf-8'):
            line = line.rstrip('\n')
            if not line:
                continue
            k, _, v = line.partition('\t'); k = int(k)
            if k >= len(new):
                sys.exit(f'text/{li:02d}.txt: string {k} does not exist (only {len(new)})')
            new[k] = unesc(v)
        if new == orig:
            tables.append(d[p:p + u32(d, p)])
        else:
            tables.append(build_table(new)); tchanged += sum(a != b for a, b in zip(new, orig))
    head = bytearray(d[s1:s1 + hsize]); off = hsize; body = bytearray()
    for li, t in enumerate(tables):
        struct.pack_into('<I', head, 0x14 + 4 * li, off + len(body)); body += t
    sec1 = bytes(head) + body
    rest = [d[s:e] for s, e in secs[2:]]
    # section 2: the UI font. Rebuilt only if DIR/font.otf differs from the original
    # (layout: u32 size, u32 1, u32 0x10, u32 0xBAADF00D, u32 font length, font, padding to 4)
    s2 = secs[2][0]
    old_font = d[s2 + 0x14:s2 + 0x14 + u32(d, s2 + 0x10)]
    fpath = f'{src_dir}/font.otf'
    if os.path.exists(fpath):
        new_font = open(fpath, 'rb').read()
        if new_font != old_font:
            hdr2 = bytearray(d[s2:s2 + 0x14])
            body = new_font + b'\0' * (-len(new_font) % 4)
            struct.pack_into('<I', hdr2, 0x10, len(new_font))
            struct.pack_into('<I', hdr2, 0x00, 0x14 + len(body))
            rest[0] = bytes(hdr2) + body
            print(f'font replaced: {len(old_font):,} -> {len(new_font):,} bytes')
    out = bytearray(d[:0x24])
    parts = [sec0, sec1] + rest; pos = 0x24
    for i, part in enumerate(parts):
        struct.pack_into('<I', out, 12 + 4 * i, pos); pos += len(part)
    for part in parts:
        out += part
    open(dst, 'wb').write(out)
    print(f'{changed} images and {tchanged} strings changed; {len(d):,} -> {len(out):,} bytes -> {dst}')


def sheet(src_dir, dst, first=0, count=200, cell=170, cols=8):
    m = json.load(open(f'{src_dir}/manifest.json', encoding='utf-8'))
    from PIL import ImageDraw
    ids = list(range(first, min(first + count, len(m['images']))))
    rows = (len(ids) + cols - 1) // cols
    out = Image.new('RGBA', (cols * cell, rows * cell), (60, 60, 70, 255))
    dr = ImageDraw.Draw(out)
    for n, i in enumerate(ids):
        im = Image.open(f'{src_dir}/images/{i:04d}.png').convert('RGBA')
        w, h = im.size
        im.thumbnail((cell - 8, cell - 22))
        x, y = (n % cols) * cell, (n // cols) * cell
        # checkerboard so transparency is visible
        for cy in range(0, cell - 22, 10):
            for cx in range(0, cell - 8, 10):
                if (cx // 10 + cy // 10) % 2:
                    dr.rectangle([x + 4 + cx, y + 4 + cy, x + 13 + cx, y + 13 + cy], fill=(75, 75, 85, 255))
        out.alpha_composite(im, (x + 4, y + 4))
        dr.text((x + 4, y + cell - 16), f'{i}  {w}x{h}', fill=(255, 255, 0, 255))
    out.save(dst)


if __name__ == '__main__':
    if len(sys.argv) < 4 or sys.argv[1] not in ('unpack', 'pack', 'sheet'):
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == 'unpack': unpack(sys.argv[2], sys.argv[3])
    elif cmd == 'pack': pack(sys.argv[2], sys.argv[3])
    else: sheet(sys.argv[2], sys.argv[3], *(int(x) for x in sys.argv[4:8]))

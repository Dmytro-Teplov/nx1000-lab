#!/usr/bin/env python3
"""Write raw 32-bit pixels as a PNG (no external libraries).
Usage: rgba_png.py RAW OUT.png WIDTH HEIGHT [--offset N] [--stride BYTES] [--order rgba|bgra|argb]"""
import argparse, struct, zlib

def write_png(path, w, h, rows):
    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    raw = b''.join(b'\x00' + r for r in rows)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))

def convert(row, order):
    if order == 'rgba': return row
    out = bytearray(len(row))
    if order == 'bgra':
        out[0::4], out[1::4], out[2::4], out[3::4] = row[2::4], row[1::4], row[0::4], row[3::4]
    elif order == 'argb':
        out[0::4], out[1::4], out[2::4], out[3::4] = row[1::4], row[2::4], row[3::4], row[0::4]
    return bytes(out)

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('raw'); ap.add_argument('out'); ap.add_argument('w', type=int); ap.add_argument('h', type=int)
    ap.add_argument('--offset', type=lambda x: int(x, 0), default=0)
    ap.add_argument('--stride', type=lambda x: int(x, 0))
    ap.add_argument('--order', default='rgba')
    ap.add_argument('--opaque', action='store_true', help='ignore alpha')
    a = ap.parse_args()
    data = open(a.raw, 'rb').read()
    stride = a.stride or a.w * 4
    rows = []
    for y in range(a.h):
        r = convert(data[a.offset + y * stride: a.offset + y * stride + a.w * 4].ljust(a.w * 4, b'\0'), a.order)
        if a.opaque:
            r = bytearray(r); r[3::4] = b'\xff' * a.w; r = bytes(r)
        rows.append(r)
    write_png(a.out, a.w, a.h, rows)

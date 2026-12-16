#!/usr/bin/env python3
"""List / extract the resource archive (nx1000.Rom) from Samsung NX1000/NX1100 firmware.

Format (little-endian):
  0x000  u32  entry count
  0x800  entries, 0x90 bytes each:
           char name[0x80]   (NUL-padded)
           u32  offset       (absolute, from start of file)
           u32  size
           u32  reserved (0)
           u32  reserved (0)
Data blobs are 0x800-aligned.

Usage: nx_rom_extract.py nx1000.Rom [outdir [NAME ...]]   (NAMEs: extract only these entries)
"""
import os, struct, sys

def entries(data):
    count = struct.unpack_from('<I', data, 0)[0]
    for i in range(count):
        o = 0x800 + i * 0x90
        name = data[o:o + 0x80].split(b'\0')[0].decode('latin1')
        off, size = struct.unpack_from('<2I', data, o + 0x80)
        yield i, name, off, size

def main():
    data = open(sys.argv[1], 'rb').read()
    out = sys.argv[2] if len(sys.argv) > 2 else None
    only = set(sys.argv[3:])
    seen = {}
    for i, name, off, size in entries(data):
        if only and name not in only:
            continue
        print(f'{i:3} {off:#010x} {size:10}  {name}')
        if out:
            # the archive has duplicate names (NoSupport.JPG, WonderFile.JPG): keep both
            n = seen.get(name.lower(), 0); seen[name.lower()] = n + 1
            fn = name if n == 0 else f'{os.path.splitext(name)[0]}__{n}{os.path.splitext(name)[1]}'
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, fn), 'wb') as f:
                f.write(data[off:off + size])

if __name__ == '__main__':
    main()

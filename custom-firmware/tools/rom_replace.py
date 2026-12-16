#!/usr/bin/env python3
"""Replace files inside nx1000.Rom (the firmware's resource archive) and write a new .Rom.

Usage: rom_replace.py IN.Rom OUT.Rom NAME=FILE [NAME=FILE ...]
  e.g. rom_replace.py nx1000.Rom custom/nx1000.Rom skin.bin=custom/skin.bin

Names are matched case-insensitively against the archive's directory (first match). Files keep
their order; data is re-laid out exactly like Samsung's packer (each file padded up to the next 2 KB, at least 1 byte). The result must still fit
the FILESYSTEM1 partition (blocks 282-902 of the OneNAND = 621 x 128 KB = 81,395,712 bytes, minus
what build_flash.py's 2 KB-per-file padding adds).
"""
import struct, sys

ALIGN = 0x800
CAPACITY = 621 * 128 * 1024


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    rom = open(src, 'rb').read()
    repl = {}
    for arg in sys.argv[3:]:
        name, _, path = arg.partition('=')
        repl[name.lower()] = open(path, 'rb').read()
    count = struct.unpack_from('<I', rom, 0)[0]
    hdr = bytearray(rom[:0x800 + count * 0x90])
    first = struct.unpack_from('<I', rom, 0x800 + 0x80)[0]      # where data starts in the original
    out = bytearray(hdr) + bytes(rom[len(hdr):first])
    done = set()
    for i in range(count):
        e = 0x800 + i * 0x90
        name = rom[e:e + 0x80].split(b'\0')[0].decode('latin1')
        off, size = struct.unpack_from('<2I', rom, e + 0x80)
        data = rom[off:off + size]
        if name.lower() in repl and name.lower() not in done:
            data = repl[name.lower()]; done.add(name.lower())
            print(f'{name}: {size:,} -> {len(data):,} bytes')
        struct.pack_into('<2I', out, e + 0x80, len(out), len(data))
        out += data
        out += b'\0' * (ALIGN - len(data) % ALIGN)     # Samsung's packer always pads (a whole 2 KB if already aligned)
    del out[struct.unpack_from('<I', out, 0x800 + (count - 1) * 0x90 + 0x80)[0] + len(data):]   # no padding after the last file
    missing = set(repl) - done
    if missing:
        sys.exit(f'not in the archive: {", ".join(sorted(missing))}')
    if len(out) > CAPACITY:
        sys.exit(f'{len(out):,} bytes does not fit the {CAPACITY:,}-byte RomFS partition')
    open(dst, 'wb').write(out)
    print(f'wrote {dst}: {len(rom):,} -> {len(out):,} bytes ({CAPACITY - len(out):,} bytes of partition left)')


if __name__ == '__main__':
    main()

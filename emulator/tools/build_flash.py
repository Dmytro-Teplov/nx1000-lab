#!/usr/bin/env python3
"""Build an emulated OneNAND image for emu_boot.py.

Starts from a folder the firmware formatted itself (XSR control blocks + empty user
file system, made with --call-at 0xc02c7c34:0xc02cc2c4, see emulator/setup.sh) and writes the firmware files
into their read-only XSR partitions. With no bad blocks, a partition's virtual block N is
physical block N, so files go in raw, page after page; spare areas are blank except for
the hardware ECC bytes a real chip writes (spare bytes 8-10 of each sector).

XSR partition table (built by 0xC008C8D4, see research/NOTES.md):
  NBL1        block    0        bootloaders (ONBL1 + ONBL2)
  COPIEDOS    blocks   1-280    main firmware image (nx1000.bin)
  FILESYSTEM1 blocks 281-902    RomFS, laid out the way "romfs write" (0xC0300CDC) does it:
                                  block 281: u32 count at 0, directory (0x90-byte entries)
                                  at 0x800, as in the .Rom header, but each entry gets
                                  +0x88 = start block and +0x8C = start sector (512 B,
                                  absolute on the chip); files from block 282 on, packed
                                  back to back, each padded to a 2 KB page
  FILESYSTEM2-5  903-935        small raw areas (not filled)
  FILESYSTEM  blocks 956-997    read/write user file system (formatted by the firmware)

Usage: build_flash.py BASE_DIR OUT_DIR [--rom nx1000.Rom] [--bin nx1000.bin]
"""
import argparse, os, shutil, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from onenand import PAGE, PAGE_MAIN, PAGES_PER_BLOCK, BLOCK, SECTOR, SECTOR_SPARE, sector_ecc

PARTS = {'COPIEDOS': (1, 280), 'FILESYSTEM1': (281, 622)}


def put(out, first, count, data, name):
    per_block = PAGE_MAIN * PAGES_PER_BLOCK
    need = -(-len(data) // per_block)
    if need > count:
        sys.exit(f'{name}: {len(data):,} bytes need {need} blocks, partition has {count}')
    for b in range(need):
        chunk = data[b * per_block:(b + 1) * per_block]
        blk = bytearray(b'\xff' * BLOCK)
        for p in range(PAGES_PER_BLOCK):
            page = chunk[p * PAGE_MAIN:(p + 1) * PAGE_MAIN]
            if page:
                page = page + b'\xff' * (PAGE_MAIN - len(page))
                blk[p * PAGE:p * PAGE + PAGE_MAIN] = page
                for s in range(4):                      # hardware ECC, as the chip would write it
                    o = p * PAGE + PAGE_MAIN + s * SECTOR_SPARE + 8
                    blk[o:o + 3] = sector_ecc(page[s * SECTOR:(s + 1) * SECTOR])
        with open(os.path.join(out, f'blk_{first + b:04d}.bin'), 'wb') as f:
            f.write(blk)
    print(f'{name}: {len(data):,} bytes -> blocks {first}-{first + need - 1}')


ROMFS_HEADER_BLOCK, ROMFS_FIRST_DATA_BLOCK, ROMFS_LAST_BLOCK = 281, 282, 902
SECTOR, SECTORS_PER_BLOCK = 512, 256


def romfs_image(rom):
    """Turn a .Rom archive into the on-flash RomFS layout (blocks 281 onwards)."""
    count = struct.unpack_from('<I', rom, 0)[0]
    header = bytearray(rom[:0x800 + count * 0x90])
    data = bytearray()
    sector = ROMFS_FIRST_DATA_BLOCK * SECTORS_PER_BLOCK        # absolute sector of the next file
    for i in range(count):
        e = 0x800 + i * 0x90
        off, size = struct.unpack_from('<2I', rom, e + 0x80)
        struct.pack_into('<2I', header, e + 0x88, sector // SECTORS_PER_BLOCK, sector)
        padded = -(-size // PAGE_MAIN) * PAGE_MAIN
        data += rom[off:off + size] + b'\xff' * (padded - size)
        sector += padded // SECTOR
    last = (sector - 1) // SECTORS_PER_BLOCK
    if last > ROMFS_LAST_BLOCK:
        sys.exit(f'RomFS needs blocks up to {last}, partition ends at {ROMFS_LAST_BLOCK}')
    block_bytes = PAGE_MAIN * PAGES_PER_BLOCK
    header += b'\xff' * (block_bytes - len(header))
    return bytes(header) + bytes(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('base'); ap.add_argument('out')
    ap.add_argument('--rom'); ap.add_argument('--bin')
    a = ap.parse_args()
    if os.path.exists(a.out):
        shutil.rmtree(a.out)
    shutil.copytree(a.base, a.out)
    if a.bin:
        put(a.out, *PARTS['COPIEDOS'], open(a.bin, 'rb').read(), 'COPIEDOS')
    if a.rom:
        put(a.out, *PARTS['FILESYSTEM1'], romfs_image(open(a.rom, 'rb').read()), 'FILESYSTEM1 (RomFS)')


if __name__ == '__main__':
    main()

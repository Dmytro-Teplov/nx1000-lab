#!/usr/bin/env python3
"""Create a FAT32 SD card image for the emulator (emu_boot.py --sd).

Layout like a freshly formatted SDHC card: MBR with one FAT32 (LBA, type 0x0C) partition
starting at sector 8192, 32 KB clusters, two FATs. Files given on the command line are
copied into the root directory (8.3 names, stored in contiguous clusters). The image is a
sparse file, so a 4 GB card takes only a few MB of disk.

Usage: make_sdcard.py OUT.img [--size 4G] [--label NX1000] [FILE[=NAME.EXT] ...]
"""
import argparse, math, os, struct, time

SECTOR = 512


def short_name(name):
    base, _, ext = name.upper().rpartition('.') if '.' in name else (name.upper(), '', '')
    base, ext = base.replace(' ', '')[:8], ext[:3]
    return (base.ljust(8) + ext.ljust(3)).encode('ascii')


def dos_datetime(t):
    lt = time.localtime(t)
    date = ((lt.tm_year - 1980) << 9) | (lt.tm_mon << 5) | lt.tm_mday
    tim = (lt.tm_hour << 11) | (lt.tm_min << 5) | (lt.tm_sec // 2)
    return tim, date


def make(path, size, label, files):
    total = size // SECTOR
    start = 8192
    part = total - start
    spc = 64                                              # 32 KB clusters
    reserved = 32
    fatsz = 1
    while True:                                           # FAT size that fits the clusters
        clusters = (part - reserved - 2 * fatsz) // spc
        need = math.ceil((clusters + 2) * 4 / SECTOR)
        if need <= fatsz:
            break
        fatsz = need
    data_start = start + reserved + 2 * fatsz             # absolute LBA of cluster 2

    with open(path, 'wb') as f:
        f.truncate(size)

        def put(lba, data):
            f.seek(lba * SECTOR); f.write(data)

        # MBR
        mbr = bytearray(SECTOR)
        entry = struct.pack('<B3sB3sII', 0x00, b'\xfe\xff\xff', 0x0C, b'\xfe\xff\xff', start, part)
        mbr[446:462] = entry
        mbr[510:512] = b'\x55\xaa'
        put(0, mbr)

        # boot sector (BPB)
        bs = bytearray(SECTOR)
        bs[0:3] = b'\xEB\x58\x90'
        bs[3:11] = b'MSWIN4.1'
        struct.pack_into('<HBHBHHBHHHII', bs, 11, SECTOR, spc, reserved, 2, 0, 0, 0xF8, 0, 63, 255, start, part)
        struct.pack_into('<IHHIHH', bs, 36, fatsz, 0, 0, 2, 1, 6)
        bs[64] = 0x80; bs[66] = 0x29
        struct.pack_into('<I', bs, 67, 0x4E583130)            # volume serial "NX10"
        bs[71:82] = label.upper().encode('ascii')[:11].ljust(11)
        bs[82:90] = b'FAT32   '
        bs[510:512] = b'\x55\xaa'
        put(start, bs)
        put(start + 6, bs)                                    # backup boot sector

        # files: contiguous cluster runs after the root directory (cluster 2)
        fat = {0: 0x0FFFFFF8, 1: 0x0FFFFFFF, 2: 0x0FFFFFFF}
        root = bytearray()
        root += label.upper().encode('ascii')[:11].ljust(11) + b'\x08' + bytes(20)  # volume label entry
        nxt = 3
        cluster_bytes = spc * SECTOR
        for src, name in files:
            data = open(src, 'rb').read()
            n = max(1, math.ceil(len(data) / cluster_bytes)) if data else 0
            first = nxt if n else 0
            for i in range(n):
                fat[nxt + i] = (nxt + i + 1) if i < n - 1 else 0x0FFFFFFF
            if n:
                put(data_start + (first - 2) * spc, data)
            nxt += n
            tim, date = dos_datetime(os.path.getmtime(src))
            root += short_name(name) + struct.pack('<BBBHHHHHHHI', 0x20, 0, 0, tim, date, date,
                                                    first >> 16, tim, date, first & 0xFFFF, len(data))
            print(f'  {name:14} {len(data):>12,} bytes  clusters {first}-{first + n - 1}')
        put(data_start, bytes(root))

        # FATs
        fat_bytes = bytearray(fatsz * SECTOR)
        for c, v in fat.items():
            struct.pack_into('<I', fat_bytes, c * 4, v)
        put(start + reserved, fat_bytes)
        put(start + reserved + fatsz, fat_bytes)

        # FSInfo
        fsi = bytearray(SECTOR)
        struct.pack_into('<I', fsi, 0, 0x41615252)
        struct.pack_into('<III', fsi, 484, 0x61417272, clusters - (nxt - 2), nxt)
        fsi[510:512] = b'\x55\xaa'
        put(start + 1, fsi)
        put(start + 7, fsi)

    print(f'{path}: {size >> 20} MB, FAT32, {clusters:,} clusters of 32 KB, data at LBA {data_start}')


def parse_size(s):
    mult = {'K': 1 << 10, 'M': 1 << 20, 'G': 1 << 30}
    return int(float(s[:-1]) * mult[s[-1].upper()]) if s[-1].upper() in mult else int(s)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--size', default='4G', type=parse_size)
    ap.add_argument('--label', default='NX1000')
    ap.add_argument('files', nargs='*', help='FILE or FILE=NAME.EXT to copy into the root directory')
    a = ap.parse_args()
    files = [(f.split('=', 1)[0], f.split('=', 1)[1] if '=' in f else os.path.basename(f)) for f in a.files]
    make(a.out, a.size, a.label, files)

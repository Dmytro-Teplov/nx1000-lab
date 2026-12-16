#!/usr/bin/env python3
"""List the files on a FAT32 SD card image (as made by make_sdcard.py or written by the firmware).
Usage: ls_sdcard.py card.img [--extract DIR]"""
import argparse, os, struct

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('img'); ap.add_argument('--extract')
    a = ap.parse_args()
    f = open(a.img, 'rb')
    rd = lambda lba, n=1: (f.seek(lba * 512), f.read(n * 512))[1]
    mbr = rd(0)
    start = struct.unpack_from('<I', mbr, 454)[0]
    bs = rd(start)
    spc, reserved, nfats = bs[13], struct.unpack_from('<H', bs, 14)[0], bs[16]
    fatsz, root = struct.unpack_from('<I', bs, 36)[0], struct.unpack_from('<I', bs, 44)[0]
    fat = rd(start + reserved, fatsz)
    data = start + reserved + nfats * fatsz
    def chain(c):
        while 2 <= c < 0x0FFFFFF8:
            yield c
            c = struct.unpack_from('<I', fat, c * 4)[0] & 0x0FFFFFFF
    def read_chain(c):
        return b''.join(rd(data + (x - 2) * spc, spc) for x in chain(c))
    def walk(c, path):
        d = read_chain(c)
        lfn = ''
        for i in range(0, len(d), 32):
            e = d[i:i + 32]
            if e[0] == 0: break
            if e[0] == 0xE5: lfn = ''; continue
            if e[11] == 0x0F:
                part = (e[1:11] + e[14:26] + e[28:32]).decode('utf-16le', 'ignore').split('\0')[0]
                lfn = part + lfn; continue
            name = lfn or (e[0:8].decode('latin1').rstrip() + ('.' + e[8:11].decode('latin1').rstrip() if e[8:11].strip() else ''))
            lfn = ''
            if e[11] & 0x08 or name in ('.', '..'): continue
            clus = (struct.unpack_from('<H', e, 20)[0] << 16) | struct.unpack_from('<H', e, 26)[0]
            size = struct.unpack_from('<I', e, 28)[0]
            p = f'{path}/{name}'
            if e[11] & 0x10:
                print(f'{p}/'); walk(clus, p)
            else:
                print(f'{p}  {size:,} bytes')
                if a.extract:
                    out = os.path.join(a.extract, p.lstrip('/')); os.makedirs(os.path.dirname(out), exist_ok=True)
                    open(out, 'wb').write(read_chain(clus)[:size])
    walk(root, '')

if __name__ == '__main__':
    main()

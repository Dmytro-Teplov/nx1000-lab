#!/usr/bin/env python3
"""Build a custom NX1000 firmware image from the stock nx1000.bin.

Usage:
  patch_fw.py BASE.bin OUT.bin [--version 01.16] [--patches FILE] [--force]

--version   replaces the user version string everywhere it appears (5 copies in 1.15: the header
            one the updater compares in "Body Upgrade? A > B", the one Device Information shows, ...)
--patches   text file, one patch per line:
                ADDRESS  EXPECTED_HEX  NEW_HEX   # comment
            ADDRESS is a virtual address (0xC0xxxxxx, image loads at 0xC0004000) or a file
            offset. EXPECTED_HEX must match the bytes currently there, so a patch written for
            one build cannot be applied to the wrong place. Use EXPECTED_HEX '*' to skip the check.

Prints what changed and the SHA-1 of the result. The input file is never modified.
"""
import argparse, hashlib, struct, sys

BASE = 0xC0004000


def to_offset(addr, size):
    off = addr - BASE if addr >= BASE else addr
    if not 0 <= off < size:
        sys.exit(f'address {addr:#x} is outside the image')
    return off


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('base'); ap.add_argument('out')
    ap.add_argument('--version', help='new user version string, e.g. 01.16 (5 characters)')
    ap.add_argument('--patches', help='patch list file')
    ap.add_argument('--force', action='store_true', help='apply even if expected bytes differ')
    a = ap.parse_args()

    img = bytearray(open(a.base, 'rb').read())
    print(f'base {a.base}: {len(img):,} bytes, sha1 {hashlib.sha1(img).hexdigest()}')

    if a.version:
        # The stock image holds the version string in 5 places (header word 0, the UI,
        # CVersionInformation, USB/PTP device info, ...). Change every NUL-delimited copy.
        off = struct.unpack_from('<I', img, 0)[0] - BASE
        old = bytes(img[off:off + 16]).split(b'\0')[0]
        new = a.version.encode('ascii')
        if len(new) != len(old):
            sys.exit(f'version must be {len(old)} characters like {old.decode()!r}')
        pos, n = 0, 0
        while (pos := img.find(b'\0' + old + b'\0', pos)) >= 0:
            img[pos + 1:pos + 1 + len(new)] = new
            print(f'version {old.decode()} -> {a.version} at {BASE + pos + 1:#x}')
            pos += 1; n += 1
        print(f'{n} version strings changed')

    if a.patches:
        for n, line in enumerate(open(a.patches), 1):
            line = line.split('#', 1)[0].strip()
            if not line:
                continue
            addr, expected, new = line.split()
            addr = int(addr, 0)
            new = bytes.fromhex(new)
            off = to_offset(addr, len(img))
            cur = bytes(img[off:off + len(new)])
            if expected != '*' and cur != bytes.fromhex(expected):
                msg = f'line {n}: at {addr:#x} expected {expected} but found {cur.hex()}'
                if not a.force:
                    sys.exit(msg + ' (wrong build? use --force to override)')
                print('WARNING ' + msg)
            img[off:off + len(new)] = new
            print(f'patch {addr:#010x}: {cur.hex()} -> {new.hex()}')

    open(a.out, 'wb').write(img)
    print(f'wrote {a.out}, sha1 {hashlib.sha1(img).hexdigest()}')


if __name__ == '__main__':
    main()

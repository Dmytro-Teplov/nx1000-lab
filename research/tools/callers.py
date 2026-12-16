#!/usr/bin/env python3
"""Find BL/B instructions that target an address in nx1000.bin. Usage: callers.py IMAGE TARGET [TARGET...]"""
import sys, struct
BASE = 0xC0004000
d = open(sys.argv[1], 'rb').read()
targets = {int(t, 0) for t in sys.argv[2:]}
words = struct.unpack_from('<%dI' % (0xdd0000 // 4), d)
for i, w in enumerate(words):
    if (w >> 25) & 7 == 5 and (w >> 28) != 0xF:          # B / BL
        off = (w & 0xFFFFFF) << 2
        if off & 0x2000000: off -= 1 << 26
        t = BASE + 4 * i + 8 + off
        if t in targets:
            print(f'{BASE + 4 * i:#010x}: {"bl" if w & 0x1000000 else "b "} {t:#010x}')

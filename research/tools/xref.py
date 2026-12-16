#!/usr/bin/env python3
"""Find code that loads a 32-bit constant (via a literal pool) in nx1000.bin.
Usage: xref.py IMAGE VALUE [VALUE...]   (values may be addresses or plain constants)"""
import sys, struct
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
BASE = 0xC0004000
d = open(sys.argv[1], 'rb').read()
code_end = int(__import__("os").environ.get("CODE_END", "0xdd0000"), 0)   # override with CODE_END=0x1d20000 for the whole image
want = {int(v, 0) for v in sys.argv[2:]}
words = struct.unpack_from('<%dI' % (code_end // 4), d)
pools = {BASE + 4 * i: w for i, w in enumerate(words) if w in want}
cs = Cs(CS_ARCH_ARM, CS_MODE_ARM); cs.skipdata = True
for lit, val in sorted(pools.items()):
    # ARM ldr literal reach is +-4 KB
    lo = max(lit - 4096, BASE)
    for i in cs.disasm(d[lo - BASE:lit - BASE], lo):
        if i.mnemonic.startswith('ldr') and '[pc, #' in i.op_str:
            if i.address + 8 + int(i.op_str.split('#')[1].rstrip(']'), 0) == lit:
                print(f'{i.address:#010x}: {i.mnemonic} {i.op_str:24} ; ={val:#010x}')

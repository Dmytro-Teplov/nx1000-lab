#!/usr/bin/env python3
"""Disassemble nx1000.bin at a virtual address. Usage: disasm.py IMAGE START_VA [COUNT]"""
import sys, struct
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
BASE = 0xC0004000
d = open(sys.argv[1], 'rb').read()
va = int(sys.argv[2], 0); n = int(sys.argv[3]) if len(sys.argv) > 3 else 40
cs = Cs(CS_ARCH_ARM, CS_MODE_ARM); cs.skipdata = True
off = va - BASE
for i in cs.disasm(d[off:off + n * 4], va):
    extra = ''
    if i.mnemonic.startswith('ldr') and '[pc, #' in i.op_str:   # resolve literal pool loads
        imm = int(i.op_str.split('#')[1].rstrip(']'), 0)
        lit = struct.unpack_from('<I', d, i.address + 8 + imm - BASE)[0]
        extra = f'    ; ={lit:#010x}'
    print(f'{i.address:#010x}: {i.mnemonic:8} {i.op_str}{extra}')

#!/usr/bin/env python3
"""Trace every BL made inside one function during a run, with arguments and results.

Usage: calltrace.py IMAGE FUNC_START FUNC_END [--flash DIR] [--sd IMG] [--blocks N] [--after N] [--times N]
Prints each call (r0-r3) and what it returned (r0), for the first --times entries of the function.
"""
import argparse, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'emulator', 'tools'))
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
import emu_boot as E

ap = argparse.ArgumentParser()
ap.add_argument('image'); ap.add_argument('start', type=lambda x: int(x, 0)); ap.add_argument('end', type=lambda x: int(x, 0))
ap.add_argument('--flash'); ap.add_argument('--sd'); ap.add_argument('--blocks', type=int, default=20_000_000)
ap.add_argument('--after', type=int, default=0); ap.add_argument('--times', type=int, default=1)
ap.add_argument('--key', action='append', help='as in emu_boot.py')
a = ap.parse_args()
d = open(a.image, 'rb').read()
cs = Cs(CS_ARCH_ARM, CS_MODE_ARM); cs.skipdata = True
calls = {i.address: int(i.op_str.lstrip('#'), 16)
         for i in cs.disasm(d[a.start - E.BASE:a.end - E.BASE], a.start) if i.mnemonic == 'bl'}

class Args:  # noqa
    tick = 20000; timer_irq = 1; log = os.devnull; console = None; input = None; interactive = False
    max_exceptions = 50; poll_limit = 5000; onenand_id = 0x30; call_at = None; screenshot = None; sd_size = 4 << 30; key = None; shot = None; scratch = True
Args.flash, Args.sd, Args.blocks, Args.key = a.flash, a.sd, a.blocks, a.key
b = E.Boot(d, Args)
b.emit = lambda ch: None
state = {'n': 0, 'on': False}
reg = lambda uc, n: uc.reg_read(getattr(E.ARMC, f'UC_ARM_REG_R{n}'))
def enter(uc, addr, size, _):
    if b.icount >= a.after and state['n'] < a.times:
        state['n'] += 1; state['on'] = True
        print(f'blk#{b.icount} enter {a.start:#x}({reg(uc,0):#x}, {reg(uc,1):#x}, {reg(uc,2):#x}, {reg(uc,3):#x})')
def site(uc, addr, size, _):
    if state['on']:
        print(f'   {addr:#x}: bl {calls[addr]:#x}({reg(uc,0):#x}, {reg(uc,1):#x}, {reg(uc,2):#x}, {reg(uc,3):#x})', end='')
def after(uc, addr, size, _):
    if state['on']:
        print(f'  -> {reg(uc,0):#x}')
b.uc.hook_add(E.UC_HOOK_CODE, enter, begin=a.start, end=a.start)
for s in calls:
    b.uc.hook_add(E.UC_HOOK_CODE, site, begin=s, end=s)
    b.uc.hook_add(E.UC_HOOK_CODE, after, begin=s + 4, end=s + 4)
b.run()

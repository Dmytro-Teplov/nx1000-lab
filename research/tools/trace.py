#!/usr/bin/env python3
"""Run the emulator and print registers whenever execution reaches given addresses.

Usage: trace.py IMAGE --flash DIR --blocks N ADDR[:label] [ADDR[:label] ...]
Each hit prints the block count, label, r0-r3, sp and lr (first --max hits per address).
"""
import argparse, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'emulator', 'tools'))
import emu_boot as E

ap = argparse.ArgumentParser()
ap.add_argument('image'); ap.add_argument('points', nargs='+')
ap.add_argument('--flash'); ap.add_argument('--blocks', type=int, default=4_000_000)
ap.add_argument('--max', type=int, default=5)
ap.add_argument('--console', action='store_true', help='also print the UART console')
ap.add_argument('--call-at', action='append', help='as in emu_boot.py')
ap.add_argument('--sd', help='SD card image, as in emu_boot.py')
a = ap.parse_args()

class Args:
    tick = 20000; timer_irq = 1; log = os.devnull; console = None; input = None
    interactive = False; max_exceptions = 50; poll_limit = 5000; onenand_id = 0x30; screenshot = None; sd_size = 4 << 30; key = None; shot = None
Args.flash, Args.blocks, Args.call_at, Args.sd = a.flash, a.blocks, a.call_at, a.sd
b = E.Boot(open(a.image, 'rb').read(), Args)
if not a.console:
    b.emit = lambda ch: None
hits = {}
def hook(uc, addr, size, label):
    hits[addr] = hits.get(addr, 0) + 1
    if hits[addr] <= a.max:
        r = lambda n: uc.reg_read(getattr(E.ARMC, 'UC_ARM_REG_' + n))
        print(f'blk#{b.icount:<10} {label:28} r0={r("R0"):#010x} r1={r("R1"):#010x} r2={r("R2"):#010x} '
              f'r3={r("R3"):#010x} sp={r("SP"):#010x} lr={r("LR"):#010x}', flush=True)
for p in a.points:
    addr, _, label = p.partition(':')
    addr = int(addr, 0)
    b.uc.hook_add(E.UC_HOOK_CODE, hook, label or hex(addr), begin=addr, end=addr)
b.run()
print({hex(k): v for k, v in hits.items()})

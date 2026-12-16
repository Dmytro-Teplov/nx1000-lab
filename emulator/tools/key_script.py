#!/usr/bin/env python3
"""Run the emulator with a sequence of button presses and screenshots.

Usage: key_script.py OUTDIR "MENU RIGHT RIGHT RIGHT shot DOWN shot ..." [--start 30M] [--gap 8M] [--image FW.bin] [emu_boot options]
Each word is a key name (see buttons.py) or 'shot'. Keys are pressed every --gap blocks
(held 2M blocks = 0.1 s); 'shot' saves OUTDIR/NN.png at that point in the sequence.
"""
import os, subprocess, sys

def blocks(s):
    return int(float(s[:-1]) * 1e6) if s[-1] in 'Mm' else int(s)

out, seq = sys.argv[1], sys.argv[2].split()
rest = sys.argv[3:]
start, gap = 30_000_000, 8_000_000
if '--start' in rest:
    i = rest.index('--start'); start = blocks(rest[i + 1]); del rest[i:i + 2]
if '--gap' in rest:
    i = rest.index('--gap'); gap = blocks(rest[i + 1]); del rest[i:i + 2]
EMU = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
image = os.path.join(os.path.dirname(EMU), 'original-firmware', 'nx1000.bin')
if '--image' in rest:
    i = rest.index('--image'); image = rest[i + 1]; del rest[i:i + 2]
os.makedirs(out, exist_ok=True)
t, args, n = start, [], 0
for word in seq:
    if word == 'shot':
        args += ['--shot', f'{t}:{out}/{n:02d}.png']; n += 1
    else:
        args += ['--key', f'{t}:{word}:2000000']
        t += gap
end = t + 1
cmd = [sys.executable, os.path.join(os.path.dirname(__file__), 'emu_boot.py'), image,
       '--flash', os.path.join(EMU, 'data', 'flash_stock'), '--sd', os.path.join(EMU, 'data', 'sd.img'), '--scratch', '--blocks', str(end),
       '--log', f'{out}/report.txt'] + args + rest
print(' '.join(cmd))
subprocess.run(cmd)

"""which_images.py KEYS... : boot, press keys, list skin images drawn after the last key (by watching
reads of skin.bin's image offset table in RAM)."""
import os, sys, struct, json
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.join(HERE, '..', '..')
sys.path.insert(0, os.path.join(REPO, 'emulator', 'tools'))
import emu_boot as E
from unicorn import UC_HOOK_MEM_READ
import os
COUNT = int(os.environ.get('SKIN_COUNT', '2641'))     # 2641 = skin.bin, 1209 = network_skin.bin
DIAL = os.environ.get('DIAL', 'P')
keys = sys.argv[1:]
args = [os.path.join(REPO, 'original-firmware', 'nx1000.bin'), '--flash', os.environ.get('FLASH', os.path.join(REPO, 'emulator', 'data', 'flash_stock')),
        '--sd', os.path.join(REPO, 'emulator', 'data', 'sd.img'), '--scratch',
        '--log', '/dev/null', '--dial', f'0:{DIAL}']
t = 30_000_000
for k in keys:
    args += ['--key', f'{t}:{k}:2000000']; t += 8_000_000
mark = int(os.environ.get('MARK', t - 8_000_000))
if os.environ.get('DIAL2'):
    args += ['--dial', os.environ['DIAL2']]
args += ['--blocks', str(int(os.environ.get('END', t + 4_000_000))), '--screenshot', os.environ.get('SHOT', os.path.join(HERE, '..', 'work', 'which.png'))]
a = E.make_parser().parse_args(args)
b = E.Boot(open(a.image, 'rb').read(), a)
sig = bytes.fromhex('2400000013000000020000002400000000') [:16]
state = {'base': None}
used = {}
def find_skin():
    # RAM is 0x40000000.. in physical? scan mapped RAM for the skin header
    ram = bytes(b.uc.mem_read(E.RAM_START, E.RAM_SIZE))
    i = ram.find(sig)
    while i >= 0:
        if struct.unpack_from('<I', ram, i + 0x50)[0] == COUNT:
            return E.RAM_START + i
        i = ram.find(sig, i + 4)
def hook(uc, access, addr, size, value, _):
    if b.icount >= mark:
        used[(addr - state['tbl']) // 4] = used.get((addr - state['tbl']) // 4, 0) + 1
orig_periodic = b.periodic
def per():
    if state['base'] is None and b.icount >= 25_000_000:
        base = find_skin()
        if base:
            state['base'] = base; state['tbl'] = base + 0x54
            b.uc.hook_add(UC_HOOK_MEM_READ, hook, begin=base + 0x54, end=base + 0x54 + COUNT * 4 - 1)
b.periodic = per
b.run()
print('skin.bin in RAM at', hex(state['base'] or 0))
print(json.dumps(sorted(used)))

"""Samsung OneNAND model for the NX1000 emulator (emu_boot.py).

The firmware's ONLD driver sees the chip at virtual 0x10000000, which the MMU maps to
physical 0x00000000. Unicorn works in physical addresses, so this model lives at 0x0.

Window layout (byte offsets, standard OneNAND):
  0x00000-0x003FF  BootRAM main  (buffer sectors 0-1)
  0x00400-0x00BFF  DataRAM0 main (buffer sectors 8-11)
  0x00C00-0x013FF  DataRAM1 main (buffer sectors 12-15)
  0x10000-0x1001F  BootRAM spare (16 bytes per sector)
  0x10020-0x1009F  DataRAM spare
  0x1E000-0x1FFFF  registers (register number 0xFnnn at 0x1E000 + 2 * (n))
The buffers are ordinary emulator memory, so the firmware reads them at full speed. Only
the register page is hooked.

Hardware ECC: when a page is programmed with ECC on (SYS_CFG1 bit 8 clear), a real chip
writes an ECC code for each 512-byte sector into spare bytes 8-10. XSR's STL relies on
it: its unit classifier (0xC006FB04) reads those 3 bytes as 12 bit pairs and treats a
header whose pairs are not complementary (e.g. erased 0xFF) as never written. Only the
hardware checks the code itself, and this model always reports "no ECC error", so the
model stores a 12-bit Hamming parity with each bit next to its complement (see sector_ecc).

Flash storage: 2112-byte pages (2048 main + 64 spare), 64 pages per 128 KB block. Blocks
that were never written read as erased (0xFF). With a storage folder, each written block
is kept as blk_NNNN.bin (64 x 2112 bytes) and saved when the emulator stops.
"""
import collections, os

# parity of every byte value
_PARITY = bytes(bin(i).count('1') & 1 for i in range(256))


def sector_ecc(data):
    """3 ECC bytes for a 512-byte sector: 12 parity bits (9 over the byte address bits,
    3 over the bit position), each stored as the pair (p, not p), packed LSB first and
    inverted, so every pair is complementary."""
    bits = []
    for k in range(9):                                   # byte-address parities
        p = 0
        for i in range(len(data)):
            if i >> k & 1:
                p ^= _PARITY[data[i]]
        bits.append(p)
    col = 0
    for b in data:
        col ^= b                                         # column parity of all bytes
    for k in range(3):                                   # bit-position parities
        p = 0
        for bit in range(8):
            if bit >> k & 1:
                p ^= col >> bit & 1
        bits.append(p)
    v = 0
    for i, p in enumerate(bits):
        v |= (p | ((p ^ 1) << 1)) << (2 * i)
    return (~v & 0xFFFFFF).to_bytes(3, 'little')

PAGE_MAIN, PAGE_SPARE, PAGES_PER_BLOCK = 2048, 64, 64
PAGE = PAGE_MAIN + PAGE_SPARE
BLOCK = PAGE * PAGES_PER_BLOCK
SECTOR, SECTOR_SPARE = 512, 16
REGS = 0x1E000
WINDOW = 0x20000

# register byte offsets inside the window
MANUF_ID, DEVICE_ID, VERSION_ID = 0x1E000, 0x1E002, 0x1E004
DATA_BUF_SIZE, BOOT_BUF_SIZE, NUM_BUFS, TECHNOLOGY = 0x1E006, 0x1E008, 0x1E00A, 0x1E00C
START_ADDR1, START_ADDR2, START_ADDR3, START_ADDR4, START_ADDR8 = 0x1E200, 0x1E202, 0x1E204, 0x1E206, 0x1E20E
START_BUFFER, COMMAND, SYS_CFG1, SYS_CFG2 = 0x1E400, 0x1E440, 0x1E442, 0x1E444
CTRL_STATUS, INTERRUPT, START_BLOCK, WP_STATUS = 0x1E480, 0x1E482, 0x1E498, 0x1E49C
ECC_STATUS = 0x1FE00

# CTRL_STATUS bits
ST_LOCK, ST_ERROR = 1 << 14, 1 << 10
# INTERRUPT bits
INT_MASTER, INT_READ, INT_WRITE, INT_ERASE, INT_RESET = 0x8000, 0x80, 0x40, 0x20, 0x10
# WP_STATUS values
WP_UNLOCKED, WP_LOCKED, WP_TIGHT = 0x4, 0x2, 0x1

CMD_NAMES = {0x00: 'load', 0x13: 'load-spare', 0x80: 'program', 0x1A: 'program-spare',
             0x1B: 'copy-back', 0x94: 'erase', 0x95: 'multi-erase', 0x71: 'erase-verify',
             0xB0: 'erase-suspend', 0x30: 'erase-resume', 0x0E: 'cache-read', 0x0C: 'cache-read-end',
             0x23: 'unlock', 0x27: 'unlock-all', 0x2A: 'lock', 0x2C: 'lock-tight',
             0xF0: 'reset-core', 0xF3: 'reset', 0x65: 'otp'}


def buf_main(bsa):
    """Byte offset of buffer sector BSA (0-1 BootRAM, 8-15 DataRAM) in the main area."""
    return bsa * SECTOR if bsa < 2 else 0x400 + (bsa - 8) * SECTOR


def buf_spare(bsa):
    return 0x10000 + bsa * SECTOR_SPARE if bsa < 2 else 0x10020 + (bsa - 8) * SECTOR_SPARE


class OneNand:
    def __init__(self, uc, device_id=0x50, blocks=4096, folder=None, version=0x0031):
        self.uc, self.device_id, self.nblocks, self.version = uc, device_id, blocks, version
        self.folder = folder
        self.store = {}                       # block -> bytearray(BLOCK); missing = erased
        self.dirty = set()
        if folder:
            os.makedirs(folder, exist_ok=True)
            for fn in os.listdir(folder):
                if fn.startswith('blk_') and fn.endswith('.bin'):
                    data = open(os.path.join(folder, fn), 'rb').read()
                    if len(data) == BLOCK:
                        self.store[int(fn[4:8])] = bytearray(data)
        self.regs = collections.defaultdict(int)
        self.unlocked = set()                 # blocks unlocked since reset
        self.tight = False
        self.cache = None                     # cache read in progress: pending (block, page, DataRAM BSA)
        self.stats = collections.Counter()    # (op, block) -> count
        self.oplog = []                       # first operations, for the report
        self.errors = []
        uc.mem_map(0, WINDOW)
        self.reset(cold=True)

    # --- storage -----------------------------------------------------------
    def page(self, block, page):
        """Return (bytes view, offset) of a page; reads of unwritten blocks give 0xFF."""
        b = self.store.get(block)
        if b is None:
            return None, page * PAGE
        return b, page * PAGE

    def read_page(self, block, page):
        b, off = self.page(block, page)
        return bytes(b[off:off + PAGE]) if b is not None else b'\xff' * PAGE

    def write_page(self, block, page, data, at=0):
        """NAND program: bits can only go from 1 to 0."""
        b = self.store.get(block)
        if b is None:
            b = self.store[block] = bytearray(b'\xff' * BLOCK)
        off = page * PAGE + at
        b[off:off + len(data)] = bytes(x & y for x, y in zip(b[off:off + len(data)], data))
        self.dirty.add(block)

    def erase(self, block):
        if block in self.store:
            del self.store[block]
        self.dirty.add(block)

    def save(self):
        if not self.folder:
            return
        for blk in self.dirty:
            fn = os.path.join(self.folder, f'blk_{blk:04d}.bin')
            if blk in self.store:
                open(fn, 'wb').write(self.store[blk])
            elif os.path.exists(fn):
                os.remove(fn)
        self.dirty.clear()

    # --- registers ---------------------------------------------------------
    def reset(self, cold=False, core_only=False):
        """cold/hot reset (0xF3) locks every block; a NAND-core reset (0xF0) keeps lock state."""
        self.regs.update({CTRL_STATUS: 0, INTERRUPT: INT_MASTER | INT_RESET, ECC_STATUS: 0})
        if core_only:
            return
        self.regs.update({SYS_CFG1: 0x40C0, START_BUFFER: 0})
        self.unlocked.clear()
        self.tight = False
        if cold:
            # power-on: block 0 page 0 sectors 0-1 are copied into BootRAM
            data = self.read_page(0, 0)
            self.uc.mem_write(0, data[:2 * SECTOR])
            self.uc.mem_write(0x10000, data[PAGE_MAIN:PAGE_MAIN + 2 * SECTOR_SPARE])

    def read(self, off):
        fixed = {MANUF_ID: 0x00EC, DEVICE_ID: self.device_id, VERSION_ID: self.version,
                 DATA_BUF_SIZE: 0x0800, BOOT_BUF_SIZE: 0x0200, NUM_BUFS: 0x0201, TECHNOLOGY: 0}
        if off in fixed:
            return fixed[off]
        if off == WP_STATUS:
            blk = self.regs[START_BLOCK] & 0xFFFF
            return WP_TIGHT if self.tight else (WP_UNLOCKED if blk in self.unlocked else WP_LOCKED)
        return self.regs[off]

    def write(self, off, v):
        v &= 0xFFFF
        if off == COMMAND:
            self.command(v)
        else:
            self.regs[off] = v
            if off == START_ADDR8 and self.cache is not None:
                self.regs[INTERRUPT] = INT_MASTER | INT_READ      # prefetch "done" at once

    # --- commands ----------------------------------------------------------
    def addr(self):
        a1, a8 = self.regs[START_ADDR1], self.regs[START_ADDR8]
        return a1 & 0x0FFF, (a8 >> 2) & 0x3F, a8 & 3

    def sectors(self):
        sb = self.regs[START_BUFFER]
        bsa, bsc = (sb >> 8) & 0xF, sb & 3
        return bsa, bsc or 4

    def done(self, intbit, error=False, lock=False):
        self.regs[CTRL_STATUS] = (ST_ERROR if error else 0) | (ST_LOCK if lock else 0)
        self.regs[INTERRUPT] = INT_MASTER | intbit

    clock = staticmethod(lambda: 0)          # set by the emulator to its block counter

    def note(self, name, blk, pg=None, extra=''):
        self.stats[(name, blk)] += 1
        if len(self.oplog) < 2000:
            self.oplog.append(f'blk#{self.clock():<10} {name:14} block {blk:4} page '
                              f'{pg if pg is not None else "-":>2} {extra}')

    def load_page(self, blk, pg, bsa, sec=0, cnt=4, spare_only=False):
        data = self.read_page(blk, pg)
        for i in range(cnt):
            s, b = (sec + i) & 3, bsa + i
            if not spare_only:
                self.uc.mem_write(buf_main(b), data[s * SECTOR:(s + 1) * SECTOR])
            sp = PAGE_MAIN + s * SECTOR_SPARE
            self.uc.mem_write(buf_spare(b), data[sp:sp + SECTOR_SPARE])

    def writable(self, blk):
        return blk in self.unlocked and not self.tight

    def command(self, cmd):
        uc = self.uc
        blk, pg, sec = self.addr()
        bsa, cnt = self.sectors()
        name = CMD_NAMES.get(cmd, f'cmd {cmd:#04x}')
        if blk >= self.nblocks and cmd in (0x00, 0x13, 0x80, 0x1A, 0x94, 0x1B):
            self.errors.append(f'{name} past end of flash: block {blk}')
            return self.done(INT_READ, error=True)

        if cmd in (0x00, 0x13):                                  # load page (or spare) into buffer RAM
            self.load_page(blk, pg, bsa, sec, cnt, spare_only=cmd == 0x13)
            self.note(name, blk, pg)
            self.done(INT_READ)
        elif cmd in (0x80, 0x1A):                                # program buffer RAM into page
            if not self.writable(blk):
                self.note(name + '(LOCKED)', blk, pg)
                return self.done(INT_WRITE, error=True, lock=True)
            ecc_on = not self.regs[SYS_CFG1] & 0x100
            for i in range(cnt):
                s, b = (sec + i) & 3, bsa + i
                spare = bytearray(uc.mem_read(buf_spare(b), SECTOR_SPARE))
                if cmd == 0x80:
                    main = bytes(uc.mem_read(buf_main(b), SECTOR))
                    self.write_page(blk, pg, main, s * SECTOR)
                    if ecc_on:
                        spare[8:11] = sector_ecc(main)
                self.write_page(blk, pg, bytes(spare), PAGE_MAIN + s * SECTOR_SPARE)
            self.note(name, blk, pg)
            self.done(INT_WRITE)
        elif cmd == 0x1B:                                        # copy-back to START_ADDR3/4
            dblk = self.regs[START_ADDR3] & 0x0FFF
            dpg = (self.regs[START_ADDR4] >> 2) & 0x3F
            if not self.writable(dblk):
                return self.done(INT_WRITE, error=True, lock=True)
            self.write_page(dblk, dpg, self.read_page(blk, pg))
            self.note(name, blk, pg, f'-> {dblk}/{dpg}')
            self.done(INT_WRITE)
        elif cmd in (0x94, 0x95):                                # erase (multi-erase: erase now)
            if not self.writable(blk):
                self.note(name + '(LOCKED)', blk)
                return self.done(INT_ERASE, error=True, lock=True)
            self.erase(blk)
            self.note(name, blk)
            self.done(INT_ERASE)
        elif cmd == 0x0E:
            # Cache read, as the ONLD driver (0xC0075F98-0xC0076920) runs it:
            #   first 0x0E: START_ADDR3/4 = first page -> DataRAM named by START_BUFFER,
            #               START_ADDR1/8 = page to prefetch into the other DataRAM;
            #   next 0x0E:  the pending prefetch lands, START_ADDR1/8 becomes the new one;
            #   0x0C:       the last prefetch lands and the sequence ends.
            # Status stays busy+loading (0xA000) in between.
            if self.cache is None:
                dram = bsa if bsa >= 8 else 8
                fblk, fpg = self.regs[START_ADDR3] & 0x0FFF, (self.regs[START_ADDR4] >> 2) & 0x3F
                self.load_page(fblk, fpg, dram)
                self.note('cache-first', fblk, fpg, f'-> DataRAM BSA {dram}')
                self.cache = (blk, pg, dram ^ 4)
            else:
                pblk, ppg, pdram = self.cache
                self.load_page(pblk, ppg, pdram)
                self.note(name, pblk, ppg, f'-> DataRAM BSA {pdram}')
                self.cache = (blk, pg, pdram ^ 4)
            self.regs[CTRL_STATUS] = 0xA000
            self.regs[INTERRUPT] = INT_MASTER | INT_READ
        elif cmd == 0x0C:
            if self.cache is not None:
                pblk, ppg, pdram = self.cache
                self.load_page(pblk, ppg, pdram)
                self.note(name, pblk, ppg, f'-> DataRAM BSA {pdram}')
            self.cache = None
            self.done(INT_READ)
        elif cmd in (0x71, 0xB0, 0x30):                          # erase verify / suspend / resume
            self.note(name, blk)
            self.done(INT_ERASE)
        elif cmd in (0x23, 0x27, 0x2A, 0x2C):                    # lock control on START_BLOCK
            sblk = self.regs[START_BLOCK] & 0xFFFF
            if cmd == 0x23: self.unlocked.add(sblk)
            elif cmd == 0x27: self.unlocked.update(range(sblk, self.nblocks))
            elif cmd == 0x2A: self.unlocked.discard(sblk)
            else: self.tight = True
            self.note(name, sblk)
            self.done(0)
        elif cmd in (0xF0, 0xF3):
            self.reset(core_only=cmd == 0xF0)
            self.note(name, 0)
            self.done(INT_RESET)
        else:
            self.note(name, blk, pg)
            self.done(INT_READ)

    # --- report ------------------------------------------------------------
    def summary(self):
        ops = collections.defaultdict(list)
        for (name, blk), n in sorted(self.stats.items()):
            ops[name].append((blk, n))
        lines = []
        for name, items in ops.items():
            total = sum(n for _, n in items)
            blocks = [b for b, _ in items]
            lines.append(f'  {name:16} {total:7} ops on {len(blocks):4} blocks: {ranges(blocks)}')
        return lines


def ranges(nums):
    out, start, prev = [], None, None
    for n in sorted(nums):
        if start is None: start = prev = n
        elif n == prev + 1: prev = n
        else:
            out.append(f'{start}-{prev}' if start != prev else str(start)); start = prev = n
    if start is not None: out.append(f'{start}-{prev}' if start != prev else str(start))
    s = ', '.join(out)
    return s if len(s) < 300 else s[:300] + ' ...'

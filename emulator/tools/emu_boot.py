#!/usr/bin/env python3
"""Boot nx1000.bin in Unicorn (ARM926EJ-S) with a minimal DRIMe III model.

What is modelled (addresses found by watching the boot, see NOTES.md):
  0x70000000  VIC0  ARM PL190-style interrupt controller
  0x70010000  VIC1  second PL190
  0x71000000  TIMER system tick timer on VIC0 line 1 (ctrl 0x00, prescale 0x04, reload 0x08, ack 0x0C)
  0x90030000  UART0 ARM PL011 serial console on VIC0 line 28 (DR 0x00, FR 0x18, IMSC 0x38, MIS 0x40, ICR 0x44)
  0x90031000  UART1 PL011 on VIC0 line 29
  0x00000000  OneNAND flash (physical; the firmware uses virtual 0x10000000), see onenand.py
  0x80010000  DMA copy/fill on VIC0 line 12 (ch0: LEN 0x00, CTRL 0x04, SRC 0x08, DST 0x0C;
              INT_STATUS 0x18, INT_ENABLE 0x1C, INT_CLEAR 0x20); addresses are virtual
  0x90070000  boot-mode strap, reads 1 (OneNAND boot)
  0x9005x000  serial controller (I2C/SPI?): +0x0C reads 0x1 (done, not busy)
  0x9006x000  unknown controller: bit 4 of +0x00 is polled as "done", so it reads as set
Any other register polled poll_limit times by one instruction gets its bits flipped.
Everything else outside RAM is mapped on first touch, reads 0 and is logged.

Timer ticks are delivered as IRQs every --tick blocks while interrupts are enabled.

Time is counted in "blocks" (ARM basic blocks, about 4 instructions each). By default the CPU runs
natively in chunks of up to one timer tick (Unicorn instruction count = blocks x IPB) and the devices
are serviced between chunks; when VxWorks reaches its idle loop (found by its byte pattern) the
emulator jumps straight to the next timer tick or scheduled event. --exact instead calls Python after
every basic block (about 30x slower; exact block counts, hot-loop detection and a block trail).
UART0 output is printed live and saved to the console file.

CPU faults (data abort etc.) are passed to the firmware's own exception vectors,
so VxWorks reports them and suspends just the faulting task.

Usage: .venv/bin/python emulator/tools/emu_boot.py original-firmware/nx1000.bin
           [--blocks N] [--tick N] [--log FILE] [--console FILE]
           [--input "i" --input "version" ...] [--interactive]
           [--flash DIR] [--sd card.img] [--screenshot out.png] [--onenand-id 0x30] [--call-at WHERE:FUNC ...] [--skip FROM:TO ...]
"""
import argparse, collections, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import onenand, isp
import sdmmc
import buttons
import codec
import unicorn.arm_const as ARMC
from unicorn import *
from unicorn.arm_const import *
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB

BASE      = 0xC0004000          # load address (see NOTES.md)
ENTRY     = BASE + 0x20         # first instruction after the 0x20-byte header
RAM_START = 0xC0000000
RAM_SIZE  = 0x10000000          # 256 MiB guess: covers image + BSS (ends 0xC1644000) + heap
PAGE      = 0x1000

VIC0, VIC1, TIMER, UART0, UART1 = 0x70000000, 0x70010000, 0x71000000, 0x90030000, 0x90031000
BLIT = 0x80011000            # 2D engine: GUI frame -> display layer (W 0x14, H 0x18, SRC 0x24, DST 0x28, start 0x00)
GUI_STRIDE = 4096
SD_BASE = 0x60000000
# Serial controller 0x9005n000 (I2C/SPI, one page per channel): +0x04 bit 1 starts a transfer,
# +0x14 enables its interrupt; ISR 0xC0089974 runs the channel handler and gives a semaphore.
SERIAL_BASE = 0x90050000
GPIO_IRQ = {6: (VIC1, 25), 7: (VIC1, 26)}     # GPIO bank -> (VIC, line): intConnect vectors 0x39 / 0x3A (0xC0085E94)
SERIAL_IRQ = {1: (VIC0, 27), 2: (VIC1, 3), 7: (VIC1, 8)}     # channel -> (VIC, line), from intConnect         # Synopsys DesignWare SD host ("synopmob"); see sdmmc.py            # the GUI's frame buffer rows are 1024 pixels of RGBA apart
DMA, DMA_IRQ = 0x80010000, 12

IDLE_SIG = bytes.fromhex('00e019e500005ee3fcffff0a')   # ldr lr,[sb]; cmp lr,#0; beq .-8  (VxWorks idle: wait for work)
IPB = 4                                                 # instructions per block, measured 4.1 during boot


# Setting getter 0xC037D930(id) (store 3 via 0xC011A474). Setting 0x2D is the service menu's
# "(7) NO LENS RELEASE ENABLE": the live-view shutter handler (0xC0472F4C) shows "Check the lens."
# when no lens answers and this is 0. Checked by bytes so another build is not patched blindly.
SETTING_GET = 0xC037D930
SETTING_GET_SIG = bytes.fromhex('00482de904d04de200b0a0e100e0a0e300e08de500104de20b00a0e1a20700eb')
NO_LENS_RELEASE = 0x2D


def find_idle(image):
    i = image.find(IDLE_SIG)
    return None if i < 0 or image.find(IDLE_SIG, i + 1) >= 0 else BASE + i


def is_ram(a):
    return RAM_START <= a < RAM_START + RAM_SIZE


class Vic:
    """PL190: 0x00 IRQStatus, 0x04 FIQStatus, 0x08 RawIntr, 0x0C IntSelect,
    0x10 IntEnable (W: set bits), 0x14 IntEnClear, 0x18 SoftInt, 0x1C SoftIntClear."""
    def __init__(self, base):
        self.base, self.raw, self.enable, self.select, self.soft = base, 0, 0, 0, 0

    def irq_status(self):
        return (self.raw | self.soft) & self.enable & ~self.select

    def read(self, off):
        return {0x00: self.irq_status(),
                0x04: (self.raw | self.soft) & self.enable & self.select,
                0x08: self.raw | self.soft, 0x0C: self.select, 0x10: self.enable}.get(off)

    def write(self, off, v):
        if off == 0x0C: self.select = v
        elif off == 0x10: self.enable |= v
        elif off == 0x14: self.enable &= ~v
        elif off == 0x18: self.soft |= v
        elif off == 0x1C: self.soft &= ~v


class Pl011:
    """Just enough PL011 for interrupt-driven output. A byte written to DR raises
    the TX interrupt TX_DELAY blocks later (like a FIFO draining at line speed;
    raising it at once re-enters the driver before it advances its ring buffer,
    which prints every chunk twice). ICR bit 5 clears it."""
    TX = 1 << 5
    TX_DELAY = 300
    RX = (1 << 4) | (1 << 6)            # RX and RX-timeout interrupts
    def __init__(self, line):
        self.line, self.imsc, self.ris, self.tx_due = line, 0, 0, None
        self.rx = collections.deque()

    def feed(self, data):
        self.rx.extend(data)

    def tick(self, now):
        if self.tx_due is not None and now >= self.tx_due:
            self.ris |= self.TX
            self.tx_due = None
        if self.rx: self.ris |= self.RX
        else: self.ris &= ~self.RX

    def mis(self):
        return self.ris & self.imsc

    def read(self, off):
        if off == 0x00:
            return self.rx.popleft() if self.rx else 0
        return {0x18: 0x80 | (0x10 if not self.rx else 0),   # FR: TXFE, RXFE when no input
                0x38: self.imsc, 0x3C: self.ris, 0x40: self.mis()}.get(off)

    def write(self, off, v, now=0):
        if off == 0x00:
            self.ris &= ~self.TX
            self.tx_due = now + self.TX_DELAY
        elif off == 0x38: self.imsc = v
        elif off == 0x44: self.ris &= ~v


class Dma:
    """Memory-to-memory DMA used by the OneNAND driver (0xC00A34B0) to copy out of the
    flash buffers. A transfer completes at once; its interrupt is raised on the next block.
    The driver hands it virtual addresses, so they go through the CPU's page tables."""
    def __init__(self, boot):
        self.boot, self.regs, self.status, self.enable = boot, {}, 0, 0
        self.transfers = 0

    def read(self, off):
        return {0x18: self.status, 0x1C: self.enable, 0x20: 0}.get(off, self.regs.get(off, 0))

    def write(self, off, v):
        self.regs[off] = v
        if off == 0x1C: self.enable = v
        elif off == 0x20: self.status &= ~v
        elif off == 0x04 and v & 1:
            # CTRL bit 0 = start; bit 4 set = copy SRC->DST (0x11, 0xC00A34B0),
            # bit 4 clear = fill DST with the byte in bits 31:24 (0xC00A356C, a DMA memset)
            n, src, dst = self.regs.get(0x00, 0), self.regs.get(0x08, 0), self.regs.get(0x0C, 0)
            uc = self.boot.uc
            if v & 0x10:
                data = b''.join(bytes(uc.mem_read(self.boot.v2p(src + i), min(PAGE - ((src + i) & (PAGE - 1)), n - i)))
                                for i in self.chunks(src, n))
            else:
                data = bytes([(v >> 24) & 0xFF]) * n
            pos = 0
            for i in self.chunks(dst, n):
                k = min(PAGE - ((dst + i) & (PAGE - 1)), n - i)
                uc.mem_write(self.boot.v2p(dst + i), data[pos:pos + k]); pos += k
            self.status |= 1
            self.transfers += 1

    @staticmethod
    def chunks(addr, n):
        i = 0
        while i < n:
            yield i
            i += min(PAGE - ((addr + i) & (PAGE - 1)), n - i)


# fixed values for status registers the firmware polls: addr -> value
FAKE_READS = {0x90060000: 0x10, 0x90062000: 0x10,
              # boot-mode strap: 1 = OneNAND boot. 0xC005B71C then maps the OneNAND controller
              # at 0x10000000; any other value marks it absent and tSPID_BOOT crashes.
              0x90070000: 0x1}
# 0x9005n000: serial controller, one 4 KB page per channel. The driver (0xC00898A8) waits for
# +0x0C bit 0 (done), then for bit 4 (busy) to clear, on every transfer.
FAKE_READS.update({0x9005000C + (n << 12): 0x1 for n in range(8)})


class Boot:
    def __init__(self, image, args):
        self.args = args
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_926)
        self.uc.mem_map(RAM_START, RAM_SIZE)
        self.uc.mem_write(BASE, image)
        self.uc.reg_write(UC_ARM_REG_SP, BASE - 0x10)
        for page in (VIC0, VIC1, TIMER, UART0, UART1):
            self.uc.mem_map(page, PAGE)
        self.mmio_pages = {VIC0, VIC1, TIMER, UART0, UART1}
        self.vics = {VIC0: Vic(VIC0), VIC1: Vic(VIC1)}
        self.uarts = {UART0: Pl011(28), UART1: Pl011(29)}
        self.dma = Dma(self)
        card = sdmmc.SdCard(args.sd, args.sd_size, readonly=getattr(args, 'scratch', False)) \
            if getattr(args, 'sd', None) else None
        self.sd = sdmmc.DwMmc(self.uc, SD_BASE, card, lambda: self.icount, self.v2p)
        self.uc.mem_map(SD_BASE, PAGE)
        self.blit_regs, self.last_blit, self.full_frame, self.blits = {}, None, None, 0
        self.buttons = buttons.Buttons()
        self.codec = codec.Codec(self)
        self.serial_en, self.serial_busy = {}, {}
        self.events = []                                # (blk, action, arg) from --key / --shot
        for spec in getattr(args, 'key', None) or []:
            at, key, *hold = spec.split(':')
            k, at = buttons.parse_key(key), int(float(at))
            hold = int(float(hold[0])) if hold else 4_000_000
            self.events += [(at, 'press', k), (at + hold, 'release', k)]
        for spec in getattr(args, 'dial', None) or []:
            at, pos = spec.split(':')
            self.events.append((int(float(at)), 'dial', buttons.parse_dial(pos)))
        for spec in getattr(args, 'shot', None) or []:
            at, path = spec.split(':', 1)
            self.events.append((int(float(at)), 'shot', path))
        self.events.sort(key=lambda e: e[0])
        self.keylog = []
        self.uc.mem_map(DMA, PAGE)
        self.timer_ctrl = 0
        self.cs_arm = Cs(CS_ARCH_ARM, CS_MODE_ARM)
        self.cs_thumb = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        self.log = []                                  # (blk#, pc, kind, addr, size, value)
        self.first_seen = set()
        self.blocks = collections.Counter()
        self.trail = collections.deque(maxlen=40)
        self.icount = 0
        self.irqs = 0
        self.next_tick = None
        self.uart0_ready = False
        self.console = bytearray()
        self.console_file = open(args.console, 'wb') if args.console else None
        self.stop_reason = None
        self.polls = {}                                # (pc, addr) -> reads of unmodelled registers
        self.auto_reads = {}                           # addr -> value set by the poll breaker
        self.auto_log = []
        self.injected = []                             # --call-at events
        self.exceptions = []                           # (blk#, name, pc) handed to VxWorks
        self.script = [l.encode() + b'\r' for l in args.input] if args.input else []
        self.stdin_q = collections.deque()
        if args.interactive:
            import threading
            def reader():
                for line in sys.stdin:
                    self.stdin_q.append(line.rstrip('\n').encode() + b'\r')
            threading.Thread(target=reader, daemon=True).start()

        nblocks = {0x60: 8192, 0x50: 4096, 0x40: 2048, 0x30: 1024, 0x20: 512}.get(args.onenand_id & 0xF0, 4096)
        self.nand = onenand.OneNand(self.uc, args.onenand_id, nblocks, args.flash)
        self.nand.clock = lambda: self.icount
        self.mmio_pages.update(range(0, onenand.WINDOW, PAGE))

        u = self.uc
        u.hook_add(UC_HOOK_MEM_UNMAPPED, self.on_unmapped)
        # OneNAND buffer RAM (0x0-0x1DFFF) is plain memory and not hooked, for speed
        for lo, hi in ((onenand.REGS, RAM_START - 1), (RAM_START + RAM_SIZE, 0xFFFFFFFF)):
            u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.on_mmio, begin=lo, end=hi)
        self.isp = isp.Isp(self, getattr(args, 'isp_frame', None))
        self.next_frame = isp.FRAME_BLOCKS if self.isp.frame else None
        self.exact = getattr(args, 'exact', False)
        self.next_periodic = self.PERIODIC
        self.idle_pc = None if self.exact else find_idle(image)
        self.idle_hit = self.idle_skip_once = False
        self.idle_skips = self.chunks = 0
        if self.exact:
            u.hook_add(UC_HOOK_BLOCK, self.on_block)
        elif self.idle_pc is not None:
            u.hook_add(UC_HOOK_CODE, self.on_idle, begin=self.idle_pc, end=self.idle_pc)
        # UI key events: CSAFKeyEvent(code, action) constructor (see NOTES.md, Buttons)
        u.hook_add(UC_HOOK_CODE, lambda uc, a, sz, _: self.keylog.append(
            f'blk#{self.icount} UI key event code={uc.reg_read(UC_ARM_REG_R1)} action={uc.reg_read(UC_ARM_REG_R2)}'),
            begin=0xC017A888, end=0xC017A888)
        for spec in getattr(args, 'skip', None) or []:
            frm, to = (int(x, 0) for x in spec.split(':'))
            def jump(uc, addr, size, _ud, to=to):
                uc.reg_write(UC_ARM_REG_PC, to)
            u.hook_add(UC_HOOK_CODE, jump, begin=frm, end=frm)
        for spec in args.call_at or []:
            spec, _, after = spec.partition('@')
            where, func = (int(x, 0) for x in spec.split(':'))
            u.hook_add(UC_HOOK_CODE, self.make_call_at(where, func, int(float(after or 0))), begin=where, end=where)
        u.hook_add(UC_HOOK_INTR, self.on_intr)
        if getattr(args, 'no_lens_release', False):
            o = SETTING_GET - BASE
            if image[o:o + len(SETTING_GET_SIG)] == SETTING_GET_SIG:
                def force(uc, addr, size, _):
                    if uc.reg_read(UC_ARM_REG_R0) == NO_LENS_RELEASE:
                        uc.reg_write(UC_ARM_REG_R0, 1)
                        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
                u.hook_add(UC_HOOK_CODE, force, begin=SETTING_GET, end=SETTING_GET)
            else:
                print('warning: --no-lens-release: setting getter not found in this image, ignored', file=sys.stderr)

    # --- peripherals -------------------------------------------------------
    def on_unmapped(self, uc, access, addr, size, value, _):
        if access == UC_MEM_FETCH_UNMAPPED:
            self.stop_reason = f'jump to unmapped address {addr:#010x}'
            return False
        page = addr & ~(PAGE - 1)
        uc.mem_map(page, PAGE)
        self.mmio_pages.add(page)
        return True

    def on_mmio(self, uc, access, addr, size, value, _):
        pc = uc.reg_read(UC_ARM_REG_PC)
        page, off = addr & ~(PAGE - 1), addr & (PAGE - 1)
        if addr < onenand.WINDOW:
            if access == UC_MEM_READ:
                uc.mem_write(addr, struct.pack('<I', self.nand.read(addr & ~1) & 0xFFFF)[:size])
                value, kind = int.from_bytes(uc.mem_read(addr, size), 'little'), 'R'
            else:
                self.nand.write(addr & ~1, value)
                kind = 'W'
            key = (pc, kind, addr)
            if key not in self.first_seen:
                self.first_seen.add(key)
                self.log.append((self.icount, pc, kind, addr, size, value))
            return
        if access == UC_MEM_READ:
            v = None
            if page in self.vics:
                v = self.vics[page].read(off)
            elif page in self.uarts:
                v = self.uarts[page].read(off)
            elif page == DMA:
                v = self.dma.read(off)
            elif page == SD_BASE:
                v = self.sd.read(off)
            elif codec.BASE <= page < codec.BASE + 0x2000:
                v = self.codec.read(addr - codec.BASE)
            elif isp.BASE <= addr < isp.BASE + isp.SIZE:
                v = self.isp.read(addr - isp.BASE)
            elif buttons.GPIO_BASE <= page < buttons.GPIO_BASE + 0xB000 and off == 4:
                v = self.buttons.gpio_read((page - buttons.GPIO_BASE) >> 12,
                                           int.from_bytes(uc.mem_read(addr, 4), 'little'))
            elif buttons.GPIO_BASE <= page < buttons.GPIO_BASE + 0xB000 and off == 0x10:
                v = self.gpio_pending((page - buttons.GPIO_BASE) >> 12)
            elif page == buttons.ADC_BASE and buttons.ADC_DATA <= off < buttons.ADC_DATA + 0x20:
                v = self.buttons.adc_read((off - buttons.ADC_DATA) // 4)
            elif addr in FAKE_READS:
                v = FAKE_READS[addr]
            else:
                # Poll breaker: the same instruction reading the same unmodelled register
                # poll_limit times is a wait-for-status loop. Flip every bit of the value.
                # Counted per instruction, so a later loop on the same register can flip it back.
                v = self.auto_reads.get(addr)
                n = self.polls[(pc, addr)] = self.polls.get((pc, addr), 0) + 1
                if n % self.args.poll_limit == 0:
                    cur = int.from_bytes(uc.mem_read(addr, size), 'little')
                    v = self.auto_reads[addr] = ~cur & 0xffffffff
                    self.auto_log.append((self.icount, pc, addr, cur, v))
            if v is not None:
                uc.mem_write(addr, struct.pack('<I', v & 0xffffffff)[:size])
            value = int.from_bytes(uc.mem_read(addr, size), 'little')
            kind = 'R'
        else:
            kind = 'W'
            if page in self.vics:
                self.vics[page].write(off, value)
            elif page == TIMER:
                if off == 0x00:
                    self.timer_ctrl = value
                    if value & 1 and self.next_tick is None:
                        self.next_tick = self.icount + self.args.tick
                elif off == 0x0C:   # sysClkInt (0xC0004B5C) acknowledges by writing 0 here
                    self.vics[VIC0].raw &= ~(1 << self.args.timer_irq)
            elif page == DMA:
                self.dma.write(off, value)
            elif page == SD_BASE:
                self.sd.write(off, value)
            elif codec.BASE <= page < codec.BASE + 0x2000:
                self.codec.write(addr - codec.BASE, value)
            elif isp.BASE <= addr < isp.BASE + isp.SIZE:
                self.isp.write(addr - isp.BASE, value)
            elif SERIAL_BASE <= page < SERIAL_BASE + 0x8000:
                ch = (page - SERIAL_BASE) >> 12
                if off == 0x14: self.serial_en[ch] = value
                elif off == 0x04 and value & 2: self.serial_busy[ch] = True
                elif off == 0x20: self.serial_busy[ch] = False
            elif page == BLIT:
                self.blit_regs[off] = value
                if off == 0x00 and value & 1:
                    r = self.blit_regs
                    self.last_blit = (r.get(0x24, 0), r.get(0x14, 0), r.get(0x18, 0), r.get(0x28, 0))
                    if self.last_blit[1] * self.last_blit[2] >= 640 * 480:
                        self.full_frame = self.last_blit          # partial updates reuse this buffer
                    self.do_blit(*self.last_blit)
                    self.dma.status |= 2      # the 2D engine is DMA channel 1: signal "done" (ISR 0xC00CAD94)
            elif page in self.uarts:
                self.uarts[page].write(off, value, self.icount)
                if addr == UART0 and self.uart0_ready:
                    self.emit(value & 0xff)
                if off == 0x30 and value & 1:        # CR.UARTEN: init done, later DR writes are output
                    self.uart0_ready |= page == UART0
        key = (pc, kind, addr)
        if key not in self.first_seen:
            self.first_seen.add(key)
            self.log.append((self.icount, pc, kind, addr, size, value))

    def emit(self, ch):
        self.console.append(ch)
        if self.console_file:
            self.console_file.write(bytes([ch])); self.console_file.flush()
        if ch in (9, 10, 13) or 32 <= ch < 127:
            sys.stdout.write(chr(ch)); sys.stdout.flush()

    def take_irq(self, uc, ret_pc):
        """Do what the ARM core does when it takes an IRQ."""
        cpsr = uc.reg_read(UC_ARM_REG_CPSR)
        uc.reg_write(UC_ARM_REG_CPSR, (cpsr & ~0x3f) | 0x12 | 0x80)   # IRQ mode, ARM state, I set
        uc.reg_write(UC_ARM_REG_SPSR, cpsr)
        uc.reg_write(UC_ARM_REG_LR, ret_pc + 4)                       # handler returns with subs pc, lr, #4
        uc.reg_write(UC_ARM_REG_PC, 0x18)
        self.irqs += 1
        self.blocks.clear()                                           # idle loop between ticks is fine

    def mem_write_va(self, va, data):
        i = 0
        while i < len(data):
            k = min(PAGE - ((va + i) & (PAGE - 1)), len(data) - i)
            self.uc.mem_write(self.v2p(va + i), data[i:i + k]); i += k

    def mem_read_va(self, va, n):
        out, i = bytearray(), 0
        while i < n:
            k = min(PAGE - ((va + i) & (PAGE - 1)), n - i)
            out += self.uc.mem_read(self.v2p(va + i), k); i += k
        return bytes(out)

    def v2p(self, va):
        """Translate a virtual address with the ARMv5 page tables (sections, coarse 4K/64K)."""
        u = self.uc
        sctlr = u.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 1, 0, 0, 0))
        if not sctlr & 1:
            return va
        ttb = u.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 2, 0, 0, 0)) & 0xFFFFC000
        l1 = struct.unpack('<I', bytes(u.mem_read(ttb | ((va >> 20) << 2), 4)))[0]
        if l1 & 3 == 2:                                   # 1 MB section
            return (l1 & 0xFFF00000) | (va & 0xFFFFF)
        if l1 & 3 == 1:                                   # coarse table
            l2 = struct.unpack('<I', bytes(u.mem_read((l1 & 0xFFFFFC00) | (((va >> 12) & 0xFF) << 2), 4)))[0]
            if l2 & 3 == 1: return (l2 & 0xFFFF0000) | (va & 0xFFFF)     # 64 KB large page
            if l2 & 3 in (2, 3): return (l2 & 0xFFFFF000) | (va & 0xFFF)  # 4 KB small page
        raise UcError(UC_ERR_READ_UNMAPPED)

    def make_call_at(self, where, func, after=0):
        """When execution first reaches `where`, call `func()` from there in the same task,
        then restore every register and continue at `where` as if nothing happened."""
        state = {'phase': 0, 'regs': None}
        regs = [getattr(ARMC, f'UC_ARM_REG_R{i}') for i in range(13)] + \
               [UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_CPSR]
        def hook(uc, addr, size, _):
            if state['phase'] == 0 and self.icount < after:
                return
            if state['phase'] == 0:
                state['regs'] = [uc.reg_read(r) for r in regs]
                state['phase'] = 1
                self.injected.append((self.icount, where, func, 'called'))
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_LR, where)       # func returns here
                uc.reg_write(UC_ARM_REG_PC, func)
            elif state['phase'] == 1:
                self.injected.append((self.icount, where, func, f'returned r0={uc.reg_read(UC_ARM_REG_R0):#x}'))
                for r, v in zip(regs, state['regs']):
                    uc.reg_write(r, v)
                state['phase'] = 2
        return hook

    # --- execution hooks ---------------------------------------------------
    periodic = None                                     # optional callback, every 100k blocks (emu_gui.py)
    PERIODIC = 100_000

    def on_block(self, uc, addr, size, _):
        """--exact mode: called before every basic block."""
        self.icount += 1
        self.blocks[addr] += 1
        self.trail.append(addr)
        if self.service(uc, addr):
            return
        if self.blocks[addr] == 2_000_000:
            self.stop_reason = f'hot loop at {addr:#010x} with no interrupt to break it'
            uc.emu_stop()
        if self.icount >= self.args.blocks:
            self.stop_reason = f'block limit {self.args.blocks:,} reached'
            uc.emu_stop()

    def on_idle(self, uc, addr, size, _):
        if self.idle_skip_once:                         # resuming right here: let the check run once
            self.idle_skip_once = False
            return
        self.idle_hit = True
        uc.emu_stop()

    def deadline(self):
        """Block count at which the devices next need servicing."""
        d = min(self.args.blocks, self.next_periodic if self.periodic else 1 << 62)
        if self.events: d = min(d, self.events[0][0])
        if self.next_tick is not None: d = min(d, self.next_tick)
        if self.next_frame is not None: d = min(d, self.next_frame)
        for uart in self.uarts.values():
            if uart.tx_due is not None: d = min(d, uart.tx_due)
        return max(d, self.icount + 1)

    def gpio_pending(self, bank):
        """GPIO interrupt status (+0x10) for the pins wired to buttons: +0x08 enables a pin, +0x0C is the
        level it fires on (the key service flips it after each interrupt to catch the release too)."""
        base = buttons.GPIO_BASE + (bank << 12)
        try:
            en, edge = struct.unpack('<2I', bytes(self.uc.mem_read(base + 8, 8)))
            data = int.from_bytes(self.uc.mem_read(base + 4, 4), 'little')
        except UcError:
            return 0
        level = self.buttons.gpio_read(bank, data)
        return en & ~(level ^ edge) & self.buttons.gpio_mask(bank)

    def irq_pending(self):
        return any(v.irq_status() for v in self.vics.values())

    def service(self, uc, pc):
        """Advance the devices to self.icount; take an IRQ at pc if one is pending and unmasked.
        Returns True if an IRQ was taken."""
        if self.periodic and self.icount >= self.next_periodic:
            self.next_periodic = (self.icount // self.PERIODIC + 1) * self.PERIODIC
            self.periodic()
        while self.events and self.icount >= self.events[0][0]:
            at, what, arg = self.events.pop(0)
            if what == 'press': self.buttons.press(arg)
            elif what == 'release': self.buttons.release(arg)
            elif what == 'dial':
                self.buttons.dial = arg
                self.keylog.append(f'blk#{self.icount} dial -> {buttons.DIAL_NAMES[arg]} ({arg})')
                continue
            elif what == 'shot': self.screenshot(arg)
            if what != 'shot':
                self.keylog.append(f'blk#{self.icount} {what} {buttons.NAMES.get(arg, hex(arg))}')
        if self.next_tick is not None and self.icount >= self.next_tick:
            self.next_tick = self.icount + self.args.tick
            if self.timer_ctrl & 1:
                self.vics[VIC0].raw |= 1 << self.args.timer_irq
        u0 = self.uarts[UART0]
        if not u0.rx:
            if self.stdin_q:
                u0.feed(self.stdin_q.popleft())
            elif self.script and self.console.endswith(b'# '):   # next scripted line after a prompt
                line = self.script.pop(0)
                u0.feed(line)
                self.console.extend(b'')                         # keep endswith() from re-firing
                self.console += b'\0'
        vic0 = self.vics[VIC0]
        if self.dma.status & self.dma.enable: vic0.raw |= 1 << DMA_IRQ
        else: vic0.raw &= ~(1 << DMA_IRQ)
        if self.codec.irq(): vic0.raw |= 1 << codec.IRQ_LINE
        else: vic0.raw &= ~(1 << codec.IRQ_LINE)
        if self.sd.irq(): vic0.raw |= 1 << self.sd.LINE
        else: vic0.raw &= ~(1 << self.sd.LINE)
        if self.next_frame is not None and self.icount >= self.next_frame:
            self.next_frame = self.icount + isp.FRAME_BLOCKS
            self.isp.tick()
        for line, on in self.isp.lines().items():
            if on: vic0.raw |= 1 << line
            else: vic0.raw &= ~(1 << line)
        for bank, (vic, line) in GPIO_IRQ.items():
            if self.gpio_pending(bank): self.vics[vic].raw |= 1 << line
            else: self.vics[vic].raw &= ~(1 << line)
        for ch, (vic, line) in SERIAL_IRQ.items():
            v = self.vics[vic]
            if self.serial_en.get(ch) and self.serial_busy.get(ch): v.raw |= 1 << line
            else: v.raw &= ~(1 << line)
        for uart in self.uarts.values():
            uart.tick(self.icount)
            if uart.mis(): vic0.raw |= 1 << uart.line
            else: vic0.raw &= ~(1 << uart.line)
        if self.irq_pending() and not uc.reg_read(UC_ARM_REG_CPSR) & 0x80:
            self.take_irq(uc, pc)
            return True
        return False

    def run_chunks(self):
        """Default mode: run natively up to the next deadline, then service the devices."""
        uc = self.uc
        pc = ENTRY
        while True:
            d = self.deadline()
            if self.irq_pending():                      # IRQ waiting for the CPU to unmask: check again soon
                d = min(d, self.icount + 200)
            budget = d - self.icount
            self.idle_hit = False
            self.idle_skip_once = pc == self.idle_pc
            thumb = uc.reg_read(UC_ARM_REG_CPSR) & 0x20
            self.chunks += 1
            uc.emu_start(pc | (1 if thumb else 0), 0xFFFFFFFF, count=budget * IPB)
            if self.stop_reason:
                return
            pc = uc.reg_read(UC_ARM_REG_PC)
            if self.idle_hit:
                # Idle: nothing runs until an interrupt. Deliver one now if a device has one,
                # otherwise skip to the deadline (timer tick, key event, ...).
                self.icount += 1
                if not self.service(uc, pc) and not self.irq_pending():
                    self.idle_skips += 1
                    self.icount = max(self.icount, min(d, self.deadline()))   # the chunk may have started the timer
                    self.service(uc, pc)
            else:
                self.icount = d
                self.service(uc, pc)
            pc = uc.reg_read(UC_ARM_REG_PC)
            if self.icount >= self.args.blocks:
                self.stop_reason = f'block limit {self.args.blocks:,} reached'
                return

    # intno -> (name, CPU mode, vector, LR offset from the faulting PC)
    EXC = {1: ('undefined instruction', 0x1B, 0x04, 4),
           3: ('prefetch abort', 0x17, 0x0C, 4),
           4: ('data abort', 0x17, 0x10, 8)}

    def on_intr(self, uc, intno, _):
        pc = uc.reg_read(UC_ARM_REG_PC)
        if intno in self.EXC and len(self.exceptions) < self.args.max_exceptions:
            # Hand the fault to VxWorks, as the CPU would: it prints an exception
            # message and suspends only the faulting task.
            name, mode, vec, lr_off = self.EXC[intno]
            self.exceptions.append((self.icount, name, pc))
            cpsr = uc.reg_read(UC_ARM_REG_CPSR)
            uc.reg_write(UC_ARM_REG_CPSR, (cpsr & ~0x3f) | mode | 0x80)
            uc.reg_write(UC_ARM_REG_SPSR, cpsr)
            uc.reg_write(UC_ARM_REG_LR, pc + lr_off)
            uc.reg_write(UC_ARM_REG_PC, vec)
            return
        names = {1: 'undefined instruction', 2: 'SWI', 3: 'prefetch abort', 4: 'data abort',
                 5: 'IRQ', 6: 'FIQ', 7: 'BKPT'}
        self.stop_reason = f'CPU exception {intno} ({names.get(intno, "?")}) at pc={pc:#010x}'
        uc.emu_stop()

    # --- run + report ------------------------------------------------------
    def disasm(self, addr, n=6):
        thumb = self.uc.reg_read(UC_ARM_REG_CPSR) & 0x20
        cs = self.cs_thumb if thumb else self.cs_arm
        try:
            code = bytes(self.uc.mem_read(addr, n * 4))
        except UcError:
            return '    <unreadable>'
        return '\n'.join(f'    {i.address:#010x}: {i.mnemonic:8} {i.op_str}'
                         for i in list(cs.disasm(code, addr))[:n])

    def run(self):
        try:
            if self.exact:
                self.uc.emu_start(ENTRY, 0xFFFFFFFF)
            else:
                self.run_chunks()
        except UcError as e:
            self.stop_reason = self.stop_reason or f'Unicorn error: {e}'
        except KeyboardInterrupt:
            self.stop_reason = 'interrupted (Ctrl-C)'
        if not getattr(self.args, 'scratch', False):
            self.nand.save()
        if self.args.screenshot:
            self.screenshot(self.args.screenshot)
        self.report()

    def do_blit(self, src, w, h, dst):
        """2D engine copy: w x h RGBA pixels, both sides with 4096-byte rows."""
        for y in range(h):
            row = self.uc.mem_read(self.v2p(src + y * GUI_STRIDE), w * 4)
            self.uc.mem_write(self.v2p(dst + y * GUI_STRIDE), bytes(row))
        self.blits += 1

    def screen_image(self):
        """The LCD as a Pillow image: display layer A with layer B alpha-blended on top."""
        from PIL import Image
        def rd(a):
            try:
                return int.from_bytes(self.uc.mem_read(a, 4), 'little')
            except UcError:                                  # display controller not touched yet
                return 0
        out = Image.new('RGBA', (640, 480), (0, 0, 0, 255))
        for base in (rd(0x800A0A20), rd(0x800A0B20)):
            if base:
                data = bytes(self.uc.mem_read(self.v2p(base), GUI_STRIDE * 480))
                out.alpha_composite(Image.frombuffer('RGBA', (640, 480), data, 'raw', 'RGBA', GUI_STRIDE, 1))
        return out.convert('RGB')

    def screenshot(self, path):
        """Save what the LCD shows: display layer A (0x800A0A20) with layer B (0x800A0B20)
        alpha-blended on top, 640x480, 4096-byte rows, over black."""
        import rgba_png
        rd = lambda a: int.from_bytes(self.uc.mem_read(a, 4), 'little')
        layers = [rd(0x800A0A20), rd(0x800A0B20)]
        w, h = 640, 480
        rows = []
        for y in range(h):
            out = bytearray(w * 3)
            for base in layers:
                if not base:
                    continue
                px = self.uc.mem_read(self.v2p(base + y * GUI_STRIDE), w * 4)
                for x in range(w):
                    a = px[4 * x + 3]
                    if a:
                        for c in range(3):
                            o = 3 * x + c
                            out[o] = (px[4 * x + c] * a + out[o] * (255 - a)) // 255
            row = bytearray(w * 4)
            row[0::4], row[1::4], row[2::4], row[3::4] = out[0::3], out[1::3], out[2::3], b'\xff' * w
            rows.append(bytes(row))
        rgba_png.write_png(path, w, h, rows)
        print(f'\nscreenshot: display layers {[hex(l) for l in layers]} -> {path}')

    def report(self):
        u = self.uc
        out = open(self.args.log, 'w') if self.args.log else sys.stdout
        pc = u.reg_read(UC_ARM_REG_PC)
        p = lambda *a: print(*a, file=out)
        p(f'\n\nStopped: {self.stop_reason or "emulation returned"}')
        p(f'  blocks executed: {self.icount:,}   IRQs delivered: {self.irqs:,}   console bytes: {len(self.console):,}')
        p(f'  mode: ' + ('exact (per-block hook)' if self.exact else
                       f'chunked: {self.chunks:,} chunks, {self.idle_skips:,} idle skips, idle loop at '
                       + (f'{self.idle_pc:#010x}' if self.idle_pc else 'not found')))
        regs = ['R0', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9', 'R10', 'R11',
                'R12', 'SP', 'LR', 'PC', 'CPSR']
        p('  ' + '  '.join(f'{r}={u.reg_read(getattr(ARMC, "UC_ARM_REG_" + r)):08x}' for r in regs))
        p('  code at PC:'); p(self.disasm(pc))
        p('  last blocks: ' + ' '.join(f'{a:08x}' for a in list(self.trail)[-12:]))

        for ic, where, func, what in self.injected:
            p(f'\n--call-at {where:#010x}:{func:#010x} at blk#{ic}: {what}')
        p(f'\nCPU exceptions handed to VxWorks ({len(self.exceptions)}):')
        for ic, name, epc in self.exceptions:
            p(f'  blk#{ic:<10} {name} at pc={epc:#010x}')

        p(f'\nDMA transfers: {self.dma.transfers:,}')
        p(f'\nJPEG codec starts ({len(self.codec.decodes)}):')
        for ic, src, n, w, h, err in self.codec.decodes[:40]:
            p(f'  blk#{ic} src={src:#x} {n} bytes -> {w}x{h} err={err}')
        p('\nButton events:')
        for line in self.keylog:
            p('  ' + line)
        p(f'\nSD card commands ({len(self.sd.cmdlog)}{"+" if len(self.sd.cmdlog) >= 3000 else ""}):')
        for line in self.sd.cmdlog[:300]:
            p('  ' + line)
        p(f'\nOneNAND ({self.args.onenand_id:#06x}, {self.nand.nblocks} blocks): operations by type')
        for line in self.nand.summary():
            p(line)
        for e in self.nand.errors[:20]:
            p('  error: ' + e)
        p('  first operations:')
        for line in self.nand.oplog[:600]:
            p('    ' + line)

        p(f'\nStatus registers forced by the poll breaker ({len(self.auto_log)}):')
        for ic, ppc, addr, old, new in self.auto_log:
            p(f'  blk#{ic:<10} pc={ppc:#010x} polled {addr:#010x}: {old:#x} -> now reads {new:#x}')

        by_page = collections.defaultdict(list)
        for e in self.log:
            by_page[e[3] & ~(PAGE - 1)].append(e)
        p(f'\nPeripheral pages touched ({len(by_page)}):')
        for page in sorted(by_page):
            ev = by_page[page]
            r = sum(1 for e in ev if e[2] == 'R')
            p(f'  {page:#010x}  {len(ev):4} unique accesses  (R {r}, W {len(ev) - r})')
        p('\nAccess log (first time each pc/addr pair is seen):')
        for ic, pc, kind, addr, size, value in self.log:
            p(f'  blk#{ic:<10} pc={pc:#010x}  {kind} {addr:#010x} [{size}] = {value:#x}')
        if self.args.log:
            print(f'\n\nStopped: {self.stop_reason}  (blocks {self.icount:,}, IRQs {self.irqs:,}); '
                  f'full report in {self.args.log}')


def make_parser():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--blocks', type=int, default=20_000_000, help='stop after this many basic blocks')
    ap.add_argument('--tick', type=int, default=20_000, help='blocks between timer interrupts')
    ap.add_argument('--timer-irq', type=int, default=1, help='VIC0 line of the tick timer (sysClkEnable calls intEnable(1))')
    ap.add_argument('--log', help='write the report here instead of stdout')
    ap.add_argument('--input', action='append', help='shell line to type at the next prompt (repeatable)')
    ap.add_argument('--interactive', action='store_true', help='type shell commands from stdin')
    ap.add_argument('--poll-limit', type=int, default=5000,
                    help='reads of one unmodelled register from one PC before its bits are flipped')
    ap.add_argument('--key', action='append', metavar='BLK:KEY[:HOLD]',
                    help='press KEY (id like 0x451 or a name) at block BLK for HOLD blocks (default 4M = 0.2 s)')
    ap.add_argument('--scratch', action='store_true', help='keep flash and SD card writes in memory (images unchanged)')
    ap.add_argument('--dial', action='append', metavar='BLK:POS',
                    help='turn the mode dial to POS (0-9 or a name like P, M, SCN) at block BLK')
    ap.add_argument('--shot', action='append', metavar='BLK:PNG', help='save a screenshot at block BLK')
    ap.add_argument('--sd', metavar='IMG', help='SD card image file (created empty if missing); no card if omitted')
    ap.add_argument('--sd-size', type=lambda x: int(x, 0), default=4 << 30, help='size for a new card image (default 4 GiB)')
    ap.add_argument('--screenshot', metavar='PNG', help='save the last GUI frame as a PNG when the run ends')
    ap.add_argument('--flash', help='folder holding the OneNAND contents (blk_NNNN.bin); kept between runs')
    ap.add_argument('--onenand-id', type=lambda x: int(x, 0), default=0x30,
                    help='OneNAND device ID (0x30 = KFM1G16Q2A, 1 Gbit / 128 MB, matches the partition table)')
    ap.add_argument('--skip', action='append', metavar='FROM:TO',
                    help='experiment: whenever execution reaches FROM, jump to TO (repeatable)')
    ap.add_argument('--call-at', action='append', metavar='WHERE:FUNC[@BLK]',
                    help='when WHERE is first reached (after block BLK), call FUNC() there, then continue (repeatable)')
    ap.add_argument('--max-exceptions', type=int, default=50,
                    help='CPU faults to pass to VxWorks before stopping')
    ap.add_argument('--console', help='also save UART0 output to this file')
    ap.add_argument('--no-lens-release', action='store_true',
                    help='act as if the service menu option "NO LENS RELEASE ENABLE" is on (shutter fires without a lens)')
    ap.add_argument('--isp-frame', metavar='OFF=BITS,...',
                    help='experiment: each frame (30 fps) set these status bits in the 0x800B0000 block')
    ap.add_argument('--exact', action='store_true',
                    help='call Python after every basic block (slow; exact block counts, hot-loop detection)')
    return ap


if __name__ == '__main__':
    a = make_parser().parse_args()
    Boot(open(a.image, 'rb').read(), a).run()

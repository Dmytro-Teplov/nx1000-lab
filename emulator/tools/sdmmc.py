"""SD card model for the NX1000 emulator: a Synopsys DesignWare Mobile Storage host
(the firmware calls it "synopmob", Linux calls it dw_mmc) at 0x60000000 with an SDHC card
behind it. The card's contents are a plain disk image file (sector 0 = card sector 0).

Host registers (dw_mmc numbering):
  0x00 CTRL (reset bits 0-2 self-clear)   0x2C CMD (bit 31 start, self-clears)
  0x28 CMDARG   0x30-0x3C RESP0-3          0x40 MINTSTS  0x44 RINTSTS (write 1 to clear)
  0x48 STATUS   0x50 CDETECT (0 = present) 0x54 WRTPRT   0x1C BLKSIZ  0x20 BYTCNT
  0x80 BMOD (bit 0 self-clears)            0x8C IDSTS    0x100 / 0x200 data FIFO
Commands complete at once. Small reads (SCR, SD status, CMD6) go through the FIFO the driver
drains from 0x100. Block transfers use the internal DMA (IDMAC: CTRL bit 25 + BMOD bit 7):
the model walks the descriptor list at DBADDR (DES0 OWN/CH/LD, DES1 sizes, DES2/DES3 buffers;
virtual addresses, translated by the emulator), copies the data and sets IDSTS.
Interrupt: VIC0 line 16 (ISR 0xC00DA308, registered at 0xC00DA470).
"""
import collections, os, struct

CTRL, PWREN, CLKDIV, CLKSRC, CLKENA, TMOUT, CTYPE, BLKSIZ, BYTCNT, INTMASK = range(0, 0x28, 4)
CMDARG, CMD = 0x28, 0x2C
RESP0, RESP1, RESP2, RESP3, MINTSTS, RINTSTS, STATUS, FIFOTH, CDETECT, WRTPRT = range(0x30, 0x58, 4)
TCBCNT, TBBCNT, VERID, HCON, BMOD, IDSTS = 0x5C, 0x60, 0x6C, 0x70, 0x80, 0x8C
DBADDR, IDINTEN = 0x88, 0x90
# IDSTS bits
IDS_TI, IDS_RI, IDS_NIS = 1, 2, 1 << 8

# RINTSTS bits
CD, RE, CMD_DONE, DTO, TXDR, RXDR, RCRC, DCRC, RTO, DRTO = (1 << i for i in range(10))
ACD = 1 << 14

SECTOR = 512


class SdCard:
    """Just enough of an SDHC card: identification, select, read/write blocks."""
    RCA = 0x0001

    def __init__(self, path, size, readonly=False):
        self.path, self.size = path, size
        if path and not os.path.exists(path):
            with open(path, 'wb') as f:
                f.truncate(size)                       # sparse file of zeros
        if path:
            self.size = os.path.getsize(path)
        self.f = open(path, 'rb' if readonly else 'r+b') if path else None
        self.readonly = readonly
        self.mem = {}                                  # written sectors kept in memory when readonly
        self.state = 'idle'
        self.app = False
        self.blocklen = SECTOR
        self.bus4 = False                                  # ACMD6: 1-bit or 4-bit bus
        self.last_write_blocks = 0

    def read(self, lba, n):
        if self.f and self.readonly and any(lba + i in self.mem for i in range(n)):
            return b''.join(self.mem.get(lba + i) or self._file(lba + i, 1) for i in range(n))
        if self.f:
            self.f.seek(lba * SECTOR)
            return self.f.read(n * SECTOR).ljust(n * SECTOR, b'\0')
        return b''.join(self.mem.get(lba + i, bytes(SECTOR)) for i in range(n))

    def _file(self, lba, n):
        self.f.seek(lba * SECTOR)
        return self.f.read(n * SECTOR).ljust(n * SECTOR, b'\0')

    def write(self, lba, data):
        self.last_write_blocks = len(data) // SECTOR
        if self.f and not self.readonly:
            self.f.seek(lba * SECTOR); self.f.write(data); self.f.flush()
        else:
            for i in range(len(data) // SECTOR):
                self.mem[lba + i] = data[i * SECTOR:(i + 1) * SECTOR]

    def status(self):
        st = {'idle': 0, 'ready': 1, 'ident': 2, 'stby': 3, 'tran': 4, 'data': 5, 'rcv': 6}[self.state]
        return (st << 9) | 0x100 | (0x20 if self.app else 0)   # READY_FOR_DATA, APP_CMD

    def cid(self):
        # MID 0x1B (Samsung), OID 'SM', name 'EMUSD', rev 1.0, serial, date
        v = (0x1B << 120) | (int.from_bytes(b'SM', 'big') << 104) | (int.from_bytes(b'EMUSD', 'big') << 64)
        v |= (0x10 << 56) | (0x12345678 << 24) | (0x0C1 << 8) | 1
        return v

    def csd(self):
        c_size = self.size // (512 * 1024) - 1             # CSD v2.0 (SDHC)
        v = (1 << 126) | (0x0E << 112) | (0x32 << 96) | (0x5B5 << 84) | (9 << 80)
        v |= (c_size << 48) | (1 << 46) | (0x7F << 39) | (2 << 26) | (9 << 22) | 1
        return v

    def sd_status(self):
        """ACMD13 reply. The driver reads it after ACMD6 to check the bus width took effect
        (bits 511:510 = 10 for 4-bit); it falls back to 1-bit otherwise and then gives up."""
        st = bytearray(64)
        st[0] = 0x80 if self.bus4 else 0x00
        st[8] = 0x02                                        # speed class 4
        st[10] = 0x90                                       # AU size 4 MB
        return bytes(st)

    def switch_status(self, arg):
        """CMD6 reply (512-bit switch function status, big-endian): 100 mA, every group
        supports function 0, group 1 also 1 (high speed); byte 16 = selected function."""
        st = bytearray(64)
        st[0:2] = (100).to_bytes(2, 'big')
        for g in range(6):                                  # groups 6..1 support, bytes 2..13
            st[2 + 2 * g:4 + 2 * g] = (0x8001 if g < 5 else 0x8003).to_bytes(2, 'big')
        fn1 = arg & 0xF
        st[16] = fn1 if fn1 in (0, 1) else (0xF if fn1 != 0xF else 0)
        st[17] = 1                                          # data structure version 1
        return bytes(st)

    def scr(self):
        return bytes([0x02, 0x35, 0x80, 0x00, 0, 0, 0, 0])   # SD 2.0, 1+4 bit bus, SDHC security


class DwMmc:
    LINE = 16

    def __init__(self, uc, base, card, log, v2p=lambda a: a):
        self.uc, self.base, self.card, self.log, self.v2p = uc, base, card, log, v2p
        self.r = collections.defaultdict(int)
        self.r[VERID] = 0x5342240A                         # "SD" 2.40a
        self.r[HCON] = 0x00C4_3881
        self.r[CDETECT] = 0 if card else 1                 # 0 = card present
        self.fifo = collections.deque()                    # read data, as 32-bit words
        self.wbuf = bytearray()
        self.wpos = None                                   # (lba) of a write in progress
        self.multi = False
        self.cmdlog = []
        self.pending_write = None                          # (lba, nbytes) for a DMA write

    def irq(self):
        return bool((self.r[RINTSTS] & self.r[INTMASK]) or (self.r[IDSTS] & self.r[IDINTEN])) \
            and bool(self.r[CTRL] & 0x10 or self.r[IDSTS] & self.r[IDINTEN])

    def dma_on(self):
        return bool(self.r[CTRL] & (1 << 25)) and bool(self.r[BMOD] & 0x80)

    def descriptors(self):
        """Yield (desc_va, buf_va, size) for each OWN descriptor of the chain at DBADDR."""
        va = self.r[DBADDR]
        for _ in range(4096):
            d0, d1, d2, d3 = struct.unpack('<4I', bytes(self.uc.mem_read(self.v2p(va), 16)))
            if not d0 & (1 << 31):
                return
            for buf, size in ((d2, d1 & 0x1FFF), (d3 if not d0 & 0x10 else 0, (d1 >> 13) & 0x1FFF)):
                if size:
                    yield buf, size
            self.uc.mem_write(self.v2p(va), struct.pack('<I', d0 & ~(1 << 31)))   # give it back
            if d0 & 0x4:                                   # LD: last descriptor
                return
            va = d3 if d0 & 0x10 else (self.r[DBADDR] if d0 & 0x20 else va + 16)

    def copy_out(self, data):
        """DMA card data into the descriptor buffers."""
        pos = 0
        for buf, size in self.descriptors():
            self.mem_write_va(buf, data[pos:pos + size])
            pos += size
            if pos >= len(data):
                break

    def copy_in(self, n):
        out = bytearray()
        for buf, size in self.descriptors():
            out += self.mem_read_va(buf, size)
            if len(out) >= n:
                break
        return bytes(out[:n])

    def mem_write_va(self, va, data):
        i = 0
        while i < len(data):
            k = min(0x1000 - ((va + i) & 0xFFF), len(data) - i)
            self.uc.mem_write(self.v2p(va + i), data[i:i + k]); i += k

    def mem_read_va(self, va, n):
        out, i = bytearray(), 0
        while i < n:
            k = min(0x1000 - ((va + i) & 0xFFF), n - i)
            out += self.uc.mem_read(self.v2p(va + i), k); i += k
        return bytes(out)

    # --- register access ----------------------------------------------------
    def read(self, off):
        if off >= 0x100:                                   # data FIFO
            w = self.fifo.popleft() if self.fifo else 0
            if not self.fifo and self.r[RINTSTS] & RXDR:
                self.r[RINTSTS] &= ~RXDR
            return w
        if off == MINTSTS:
            return self.r[RINTSTS] & self.r[INTMASK]
        if off == STATUS:
            n = len(self.fifo)
            st = (n << 17) | (0x4 if n == 0 else 0) | (0x100 if self.card else 0)
            return st
        return self.r[off]

    def write(self, off, v):
        v &= 0xFFFFFFFF
        if off >= 0x100:                                   # data FIFO (write)
            self.wbuf += struct.pack('<I', v)
            self.flush_write()
            return
        if off == RINTSTS:
            self.r[RINTSTS] &= ~v
            return
        if off == IDSTS:
            self.r[IDSTS] &= ~v
            return
        if off == CTRL:
            if v & 2: self.fifo.clear()                    # FIFO reset
            self.r[CTRL] = v & ~0x7                        # resets complete at once
            return
        if off == BMOD:
            self.r[BMOD] = v & ~1
            return
        self.r[off] = v
        if off == CMD and v & (1 << 31):
            self.r[CMD] = v & ~(1 << 31)
            if v & (1 << 21):                              # clock update only
                return
            self.command(v)

    # --- commands -----------------------------------------------------------
    def respond(self, short=None, long=None):
        if long is not None:
            for i in range(4):
                self.r[RESP0 + 4 * i] = (long >> (32 * i)) & 0xFFFFFFFF
        elif short is not None:
            self.r[RESP0] = short & 0xFFFFFFFF

    def command(self, v):
        c, arg = self.r[CMDARG], None
        idx, arg = v & 0x3F, self.r[CMDARG]
        card = self.card
        app = card.app if card else False
        name = f'{"A" if app else ""}CMD{idx}'
        ints = CMD_DONE
        if not card:
            self.r[RINTSTS] |= CMD_DONE | RTO
            self.note(name, arg, 'no card')
            return
        card.app = False
        result = ''
        if idx == 0:
            card.state = 'idle'
        elif idx == 8:
            self.respond(arg & 0xFFF)
        elif idx == 55:
            card.app = True
            self.respond(card.status())
        elif app and idx == 41:
            if arg & 0x00FF8000:
                card.state = 'ready'
            self.respond(0xC0FF8000)                         # powered up, SDHC (CCS), 2.7-3.6 V
        elif idx in (1, 5) or (idx == 41 and not app):
            ints |= RTO                                      # not an MMC / SDIO card
            result = 'timeout'
        elif idx == 2:
            card.state = 'ident'
            self.respond(long=card.cid())
        elif idx == 3:
            card.state = 'stby'
            self.respond((card.RCA << 16) | 0x0500)
        elif idx == 9:
            self.respond(long=card.csd())
        elif idx == 10:
            self.respond(long=card.cid())
        elif idx == 7:
            card.state = 'tran' if (arg >> 16) == card.RCA else 'stby'
            self.respond(card.status())
        elif app and idx == 22:                              # SEND_NUM_WR_BLOCKS: 4 bytes, big-endian
            data = card.last_write_blocks.to_bytes(4, 'big')
            if self.dma_on():
                self.copy_out(data); self.r[IDSTS] |= IDS_RI | IDS_NIS
            else:
                self.queue_read(data)
            self.respond(card.status()); ints |= DTO
        elif app and idx == 13:                              # SD_STATUS: 64 bytes (checked before CMD13)
            self.queue_read(card.sd_status()); self.respond(card.status()); ints |= DTO
        elif idx in (13, 16, 23, 12) or (app and idx in (6, 42)):
            if idx == 16: card.blocklen = arg
            if app and idx == 6: card.bus4 = (arg & 3) == 2
            if idx == 12:
                self.wpos = None; card.state = 'tran'
                ints |= ACD
            self.respond(card.status())
        elif idx in (17, 18):                                # read block(s)
            n = max(1, self.r[BYTCNT] // SECTOR) if idx == 18 else 1
            data = card.read(arg, n)
            if self.dma_on():
                self.copy_out(data)
                self.r[IDSTS] |= IDS_RI | IDS_NIS
            else:
                self.queue_read(data)
            self.respond(card.status())
            ints |= DTO
            if idx == 18 and v & (1 << 12): ints |= ACD     # auto stop
            result = f'lba {arg} x{n}' + (' dma' if self.dma_on() else '')
        elif idx in (24, 25):                                # write block(s)
            n = max(1, self.r[BYTCNT] // SECTOR) if idx == 25 else 1
            if self.dma_on():
                card.write(arg, self.copy_in(n * SECTOR))
                self.r[IDSTS] |= IDS_TI | IDS_NIS
                ints |= DTO
                if idx == 25 and v & (1 << 12): ints |= ACD
            else:
                self.wpos, self.wbuf = arg, bytearray()
                ints |= TXDR
            self.respond(card.status())
            result = f'lba {arg} x{n}' + (' dma' if self.dma_on() else '')
        elif idx == 6:                                       # SWITCH_FUNC: 64-byte status
            self.queue_read(card.switch_status(arg))
            self.respond(card.status()); ints |= DTO
        elif app and idx == 51:
            self.queue_read(card.scr()); self.respond(card.status()); ints |= DTO
        else:
            self.respond(card.status())
            result = 'unhandled'
        self.r[RINTSTS] |= ints
        self.note(name, arg, result)

    def queue_read(self, data):
        self.fifo.extend(struct.unpack('<%dI' % (len(data) // 4), data))
        self.r[RINTSTS] |= RXDR

    def flush_write(self):
        need = self.r[BYTCNT] or SECTOR
        if self.wpos is not None and len(self.wbuf) >= need:
            self.card.write(self.wpos, bytes(self.wbuf[:need]))
            self.note('write-data', self.wpos, f'{need} bytes')
            self.wpos, self.wbuf = None, bytearray()
            self.r[RINTSTS] |= DTO

    def note(self, name, arg, result=''):
        if len(self.cmdlog) < 3000:
            self.cmdlog.append(f'blk#{self.log():<10} {name:7} arg={arg:#010x} {result}')

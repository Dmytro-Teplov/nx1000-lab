"""JPEG codec block of the DRIMe III (0x800C0000), as far as the GUI needs it.

Interrupts: status 0x800C0018 (28 sources), clear by writing 1<<n to 0x800C0014, enable
0x800C0010, dispatcher 0xC009BC0C on VIC0 line 7. The GUI registers its "done" callback
(0xC0024F94, gives a semaphore it waits on for up to 500 ticks) on sources 0 and 3.

Decoder (0x800C1000): source address 0x800C1438 (virtual), byte count 0x800C1404,
start = write 1 to 0x800C1000. After a header parse the driver (0xC0026558) reads
  0x800C101C  error status (0 = OK)
  0x800C100C  (width << 16) | height
  0x800C1010  low nibble: 2 = 4:2:0, 1 = unsupported, other = 4:2:2
Decode pass (0xC00268D0-0xC0026A24): start = write 2 to 0x800C1000. Output is YCbCr
semi-planar, as set up by the driver:
  0x800C1410  (out_width << 16) | out_height
  0x800C1414  Y plane address      0x800C141C  Y stride
  0x800C1420  CbCr plane address   0x800C1430  CbCr stride (Cb, Cr interleaved)
  (0x800C1418 / 0x800C1424 point half-way down each plane)
4:2:2 halves chroma horizontally, 4:2:0 also vertically. The model decodes with Pillow.
Every start answers the header registers and raises source 0 ("done").
"""
import io

BASE = 0x800C0000
IRQ_LINE = 7


class Codec:
    def __init__(self, boot):
        self.boot, self.status, self.enable = boot, 0, 0
        self.regs = {}
        self.decodes = []

    def irq(self):
        return bool(self.status & self.enable)

    def read(self, off):
        if off == 0x18: return self.status
        if off == 0x10: return self.enable
        return self.regs.get(off)

    def write(self, off, v):
        if off == 0x10: self.enable = v
        elif off == 0x14: self.status &= ~v
        else: self.regs[off] = v
        if off == 0x1000 and v & 3:
            self.start(decode=bool(v & 2))

    def start(self, decode=False):
        src, n = self.regs.get(0x1438, 0), self.regs.get(0x1404, 0)
        w = h = 0
        fmt = 2
        try:
            from PIL import Image
            data = self.boot.mem_read_va(src, min(n, 4 << 20))
            im = Image.open(io.BytesIO(data))
            w, h = im.size
            ysamp = im.layer[0][1:3] if getattr(im, 'layer', None) else (2, 2)
            fmt = 2 if tuple(ysamp) == (2, 2) else 3
            err = 0
            if decode:
                self.decode(im, fmt)
        except Exception:
            err = 1
        self.regs[0x101C] = err
        self.regs[0x100C] = (w << 16) | h
        self.regs[0x1010] = fmt
        self.decodes.append((self.boot.icount, src, n, w, h, err if not decode else f'{err} decoded'))
        self.status |= 1                      # source 0: done

    def decode(self, im, fmt):
        r = self.regs
        ow, oh = (r.get(0x1410, 0) >> 16) & 0xFFFF, r.get(0x1410, 0) & 0xFFFF
        if not ow or not oh:
            ow, oh = im.size
        ya, ys = r.get(0x1414, 0), r.get(0x141C, ow) or ow
        ca, cs = r.get(0x1420, 0), r.get(0x1430, ow) or ow
        ycc = im.convert('YCbCr')
        if ycc.size != (ow, oh):
            ycc = ycc.resize((ow, oh))
        y, cb, cr = ycc.split()
        cw, ch = ow // 2, (oh // 2 if fmt == 2 else oh)
        cb, cr = cb.resize((cw, ch)), cr.resize((cw, ch))
        yb, cbb, crb = y.tobytes(), cb.tobytes(), cr.tobytes()
        for row in range(oh):
            self.boot.mem_write_va(ya + row * ys, yb[row * ow:(row + 1) * ow])
        inter = bytearray(cw * 2 * ch)
        inter[0::2], inter[1::2] = cbb, crb
        for row in range(ch):
            self.boot.mem_write_va(ca + row * cs, bytes(inter[row * cw * 2:(row + 1) * cw * 2]))

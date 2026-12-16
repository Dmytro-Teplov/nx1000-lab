"""Image pipeline (sensor interface / ISP) model for the NX1000 emulator, block at 0x800B0000.

What the firmware shows (1.15):
  VIC0 line 5 -> 0xC00CB8A4: 32 sources, status 0x800B0020, enable 0x800B0024 (set/clear helpers
                 0xC00CFF7C / 0xC00CFFC0), acknowledge by writing the bit to 0x800B0028
                 (0xC00D014C); per-source handlers in the table at 0xC11FE1EC.
                 Source 21 -> 0xC001E900 reads a second status at 0x800B0104 (sensor interface).
  VIC0 line 4 -> 0xC00D6A88: 7 sources, status 0x800B245C, acknowledged by writing 1s back
                 (0xC00D714C); handlers at 0xC11FED98 (1 and 6 post capture events).

Each "frame" sets the bits listed in FRAME (register offset -> bits). That list is what the
experiments below settle; see NOTES.md.
"""
BASE = 0x800B0000
SIZE = 0x4000
LINE_MAIN, LINE_AUX = 5, 4
FRAME_BLOCKS = 666_667                  # 30 frames per second at 20,000 blocks per ms


def parse_frame(spec):
    """'20=0x200000,104=0x100000' -> {0x20: 0x200000, 0x104: 0x100000}"""
    out = {}
    for part in filter(None, (spec or '').split(',')):
        k, v = part.split('=')
        out[int(k, 16)] = int(v, 0)
    return out


class Isp:
    def __init__(self, boot, frame_spec=None):
        self.boot = boot
        self.frame = parse_frame(frame_spec)
        self.st = {0x20: 0, 0x104: 0, 0x245C: 0}
        self.frames = 0
        self.log = []

    def mem(self, off):
        try:
            return int.from_bytes(self.boot.uc.mem_read(BASE + off, 4), 'little')
        except Exception:                 # page not touched by the firmware yet
            return 0

    def read(self, off):
        if off in self.st:
            return self.st[off]
        if off == 0x28:
            return 0
        return None

    def write(self, off, v):
        if off == 0x28:
            self.st[0x20] &= ~v
        elif off in (0x245C, 0x104):
            self.st[off] &= ~v

    def tick(self):
        """One frame: raise the configured sources."""
        if not self.frame:
            return
        self.frames += 1
        for off, bits in self.frame.items():
            self.st[off] = self.st.get(off, 0) | bits

    def lines(self):
        main = self.st[0x20] & self.mem(0x24)
        aux = self.st[0x245C]
        return {LINE_MAIN: bool(main), LINE_AUX: bool(aux)}

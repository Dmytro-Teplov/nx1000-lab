"""Capture the firmware's debug log calls (normally filtered out before they reach the UART).

Each entry is (function address, index of the format-string argument). Arguments are ARM EABI
varargs: r0-r3, then the stack. Formats are expanded printf-style (%d %u %x %s %c %p, width/flags).
These addresses are for 1.15.
"""
import re, struct
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import *

LOGGERS = {
    0xC02902A0: 2,     # AF/lens module log(module, level, fmt, ...)       e.g. "S1 AF : Detect Peak"
    0xC058C36C: 1,     # shutter log(obj, fmt, ...)                          "Receive Shutter Charge Permit"
    0xC056CD20: 2,     # capture log(obj, level, fmt, ...)                   "ShutterDrive has NOT finished"
    0xC0BBFCA4: 0,     # printf-like (fmt, ...)                              "CCapPreLiveview::OpenShutter -> error"
}
SPEC = re.compile(rb'%[-+ #0]*\d*(?:\.\d+)?(?:hh|h|ll|l|z)?([diuxXscpf%])')


def install(boot, sink, loggers=LOGGERS):
    def hook(uc, addr, size, idx):
        regs = [uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        sp = uc.reg_read(UC_ARM_REG_SP)
        args = regs[idx:] + list(struct.unpack('<16I', boot.mem_read_va(sp, 64)))
        try:
            fmt = boot.mem_read_va(args[0], 200).split(b'\0')[0]
        except Exception:
            return
        vals = iter(args[1:])
        def one(m):
            c = m.group(1)
            if c == b'%': return b'%'
            v = next(vals)
            if c == b's':
                try: return boot.mem_read_va(v, 120).split(b'\0')[0]
                except Exception: return b'<?>'
            if c == b'c': return bytes([v & 0xFF])
            if c in b'di': return str(v - (1 << 32) if v >> 31 else v).encode()
            if c == b'f': return b'<f>'
            if c in b'xXp': return f'{v:x}'.encode()
            return str(v).encode()
        try:
            text = SPEC.sub(one, fmt)
        except StopIteration:
            text = fmt
        text = re.sub(rb'\x1b\[[0-9;]*m', b'', text).decode('latin1').rstrip()
        sink(f'blk#{boot.icount} [{addr:#x}] {text}')
    for addr, idx in loggers.items():
        boot.uc.hook_add(UC_HOOK_CODE, hook, idx, begin=addr, end=addr)

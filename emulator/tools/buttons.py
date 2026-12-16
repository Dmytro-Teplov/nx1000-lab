"""Button model for the NX1000 emulator.

The key service (CKeyService, Key.cpp ~0xC012D000) reads the buttons in three ways:
  * GPIO pins (banks at 0x9004n000, data register +0x04, read by 0xC0085CC0):
        GPIO6.0 low  -> key 0x44E      GPIO6.1 low  -> key 0x44F
        GPIO4.9 high -> key 0x44D      GPIO4.15 high -> key 0x460
  * two resistor-ladder ADC channels (ADC at 0x900C0000, channel n result at
    0x900C003C + 4n, 10 bits, ~3300 mV full scale). The decoders (0xC012D4E0 ch2,
    0xC012D638 ch1) turn the reading into mV and look it up in windows centred on
    0, 550, 1100, 1650 and 2200 mV; anything else means "no key". Released = 1023.
        ch1: 0x451  0x453  0x45A  0x459  0x452
        ch2: 0x454  0x455  0x457  0x456  0x458
Key names come from pressing each key in the emulator and watching the GUI (see NOTES.md).

The mode dial (DialService, read by 0xC01294B0, debounced by GetModeDialImmediately 0xC01296D4) is
another resistor ladder on ADC channels 0 and 7: mV = raw*330//1023*10, windows "< 80" and
[601, 760) [1251, 1410) [1851, 2010) [2501, 2660). Channel 7 gives positions 5-9, channel 0 positions
0-4 and wins if both match; the position is stored at 0xC1201540.
"""
GPIO_BASE, ADC_BASE = 0x90040000, 0x900C0000
ADC_DATA = 0x3C
WINDOW_MV = [0, 550, 1100, 1650, 2200]

# key id -> how it is wired
WIRING = {
    0x44E: ('gpio', 6, 0, 0), 0x44F: ('gpio', 6, 1, 0),        # (bank, pin, pressed level)
    0x44D: ('gpio', 4, 9, 1), 0x460: ('gpio', 4, 15, 1),
}
for i, k in enumerate((0x451, 0x453, 0x45A, 0x459, 0x452)):
    WIRING[k] = ('adc', 1, WINDOW_MV[i])
for i, k in enumerate((0x454, 0x455, 0x457, 0x456, 0x458)):
    WIRING[k] = ('adc', 2, WINDOW_MV[i])

# Idle ADC readings. Channel 5 is the battery: the level code (0xC02ADBE4) treats raw > 892 as
# full, and a reading of 0 makes the battery averaging (0xC02AE3D4) assert, which kills the
# "Event Detect" task and with it all key polling.
ADC_DEFAULTS = {1: 1023, 2: 1023, 5: 950}

DIAL_MV = [40, 680, 1330, 1930, 2580]                  # centre of each window
DIAL_CH = (0, 7)                                        # positions 0-4 on ch0, 5-9 on ch7


def mv_to_raw(mv):
    raw = round(mv * 1023 / 3300)
    assert abs(raw * 330 // 1023 * 10 - mv) <= 20, mv   # what the firmware will compute
    return raw

# Names found by pressing each key in the emulator (in live view and inside the menu).
# UI key code = CSAFKeyEvent code. "?" = inferred, not confirmed on screen.
NAMES = {
    0x452: 'MENU',    # code 5: opens CAPPCaptureMenuState
    0x458: 'OK',      # code 11: opens the selected menu item
    0x454: 'UP',      # code 7
    0x455: 'DOWN',    # code 8
    0x457: 'LEFT',    # code 10 (live view: CAPPCaptureHotKeyState)
    0x456: 'RIGHT',   # code 9
    0x453: 'FN',      # code 6: CAPPCaptureFunctionState
    0x459: 'PLAY',    # code 12: playback ("No Image File")
    0x460: 'SMARTLINK',  # code 19: "[SMART LINK Button] Start the AutoShare feature"
    0x44D: 'POWER',   # code 0: CAPPUIPowerOffState
    0x451: 'REC',     # code 4: leaves the menu; movie record button?
    0x45A: 'DEL',     # code 13: no visible effect yet; delete/custom button?
    0x44E: 'S1',      # GPIO6.0: shutter half press? (no CSAFKeyEvent)
    0x44F: 'S2',      # GPIO6.1: shutter full press? (no CSAFKeyEvent)
}


def parse_key(s):
    s = s.strip()
    for k, n in NAMES.items():
        if n.lower() == s.lower():
            return k
    return int(s, 0)


class Buttons:
    def __init__(self, dial=0):
        self.pressed = set()
        self.dial = dial                                # mode dial position 0-9

    def press(self, key):
        if key not in WIRING:
            raise ValueError(f'unknown key {key:#x}')
        self.pressed.add(key)

    def release(self, key):
        self.pressed.discard(key)

    def gpio_read(self, bank, value):
        """Return GPIO bank data with the button pins driven to their current level."""
        for key, w in WIRING.items():
            if w[0] == 'gpio' and w[1] == bank:
                _, _, pin, active = w
                level = active if key in self.pressed else 1 - active
                value = (value & ~(1 << pin)) | (level << pin)
        return value

    def gpio_mask(self, bank):
        """Pins of a GPIO bank that are wired to buttons."""
        return sum(1 << w[2] for w in WIRING.values() if w[0] == 'gpio' and w[1] == bank)

    def adc_read(self, ch):
        if ch in DIAL_CH:
            lo, hi = DIAL_CH.index(ch) * 5, DIAL_CH.index(ch) * 5 + 5
            return mv_to_raw(DIAL_MV[self.dial - lo]) if lo <= self.dial < hi else 1023
        for key in self.pressed:
            w = WIRING[key]
            if w[0] == 'adc' and w[1] == ch:
                return round(w[2] * 1023 / 3300)
        return ADC_DEFAULTS.get(ch)                        # other channels: leave as they are


# Found by booting with each position (NOTES.md); the order matches the printed dial.
DIAL_NAMES = ['SMART', 'P', 'A', 'S', 'M', 'i', 'MAGIC', 'SCN', 'MOVIE', 'WIFI']


def parse_dial(s):
    s = str(s).strip()
    for i, n in enumerate(DIAL_NAMES):
        if n.lower() == s.lower():
            return i
    i = int(s, 0)
    if not 0 <= i < 10:
        raise ValueError(f'dial position {s} (0-9)')
    return i

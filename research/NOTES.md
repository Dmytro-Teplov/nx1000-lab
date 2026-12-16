# Samsung NX1000 firmware 01.15: analysis notes

Source: `original-firmware/` (`nx1000.bin` + `nx1000.Rom`). Neither file is encrypted or compressed.

## nx1000.bin: main firmware (30,539,776 bytes)

| Item | Value |
|---|---|
| SHA-1 | `1beb4b2ef42f9e63f86dc6a06261a73addc1d1d7` |
| CPU | 32-bit ARM, little-endian, ARM mode, **ARM926EJ-S (ARMv5TE)** (Samsung **DRIMe III** SoC). The image has no ARMv6 instructions (ldrex/rev/uxtb/cps: 0) but has ~6,500 ldrd/strd and ~110 smulxy (v5TE), and the cache code uses the ARM926-only "test, clean and invalidate" loop (`mrc p15,0,APSR_nzcv,c7,c14,3`) |
| OS | **VxWorks 6.6** (Wind River), built `Mar 10 2014, 09:28:11` |
| Load address | **`0xC0004000`** (file offset 0 = VA 0xC0004000) |
| Code/data end | file offset `0x1D1591A`, then zero padding to `0x1D20000` |
| Entry | offset 0x20 (MMU/CP15 setup), reaching `0xC000FBF4` via the branch at offset 0xB0 |

Header (the first 0x20 bytes are data, not code):

| Offset | Value | Meaning |
|---|---|---|
| 0x00 | `0xC0DDA044` | ptr to `"01.15"` (user version) |
| 0x04 | `0xC0DDA04C` | ptr to `"NX1000"` (model) |
| 0x08 | `0xC0DDA054` | ptr to `"NX1000_FW_X_F1403101"` (full version: 2014-03-10, build 1) |
| 0x0C | `0x20120527` | probably a board or platform date (2012-05-27) |
| 0x1C | `0xC1644000` | probably end of BSS or start of the heap |

There is no checksum or signature footer in the file. Whether ONBL2 or the updater checks a CRC still has to be confirmed. One string says "`-c means write regardless of crc`".

### Loading into Ghidra
Import as **Raw Binary** with language `ARM:LE:32:v5t` (ARMv5TE; pick the v5 variant your Ghidra offers) and base address `0xC0004000`. Create a function at `0xC0004020` and run auto-analysis.
Hundreds of C++ source paths and class names (`CAPP*State`, `CVersionInformation`, etc.) help with naming functions.

### Things worth looking at
- **Developer menu** (`CAPPDevelopmentMenuState`): FW UPDATE (body/lens/ext flash/DSP backup), SYSTEM PARAMETER, ADJUSTMENT CONTROL, LENS CONTROL, FACTORY DATA CHECK; also "DISABLE POWER SAVE" and "DISABLE CHINESE LANG". The key combo that opens it is not known yet.
- **SPID boot shell**: commands `lensopen`, `lensclose`, `tasklist`, `romfs write|format|dir`, `showdcflist`, `SHOWMMAP`, `CAPBURNING`… These are probably on a serial (UART) console.
- **Update paths on the SD card**: `/ext/sd0/nx1000.bin`, `/ext/sd0/nx1000.Rom`, `/ext/sd0/SPID.Rom`, `/ext/sd0/rom.txt`, `factory.bin` (factory downloader that formats OneNAND).
- The VxWorks shell, telnet login strings, iperf, and Broadcom BCM43362 Wi‑Fi (`wl`/`dhd` tools) are all built in.
- Factory calibration blocks: `ADJUST_WB_CHECKSUM`, `ADJUST_SENSOR_DEFECT_CHECKSUM`, … **Do not overwrite them.** They are unique to each camera.

## Hardware map (found by emulating the boot)

| Address | What | Evidence |
|---|---|---|
| `0xC0000000` | DRAM. VA 0 maps here (vector table at PA 0xC0000000); the image loads at +0x4000 | page tables at TTBR `0xC2118000` |
| `0x00000000` (phys) | **OneNAND** flash, seen by the firmware at virtual `0x10000000` (1 MB section → PA 0). Buffers at +0x0, registers at +0x1E000 | config from `0xC005B71C`; `ONLD` driver |
| `0x80010000` | **DMA**, VIC0 line 12. Ch0: LEN `+0x00`, CTRL `+0x04`, SRC `+0x08`, DST `+0x0C`; INT status/enable/clear `+0x18/+0x1C/+0x20`. CTRL bit 0 = start; bit 4 set = copy (`0x11`), clear = fill DST with the byte in bits 31:24. Takes **virtual** addresses | `0xC00A34B0` (copy), `0xC00A356C` (fill), ISR `0xC00CAD94` |
| `0x80011000` | **2D engine** that puts the GUI frame on screen: W `+0x14`, H `+0x18`, SRC `+0x24`, DST `+0x28`, start `+0x00` = 1 (not modelled; the emulator only records it) | `0xC009F2F8` |
| `0x800A0000` | **Display controller**, 640×480 (`+0x704`-`+0x70C` = `0x1E0`×`0x280`); layer A buffer `+0xA20` = `0xC6400000`, layer B `+0xB20` = `0xC65E0000` | `0xC002E558` |
| `0x800E0000`-`0x800E7FFF` | 8 × 1024-entry tables filled by the GUI at start (palettes / gamma LUTs?) | |
| `0x70000000` | VIC0, ARM PL190 interrupt controller | IntEnable/IntEnClear use; dispatcher `0xC0005108` |
| `0x70010000` | VIC1, second PL190 | same |
| `0x71000000` | System tick timer, **VIC0 line 1**, 1 kHz (prescale 99, reload 999, ack: write `+0x0C`) | sysClkEnable `0xC0004BD8`, sysClkInt `0xC0004B5C` |
| `0x90030000` | **UART0**, ARM PL011 serial console, VIC0 line 28 | DR/FR/IMSC/MIS/ICR use; TX drain `0xC0004798` |
| `0x90031000` | UART1, PL011 | same init |
| `0x9005n000` | Serial controller (I2C or SPI?), one page per channel; `+0x0C` bit 0 = done, bit 4 = busy | `0xC00898A8` |
| `0x9006n000` | Unknown controller; `+0x00` bit 4 polled as "done" | `0xC008CF4C` |
| `0x90070000` | Boot-mode strap: 1 = OneNAND boot | `0xC005B71C` |
| `0x60000000` | **SD card host**, Synopsys DesignWare Mobile Storage ("synopmob" = Linux dw_mmc), **VIC0 line 16**. FIFO at `+0x100`; block transfers through its internal DMA (IDMAC, descriptors at DBADDR `+0x88`, virtual addresses) | ISR `0xC00DA308` (registered `0xC00DA470`), init `0xC00D9F48`, card setup `0xC00DD06C` |
| `0x60010000` | Second dw_mmc host, used by the Broadcom BCM43362 Wi-Fi driver (SDIO) | driver code near `0xC19A0000` |

Interrupt lines on VIC0: 1 = timer, 4 = GPIO group, 12 = DMA, 16 = SD host, 28 = UART0, 29 = UART1.

Unicorn note: memory hooks and `mem_read`/`mem_write` use **physical** addresses. The MMU is on
from early boot (TTBR `0xC2118000`); RAM is mapped 1:1, but OneNAND is not.

## Internal flash (OneNAND + Samsung XSR 1.6.1)

The firmware supports the OneNAND parts in its table at `0xC1193B04` (KFM/KFG/KFN/KFH, 64-512 MB).
Its XSR partition table (built by `0xC008C8D4`) ends at block 998, which fits a **1 Gbit (1024 × 128 KB)**
chip, such as KFM1G16Q2A (device ID `0x30`). XSR keeps its control blocks in the reserved blocks 998-1023.

| XSR partition | Blocks | Contents |
|---|---|---|
| NBL1 (`0x00`, frozen) | 0 | bootloaders ONBL1 + ONBL2 |
| COPIEDOS (`0x03`, RO) | 1-280 | main firmware image (`nx1000.bin`) |
| FILESYSTEM1 (`0x09`, RO) | 281-902 | **RomFS**: built from `nx1000.Rom` by `romfs write`, see below |
| FILESYSTEM2-5 (`0x0A`-`0x0D`, RO) | 903-935 | small raw areas (906-907 read at boot; probably calibration) |
| FILESYSTEM (`0x08`, RW) | 956-997 | user file system: TFS4 on XSR STL |

**RomFS on flash** (writer `0xC0300CDC`, reader `0xC02FFCC8`). It is *not* a raw copy of the `.Rom` file:
- block 281: u32 count at 0, directory (0x90-byte entries) at 0x800, as in the `.Rom` header;
- each entry's `+0x88` = start block and `+0x8C` = start sector (512 B, absolute on the chip); the reader
  ignores `+0x80` (the `.Rom` offset) and reads block `+0x88` + pos/128 KB, after a bad-block skip list;
- file data from block 282 on, packed back to back, each file padded to a 2 KB page.

**Hardware ECC matters.** A real OneNAND writes an ECC code into spare bytes 8-10 of every sector when a page
is programmed with ECC on (SYS_CFG1 bit 8 clear). XSR's STL unit classifier (`0xC006FB04`) reads those bytes as
12 bit pairs, and if the pairs are not complementary (erased `0xFF`) it treats the unit as never written. Without
ECC bytes the STL dropped the live log unit at every boot, the user file system mount failed (code 2), the
cleanup closed the shared XSR volume, and every later RomFS read failed. The model writes a 12-bit parity with
each bit next to its complement (`onenand.sector_ecc`); only the hardware checks the code itself.

Other driver details the model had to match: cache read (`0x0E` start, `0x0C` finish; the first page comes from
START_ADDR3/4, the prefetch from START_ADDR1/8), erase verify `0x71`, and the NAND-core reset (`0xF0`) keeps
block lock state.

**GetImgInfo** (`0xC02C7C34`, boot task) reads one sector at absolute sector `0xFC` = block 0 page 63: the image
information record at the end of the bootloader block. It is blank in the emulated flash; the read now succeeds.

Making a flash image:
1. Let the firmware's **factory downloader** (`0xC02CC2C4`, "SPID Firmware DownLoader") format a blank flash:
   `--call-at 0xc02c7c34:0xc02cc2c4`. It erases all blocks, runs Low Format (XSR) and Format (STL + TFS4), mounts,
   then stops because no SD card holds firmware. Result: `emulator/data/flash_formatted/`.
   (The other helper, `0xC00DE484`, formats too, but its file system does not mount on the next boot.)
2. `emulator/tools/build_flash.py emulator/data/flash_formatted emulator/data/flash_stock --rom …/nx1000.Rom --bin …/nx1000.bin`
   writes `nx1000.bin` into COPIEDOS and builds the RomFS layout above, with ECC bytes on every page.

## SD card

The SD driver's card checks (what the model in `emulator/tools/sdmmc.py` had to get right):
- ACMD41 OCR `0xC0FF8000` (SDHC), CSD v2.0, SCR advertising 4-bit bus;
- `CMD6` switch status (`0xC00DBC44`): bytes 12-13 must advertise high speed (bit 1), byte 16 = selected function,
  byte 17 = version 1, bytes 0-1 (max current) non-zero;
- after `ACMD6` (4-bit bus) the driver reads `ACMD13` SD status and checks bits 511:510 = `10`; if not, it falls back
  to 1-bit and the final check `0xC00DCFB0` rejects the card (`host[0x68]` = bus width must be non-zero; capacity
  256 MB-2 TB);
- block reads/writes are `CMD18`/`CMD25` + `CMD12` through IDMAC; writes are followed by `ACMD22`.

Behaviour: a blank card brings up "Delete All Data 0 MB / 0 MB, Yes / No" (format prompt). A FAT32 card mounts;
on first use the camera creates `/DCIM/` and `/MISC/` and shows 784 shots left (4 GB, 20M). Firmware files in
the root (`NX1000.BIN`, `NX1000.ROM`) are not looked at during boot: updates start from the menu.

Tools: `emulator/tools/make_sdcard.py OUT.img [--size 4G] [FILE[=NAME] ...]` (FAT32 image, sparse, optional files in the
root), `emulator/tools/ls_sdcard.py card.img [--extract DIR]` (list / extract files the firmware wrote).

## Emulator (`emulator/tools/emu_boot.py`)

Unicorn (ARM926) with small models of the VIC, the timer, the PL011 UART, the DMA engine (copy and fill) and
the OneNAND chip (`emulator/tools/onenand.py`; storage is a folder of `blk_NNNN.bin` files, saved on exit). It boots the
kernel, delivers timer ticks, prints the serial console, and hands CPU faults to VxWorks's
own exception vectors. A "poll breaker" flips the bits of any unmodelled register that one
instruction keeps polling.

```
.venv/bin/python emulator/tools/emu_boot.py original-firmware/nx1000.bin --flash emulator/data/flash_stock \
    --blocks 60000000 --log research/work/emu_out/report.txt --console research/work/emu_out/console.bin
```
Options: `--input "cmd"` types a line at the next prompt (repeatable); `--interactive` reads lines from stdin;
`--flash DIR` is the OneNAND contents (blank if omitted); `--onenand-id` (default `0x30`);
`--call-at WHERE:FUNC` calls a firmware function from a task once WHERE is reached, then resumes;
`--screenshot out.png` saves the last full GUI frame (640×480 RGBA, row stride 4096 bytes) when the run ends;
`--sd card.img` attaches an SD card (`--sd-size` for a new blank image; omit for no card);
`--skip FROM:TO` jumps over code (for experiments).
The report lists every OneNAND operation by type and block, DMA transfers, faults, and hardware accesses.
Helpers: `research/tools/disasm.py IMAGE VA [N]` (resolves literal-pool loads), `research/tools/xref.py IMAGE VALUE…` (finds code
that loads a constant), `research/tools/callers.py IMAGE ADDR…` (finds B/BL to an address), `research/tools/trace.py IMAGE --flash DIR
ADDR:label…` (prints registers each time execution reaches an address), `research/tools/calltrace.py IMAGE START END …`
(every call inside one function with arguments and results), `emulator/tools/rgba_png.py` (raw pixels → PNG).

How far it gets now (with `flash_full` and a FAT32 `--sd` card): the camera boots to its **Smart Auto live-view
overlay** with no errors, mounts the SD card, creates `/DCIM` and `/MISC`, and shows the shots-remaining counter
(`research/work/emu_out/screen_sd.png`). Without a card it shows "Card Error". The kernel, OneNAND/XSR, the user file system (mounts), the RomFS and the
demand-loaded `skin.bin` all work, and the GUI draws a frame: 20M, sRGB, flash off, the Smart Auto scene icons
and a "Card Error" popup (no SD card). See `research/work/emu_out/screen.png`. The GUI draws into `0xC4900000` and asks the 2D
engine to copy it to display layer A.

The GUI's skin is demand-loaded: `0xC017F464` sets up a page cache over `skin.bin` (512-byte pages, callback
`0xC0183C2C`), and `0xC017F538` loads missing pages. Resources are found by hashed ID through the table at
`*0xC120D174` (lookup `0xC018725C` → `0xC078856C`).

## nx1000.Rom: resource archive (77,537,833 bytes)

Simple table format (little-endian). Unpack it with `custom-firmware/tools/nx_rom_extract.py`; the output is in `research/work/extracted/rom/`.

```
0x000  u32 count (138)
0x800  count × 0x90-byte entries: char name[0x80]; u32 offset; u32 size; u32 0; u32 0
data   0x800-aligned blobs
```

Contents: UI skins (`skin.bin`, `hdmi_skin*.bin`, `network_skin.bin`; their own container format, not decoded yet), shutter `.snd`, slideshow MP3s, Art-filter assets (`ADE_*.RAW/JPG`), template JPGs, menu backgrounds, Chinese IME dictionaries, and the bootloaders **`ONBL1.bin`** (948 B, first-stage ARM) and **`ONBL2.bin`** (39 KB, second stage with FAT32 and the SD updater; it also names nx20/nx210/nx250 files).

## Safety
- Flashing a modified `nx1000.bin` can brick the camera, and there is no known unbrick path except possibly JTAG or UART. Study the update/CRC path in ONBL2 and the main firmware before you flash anything.
- Back up first: the developer menu has a "DSP FW BACKUP" entry.

## Buttons and menus

Key wiring (CSAFKeyEvent code in brackets; modelled in `emulator/tools/buttons.py`):
- ADC at `0x900C0000` (channel n result `+0x3C + 4n`, 10-bit ≈ 3300 mV). Ladders with windows at 0/550/1100/1650/2200 mV:
  ch1: REC? `0x451`[4], FN `0x453`[6], DEL? `0x45A`[13], PLAY `0x459`[12], MENU `0x452`[5];
  ch2: UP `0x454`[7], DOWN `0x455`[8], LEFT `0x457`[10], RIGHT `0x456`[9], OK `0x458`[11]. Released = raw 1023.
- GPIO (banks `0x9004n000`, data `+0x04`): POWER GPIO4.9 high `0x44D`[0], SMART LINK GPIO4.15 high `0x460`[19],
  shutter half/full (inferred) GPIO6.0 / GPIO6.1 low `0x44E` / `0x44F` (they produce no CSAFKeyEvent).
- ADC channel 5 is the battery (raw > 892 = full; the model uses 950).

What had to be added before the UI would react:
1. Serial controller interrupts (`0x9005n000`; ISR `0xC0089974`; ch1 → VIC0 27, ch2 → VIC1 3, ch7 → VIC1 8). The
   "Event Detect" task (the only key poller) blocked in a channel-7 transfer waiting for its interrupt.
2. A non-zero battery reading: a 0 makes the battery averaging (`0xC02AE3D4`) assert, killing "Event Detect".
3. "Blit done": the 2D engine at `0x80011000` is DMA channel 1; the GUI waits up to 1 s per blit for DMA status bit 1.
4. Blits actually copied to the display layers (A `0x800A0A20`, B `0x800A0B20`, 4096-byte rows); screenshots
   composite the layers like the LCD.
5. The JPEG codec (`0x800C0000`, `emulator/tools/codec.py`, VIC0 line 7): menus decode JPEG backgrounds from the RomFS. Header
   parse (start = 1 at `+0x1000`) answers `+0x1C` error, `+0x0C` (w<<16)|h, `+0x10` sampling; decode (start = 2) writes
   YCbCr semi-planar to `+0x1414` (Y) / `+0x1420` (CbCr) using Pillow.

Useful UI facts: key events go `CKeyService` → `CSAFKeyEvent(code, action)` (`0xC017A888`) → the UI state's handler
(live view: `0xC0470C4C`). `0xC051DFD0` prints the current UI/GUI state (call it with `--call-at WHERE:0xc051dfd0@BLK`).
Live view = `CAPPCaptureLiveViewState`; MENU → `CAPPCaptureMenuState`.

Menu path to the firmware updater: MENU, RIGHT ×5 (Settings page 3), UP (Device Information), OK, OK (Firmware Update),
OK (Body Firmware) → "Body Upgrade? 01.15 > 01.15 Yes/No". The camera reads the version from the `.BIN` on the card:
a copy with the string at file offset `0xDD6044` changed to "01.99" shows "01.15 > 01.99" (`research/work/emu_out/fwupdate99/`).
Device Information also shows MAC FF:FF:FF:FF:FF:FF (no Wi-Fi chip) and no lens firmware (no lens).

Tools: `emulator/tools/key_script.py OUTDIR "MENU RIGHT shot …" [--gap 8M] [--sd card.img]` (scripted presses + screenshots),
`research/tools/press_test.sh KEY`, `research/tools/menu_key_test.sh KEY`, `custom-firmware/tools/contact_sheet.py` (tile screenshots, needs Pillow).
Emulator options: `--key BLK:KEY[:HOLD]` (names or ids), `--shot BLK:png`, `--scratch`, `--call-at WHERE:FUNC@BLK`.
The report lists button events, UI key events and JPEG decodes.

Release shell commands exist (`[spid@release_shell]$`: chuistate/chguistate, `ui <cmd> <param>`), but the serial
shell does not answer yet.

## Interactive emulator (browser)

`emulator/tools/emu_gui.py` runs the emulator in a background thread and serves http://localhost:8765/ with the live
LCD (refreshed every 1M blocks), clickable NX1000 buttons and keyboard shortcuts (arrows, Enter = OK, M, F, P, D, R,
Space = shutter, H = half-press toggle), plus the serial console. Start it with
`emulator/start.sh` (see `emulator/README.md`) or `.venv/bin/python emulator/tools/emu_gui.py`.
Flash and SD writes stay in memory unless `--keep` is given; `--sd` picks another card image.
Speed: capped at real time (`--max-speed 1`; 0 = no cap). Boot to live view takes a few seconds and the menu
appears within about 2 s of pressing MENU. See "Emulator speed" below.

## Custom firmware

`custom-firmware/tools/patch_fw.py BASE.bin OUT.bin --version 01.16 [--patches list.txt]` builds a modified image. `--version`
changes all five copies of the version string in 1.15 (`0xC0CA0B04`, `0xC0CA1B3C`, `0xC0D27EB8`, `0xC0DDA008`,
`0xC0DDA044` = the header one). Changing only the header copy makes the update prompt show the new number while
Device Information still shows 01.15. Patch lines are `ADDRESS EXPECTED_HEX NEW_HEX`; the expected bytes are checked.

Run a custom image with `emulator/tools/emu_gui.py --image research/work/old_builds/nx1000_v116.bin` or `key_script.py … --image …`.
`research/work/old_builds/nx1000_v116.bin` (version only) boots normally and shows Body Firmware 01.16.

Update menu rule (seen in the emulator): Firmware Update is offered only when the card's version is the same or
newer than the running one (1.15 → 1.15 offered; 1.16 running with a 1.15 card: greyed out). So going back from a
custom 1.16 to stock needs the stock code relabelled with a version ≥ 1.16.

Not known yet: what the updater checks after "Yes" (checksums, the `.ROM`, ONBL2), and how it writes the flash.
The emulator loads the `.bin` straight into RAM; it does not yet boot through ONBL1/ONBL2 from the flash.

## "Processing" lock while saving

- Pending-shot counter: UI status item 5 (`0xc0489950(5)`, word at `0xc1fb3108`). +1 in `0xc048a24c` (shot start),
  -1 in `0xc048a2a4`, called only by `0xc0467610` (CAPPCaptureMainState, CSAFCallbackEvent `0x74` = save done).
- Gate: `0xc046c380` (live view key handler). While the counter is > 0 it refuses key codes 4-6, 8-11 and 19
  (REC, MENU, FN, DOWN, RIGHT, LEFT, OK, SMART LINK); UP, PLAY, DEL pass. Jump table at `0xc046c444` (code - 4).
- Patch `custom-firmware/patches/unlock_fn.patch.txt` (one word) allows FN only. Emulator, counter forced with
  `--call-at 0xc0470c4c:0xc048a24c`: stock shows "Processing"; patched opens the Fn menu and navigation works;
  MENU stays locked.
- Save done is still counted with a menu open: Fn menu (`CAPPCaptureFunctionState`, `0xc0481eec`) and the Menu
  state handler (`0xc04e07c4`) pass event `0x74` to the parent state (static reading, not run).
- The back-end file writer (`CFileProcess`, `0xc0561ea8`) works from a per-shot job object; no settings reads were
  found in the capture/back-end classes apart from one at `0xc05a708c`. UI-layer setting writes (`0xc037df40`) are
  plain stores. File numbering code (`0xc034d49c`) reads settings `0x4b1`/`0x4b2`.
- Not traced: what the hardware is told when a changed setting is applied on leaving the menu during a save.

## Updater and bootloader (static reading; nothing here has been run)

Boot: `ONBL1` (block 0 page 0) copies the pages after it to `0xB0000000`; `ONBL2` loads the main image and jumps to
`0xC0004020`. The image information record is at sector `0xFC`.

**Menu update** (`CBISoftwareUpdate`, `0xc01c3e9c` -> `0xc01c3b38` -> writer `0xc02c0e94`):
- `checkNewFWFile` (`0xc01c1ec8`) looks for `nx1000.bin` / `nx1000.Rom`; version string compare at `0xc01c2e4c`.
  No checksum, signature or read-back compare found.
- Order: (1) erase image blocks (start 1, limit 280; `0xc02c0d20`); (2) take ONBL1/ONBL2 from the card root if
  present, else read the resident ones from flash; (3) **erase block 0**, rewrite ONBL1, ONBL2 and the info record
  (magic `0x20120529`, size); (4) write the image; then the RomFS (`0xc01c3dcc`).
- So power loss during the update can leave no bootloader, or a partial image with a record claiming full size.

**`ONBL2.bin` from the .Rom** (may differ from the one installed in a camera):
- Flashes from SD only if the info record magic is `0x20110815` (`0xb0003468`). Only ONBL2 itself writes that value
  (before its data, as a retry flag). No key combination for recovery was found.
- Its SD writer (`0xb0006258`) allows 230 blocks; 01.15 needs 233, so it would refuse this image.
- No image checksum on normal boot.

Bootloader version = word at image offset 4 (ONBL1 `0x52`, ONBL2 `0x60` in the .Rom). The firmware has an info
screen text "ONBL1/ONBL2 Version" (`0xc03954xx`); how to reach it is not known.

## UI skin (look of the menus)

The UI graphics, menu text and font live in `nx1000.Rom`: `skin.bin` (main UI), `network_skin.bin` (Wi-Fi
screens), `hdmi_skin.bin` / `hdmi_skin_720.bin` (TV output). All four have the same layout; see the docstring of
`custom-firmware/tools/skin_tool.py`. Sections: 0 images (RGBA, per-row run-length; type 2 raw), 1 strings (22 languages,
UTF-16; table 0 Korean, 1 English), 2 OpenType font, 3 screen layouts, 4-5 tables.

Workflow:

    custom-firmware/tools/skin_tool.py unpack research/work/extracted/rom/skin.bin skin          # skin/images/NNNN.png, skin/text/NN.txt, skin/font.otf
    custom-firmware/tools/skin_tool.py sheet skin sheet.png 0 200                  # contact sheet with image numbers
    ... edit PNGs (same size; pure magenta FF00FF = transparent in most icons) or text lines "ID<TAB>text" ...
    custom-firmware/tools/skin_tool.py pack skin custom-firmware/work/skin.bin
    custom-firmware/tools/rom_replace.py original-firmware/nx1000.Rom custom-firmware/work/nx1000.Rom skin.bin=custom-firmware/work/skin.bin
    emulator/tools/build_flash.py emulator/data/flash_stock research/work/emu_out/flash_skin --rom custom-firmware/work/nx1000.Rom
    emulator/tools/emu_gui.py --flash research/work/emu_out/flash_skin                    # or key_script.py ... --flash research/work/emu_out/flash_skin

Checks: unpack+pack of all four skins and `rom_replace.py` with the original file both give byte-identical
files; the run-length encoder matches Samsung's output for 2,619 of 2,641 images (the rest decode identically).
Demo (`research/work/emu_out/skin_demo`, hue rotated 180°, two English strings renamed) boots and shows an orange menu bar.
Some colours are not in images (value text such as "NTSC" stays blue): they are in section 3 or in code.
Room: the RomFS partition holds 81,395,712 bytes; the stock `.Rom` leaves about 3.8 MB free.
Not done: replacing the font (section 2 is exported as `font.otf` only), editing layouts (section 3).

## Emulator speed

The first version called Python after every ARM basic block (≈4.1 instructions) to drive the timer, keys and
screenshots: 0.031× real time. Now (default) the CPU runs natively in chunks of up to one timer tick
(`emu_start(count = blocks × 4)`), and devices, IRQs, key events and screenshots are serviced between chunks.
VxWorks' idle loop (`0xC0C3C1C0` in 1.15: `ldr lr,[sb]; cmp lr,#0; beq`, found by byte pattern so other builds
work) takes 96% of the CPU on live view; when it is reached the emulator jumps to the next timer tick or event.

| run (same flash/SD)                    | before  | after  |
|----------------------------------------|---------|--------|
| boot, 40M blocks (2 s of camera time)  | 64.3 s  | 4.0 s  |
| boot + 8 menu keys, 94M blocks (4.7 s) | ~150 s (est.) | 6.5 s |

Results are unchanged: the 40M-block screen is pixel-identical (7,531 vs 7,534 IRQs); the 5 screenshots of the
menu run are pixel-identical with the same 16 UI key events. Remaining time: ~75% Unicorn native execution,
~25% Python register handlers (407k MMIO accesses on that run). `--exact` restores the per-block hook (exact
block counts, hot-loop detection, block trail in the report); trace.py/calltrace.py timestamps are now per chunk.

## Mode dial

`DialService` (`CSAFModeDialEvent`) reads the dial with `0xC01294B0`: ADC channels 0 and 7 are another resistor
ladder. The reading is converted with `mV = raw*330//1023*10` and matched against `< 80`, `[601,760)`,
`[1251,1410)`, `[1851,2010)`, `[2501,2660)`. Channel 7 gives positions 5–9 and channel 0 gives 0–4 (channel 0 is
checked last and wins). The result is stored at `0xC1201540`. `GetModeDialImmediately` (`0xC01296D4`) wants 3 equal
readings in a row. The dial is polled every 20 ms.

| pos | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|-----|---|---|---|---|---|---|---|---|---|---|
| mode | SMART | P | A | S | M | i-Function | Magic | Scene | Movie | Wi-Fi |

Found by booting with each position; the order is the printed dial's order (counter-clockwise). Before this
model both channels read 0, which is position 0 (SMART). Turning the dial while running shows the mode guide
(animated strip + description) about 0.8 s of camera time later; the firmware sees the new value within 1 ms.

Emulator: `emu_boot.py --dial BLK:POS` (name or number, e.g. `--dial 0:M --dial 60000000:SCN`); `buttons.Buttons.dial`.
GUI: round dial above the buttons: scroll over it, click a mode, or press `[` / `]`; `POST /dial?pos=P`.

## Shutter button (work in progress)

**Wiring:** the shutter keys are interrupt-driven, not polled. Half press (S1, key 0x44E) is GPIO6.0 and full
press (S2, 0x44F) is GPIO6.1, both active low. The key service (`0xC012E140`) works like this:
- arms the pin with `0xC0085FCC(bank, pin, level)`, which writes `+0x0C`, and enables it via `+0x08`;
- the bank ISR `0xC0086158` reads pending pins from `+0x10`, clears the enable bit, and calls the handler;
- the handler reads the pin and flips the level so the release is caught too.

Bank 6 uses intConnect vector 0x39 (VIC1 line 25); bank 7 uses 0x3A (line 26). The emulator models a wired pin as
pending while enabled and level == `+0x0C` bit (`Boot.gpio_pending`). Before this, presses never reached the firmware.

**Lens check:** with no lens the live-view S2 handler (`0xC0472DB4`) cancels and shows "Check the lens."
(popup 0x1E5 → message 0xEB → string 1328), unless setting 0x2D is set. Setting 0x2D is read through getter
`0xC037D930`, store 3, and is the service menu's "(7) NO LENS RELEASE ENABLE". The hidden "*** CS MENU ***" table
is at `0xC1350AAC` (FW update, system parameters, adjustments, lens control). `--no-lens-release` (emu_boot and
emu_gui) makes the getter return 1 for 0x2D; the bytes are checked first.

**Where it stops:** with that flag on, S2 is accepted, but no capture follows. Nothing reaches AF, the shutter or
the JPEG encoder, and the module loggers (`research/tools/fwlog.py`) stay silent. Most likely cause: there is no image
sensor model, so there are no frame/VD interrupts or image data. Live view is black for the same reason, and AF,
AE and the shutter sequence (`Start_Shutter_VDTrigger`) are timed by sensor frames.

**Next steps for a real capture:**
- sensor/ISP frame interrupts and buffers;
- shutter motor driver feedback (Copal AFE3141 / Allegro drivers, "Shutter doesn't find initial position");
- JPEG *encode* in the codec model;
- then the file write.

**Tools:** `research/tools/fwlog.py` hooks the firmware's own debug loggers (AF `0xC02902A0`, shutter `0xC058C36C`,
capture `0xC056CD20`, printf `0xC0BBFCA4`) and prints their formatted messages.

## Image pipeline (sensor emulation, in progress)

Interrupt handlers installed at live view (intConnect table `0xC1193FEC`: arg, handler per vector) that the
emulator never raised: VIC0 lines 4, 5, 6 (`0x800D0000`), 13 (`0x60020000`), 21 (`0x80048000`) and 24 (`0x90060000`),
plus VIC1 line 5 (serial ch4).

The image pipeline is the block at `0x800B0000` (`emulator/tools/isp.py`, experimental, off by default):
- **VIC0 line 5** → `0xC00CB8A4`. 32 sources; status `+0x20`, enable `+0x24` (bits 20 and 21 at live view),
  acknowledge by writing the bit to `+0x28`. Handlers are in `0xC11FE1EC`; at live view bits
  0, 3, 6, 9–12, 17–27 have one.
  - Source 20 (`0xC00D496C`) reads statistics words (`+0x2C9C`, `+0x2CA0`, `+0x2EB0`) into an 8-entry ring:
    AE/AF measurements.
  - Source 21 (`0xC001E900`) dispatches on a second status at `+0x104` (sensor interface; bits 21, 20, 17, 18,
    15, 16, 19).
  - Source 3 (`0xC05B9A70`) posts capture event 8.
- **VIC0 line 4** → `0xC00D6A88`. 7 sources; status `+0x245C` (W1C), handlers at `0xC11FED98`.
  - Sources 1 and 6 post capture events 2 and 1 to the capture event group `0xC137C964`/`0xC137C974`, the
    capture module next to `Start_Shutter_VDTrigger`.
  - The registers are written from a shadow copy (`0xC1F64968`), so which bits enable what is still unclear.
    Raising its sources at live view crashed: a handler that was not installed yet was called.

Live view is set up at boot (`Start_PP_LiveView`, `0xC00CBBF4`), so the pre-processor is waiting for frames.
Raising sources 20/21 per frame (`--isp-frame 20=0x300000`) is accepted, but changes nothing visible yet.

Save path for a higher-level approach: DCF names `/ext/sd0/DCIM/%03dPHOTO`, `SAM_%04d.JPG`;
`CallbackSaveDone`, `DSControllerSaveImage…`.

## UI revamp (flat style, images only)

Target: `custom-firmware/reference_menu.png`. Flat near-black, indigo accent `#6758F5` (light `#A39BF8`), card `#2A2D35`,
divider `#353639`, dim `#9599A6`, text `#F3F4F9`, rounded cards and outline icons.

Build (`custom-firmware/build.sh` runs all of this):

    custom-firmware/tools/skin_tool.py unpack research/work/extracted/rom/skin.bin custom-firmware/work/orig_skin            (and network_skin.bin -> custom-firmware/work/orig_network_skin)
    custom-firmware/tools/restyle.py custom-firmware/work/orig_skin custom-firmware/work/reference --palette reference --parts
    custom-firmware/tools/restyle.py custom-firmware/work/orig_network_skin custom-firmware/work/reference_net --palette reference --parts --skin network_skin
    custom-firmware/tools/skin_tool.py pack custom-firmware/work/reference custom-firmware/work/skin_flat.bin
    custom-firmware/tools/skin_tool.py pack custom-firmware/work/reference_net custom-firmware/work/network_skin_flat.bin
    custom-firmware/tools/rom_replace.py original-firmware/nx1000.Rom custom-firmware/out/sdcard/nx1000.Rom skin.bin=custom-firmware/work/skin_flat.bin network_skin.bin=custom-firmware/work/network_skin_flat.bin
    emulator/tools/build_flash.py emulator/data/flash_stock emulator/data/flash_custom --rom custom-firmware/out/sdcard/nx1000.Rom
    emulator/tools/emu_gui.py --flash emulator/data/flash_custom

**Rules** (`custom-firmware/tools/restyle.py`):
- Gradients and bevels are merged into flat regions; outlines and strokes stay.
- Neutrals keep their lightness. Text is drawn by the firmware in fixed colours: light dialogs stay light, dark
  bars dark.
- Saturated blue/cyan becomes the accent. It is solid when blue fills an icon, light for details on small icons.
- Muted colours (film, wood) keep their hue.

**Exceptions:**
- Semantic colours (WB A/G/M/B, colour charts, swatches, RGB/hue bars) are untouched.
- Photo tiles (90x110) and app/brand logo tiles (106x104, 111x112): only the selection frame is recoloured.
- Music disc art (230x230) is untouched.

**Hand-drawn parts** (`custom-firmware/tools/restyle_parts.py`, by index, 4x supersampled, UI font SDIC_GP_US):
- menu tab bar and footer;
- rounded tab card;
- outline tab icons (camera, movie, person, settings, target, play, globe, cloud, multi-play);
- page square and digits;
- inset rounded selection bar;
- outlined key caps (auto for glossy 84x47 caps, drawn D-pad caps);
- mode-dial strip: dark card, dim neighbours, indigo current tile.

The firmware draws these with the magenta key and no alpha blending, so edges are pre-blended onto the colour
underneath (black, or the card).

**Findings:**
- Menu rows are cleared to pure black by the firmware (no image), so a soft-black list and row dividers are not
  possible with images.
- Value text such as "On" is drawn by code in blue.
- `custom-firmware/tools/which_images.py` lists the skin images a screen uses, by watching reads of the image table in RAM
  (skin.bin is loaded at `0xC4CC000C`).
- Font: `skin_tool.py` now exports it correctly (TrueType at section 2 `+0x14`, length at `+0x10`).

**Review:** every image was checked on before/after sheets (`custom-firmware/work/old_revamp/review/r_*.png`, `n_*.png`); screens are in
`custom-firmware/work/old_revamp/sheets/final_tour.png`.

**Result:** skin.bin 19.96 → 18.03 MB, network_skin.bin 20.50 → 17.82 MB; the `.Rom` leaves 8.5 MB of the
partition free. `hdmi_skin*.bin` (TV output) are not restyled yet.

Revision 2 (user feedback):
- **Shorter tab card:** it now hugs the icon, page numbers and label (x 44..243 of 295).
- **No outline halos on icons.** The dark ring reached from the icon's outer transparent area (up to 3 px) is
  removed. For selected icons the blue ring was the "selected" cue, so their glyph is tinted light indigo instead.
  Dimmed icons become mid grey so they stay visible. Guards keep all-dark icons, blue-filled icons and inner
  details (battery bars) intact.
- **Filled tiles, no outlines.** Fn panel tiles, EV/ISO strips and sub-menu panels (`TILES` in restyle.py) are
  filled rounded boxes: grey `#32353E` (lighter `#40444F` for light originals), or indigo when the original
  glowed (selected). Their content (scale numbers, ticks, pointer) is lifted out of the original.
- **Photo and app tiles:** the selection glow is a crisp 3-px indigo border.

Revision 3:
- **Menu header icons:** back to the original shapes, rendered flat white (`flat_white` in restyle_parts.py).
  Shading is flattened, the outline ring is dropped, and dark inner details become cut-outs. This covers
  skin.bin 885/886/887/892/893 and network_skin.bin 848–857.
- **Value strips** (shutter/aperture selectors in M/S/A, skin.bin 1693/1741/1742/1743): the centre glow, pointer
  and tick ruler are gone. A flat tile (indigo when selected) carries one white 2-px centre line, broken around
  the middle third where the firmware draws the chosen value.

Revision 4:
- **Value strips:** the centre line is replaced by a small white dot (r 2.6 px, anti-aliased) centred above the
  numbers.
- **Menu value icons are white**, so they read on the indigo selection bar as well as on black. These are the
  blue-filled icons on the colour key; mode icons on black keep the indigo body. Halo removal is skipped for
  them, since they never had an outline. Battery level bars are always white (`WHITE_FILL`).

Revision 5:
- **Battery icons are pills** (`battery_pill` / `BATTERY` in restyle_parts.py): a rounded outline with one
  continuous charge bar for 1/3, 2/3 and full, and red with a small sliver for low. Covers skin.bin 10–14 and
  network_skin.bin 2–6, 93–95, 283–287 and 308–312.
- **Aperture shows no values in the Fn panel:** the original UI does the same in the emulator. No lens is
  emulated ("F--"), so the camera has no aperture range to list. This is not a skin problem.

## Launcher

`emulator/start.sh` (or double-click `emulator/start.command` on a Mac); details in `emulator/README.md`.
- Builds the emulator's flash and SD images on first run (`emulator/setup.sh`) from `original-firmware/`.
- Starts `emulator/tools/emu_gui.py` on the first free port from 8765 and opens `emulator/open.html`, a
  bookmarkable page that finds the emulator on ports 8765-8784 (it loads `/nx1000-emulator.png` from each)
  and shows it in a full-window frame, reconnecting by itself after a restart.
- Uses the custom UI flash (`emulator/data/flash_custom`) if it exists; `--stock` selects the original UI.
- Other options are passed to emu_gui (`--keep`, `--max-speed 2`, `--no-lens-release`, ...).

## UI font: Atkinson Hyperlegible

The camera's font (section 2 of each skin, TrueType "SDIC_GP_US", UPM 2048, 49,508 glyphs) covers CJK,
Hangul, Arabic, Hebrew, Cyrillic, Greek and more. Atkinson Hyperlegible only covers Latin (342 code points).

`custom-firmware/tools/font_merge.py CAMERA_FONT DONOR OUT --scale S` therefore *merges* the two:
- Atkinson's Latin, digits, punctuation and currency glyphs (298) replace the camera's own;
- composites are decomposed and hints dropped; everything else stays.

`skin_tool.py pack` rebuilds section 2 when `DIR/font.otf` differs from the original. The layout is
u32 section size, 1, 0x10, 0xBAADF00D, u32 font length, then the font padded to 4.

Chosen: **Bold, scale 2.3** in both skins (font from the Flash_Dimension project, `custom-firmware/fonts/`).
- Scale 2.5 matched the old text height but made the Wi-Fi tile label "MobileLink" wrap mid-word;
  2.3 fits.
- Keeping exactly the old widths would need about 2.03 (Bold) or 2.17 (Regular).
- Other languages with long Latin strings (e.g. German) were not checked yet.

Revision 6: **popups and dialogs** (`popup_panel` / `POPUPS` in restyle_parts.py) are flat rounded panels
(radius 18) with no outline.
- Dark help popups (skin.bin 1083/2545/2565, network 177) use the card colour and keep their translucency;
  the firmware blends their alpha.
- Light dialogs ("No Image File", "Check the lens.": skin.bin 1951/2375–2378/2620/2621; network 70/80–83/
  134/137/151/201/664/770/816/830/1208) are flat `#E7E9ED`.
- The title divider is kept as an inset hairline.
- Find a screen's images with `FLASH=... custom-firmware/tools/which_images.py KEYS` (env SKIN_COUNT, DIAL, MARK, END, SHOT).

Revision 7: **value icons fixed** (`value_tone` in restyle.py). The 570 icons with a lot of blue (keyed, ≤80x60;
the menu shows these on its rows and on the selection bar) come in two kinds:
- White glyphs with blue edges / blue digits in white boxes (e.g. 1873 "1080 30P"): white stays white, blue
  becomes dark ink. Revision 4 had turned blue into white, merging the "30P" digits into their box.
- Blue silhouettes with small light details (scene icons): blue becomes white, details become ink cut-outs.

Chosen per icon by the share of white pixels (≥20% → first kind). Review sheets: `custom-firmware/work/old_revamp/review/value_*.png`
(original on black | new on black | new on the indigo bar).

Revision 8: **defringe** (`defringe` in restyle.py, every small keyed icon after restyling). The original icons
were anti-aliased against black, so their edges carry dark blended pixels. The firmware draws them with a hard
colour key, with no blending, so on the indigo selection bar those pixels showed as dark specks and jagged rims
(invisible on black). For light icons (median lightness ≥ 0.6), dark pixels (< 0.42) next to any transparent
pixel (outside or a hole inside a glyph) are peeled, up to 3 deep. The thin dark separator between stacked
glyphs and their box (e.g. "720" over "30P") stays.

Revision 9: defringe now peels every dark area connected to transparency (up to 40 passes), not only a 3-px
rim. This also removes the dark gap between stacked digits and their box ("720" over "30P", "ISO" over
"AUTO"), which now shows the background. Dark text enclosed by white (inside the boxes) stays, and dark icons
are not touched.

## Vector icon pipeline (menu value icons)

The menu draws a different image for a row's value when the row is selected: a "value" image on black
rows and a "selected" image on the indigo bar (20M 1525/1527, Quality 1449/344, ISO 2152/653).
`custom-firmware/tools/icon_pipeline.py`:
- **`vectorize`**: finds every icon with a selected (purple) variant (303; 225 pair with a value twin by
  shape, IoU ≥ 0.6) and traces one glyph per design. The trace uses potrace (`potracer` package) on a bicubic
  4x upscale of the original's soft coverage. Pixel-textured glyphs (the quality checker) are traced
  pixel-exact. Output: `custom-firmware/work/icons/svg/NNNN.svg`, one white path, even-odd, no background; knocked-out
  text (the "30P" in its box) is holes.
- **`render SKIN_DIR`**: 8x supersampled even-odd rasterisation, box-filtered down (true area
  anti-aliasing), composited onto black for the value image and onto indigo for the selected image (the
  firmware has no alpha blending, so each variant is pre-blended for its own background). Hand-drawn parts
  are never overwritten.
- **`sheet OUT [scale cols first count]`**: review sheet of the pool.

**Tweaks:** `custom-firmware/tools/icon_tweaks.py` writes `custom-firmware/work/icons/tweaks/NNNN.svg`, which win over traces. These keep the
composition and reset text in Atkinson Hyperlegible Bold outlines. Done: the RAW family (0351, 0354, 1059,
1062), where the big quality letter used to overlap the W.

**Whole UI build:** `custom-firmware/build.sh` (restyle both skins → vector icons → fonts → pack → .Rom → flash).

Revision 10: **selected option tiles rounded like their grey twins.** Flat blue "selected" tiles were not in
`TILES` and kept square corners next to rounded grey ones:
- skin.bin 1268 (160x55, twin of 1266) and 2555 (213x55) with its dark twin 2556;
- network_skin.bin 877 and 880–882.

They now go through `tile_from`: same radius, accent fill, content lifted out. Left alone: 1493/1494 (tabs on a
baked black background) and network 885/886 (glossy buttons).

## Updater modes and install tests (emulator, 2026-12-16)

**Update script modes.** `0xC01C3608` parses lines of `/ext/sd0/FWUP.txt` (reader `0xC01C3924`; `//` comments)
into the mode word `0xC120E978` (default 8): `upgrade dsp` 0, `upgrade tsp` 1, `upgrade fpga` 2,
`upgrade bootloader` 3, `upgrade main_image` 4, `upgrade resource` 5, `upgrade all` 6, `adjustment data` 7
(`keep` is also parsed). `runSWUpdate` (`0xC01C4390`) dispatches on it through the jump table at `0xC01C4574`:
0 → `0xC01C3E9C` (the normal body update), 4 → `0xC01C3B38` (image only), 5 → `0xC01C3DCC` (RomFS only, never
touches the image or the bootloader), 6 → `0xC01C4014`. `runSWUpdate` is called from UI code at `0xC04EBFF8` /
`0xC04EC008`; how to reach that path is not known. The boot task reads FWUP.txt in `0xC02C2C48` (called from
`0xC02C472C`, after the AdjData check `0xC01C2974`), but in the emulator the open fails at that point (card not
mounted yet). With `FWUP.txt` = `upgrade resource` on the card, the menu update still rewrote the image and the
RomFS, and skipped the Yes/No prompt.

**Menu update, emulated end to end** (stock `nx1000.bin` + custom `.Rom` on the card, no ONBL files):
erases and writes blocks 1-233 (image, same bytes) and the RomFS (281-824 for the flat `.Rom`), plus blocks
905/906. Block 0 was not touched in the emulator (its emulated block 0 is blank; the static reading above says a
real camera rewrites it). The result boots to the flat UI. The way back works too: from the flat UI, a stock 1.15
card shows "Body Upgrade? 01.15 > 01.15" (default answer No, the prompt appears ~0.4 s after OK) and restores
the original UI with a byte-identical image. The RomFS the camera writes differs from `build_flash.py`'s layout
but reads the same.


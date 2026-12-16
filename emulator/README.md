# NX1000 emulator

Boots the unmodified NX1000 firmware 1.15 in [Unicorn](https://www.unicorn-engine.org/) (ARM926) with
models of the camera's hardware. It shows the LCD in your browser, with clickable buttons and a mode dial.
The camera boots to live view, mounts a virtual SD card, and runs the real menus. That includes the
firmware update, which writes the emulated flash the same way it writes a real camera's flash.

## Start

```bash
emulator/start.sh            # or double-click start.command in Finder (macOS)
```

The first run creates the Python environment (`.venv/` at the repository root) and builds the images in
`data/` from `original-firmware/` (see [setup.sh](setup.sh)). Then it starts the emulator and opens
**`open.html`** in your browser.

**Bookmark `open.html`.** The emulator takes the first free port from 8765. `open.html` searches ports
8765–8784, shows the emulator in a full-window frame, and keeps its own address the same. If you stop the
emulator and start it again, even on another port, the page reconnects by itself. The terminal also
prints the direct `http://localhost:PORT/` address.

Options:

| Option | Effect |
|---|---|
| `--stock` | Original Samsung UI. The default is the custom UI once [custom-firmware](../custom-firmware/) has been built. |
| `--port N` | First port to try (default 8765). |
| `--keep` | Save changes to the flash and SD card back to `data/`. By default they are lost when the emulator stops. |
| `--max-speed X` | Cap camera time at X times real time (default 1; 0 = as fast as possible). |
| `--no-lens-release` | Act as if the service-menu option "NO LENS RELEASE ENABLE" is on, so the shutter works with no lens. |

Ctrl-C in the terminal stops the emulator. To rebuild `data/` from scratch, run `emulator/setup.sh --force`.

## Controls

Click the buttons on the page, or use the keyboard:

| Key | Camera button |
|---|---|
| arrows, Enter | navigate, OK |
| M / F / P | MENU / Fn / Play |
| Del or D | Delete |
| R | Movie record |
| Space / H | shutter / toggle half-press |
| `[` / `]` | turn the mode dial (scrolling over the dial also works) |

## What works and what doesn't

- **Works:**
  - boot
  - live-view overlay
  - menus, Fn panel and mode dial
  - SD card mount, and file creation (`/DCIM`, `/MISC`)
  - JPEG decoding for menu backgrounds
  - firmware update from the card
  - serial console output
- **Doesn't work:** there is no image sensor model, so live view is black and taking a picture stops after
  the shutter press. There is also no lens, no Wi-Fi chip and no HDMI.

[research/NOTES.md](../research/NOTES.md) explains each hardware model and how it was found.

## Files

| Path | What it is |
|---|---|
| `start.sh`, `start.command` | Launcher (macOS and Linux; `.command` is for double-clicking in Finder) |
| `setup.sh` | Builds `data/`: formats a blank flash with the firmware's own factory downloader, writes the firmware into it, and creates the SD card |
| `open.html` | Bookmarkable page that finds the emulator on any port from 8765 to 8784 |
| `tools/emu_gui.py` | Web server and live emulator behind the page |
| `tools/emu_boot.py` | The emulator itself. It also has a command line (`--blocks`, `--key`, `--shot`, `--sd`, `--call-at`, …); see its docstring. |
| `tools/onenand.py`, `sdmmc.py`, `buttons.py`, `codec.py`, `isp.py` | Hardware models: OneNAND flash, SD host, buttons and dial, JPEG codec, image pipeline (experimental) |
| `tools/build_flash.py` | Writes `nx1000.bin` and a `.Rom` into an emulated flash |
| `tools/make_sdcard.py`, `ls_sdcard.py` | Create a FAT32 card image with files on it; list or extract what the camera wrote |
| `tools/key_script.py` | Scripted button presses and screenshots without the browser |
| `data/` | Generated flash and SD images (not in git) |

Example without the browser: put the firmware on a card, walk to Settings 3 → Device Information →
Firmware Update → Body Firmware, and save a screenshot of the "Body Upgrade?" prompt to `/tmp/upd/00.png`.

```bash
.venv/bin/python emulator/tools/make_sdcard.py /tmp/card.img original-firmware/nx1000.bin original-firmware/nx1000.Rom
.venv/bin/python emulator/tools/key_script.py /tmp/upd "MENU RIGHT RIGHT RIGHT RIGHT RIGHT UP OK OK OK shot" --sd /tmp/card.img
```

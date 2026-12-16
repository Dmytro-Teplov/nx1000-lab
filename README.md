<h1 align="center">NX1000 Lab</h1>

<p align="center">
  <b>Keeping a 2012 camera up to date and good-looking: firmware research, a browser emulator and a new UI for the Samsung NX1000.</b>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-6758F5"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-6758F5">
  <img alt="macOS | Linux" src="https://img.shields.io/badge/runs%20on-macOS%20%7C%20Linux-6758F5">
  <img alt="Firmware 1.15" src="https://img.shields.io/badge/firmware-1.15-6758F5">
</p>

<p align="center">
  <img src="docs/before-after.png" alt="The camera's menu and Fn panel, original Samsung UI above and the new flat UI below, both running in the emulator" width="820">
</p>

## Why

The Samsung NX1000 is still a lovely camera: it has a 20-megapixel APS-C sensor, interchangeable lenses and
a body that fits in a jacket pocket. Samsung left the camera business years ago, and the last firmware (1.15)
was built in March 2014. Nothing is going to update it, so I'm doing it myself.

The plan:

1. **Understand the firmware.** Map the hardware, the flash layout and how updates and the bootloader work,
   without guessing.
2. **Make it pretty.** The original UI is from 2012: glossy gradients, bevels and blue glow everywhere. The
   new UI is flat and dark, with an indigo accent and a more legible typeface.
3. **Make it better.** Next I want to research adding new features and fixing performance problems, such as
   the camera locking most of its buttons while it saves a photo.

This all needs to happen without bricking a camera that can't be replaced. So the work starts in an
**emulator** that runs Samsung's own firmware: every change is tried there first, including the firmware
update process itself.

## What's inside

| | Folder | What you get |
|---|---|---|
| 🖥️ | [**`emulator/`**](emulator/) | Boots the unmodified firmware to live view in your browser. It has clickable buttons, a working mode dial and the real menus, and the SD-card firmware update runs as it does on a real camera. One command starts it, and one bookmark finds it on whatever port it gets. |
| 🎨 | [**`custom-firmware/`**](custom-firmware/) | The flat UI. It is a reproducible build that changes only the UI graphics and font; the firmware code stays byte-for-byte stock. The README lists every change and a careful install and recovery guide. |
| 🔬 | [**`research/`**](research/) | [`NOTES.md`](research/NOTES.md) holds everything learned so far, with tools for disassembly, cross-references and live tracing in the emulator. It covers the hardware map, the OneNAND/XSR flash, RomFS, the skin format, the updater and bootloader, and the update-script modes. |
| 📦 | [`original-firmware/`](original-firmware/) | Where you put Samsung's firmware files. They are not included: you bring your own copy. |

```mermaid
flowchart LR
    FW["original-firmware/<br/>nx1000.bin + nx1000.Rom"] --> BUILD["custom-firmware/build.sh<br/>restyle · icons · font"]
    FW --> SETUP["emulator/setup.sh<br/>flash + SD images"]
    BUILD --> CARD["out/sdcard/<br/>files for the camera"]
    BUILD --> SETUP
    SETUP --> EMU["emulator/start.sh<br/>camera in your browser"]
```

## Quick start

You need macOS or Linux with Python 3.10 or newer. The first run sets up `.venv/` by itself.

```bash
# 1. put nx1000.bin and nx1000.Rom (firmware 1.15) into original-firmware/

# 2. run the camera in your browser (bookmark the page that opens)
emulator/start.sh

# 3. build the flat UI; the emulator shows it from now on (--stock for the original)
custom-firmware/build.sh
```

Also needed: [Atkinson Hyperlegible](custom-firmware/fonts/README.md) Bold, for the font merge.

## Where things stand

**Done**
- [x] Emulator: boot, live-view overlay, menus, Fn panel, mode dial, SD card, JPEG decoding and firmware update
- [x] Flash images built by the firmware's own factory formatter, so nothing comes from a real camera
- [x] Skin format decoded both ways (unpacking and repacking an untouched skin gives the original byte for byte)
- [x] Flat UI: 3,700+ images restyled, vector icons, merged font, reproducible build
- [x] Install and revert both tested end to end in the emulator, using the camera's own updater

**Next**
- [ ] A safer install path: an update mode exists that rewrites only the UI resources and never touches the
      code or bootloader; it still needs a way to trigger it
- [ ] Image sensor and pre-processor model, for a live picture and a full capture in the emulator
- [ ] Fix the "Processing" lock that blocks the menu and buttons while photos save (a first patch frees the Fn button)
- [ ] Look for other performance bottlenecks and new features worth adding
- [ ] Restyle the HDMI skins and check languages with long labels (German and others)

## ⚠️ Warning

> [!CAUTION]
> ### I am not responsible for your camera
>
> **Flashing custom firmware can permanently brick your camera.** I take **no responsibility** for any
> damage, data loss, bricked or otherwise unusable cameras, or any other consequences of using anything in
> this repository.
>
> This project exists to **show that a firmware this old can still be updated**. It is not a product, it
> comes with no support, and it has no guarantee that it works on your camera.
>
> **If you want to try it on a real camera, you do so entirely at your own discretion and your own risk.**

Why the risk is real:

- NX1000 updates have no checksum and no read-back check.
- No way is known to recover a failed update without opening the camera.

Read [**custom-firmware/README.md**](custom-firmware/README.md) before you put anything on a real camera.

## License

The code, documentation and design mockup here are released under the [MIT License](LICENSE). The license
does not cover:

- **Samsung's firmware** and anything built from it, such as extracted skins and the custom `.Rom`. These
  are not in this repository and stay Samsung's.
- **Atkinson Hyperlegible**, which keeps its own SIL Open Font License.

## Disclaimer

This is a personal hobby project. It is not affiliated with or endorsed by Samsung. "Samsung" and "NX1000"
are trademarks of their owners. You use everything here at your own risk.

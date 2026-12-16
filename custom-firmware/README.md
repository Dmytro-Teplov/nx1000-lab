# Custom firmware: flat UI

A restyled user interface for the NX1000 (firmware 1.15):

- flat near-black screens with an indigo accent (`#6758F5`);
- rounded cards and tiles, outline tab icons, pill-shaped battery icons;
- crisp vector-traced value icons;
- the Atkinson Hyperlegible typeface for Latin text.

[`reference_menu.png`](reference_menu.png) is the design target.

**Only graphics and the font change. The firmware code (`nx1000.bin`) is the stock file, byte for byte.**

## Build

1. Put the stock 1.15 firmware in [`original-firmware/`](../original-firmware/).
2. Put `AtkinsonHyperlegible-Bold.ttf` in [`fonts/`](fonts/). See its README for where to get it.
3. Run:
   ```bash
   custom-firmware/build.sh
   ```

The output goes to `out/sdcard/`:

- `nx1000.bin`, a copy of the stock file;
- `nx1000.Rom`, with the new skins;
- `SHA1SUMS.txt`.

If the emulator has been set up, the build also updates its custom flash, so `emulator/start.sh` shows the
new UI. The first build traces about 300 icons into vectors and takes a few minutes. Later builds reuse
`work/icons/`.

The build is reproducible. With stock 1.15 and `AtkinsonHyperlegible-Bold.ttf` SHA-1
`7a74a7b96bfb5e4ade2b0a7dd3043554c5a437e9`, `out/sdcard/nx1000.Rom` has SHA-1
`635112e9c46bd1ec0a8dda5b8d5ac9422370067d`. A different release of the font gives a different hash.

## Exactly what changes

Compared with stock 1.15:

- **`nx1000.bin`:** nothing.
- **`nx1000.Rom`:**
  - It keeps the same 138 entries in the same order. Its size goes from 77,537,833 to about 71.3 MB.
  - **136 entries are byte-identical.** They include the bootloaders (`ONBL1.bin`, `ONBL2.bin`), the HDMI
    skins, sounds, music, art-filter assets, backgrounds and the input-method dictionaries.
  - **`skin.bin` and `network_skin.bin` change:**

| Part of the skin | `skin.bin` | `network_skin.bin` |
|---|---|---|
| Section 0: images | 2,550 of 2,641 redrawn | 1,187 of 1,209 redrawn |
| Section 1: UI text, 22 languages | identical | identical |
| Section 2: font | 296 Latin characters (`!` … `™`) replaced with Atkinson Hyperlegible Bold; the glyph count (49,508) and character map are unchanged | same |
| Sections 3–5: screen layouts and tables | identical | identical |
| Header | section offsets updated, because the image section is smaller | same |

In both skins, every redrawn image keeps its size, type and index. The images get smaller (15.6 → 12.1 MB and
6.8 → 4.1 MB) because flat graphics compress better with the skin's run-length encoding.

## Installing on a camera: read this first

Flashing can make the camera unusable. The updater has no checksum and does not read back what it wrote. It
erases the main firmware before rewriting it. If power is lost or the card fails partway, the camera may not
start again, and the only known fixes need it opened (UART/JTAG). That risk is the same as for any official
Samsung update. This build avoids adding new risk:

- The code is unchanged and the version stays **01.15**. The camera only offers versions that are the same as
  or newer than the one it runs, so keeping 01.15 means a stock 1.15 card should be accepted to undo the
  change. This has only been tested in the emulator, and it only works if the camera still starts and can
  reach the menu.
- The update runs through Samsung's own menu updater, the same code path as an official update. Only the
  graphics it writes differ.
- The new `.Rom` is smaller than the stock one, so it fits the partition with room to spare.

In the emulator, the full round trip worked: stock → flat UI with the camera's own updater, then back to stock
the same way. It has not been tested on a real camera.

**Steps:**

1. **Make a recovery card first.** Format a card in the camera, then copy the *stock* `nx1000.bin` and
   `nx1000.Rom` to it. Label it.
2. **Make the install card.** Format a second card in the camera, then copy only the two files from
   `out/sdcard/`.
   - **No `ONBL1.bin` / `ONBL2.bin`.** If they are on the card, the updater flashes the bootloader from it.
   - **No `FWUP.txt`.** The firmware reads this update-script file, and it changes how the updater behaves.
3. Fully charge the battery.
4. On the camera: MENU → Settings page 3 → Device Information → Firmware Update → Body Firmware. Answer
   **Yes** to "Body Upgrade? 01.15 > 01.15". Don't touch the camera until it restarts.
5. **To try going back:** put in the recovery card and do the same steps. This only works if the camera still
   starts and the menu works, and it has only been tested in the emulator.

**What still isn't covered:**

- Screens the emulator cannot reach haven't been seen with the new skin: HDMI output, Wi-Fi with a real
  chip, a real lens, and playback of real photos. If one of them looks wrong, you can try the recovery card.
- If the UI did not start at all, there would be no menu to reflash from, and no SD-only rescue is known.
  The menu route to the updater has been checked in the emulator with this skin.

## Other experiments (not part of the build)

| Path | What it does |
|---|---|
| `patches/unlock_fn.patch.txt` | Changes one word so Fn opens while photos are still saving. Tested in the emulator only, and not applied by the build. Applying it changes `nx1000.bin`, which gives up the "code is stock" property above. |
| `tools/patch_fw.py` | Applies such patches and can change the version string. **Don't raise the version on a camera you want to take back to stock.** A camera running 1.16 won't accept a 1.15 card. |

## Tools

| Tool | Purpose |
|---|---|
| `build.sh` | The whole pipeline above |
| `tools/nx_rom_extract.py`, `rom_replace.py` | List or extract `.Rom` entries; write a `.Rom` with some entries replaced |
| `tools/skin_tool.py` | Unpack a skin to PNGs, text and font, and pack it back. Packing an untouched folder gives back the original byte for byte. |
| `tools/restyle.py`, `restyle_parts.py` | Restyle the images by rule, and draw the hand-made parts (tab bar, cards, keys, batteries, popups) |
| `tools/icon_pipeline.py`, `icon_tweaks.py` | Vectorise the menu value icons, apply manual tweaks, and render them for the black and the indigo backgrounds |
| `tools/font_merge.py` | Merge Atkinson's Latin glyphs into the camera font |
| `tools/preview.sh`, `which_images.py` | Boot a skin in the emulator and take screenshots; list the skin images a screen uses |
| `tools/contact_sheet.py`, `compare_sheet.py`, `parts_sheet.py` | Review sheets |

[research/NOTES.md](../research/NOTES.md) has the skin file format and the reasons behind each restyle
rule (sections "UI skin", "UI revamp" and "Vector icon pipeline").

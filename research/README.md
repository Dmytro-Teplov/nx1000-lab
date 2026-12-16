# Research: taking the firmware apart

[`NOTES.md`](NOTES.md) holds everything found so far, with addresses for firmware 1.15. Main sections:

- **Main firmware** (`nx1000.bin`): CPU and OS, load address, header, and loading it into Ghidra.
- **Hardware map**: DRAM, OneNAND, DMA, the 2D engine, the display, interrupt controllers, timer, UARTs,
  the SD host, the ADC (buttons and dial), GPIO (shutter).
- **Internal flash**: the XSR partition table, the RomFS layout on flash, and the hardware ECC.
- **Resource archive** (`nx1000.Rom`) and the **UI skin** format.
- **Updater and bootloader**:
  - the menu update order and where a power loss would leave the camera;
  - `ONBL2`'s SD recovery conditions;
  - the `FWUP.txt` update-script modes;
  - emulated install and revert tests.
- **Emulator internals**: what each hardware model does, what had to be added for the UI to respond, and
  speed.
- **Work in progress**: shutter and capture, the image pipeline (sensor emulation), and the "Processing" key
  lock.

## Tools

The emulator's own tools are in [`emulator/tools/`](../emulator/tools/); the skin and `.Rom` tools are in
[`custom-firmware/tools/`](../custom-firmware/tools/). These are for analysis:

| Tool | Purpose |
|---|---|
| `tools/disasm.py IMAGE VA [N]` | Disassemble and resolve literal-pool loads |
| `tools/xref.py IMAGE VALUE…` | Find code that loads a constant (string address, global) |
| `tools/callers.py IMAGE ADDR…` | Find `B`/`BL` instructions to an address |
| `tools/trace.py IMAGE --flash DIR ADDR:label…` | Run the emulator and print registers each time execution reaches an address |
| `tools/calltrace.py IMAGE START END …` | Every call inside one function, with arguments and results |
| `tools/fwlog.py` | Hooks the firmware's own debug loggers (AF, shutter, capture, printf), whose output never reaches the UART |
| `tools/press_test.sh KEY`, `menu_key_test.sh KEY` | Boot, press a key, take screenshots |

The tools take virtual addresses: VA = file offset + `0xC0004000`. Example:

```bash
.venv/bin/python research/tools/xref.py original-firmware/nx1000.bin 0xc0c9ddc4    # who uses "upgrade resource"
.venv/bin/python research/tools/disasm.py original-firmware/nx1000.bin 0xc01c4474 20
```

Generated output (screenshots, reports, card images) goes to `research/work/`, which is not in git.

## Open questions

- How to reach `runSWUpdate` with a script mode, such as `upgrade resource`, which rewrites only the
  resources and never erases the code or the bootloader.
- Whether a real camera's updater rewrites the bootloader block when no ONBL files are on the card. The
  static reading says yes; the emulator, whose bootloader block is blank, did not.
- The key combination for the service / development menu, and the serial shell (`[spid@release_shell]$`).
- The image sensor and pre-processor interrupts, needed for a black-free live view and a real capture.

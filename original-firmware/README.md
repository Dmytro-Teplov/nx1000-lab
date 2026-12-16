# Original firmware

Put Samsung's NX1000 / NX1100 firmware **version 1.15** here, with these names:

| File | Size (bytes) | SHA-1 |
|---|---|---|
| `nx1000.bin` | 30,539,776 | `1beb4b2ef42f9e63f86dc6a06261a73addc1d1d7` |
| `nx1000.Rom` | 77,537,833 | `3c2adf45c63be1aed7b8dcda4dd090b4dec7fd3d` |

Samsung distributed them as the NX1000 firmware 1.15 update (a zip named like `NX1000_NX1100_FW_v1.15`).
They are copyrighted by Samsung, so they are not part of this repository, and `.gitignore` keeps them out.

The scripts check the SHA-1s before they use the files, because every address in the notes and every patch is
for 1.15. Check yours with:

```bash
shasum original-firmware/nx1000.bin original-firmware/nx1000.Rom
```

What they are:

- **`nx1000.bin`**: the main firmware. It is a raw ARM image, loaded at `0xC0004000`, and is not encrypted or compressed.
- **`nx1000.Rom`**: the resource archive. It holds the UI skins, sounds, art-filter assets and the bootloaders.

[research/NOTES.md](../research/NOTES.md) describes both in detail.

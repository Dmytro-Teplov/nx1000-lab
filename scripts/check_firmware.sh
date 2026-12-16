# Sourced by the build and setup scripts: checks that the stock 1.15 firmware is in original-firmware/.
_repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FW_BIN="$_repo/original-firmware/nx1000.bin"
FW_ROM="$_repo/original-firmware/nx1000.Rom"

_sha1() { if command -v shasum >/dev/null; then shasum "$1"; else sha1sum "$1"; fi | cut -d' ' -f1; }

for _f in "$FW_BIN" "$FW_ROM"; do
    if [[ ! -f "$_f" ]]; then
        echo "Missing $_f"
        echo "Put Samsung's NX1000 firmware 1.15 (nx1000.bin and nx1000.Rom) in original-firmware/ (see its README)."
        exit 1
    fi
done
if [[ "$(_sha1 "$FW_BIN")" != 1beb4b2ef42f9e63f86dc6a06261a73addc1d1d7 ||
      "$(_sha1 "$FW_ROM")" != 3c2adf45c63be1aed7b8dcda4dd090b4dec7fd3d ]]; then
    echo "original-firmware/ does not hold the stock 1.15 files (SHA-1 mismatch); everything here is made for 1.15."
    exit 1
fi

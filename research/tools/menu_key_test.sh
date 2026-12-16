#!/usr/bin/env bash
# Open the menu (key 0x452 at 30M), press KEY at 46M, screenshot at 56M.
# Usage: research/tools/menu_key_test.sh KEY [OUTDIR]   (default OUTDIR: research/work/menukeys)
R="$(cd "$(dirname "$0")/../.." && pwd)"
k=$1; out=${2:-$R/research/work/menukeys}
mkdir -p "$out"
"$R/.venv/bin/python" "$R/emulator/tools/emu_boot.py" "$R/original-firmware/nx1000.bin" --flash "$R/emulator/data/flash_stock" \
    --sd "$R/emulator/data/sd.img" --scratch --blocks 56000001 --key 30000000:0x452:2000000 --key 46000000:$k:2000000 \
    --shot 56000000:$out/menu_$k.png --log $out/report_$k.txt > $out/out_$k.txt 2>&1

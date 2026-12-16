#!/usr/bin/env bash
# Boot once with KEY pressed at 30M blocks (held 0.1 s), screenshots 5M, 20M and 40M blocks later.
# Usage: research/tools/press_test.sh KEY [OUTDIR]   (default OUTDIR: research/work/keys)
R="$(cd "$(dirname "$0")/../.." && pwd)"
k=$1; out=${2:-$R/research/work/keys}
mkdir -p "$out"
"$R/.venv/bin/python" "$R/emulator/tools/emu_boot.py" "$R/original-firmware/nx1000.bin" --flash "$R/emulator/data/flash_stock" \
    --sd "$R/emulator/data/sd.img" --scratch --blocks 70000001 --key 30000000:$k:2000000 \
    --shot 35000000:$out/key_${k}_a.png --shot 50000000:$out/key_${k}_b.png --shot 70000000:$out/key_${k}_c.png \
    --log $out/report_$k.txt > $out/out_$k.txt 2>&1

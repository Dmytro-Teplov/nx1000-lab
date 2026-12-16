#!/usr/bin/env bash
# Build the flat UI firmware from the stock 1.15 files in original-firmware/.
#
#   ./build.sh            -> out/sdcard/nx1000.bin (stock, unchanged) + out/sdcard/nx1000.Rom (new skins)
#
# Steps: extract and unpack the two UI skins, restyle every image, render the vector value icons,
# merge Atkinson Hyperlegible into the camera font, pack, put the skins back into the .Rom, and
# (if the emulator has been set up) build the emulator's custom flash so start.sh shows the result.
# Intermediate files go to work/ (not in git).
set -euo pipefail
cd "$(dirname "$0")"
source ../scripts/venv.sh
source ../scripts/check_firmware.sh

FONT=fonts/AtkinsonHyperlegible-Bold.ttf
if [[ ! -f $FONT ]]; then
    echo "Missing $FONT: download Atkinson Hyperlegible (Bold) and put the .ttf there (see fonts/README.md)."
    exit 1
fi
mkdir -p work out/sdcard

echo "1/7 extract and unpack the stock skins"
[[ -f work/stock/skin.bin && -f work/stock/network_skin.bin ]] ||
    $PY tools/nx_rom_extract.py "$FW_ROM" work/stock skin.bin network_skin.bin > /dev/null
[[ -f work/orig_skin/manifest.json ]] || $PY tools/skin_tool.py unpack work/stock/skin.bin work/orig_skin
[[ -f work/orig_network_skin/manifest.json ]] || $PY tools/skin_tool.py unpack work/stock/network_skin.bin work/orig_network_skin

echo "2/7 restyle skins"
rm -rf work/reference work/reference_net
$PY tools/restyle.py work/orig_skin work/reference --palette reference --parts
$PY tools/restyle.py work/orig_network_skin work/reference_net --palette reference --parts --skin network_skin

echo "3/7 vector value icons (black + purple variants)"
[[ -f work/icons/manifest.json ]] || $PY tools/icon_pipeline.py vectorize
$PY tools/icon_tweaks.py
$PY tools/icon_pipeline.py render work/reference

echo "4/7 fonts (Atkinson Hyperlegible Bold merged into the camera fonts)"
$PY tools/font_merge.py work/orig_skin/font.otf $FONT work/reference/font.otf --scale 2.3
$PY tools/font_merge.py work/orig_network_skin/font.otf $FONT work/reference_net/font.otf --scale 2.3

echo "5/7 pack"
$PY tools/skin_tool.py pack work/reference work/skin_flat.bin
$PY tools/skin_tool.py pack work/reference_net work/network_skin_flat.bin

echo "6/7 resource archive + SD card files"
$PY tools/rom_replace.py "$FW_ROM" out/sdcard/nx1000.Rom \
    skin.bin=work/skin_flat.bin network_skin.bin=work/network_skin_flat.bin
cp "$FW_BIN" out/sdcard/nx1000.bin
( cd out/sdcard && { command -v shasum >/dev/null && shasum nx1000.bin nx1000.Rom || sha1sum nx1000.bin nx1000.Rom; } > SHA1SUMS.txt )

echo "7/7 emulator flash"
if [[ -d ../emulator/data/flash_stock ]]; then
    ../emulator/setup.sh
else
    echo "    (skipped: the emulator has not been set up yet; emulator/start.sh will do it)"
fi
echo "done: out/sdcard/ (copy nx1000.bin and nx1000.Rom to the card; read README.md first)"

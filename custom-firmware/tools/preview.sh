#!/usr/bin/env bash
# preview.sh DIR : pack a skin_tool folder (e.g. work/reference) -> skin.bin -> .Rom -> emulator flash,
# then boot and save screenshots of a few key screens to work/preview_NAME/.
set -euo pipefail
cd "$(dirname "$0")/.."
source ../scripts/venv.sh
source ../scripts/check_firmware.sh
SRC=$1; N=$(basename "$SRC"); W=work/preview_$N
rm -rf "$W"; mkdir -p "$W"
$PY tools/skin_tool.py pack "$SRC" "$W/skin.bin" | tail -1
$PY tools/rom_replace.py "$FW_ROM" "$W/nx1000.Rom" skin.bin="$W/skin.bin" | tail -1
$PY ../emulator/tools/build_flash.py ../emulator/data/flash_stock "$W/flash" --rom "$W/nx1000.Rom" > /dev/null
$PY ../emulator/tools/key_script.py "$W/shots" "shot MENU shot DOWN shot RIGHT RIGHT RIGHT RIGHT RIGHT shot MENU FN shot MENU" \
    --gap 8M --flash "$W/flash" --dial 0:P > /dev/null 2>&1
echo "screenshots: $W/shots/"

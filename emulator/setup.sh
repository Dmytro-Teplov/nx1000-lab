#!/usr/bin/env bash
# Build the emulator's flash and SD card images from the firmware in original-firmware/.
# start.sh runs this for you; run it by hand to rebuild (--force starts again from scratch).
#
#   data/flash_formatted/  blank OneNAND, formatted by the firmware's own factory downloader
#   data/flash_stock/      + stock nx1000.bin and nx1000.Rom
#   data/flash_custom/     + the custom .Rom from custom-firmware/out/sdcard/ (only if it has been built)
#   data/sd.img            empty 4 GB FAT32 card (sparse file)
set -euo pipefail
cd "$(dirname "$0")"
source ../scripts/venv.sh
source ../scripts/check_firmware.sh

DATA=data
CUSTOM_ROM=../custom-firmware/out/sdcard/nx1000.Rom
[[ ${1:-} == --force ]] && rm -rf "$DATA"
mkdir -p "$DATA"

if [[ ! -d $DATA/flash_formatted ]]; then
    echo "Formatting a blank flash with the firmware's factory downloader..."
    # GetImgInfo (boot task) is replaced by "SPID Firmware DownLoader": erase, low format, format, mount.
    $PY tools/emu_boot.py "$FW_BIN" --flash $DATA/flash_formatted.tmp \
        --call-at 0xc02c7c34:0xc02cc2c4 --blocks 60000000 --log /dev/null > /dev/null
    mv $DATA/flash_formatted.tmp $DATA/flash_formatted
fi
if [[ ! -d $DATA/flash_stock ]]; then
    echo "Writing the stock firmware into the flash..."
    $PY tools/build_flash.py $DATA/flash_formatted $DATA/flash_stock.tmp --bin "$FW_BIN" --rom "$FW_ROM" > /dev/null
    mv $DATA/flash_stock.tmp $DATA/flash_stock
fi
if [[ -f $CUSTOM_ROM && ( ! -d $DATA/flash_custom || $CUSTOM_ROM -nt $DATA/flash_custom ) ]]; then
    echo "Writing the custom firmware into a second flash..."
    rm -rf $DATA/flash_custom
    $PY tools/build_flash.py $DATA/flash_stock $DATA/flash_custom.tmp --rom $CUSTOM_ROM > /dev/null
    mv $DATA/flash_custom.tmp $DATA/flash_custom
fi
if [[ ! -f $DATA/sd.img ]]; then
    $PY tools/make_sdcard.py $DATA/sd.img --size 4G > /dev/null
fi

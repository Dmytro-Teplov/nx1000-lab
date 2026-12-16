#!/usr/bin/env bash
# Start the NX1000 emulator and open it in the browser (macOS and Linux).
#
#   ./start.sh [--stock] [--port N] [other emu_gui.py options]
#
#   --stock     original Samsung UI (default: the custom UI, if custom-firmware has been built)
#   --port N    first port to try (default 8765; the next free one is used if it is taken)
#   anything else goes to tools/emu_gui.py, e.g. --keep, --max-speed 2, --no-lens-release
#
# The browser opens emulator/open.html. Bookmark that page: it finds the emulator on whatever port it
# runs on and reconnects by itself when you restart it. Ctrl-C stops the emulator.
set -uo pipefail
cd "$(dirname "$0")"
source ../scripts/venv.sh
./setup.sh || exit 1

FLASH=data/flash_custom
[[ -d $FLASH ]] || FLASH=data/flash_stock
EXTRA=()
while (( $# )); do
    case $1 in
        --stock|--classic) FLASH=data/flash_stock ;;
        *)                 EXTRA+=("$1") ;;
    esac
    shift
done

LOG=data/emulator.log
: > $LOG
echo "NX1000 emulator, $( [[ $FLASH == *custom* ]] && echo 'custom UI' || echo 'original UI' )"
$PY -u tools/emu_gui.py --flash $FLASH ${EXTRA[@]+"${EXTRA[@]}"} > >(tee $LOG) 2>&1 &   # (bash 3.2-safe empty array)
EMU=$!
trap 'kill $EMU 2>/dev/null; exit 0' INT TERM HUP
trap 'kill $EMU 2>/dev/null' EXIT

# wait for "NX1000 emulator: http://localhost:PORT/" (up to 30 s), then open the bookmarkable page
PAGE="file://$PWD/open.html"
for _ in $(seq 60); do
    if URL=$(grep -o 'http://localhost:[0-9]*/' $LOG); then
        if [[ -z ${NO_OPEN:-} ]]; then
            if command -v open >/dev/null; then open "$PAGE"
            elif command -v xdg-open >/dev/null; then xdg-open "$PAGE" >/dev/null 2>&1
            fi
        fi
        echo "Bookmark this page (works whatever port the emulator gets): $PAGE"
        echo "Direct address this time: $URL"
        break
    fi
    kill -0 $EMU 2>/dev/null || { echo "The emulator stopped while starting."; exit 1; }
    sleep 0.5
done

echo "Running. Press Ctrl-C to stop."
wait $EMU

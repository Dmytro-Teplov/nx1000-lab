#!/bin/bash
# macOS: double-click in Finder to start the emulator (runs start.sh in Terminal).
exec "$(dirname "$0")/start.sh" "$@"

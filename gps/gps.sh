#!/usr/bin/env bash
# Entrypoint utama program GPS emulator untuk lead MateLine/XL Home.
# Terhubung dengan /Users/maaullntech/Projects/work/RMP/automation.
set -euo pipefail
GPS_DIR="$(cd "$(dirname "$0")" && pwd)"
SDK="${ANDROID_HOME:-}"
[ -x "$SDK/platform-tools/adb" ] || SDK="$HOME/Library/Android/sdk"
export ANDROID_HOME="$SDK"
export ANDROID_SDK_ROOT="$SDK"
export PATH="$SDK/platform-tools:$PATH"
export AUTOMATION_DIR="${AUTOMATION_DIR:-$(cd "$GPS_DIR/../automation" && pwd)}"
exec python3 "$GPS_DIR/gps.py" "$@"

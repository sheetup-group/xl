#!/usr/bin/env bash
# Jalankan flow bug untuk satu lead (fase BUG / manual).
#
# Pemakaian:
#   ./rmp/bug-flow.sh LEAD-20261210-117342            # isi form, jangan Kirim
#   ./rmp/bug-flow.sh LEAD-20261210-117342 --kirim    # kalau field lengkap, Kirim
#   DEVICE=emulator-5554 ./rmp/bug-flow.sh LEAD-...
#
# Flow ini memakai tangga pemulihan (RMP_BUG_LADDER=1): tap sekali, panah,
# keyboard, long-press, tap ganda. Cocok untuk lead yang ditandai BUG_FORM.
set -uo pipefail

FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
cd "$AUTOMATION_DIR"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$ANDROID_HOME}"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
export PATH="$AUTOMATION_DIR/tools/shim:$PATH"
export RMP_BUG_LADDER=1

LEAD=""
KIRIM="${KIRIM:-0}"
for arg in "$@"; do
  case "$arg" in
    --kirim) KIRIM=1 ;;
    --no-kirim) KIRIM=0 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    LEAD-*) LEAD="$arg" ;;
    *) echo "argumen tidak dikenal: $arg" >&2; exit 2 ;;
  esac
done
[ -n "$LEAD" ] || { echo "GAGAL: sebutkan LEAD-..."; exit 2; }

DEV="${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
[ -n "$DEV" ] || { echo "GAGAL: tidak ada device"; exit 1; }
export DEVICE="$DEV"

echo "BUG FLOW: $LEAD (KIRIM=$KIRIM, ladder aktif)"
KIRIM="$KIRIM" "$FLOW_DIR/visit-foto.sh" "$LEAD"

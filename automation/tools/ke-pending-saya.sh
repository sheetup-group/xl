#!/usr/bin/env bash
# Buka MateLine lalu pastikan daftar "Pending Saya" tampil.
#
# Jalur cepat: tap native lewat tools/peta.py navigasi (±20-30 dtk).
# Cadangan   : flow Maestro lama (±46 dtk) kalau layar tidak dikenali.
#
# Pemakaian: tools/ke-pending-saya.sh [device]
#   (device default: perangkat pertama yang tersambung)
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$HERE/.." && pwd)"
FLOW_DIR="$AUTOMATION_DIR/rmp"
cd "$AUTOMATION_DIR"

export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$ANDROID_HOME}"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
# flutter di mesin ini macet saat dipanggil; maestro memanggilnya untuk deteksi
# project Flutter sehingga ikut macet. Shim membuat maestro memakai uiautomator.
export PATH="$AUTOMATION_DIR/tools/shim:$PATH"

DEV="${1:-${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}}"
[ -n "$DEV" ] || { echo "HP/emulator belum tersambung"; exit 1; }
export DEVICE="$DEV"

"$AUTOMATION_DIR/tools/buka-aplikasi.sh" "$DEV" || exit 1

if python3 tools/peta.py navigasi "$DEV"; then
  exit 0
fi

echo "Navigasi native tidak berhasil; memakai Maestro (lebih lambat)." >&2
maestro --device "$DEV" test "$FLOW_DIR/flows/buka-pending-saya.yaml" >&2 || exit 1
# Pastikan hasilnya benar-benar daftar lead, bukan layar lain.
python3 tools/peta.py daftar "$DEV" >/dev/null || exit 1

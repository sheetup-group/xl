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

PACKAGE="com.huawei.matelinex.mobile"

# Jalur cepat: aplikasi sudah jalan dan daftar Pending Saya sudah terbuka.
# Ini menghindari force-stop + cold start per lead (±25-35 detik/lead).
# Kalau tidak di daftar, langsung restart seperti biasa — jangan coba
# navigasi tanpa restart (bisa memakan sampai 60 detik kalau layar aneh).
# Set RMP_RESTART_APP=1 untuk selalu restart (mis. setelah app diubah).
if [ "${RMP_RESTART_APP:-0}" != "1" ] \
   && adb -s "$DEV" shell pidof "$PACKAGE" >/dev/null 2>&1 \
   && python3 tools/peta.py daftar "$DEV" >/dev/null 2>&1; then
  echo "Daftar Pending Saya sudah terbuka; lewati restart app."
  exit 0
fi

# XL Home hilang setiap habis login ulang; tanpa tool itu menu Pending Saya
# tidak ada. Kalau belum ada, jalankan alur Add -> XL Home -> Save dulu.
if ! python3 tools/login.py ensure-xl-home --device "$DEV" >/dev/null 2>&1; then
  echo "PERINGATAN: XL Home belum terpasang; mencoba lanjut navigasi." >&2
fi

"$AUTOMATION_DIR/tools/buka-aplikasi.sh" "$DEV" || exit 1

if python3 tools/peta.py navigasi "$DEV"; then
  exit 0
fi

# Coba native sekali lagi setelah restart bersih. Ini menyelamatkan kasus
# WebView yang belum siap pada percobaan pertama, tanpa Maestro.
echo "Navigasi native gagal; restart aplikasi lalu coba lagi..." >&2
"$AUTOMATION_DIR/tools/buka-aplikasi.sh" "$DEV" || exit 1
if python3 tools/peta.py navigasi "$DEV"; then
  exit 0
fi

# Cadangan terakhir: Maestro, DIBATASI KERAS. Di mesin ini Maestro/flutter
# bisa menggantung 30+ menit kalau layar tidak dikenali (kejadian 9 Des:
# satu lead menahan batch 44 menit). Tanpa `timeout` di macOS, pakai watchdog.
maestro_timeout() {
  local batas="$1"; shift
  "$@" &
  local pid=$! i=0
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$i" -ge "$batas" ]; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
      return 124
    fi
    sleep 1
    i=$((i + 1))
  done
  wait "$pid"
}

echo "Navigasi native tetap gagal; memakai Maestro (batas ${MAESTRO_BATAS:-120} dtk)." >&2
maestro_timeout "${MAESTRO_BATAS:-120}" maestro --device "$DEV" \
  test "$FLOW_DIR/flows/buka-pending-saya.yaml" >&2 || exit 1
# Pastikan hasilnya benar-benar daftar lead, bukan layar lain.
python3 tools/peta.py daftar "$DEV" >/dev/null || exit 1

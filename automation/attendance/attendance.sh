#!/usr/bin/env bash
# Automasi Attendance (Check In) MateLine di emulator Android:
#   1. Pilih satu titik dari daftar tetap (TITIK_DAFTAR di
#      tools/titik_absensi.py — 12 koordinat jalan depan XL Center) dan
#      pastikan GPS emulator berada di titik itu.
#      (jika tidak sesuai, otomatis set lokasi ke titik koordinat tersebut).
#   2. Stage gambar barcode (picture/barcode-bandung-fit.png, kartu sudah
#      diskalakan agar QR utuh di kotak pandu) ke kamera belakang emulator
#      (-camera-back imagefile:...). Buat ulang: python3 tools/barcode-fit.py
#   3. Buka MateLine -> menu Attendance -> Check In.
#
# Pemakaian:
#   ./attendance.sh               # aktif 1x/hari antara 08:00-09:00 WITA
#   FORCE=1 ./attendance.sh       # paksa jalan di luar jam / ulang hari ini
#   PREVIEW=1 ./attendance.sh     # hanya sampai halaman Attendance, tidak menekan Check In
#   SIMPAN=1 ./attendance.sh      # simpan screenshot ke data/log/attendance-*.png
#   DEVICE=emulator-5554 ./attendance.sh
set -euo pipefail
FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
cd "$AUTOMATION_DIR"
GPS_DIR="${GPS_DIR:-$(cd "$AUTOMATION_DIR/../gps" && pwd)}"
export AUTOMATION_DIR GPS_DIR

SDK="${ANDROID_HOME:-}"
[ -x "$SDK/platform-tools/adb" ] || SDK="$HOME/Library/Android/sdk"
export ANDROID_HOME="$SDK"
export ANDROID_SDK_ROOT="$SDK"
export PATH="$SDK/platform-tools:$AUTOMATION_DIR/tools/shim:$PATH"

LAT="${LAT:-}"
LON="${LON:-}"
PUSAT="${PUSAT:--8.714533,115.185941}"   # XL Center Sunset Road
RADIUS="${RADIUS:-50}"                  # meter; perkecil kalau geofence aplikasi lebih ketat
TOLERANSI="${TOLERANSI:-1e-5}"          # ~1,1 m: paksa GPS benar-benar pindah ke titik baru

# Titik absensi dipilih dari daftar tetap TITIK_DAFTAR (tools/titik_absensi.py),
# divalidasi ke data OSM (bukan air/saluran, dekat jalan/bangunan). Set LAT &
# LON sendiri untuk memaksa satu titik tetap. Mode lama (acak radius) bisa
# dipakai lewat TITIK_MODE=radius.
if [ -z "$LAT" ] || [ -z "$LON" ]; then
  if ! TITIK="$(python3 "$AUTOMATION_DIR/tools/titik_absensi.py" \
        --mode "${TITIK_MODE:-daftar}" \
        --pusat="$PUSAT" --radius "$RADIUS" --format shell)"; then
    echo "GAGAL: tidak bisa memilih titik absensi" >&2
    exit 1
  fi
  read -r LAT LON <<< "$TITIK"
fi
export LAT LON
if [ "${TITIK_MODE:-daftar}" = "radius" ]; then
  echo "Titik absensi: $LAT, $LON (acak, radius ${RADIUS} m dari pusat $PUSAT)"
else
  echo "Titik absensi: $LAT, $LON (dari daftar tetap; pusat $PUSAT)"
fi
# Versi "fit": kartu sudah diskalakan agar QR masuk kotak pandu kamera emulator.
# Buat ulang dengan: python3 tools/barcode-fit.py
BARCODE="${BARCODE:-$AUTOMATION_DIR/picture/barcode-bandung-fit.png}"

# 0. Guard jadwal: hanya aktif 1x/hari di antara 08:00-09:00 WITA (kecuali PREVIEW=1 / FORCE=1).
if [ "${PREVIEW:-0}" != "1" ]; then
  SCHED_ARGS=()
  [ "${FORCE:-0}" = "1" ] && SCHED_ARGS+=("--force")
  rc=0
  python3 "$FLOW_DIR/attendance.py" check-schedule ${SCHED_ARGS[@]+"${SCHED_ARGS[@]}"} || rc=$?
  if [ "$rc" -eq 2 ]; then
    exit 0
  elif [ "$rc" -ne 0 ]; then
    exit "$rc"
  fi
fi

DEV="${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
[ -n "$DEV" ] || { echo "HP/emulator belum tersambung (adb devices kosong)"; exit 1; }
export DEVICE="$DEV"

cleanup_gps() {
  if [ -x "$GPS_DIR/gps.sh" ]; then
    "$GPS_DIR/gps.sh" --stop-tahan --device "$DEV" >/dev/null 2>&1 || true
  fi
}
trap cleanup_gps EXIT

# 1. Stage barcode + pastikan GPS berada di titik koordinat target.
python3 "$FLOW_DIR/attendance.py" stage-barcode --file "$BARCODE"
python3 "$FLOW_DIR/attendance.py" ensure-location "$DEV" --lat "$LAT" --lon "$LON" \
  --tolerance "$TOLERANSI" --tunggu "${GPS_TUNGGU:-8}" --tahan "${GPS_TAHAN:-150}"

# 2. Buka MateLine di Homepage (sesi login tetap).
"$AUTOMATION_DIR/tools/buka-aplikasi.sh" "$DEV"

# 3. Masuk ke menu Attendance dan lakukan Check In.
EXTRA_ARGS=()
[ "${PREVIEW:-0}" = "1" ] && EXTRA_ARGS+=("--preview")
[ "${SIMPAN:-0}" = "1" ] && EXTRA_ARGS+=("--simpan")
[ "${FORCE:-0}" = "1" ] && EXTRA_ARGS+=("--force")

python3 "$FLOW_DIR/attendance.py" run "$DEV" \
  --lat "$LAT" \
  --lon "$LON" \
  --file "$BARCODE" \
  --tolerance "$TOLERANSI" \
  --tunggu "${GPS_TUNGGU:-8}" \
  --tahan "${GPS_TAHAN:-150}" \
  ${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}

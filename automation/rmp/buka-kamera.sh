#!/usr/bin/env bash
# Buka lead OPEN → Visit To Customer → trigger GPS (/Users/maaullntech/Projects/work/RMP/gps) → kamera "Foto Lokasi".
# Skrip ini hanya NAVIGASI: tidak memotret dan tidak menekan "Kirim".
#   - Alur foto otomatis: pakai ./visit-foto.sh (stage foto + potret + cek 1/5).
#   - Menekan Kirim: tetap manual.
# Pemakaian:
#   ./buka-kamera.sh LEAD-20261202-101466     (DEVICE=... opsional)
#   ./buka-kamera.sh                         (lead OPEN pertama di Pending Saya)
set -euo pipefail
FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
cd "$AUTOMATION_DIR"
GPS_DIR="${GPS_DIR:-$(cd "$AUTOMATION_DIR/../gps" && pwd)}"
export AUTOMATION_DIR

export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}" ANDROID_SDK_ROOT="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
# flutter di mesin ini macet saat dipanggil; maestro memanggilnya untuk deteksi
# project Flutter sehingga ikut macet. Shim membuat maestro memakai uiautomator.
export PATH="$AUTOMATION_DIR/tools/shim:$PATH"

TARGET="${1:-OPEN}"
DEV="${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
[ -n "$DEV" ] || { echo "HP/emulator belum tersambung"; exit 1; }
export DEVICE="$DEV"

LEAD=""
LEAD_STATUS="OPEN"

buka_ke_lead_pending() {
  # 1-2. Buka MateLine dari Homepage (sesi login tetap) dan pastikan daftar
  #      "Pending Saya" tampil: tap native, Maestro hanya cadangan.
  "$AUTOMATION_DIR/tools/ke-pending-saya.sh" "$DEV" || exit 1

  # 3. Buka lead pending berstatus OPEN (peta + verifikasi status di kartu).
  if [ "$TARGET" = "OPEN" ]; then
    LEAD="$(python3 tools/peta.py buka-open "$DEV")"
    [ -n "$LEAD" ] || { echo "GAGAL: nomor LEAD tidak terbaca di layar"; exit 1; }
    LEAD_STATUS="OPEN"
  else
    LEAD="$TARGET"
    local rc=0
    LEAD_STATUS="$(python3 tools/ambil_koordinat.py buka-lead "$DEV" "$LEAD" --hanya-open)" || rc=$?
    if [ "$rc" -eq 2 ]; then
      echo "Lead $LEAD bukan status OPEN; alur GPS & kamera dilewati."
      exit 2
    elif [ "$rc" -ne 0 ]; then
      exit "$rc"
    fi
    LEAD_STATUS="${LEAD_STATUS:-OPEN}"
  fi
}

cleanup_gps() {
  local rc=$?
  if [ "${GPS:-1}" = "1" ] && [ "${GPS_KEEP:-0}" != "1" ] && [ -x "$GPS_DIR/gps.sh" ]; then
    "$GPS_DIR/gps.sh" --stop-tahan --device "$DEV" >/dev/null 2>&1 || true
  fi
  return "$rc"
}
trap cleanup_gps EXIT

buka_ke_lead_pending

# 3. TRIGGER & PENDING GPS: lead pending sudah terbuka → pause alur automation,
#    serahkan ke program gps (/Users/maaullntech/Projects/work/RMP/gps) untuk:
#    - memastikan status OPEN,
#    - mengecek data/peta/<LEAD>.kml (jika belum ada, otomatis jalankan run.sh <LEAD>),
#    - set & tahan GPS emulator sesuai koordinat lead, lalu baru lanjut.
if [ "${GPS:-1}" = "1" ]; then
  [ -x "$GPS_DIR/trigger.sh" ] || { echo "GAGAL: program GPS tidak ditemukan di $GPS_DIR/trigger.sh"; exit 1; }
  echo "Pending: memicu program GPS untuk $LEAD (status $LEAD_STATUS)..."
  # Halaman lead sudah terbuka (buka_ke_lead_pending di atas). Beri tahu run.sh
  # supaya ia membaca Edit Homepass langsung, tanpa buka ulang app + scan daftar.
  export LEAD_SUDAH_TERBUKA=1
  rc=0
  "$GPS_DIR/trigger.sh" "$LEAD" \
    --device "$DEV" \
    --status "$LEAD_STATUS" \
    --tunggu "${GPS_TUNGGU:-8}" \
    --tahan "${GPS_TAHAN:-150}" || rc=$?
  case "$rc" in
    0)
      echo "GPS siap; melanjutkan alur automation untuk $LEAD."
      ;;
    10)
      echo "Koordinat $LEAD baru diambil & GPS sudah aktif; membuka ulang layar lead..."
      TARGET="$LEAD"
      buka_ke_lead_pending
      ;;
    2)
      echo "Lead $LEAD bukan status OPEN; automation dihentikan."
      exit 2
      ;;
    *)
      echo "GAGAL: trigger GPS keluar dengan kode $rc."
      exit "$rc"
      ;;
  esac
  sleep "${GPS_JEDA:-1}"
fi

python3 tools/ambil_koordinat.py jawab-izin "$DEV"   # jawab pop-up izin lokasi (OK)
sleep 1

# 4. Buka kamera "Foto Lokasi" (kecuali lead sudah punya foto).
if [ "${OPEN:-1}" = "0" ]; then
  echo "Form lead $LEAD siap; kamera tidak dibuka (OPEN=0)."
  exit 0
fi
OUT="$(python3 tools/kamera.py siapkan "$DEV")"
echo "$OUT"
case "$OUT" in
  *'"dilewati": true'*) echo "Lead $LEAD sudah punya foto; kamera tidak dibuka." ;;
  *) echo "Kamera Foto Lokasi terbuka untuk $LEAD." ;;
esac

#!/usr/bin/env bash
# Buka lead OPEN di XL Home → LEAD → Pending Saya → Edit Homepass, lalu ambil
# Building Longitude/Latitude ke data/koordinat.csv + peta per lead di data/peta/<LEAD>.kml.
# Tidak mengisi/mengirim apa pun.
# Pemakaian:
#   ./run.sh                          → lead pertama berstatus OPEN di "Pending Saya"
#   ./run.sh LEAD-20261201-76398      → lead tertentu
#   LEAD_SUDAH_TERBUKA=1 ./run.sh ID  → halaman lead sudah terbuka; lewati buka ulang
#                                       aplikasi + navigasi daftar
#   DEVICE=ef18df15 ./run.sh          → pilih perangkat (default: yang tersambung)
set -euo pipefail
FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
cd "$AUTOMATION_DIR"
# Pakai adb dari Android SDK (versi yang sama dengan emulator) agar server adb tidak saling restart
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}" ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
export PATH="$AUTOMATION_DIR/tools/shim:$PATH"   # flutter di mesin ini macet → maestro ikut macet
adb get-state >/dev/null 2>&1 || { echo "HP/emulator belum tersambung (adb devices kosong)"; exit 1; }
DEV="${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
# Bila pemanggil menyatakan halaman lead sudah terbuka (mis. dari buka-kamera.sh
# lewat trigger GPS), jangan buka ulang aplikasi + navigasi + scan daftar: itu
# ~85 detik per lead. Verifikasi dulu lead di layar memang yang diminta; kalau
# tidak cocok, jatuh ke alur lama (buka ulang penuh) supaya tetap aman.
if [ "${LEAD_SUDAH_TERBUKA:-0}" = "1" ] && [ -n "${1:-}" ] \
   && [ "$(python3 tools/ambil_koordinat.py lead "$DEV")" = "$1" ]; then
  echo "Lead $1 sudah terbuka di layar; lewati buka ulang aplikasi."
  LEAD="$1"
elif [ -n "${1:-}" ]; then
  # Lead tertentu: buka ulang MateLine (NEW_TASK|CLEAR_TASK), buka daftar lewat
  # tap native (Maestro hanya cadangan), lalu lompat langsung ke kartunya.
  # Assignment ID tetap dicek setelah kartu diketuk.
  tools/ke-pending-saya.sh "$DEV" || exit 1
  python3 tools/ambil_koordinat.py buka-lead "$DEV" "$1"
  LEAD="$1"
else
  # Tanpa argumen: lead OPEN pertama (peta + verifikasi status, cadangan Maestro)
  tools/ke-pending-saya.sh "$DEV" || exit 1
  LEAD="$(python3 tools/peta.py buka-open "$DEV")"
  LEAD="${LEAD:-tidak-terbaca}"
fi

# Jawab pop-up izin lokasi (dialog native, tanpa Maestro) lalu buka form Edit Homepass
python3 tools/ambil_koordinat.py jawab-izin "$DEV"
sleep 1
python3 tools/ambil_koordinat.py tap-edit "$DEV"

# Ambil Building Longitude / Latitude (OCR lokal) dan simpan ke data/koordinat.csv
python3 tools/ambil_koordinat.py koordinat "$DEV" "$LEAD" data/koordinat.csv

# Perbarui file peta (Google My Maps / Google Earth)
python3 tools/buat_peta.py data/koordinat.csv data/peta

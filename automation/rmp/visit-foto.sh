#!/usr/bin/env bash
# Pasang foto lokasi untuk satu lead dari data/foto.csv ke form "+ Foto Lokasi":
#   1. ganti file staging kamera emulator (hot-swap, tanpa restart emulator)
#   2. buka lead OPEN → Visit To Customer
#   3. isi Form Customer: Nama Depan "No Cst", layanan "No",
#      Aspirasi Biaya "201,000-210,000", Result "Belum Bersedia".
#      Bila layanan SUDAH dijawab "Yes" sebelum automation, field tambahan
#      diisi; bila masih kosong, layanan diisi "No" (lihat PETUNJUK-FOTO.md).
#   4. buka kamera "Foto Lokasi"
#   5. potret, kembali ke form, pastikan jumlah foto bertambah
#   6. opsional: tekan "Kirim" bila KIRIM=1 (default tetap manual)
#
# Prasyarat: emulator sudah dijalankan sekali dengan ./emulator-imagefile.sh
#
# Pemakaian:
#   ./visit-foto.sh LEAD-20261202-101485
#   ./visit-foto.sh LEAD-20261202-101485 ~/Downloads/rumah.jpg
#   PREVIEW=1 ./visit-foto.sh LEAD-20261202-101485   # hanya buka kamera, tidak potret
#   KIRIM=1 ./visit-foto.sh LEAD-20261202-101485     # isi + foto + tekan Kirim
#   FOTO_MODE=malam ./visit-foto.sh LEAD-...   # pilih folder foto Malam
#   (FOTO_PAKAI_ULANG masih diterima tetapi tidak berpengaruh: foto selalu
#    diputar dan boleh dipakai ulang)
set -euo pipefail
FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
cd "$AUTOMATION_DIR"
SDK="${ANDROID_HOME:-}"
[ -x "$SDK/emulator/emulator" ] || SDK="$HOME/Library/Android/sdk"
export ANDROID_HOME="$SDK"
export ANDROID_SDK_ROOT="$SDK"
export PATH="$SDK/platform-tools:$PATH"

GPS_DIR="${GPS_DIR:-$(cd "$AUTOMATION_DIR/../gps" && pwd)}"
LEAD="${1:?Pemakaian: ./visit-foto.sh LEAD-xxxxxxxx-xxxxxx [foto.jpg]}"
FOTO="${2:-}"
DEV="${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
[ -n "$DEV" ] || { echo "HP/emulator belum tersambung"; exit 1; }
export DEVICE="$DEV"

GPS_HOLD_PID=""
cleanup_gps() {
  local rc=$?
  if [ "${GPS:-1}" = "1" ] && [ -x "$GPS_DIR/gps.sh" ]; then
    # Penahan GPS dari segarkan_gps() tidak tercatat di file PID trigger,
    # jadi matikan lewat PID-nya sendiri agar tidak menimpa lead berikutnya.
    if [ -n "${GPS_HOLD_PID:-}" ]; then
      kill "$GPS_HOLD_PID" >/dev/null 2>&1 || true
      wait "$GPS_HOLD_PID" 2>/dev/null || true
      GPS_HOLD_PID=""
    fi
    "$GPS_DIR/gps.sh" --stop-tahan --device "$DEV" >/dev/null 2>&1 || true
  fi
  return "$rc"
}
trap cleanup_gps EXIT

# Pastikan GPS masih di titik lead tepat sebelum Kirim (validasi app: radius
# 25 m). Penahan GPS 150 detik bisa habis pada flow yang lambat.
# Dijalankan di LATAR BELAKANG: hold 300 detik dulu memblokir flow ±5 menit
# per lead sebelum kirim.py sempat jalan.
segarkan_gps() {
  if [ "${GPS:-1}" = "1" ] && [ -x "$GPS_DIR/gps.sh" ]; then
    "$GPS_DIR/gps.sh" "$LEAD" --device "$DEV" --tahan 300 >/dev/null 2>&1 &
    GPS_HOLD_PID=$!
    sleep 1   # beri waktu fix pertama sampai sebelum kirim.py OCR & menekan Kirim
  fi
}

# 0. Info: file kamera emulator dideteksi otomatis dari -camera-back imagefile:<file>
#    (lihat stage-foto.sh). Foto lead berikutnya cukup menimpa file itu — tanpa restart.

# 1. Siapkan foto untuk lead ini SEBELUM kamera dibuka.
#    Default: override pakai foto acak Siang (10:00-17:59) / Malam (18:00-22:00).
#    Set FOTO_SUMBER=csv untuk kembali membaca data/foto.csv.
if [ -n "$FOTO" ]; then
  python3 tools/foto.py stage "$LEAD" --file "$FOTO"
elif [ "${FOTO_SUMBER:-auto}" = "csv" ]; then
  python3 tools/foto.py stage "$LEAD"
else
  # bash 3.2 (macOS) + set -u: array kosong tidak boleh di-"${arr[@]}".
  WAKTU_ARGS=()
  if [ -n "${FOTO_MODE:-}" ]; then WAKTU_ARGS+=(--waktu "$FOTO_MODE"); fi
  if [ -n "${FOTO_JAM:-}" ]; then WAKTU_ARGS+=(--jam "$FOTO_JAM"); fi
  if [ "${FOTO_PAKAI_ULANG:-0}" = "1" ]; then WAKTU_ARGS+=(--pakai-ulang); fi
  python3 tools/foto.py stage "$LEAD" --auto-waktu ${WAKTU_ARGS[@]+"${WAKTU_ARGS[@]}"}
fi

# 2. Navigasi: XL Home -> Pending Saya -> lead -> trigger GPS -> Visit To Customer.
#    buka-kamera.sh menolak lead non-OPEN (exit 2), jadi di sini lead sudah OPEN.
GPS_KEEP=1 OPEN=0 "$FLOW_DIR/buka-kamera.sh" "$LEAD"

# 2b. Isi Form Customer untuk lead OPEN: Nama Depan, layanan internet,
#     Aspirasi Biaya, Result. Helper tidak pernah menekan Kirim dan tidak
#     menimpa isian yang sudah ada.
if [ "${ISI_FORM:-1}" = "1" ]; then
  python3 tools/isi_form.py "$DEV" --lead "$LEAD"
fi

# 3. Buka kamera, kecuali lead ini sudah punya foto (kotaknya jadi pratinjau).
OUT="$(python3 tools/kamera.py siapkan "$DEV")"
echo "$OUT"
SEBELUM="$(printf '%s' "$OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("sebelum") or 0)')"
case "$OUT" in
  *'"dilewati": true'*)
    if [ "${KIRIM:-0}" = "1" ]; then
      echo "Lead $LEAD sudah punya foto ($OUT). Lanjut menekan Kirim..."
      segarkan_gps
      python3 tools/kirim.py "$DEV" --lead "$LEAD"
      echo "Selesai: $LEAD sudah dikirim otomatis."
    else
      echo "Lead $LEAD sudah punya foto ($OUT). Tidak ditambah; Kirim tetap manual."
    fi
    exit 0
    ;;
esac

# 4. Mode preview: berhenti dengan kamera terbuka.
if [ "${PREVIEW:-0}" = "1" ]; then
  echo "Preview foto untuk $LEAD terbuka. Tidak memotret."
  exit 0
fi

# 5. Potret + kembali ke form.
python3 tools/kamera.py potret "$DEV" --lead "$LEAD" --sebelum "$SEBELUM" ${SIMPAN:+--simpan}

# 6. Opsional: tekan Kirim. Default tetap manual; aktifkan dengan KIRIM=1.
if [ "${KIRIM:-0}" = "1" ]; then
  echo "Menekan Kirim untuk $LEAD..."
  segarkan_gps
  python3 tools/kirim.py "$DEV" --lead "$LEAD"
  echo "Selesai: $LEAD sudah dikirim otomatis."
else
  echo "Selesai: foto lokasi $LEAD terpasang. Silakan cek form dan tekan Kirim sendiri."
fi

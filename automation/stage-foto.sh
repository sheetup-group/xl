#!/usr/bin/env bash
# Ganti isi file kamera emulator secara instan (hot-swap, tanpa restart emulator).
# File tujuan otomatis mengikuti -camera-back imagefile:<file> emulator yang
# sedang jalan (bisa dipaksa lewat FOTO_STAGE atau --stage).
#
# Pemakaian:
#   ./stage-foto.sh barcode          → pasang barcode attendance (barcode-asli.jpeg)
#   ./stage-foto.sh auto             → foto acak Siang (10:00-16:00) / Malam (19:00-22:00)
#   ./stage-foto.sh siang            → paksa foto acak dari Siang Start 10.00
#   ./stage-foto.sh malam            → paksa foto acak dari Malam Start 19.00
#   ./stage-foto.sh path/ke/foto.jpg → pakai file gambar tertentu
set -euo pipefail
cd "$(dirname "$0")"

BARCODE="picture/barcode.jpeg"
BARCODE_ASLI="picture/barcode-asli.jpeg"
# Simpan satu salinan barcode asli supaya tidak hilang kalau file kamera ditimpa foto.
if [ -f "$BARCODE" ] && [ ! -f "$BARCODE_ASLI" ]; then
  cp -p "$BARCODE" "$BARCODE_ASLI"
  echo "Barcode asli disimpan: $BARCODE_ASLI"
fi

MODE="${1:?Pemakaian: ./stage-foto.sh <barcode|auto|siang|malam|file.jpg>}"
case "$MODE" in
  barcode)
    SRC="$BARCODE_ASLI"; [ -f "$SRC" ] || SRC="$BARCODE"
    # Jangan di-resize/re-encode: barcode harus tetap tajam.
    exec python3 tools/foto.py stage ATTENDANCE --file "$SRC" --no-normalize
    ;;
  auto)
    exec python3 tools/foto.py stage MANUAL --auto-waktu
    ;;
  siang|malam)
    exec python3 tools/foto.py stage MANUAL --waktu "$MODE"
    ;;
  *)
    exec python3 tools/foto.py stage MANUAL --file "$MODE"
    ;;
esac

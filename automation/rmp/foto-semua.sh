#!/usr/bin/env bash
# Pasang foto lokasi untuk BANYAK lead dari data/foto.csv (atau lead tertentu).
# Per lead: ganti file staging kamera → buka lead → buka kamera → potret → cek
# jumlah foto di form. Default berhenti sebelum "Kirim"; pakai KIRIM=1 untuk
# ikut menekan Kirim otomatis.
#
# Prasyarat: emulator sudah dijalankan sekali dengan ./emulator-imagefile.sh
# Pemakaian:
#   ./foto-semua.sh                          → semua lead di data/foto.csv
#   ./foto-semua.sh --open                   → semua lead OPEN di "Pending Saya"
#   ./foto-semua.sh --open --satu            → hanya lead OPEN pertama (1 lead)
#   ./foto-semua.sh --open --batas 3         → hanya 3 lead OPEN pertama
#   ./foto-semua.sh LEAD-a LEAD-b            → hanya lead tertentu
#   DEVICE=emulator-5554 ./foto-semua.sh
#   KIRIM=1 ./foto-semua.sh --open --satu    → 1 lead, isi + foto + Kirim
set -uo pipefail
FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
cd "$AUTOMATION_DIR"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}" ANDROID_SDK_ROOT="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
export PATH="$AUTOMATION_DIR/tools/shim:$PATH"   # flutter di mesin ini macet → maestro ikut macet

DEV="${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
[ -n "$DEV" ] || { echo "HP/emulator belum tersambung"; exit 1; }
export DEVICE="$DEV"
mkdir -p data/log

# Kamera harus sudah mode imagefile; kalau tidak, foto database tidak akan tampil.
if ! pgrep -f 'camera-back imagefile:' >/dev/null; then
  echo "PERHATIAN: emulator sepertinya tidak dijalankan dengan -camera-back imagefile:"
  echo "            Jalankan sekali: ./emulator-imagefile.sh (data app tetap)."
fi

DARI_OPEN=0
BATAS=0
LEADS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --open) DARI_OPEN=1; shift ;;
    --satu) BATAS=1; shift ;;
    --batas)
      BATAS="${2:?--batas butuh angka}"
      shift 2
      ;;
    *) LEADS+=("$1"); shift ;;
  esac
done
case "$BATAS" in
  ''|*[!0-9]*) echo "--batas harus berupa angka"; exit 1 ;;
esac
if [ ${#LEADS[@]} -eq 0 ]; then
  if [ "$DARI_OPEN" = "1" ]; then
    tools/ke-pending-saya.sh "$DEV" > data/log/daftar-foto.log 2>&1 \
      || { echo "Gagal membuka Pending Saya (lihat data/log/daftar-foto.log)"; exit 1; }
    DAFTAR_ARGS=()
    [ "$BATAS" -gt 0 ] && DAFTAR_ARGS=(--batas "$BATAS")
    while IFS= read -r l; do [ -n "$l" ] && LEADS+=("$l"); done < <(python3 tools/ambil_koordinat.py daftar-open "$DEV" ${DAFTAR_ARGS[@]+"${DAFTAR_ARGS[@]}"})
  else
    while IFS= read -r l; do [ -n "$l" ] && LEADS+=("$l"); done < <(python3 tools/foto.py list | \
      python3 -c 'import json,sys
for baris in sys.stdin:
    baris = baris.strip()
    if baris:
        print(json.loads(baris)["lead_id"])')
  fi
fi
[ ${#LEADS[@]} -gt 0 ] || { echo "Tidak ada lead untuk diproses."; exit 0; }
if [ "$BATAS" -gt 0 ] && [ ${#LEADS[@]} -gt "$BATAS" ]; then
  LEADS=("${LEADS[@]:0:$BATAS}")
fi
echo "Lead diproses: ${#LEADS[@]}"

OK=0; GAGAL=()
n=0
for l in "${LEADS[@]}"; do
  n=$((n+1))
  printf '[%d/%d] %s ... ' "$n" "${#LEADS[@]}" "$l"
  if "$FLOW_DIR/visit-foto.sh" "$l" > "data/log/foto-$l.log" 2>&1 \
     || { [ "${KIRIM:-0}" != "1" ] && "$FLOW_DIR/visit-foto.sh" "$l" > "data/log/foto-$l.log" 2>&1; }; then
    echo "OK $(python3 - "data/log/foto-$l.log" <<'PY'
import json, sys
dilewati, jumlah = None, "?"
for baris in open(sys.argv[1], encoding="utf-8"):
    baris = baris.strip()
    if not baris.startswith("{"):
        continue
    try:
        d = json.loads(baris)
    except ValueError:
        continue
    if "foto_lokasi" in d:
        jumlah = d["foto_lokasi"]
        dilewati = d.get("dilewati")
print(f"{jumlah} (dilewati: sudah ada foto)" if dilewati else jumlah)
PY
)"
    OK=$((OK+1))
  else
    echo "GAGAL (lihat data/log/foto-$l.log)"; GAGAL+=("$l")
  fi
done

if [ "${KIRIM:-0}" = "1" ]; then
  echo "Selesai: $OK berhasil, ${#GAGAL[@]} gagal. Kirim otomatis dijalankan."
else
  echo "Selesai: $OK berhasil, ${#GAGAL[@]} gagal. Kirim tetap manual."
fi
[ ${#GAGAL[@]} -eq 0 ] || printf 'Gagal: %s\n' "${GAGAL[@]}"

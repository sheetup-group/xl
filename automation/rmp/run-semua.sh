#!/usr/bin/env bash
# Ambil Building Longitude/Latitude untuk SEMUA lead berstatus OPEN di "Pending Saya".
# Lead yang sudah ada di data/koordinat.csv dilewati (pakai --ulang untuk mengambil ulang semua).
# Hasil: data/koordinat.csv + peta per lead di data/peta/<LEAD>.kml; log per lead di data/log/.
# Pemakaian:
#   ./run-semua.sh                    → semua lead OPEN yang belum diambil
#   ./run-semua.sh --ulang            → semua lead OPEN, termasuk yang sudah ada
#   ./run-semua.sh --ulang LEAD-a LEAD-b → hanya lead tertentu
#   DEVICE=emulator-5554 ./run-semua.sh
set -uo pipefail
FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
cd "$AUTOMATION_DIR"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}" ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
export PATH="$AUTOMATION_DIR/tools/shim:$PATH"   # flutter di mesin ini macet → maestro ikut macet
# Opsional: --ulang, dan/atau daftar nomor lead tertentu (tanpa memindai daftar)
ULANG=0; [ "${1:-}" = "--ulang" ] && { ULANG=1; shift; }
PILIHAN=("$@")
export DEVICE="${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
[ -n "$DEVICE" ] || { echo "HP/emulator belum tersambung"; exit 1; }
mkdir -p data/log

# 1. Buka daftar Pending Saya dan kumpulkan semua lead OPEN
tools/ke-pending-saya.sh "$DEVICE" > data/log/daftar.log 2>&1 \
  || { echo "Gagal membuka Pending Saya (lihat data/log/daftar.log)"; exit 1; }
LEADS=()
if [ ${#PILIHAN[@]} -gt 0 ]; then LEADS=("${PILIHAN[@]}")
else while IFS= read -r l; do [ -n "$l" ] && LEADS+=("$l"); done < <(python3 tools/ambil_koordinat.py daftar-open "$DEVICE"); fi
[ ${#LEADS[@]} -gt 0 ] || { echo "Tidak ada lead OPEN."; exit 0; }

# 2. Saring yang sudah pernah diambil
TODO=()
for l in "${LEADS[@]}"; do
  if [ $ULANG -eq 0 ] && [ -f data/koordinat.csv ] && cut -d, -f2 data/koordinat.csv | grep -qx "$l"; then continue; fi
  TODO+=("$l")
done
echo "Lead OPEN: ${#LEADS[@]}, akan diambil: ${#TODO[@]}"

# 3. Ambil satu per satu; gagal = coba sekali lagi, lalu lanjut ke lead berikutnya
OK=0; GAGAL=()
n=0
for l in "${TODO[@]}"; do
  n=$((n+1))
  printf '[%d/%d] %s ... ' "$n" "${#TODO[@]}" "$l"
  if "$FLOW_DIR/run.sh" "$l" > "data/log/$l.log" 2>&1 || "$FLOW_DIR/run.sh" "$l" > "data/log/$l.log" 2>&1; then
    echo "OK $(grep -h '"lead_id"' "data/log/$l.log" | tail -n 1 | python3 -c 'import json,sys; r=json.loads(sys.stdin.read() or "{}"); print(r.get("building_longitude",""), r.get("building_latitude",""))')"
    OK=$((OK+1))
  else
    echo "GAGAL (lihat data/log/$l.log)"; GAGAL+=("$l")
  fi
done

python3 tools/buat_peta.py data/koordinat.csv data/peta
echo "Selesai: $OK berhasil, ${#GAGAL[@]} gagal."
[ ${#GAGAL[@]} -eq 0 ] || printf 'Gagal: %s\n' "${GAGAL[@]}"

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
#   --retry-gagal N                          → ulangi lead gagal N kali (default 1)
#   RETRY_GAGAL=0                            → jangan ulangi lead gagal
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
    --retry-gagal)
      RETRY_GAGAL="${2:?--retry-gagal butuh angka}"
      shift 2 ;;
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
RETRY_GAGAL="${RETRY_GAGAL:-1}"
case "$RETRY_GAGAL" in
  ''|*[!0-9]*) echo "--retry-gagal harus berupa angka"; exit 1 ;;
esac

# Gagal karena bug app / data tidak bisa dipakai ulang: jangan di-retry.
permanen_gagal() {
  grep -qiE "field wajib|app bug|tidak ada foto|di luar jadwal|tidak ditemukan|lead tidak" "$1" 2>/dev/null
}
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

# Self-healing ringan: device hilang -> nyalakan emulator; sesi hilang -> stop.
pastikan_siap() {
  if ! adb get-state >/dev/null 2>&1; then
    echo "Device hilang; menyalakan emulator..." >&2
    nohup ./emulator-imagefile.sh >/tmp/rmp-heal-emulator.log 2>&1 &
    for _ in $(seq 1 80); do
      sleep 3
      adb get-state >/dev/null 2>&1 && break
    done
    adb get-state >/dev/null 2>&1 || { echo "GAGAL: emulator tidak kembali" >&2; return 1; }
  fi
  if ! python3 tools/login.py status --device "$DEV" 2>/dev/null | tail -n1 | grep -q '"logged_in": true'; then
    echo "GAGAL: sesi MateLine hilang (perlu login/MFA). Run dihentikan." >&2
    return 1
  fi
  return 0
}

OK=0; GAGAL=(); BUG=(); PERLU_MANUAL=(); BUG_OPSI=0
n=0
for l in "${LEADS[@]}"; do
  n=$((n+1))
  if ! pastikan_siap; then
    PERLU_MANUAL+=("${LEADS[@]:$((n-1))}")
    break
  fi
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
    if grep -q "PERINGATAN: opsi" "data/log/foto-$l.log" 2>/dev/null; then
      BUG_OPSI=$((BUG_OPSI+1))
      echo "    (opsi app berubah — field dibiarkan kosong, lihat data/log/bug-opsi-dropdown.csv)"
    fi
  else
    if grep -q "BUG_FORM" "data/log/foto-$l.log" 2>/dev/null; then
      echo "BUG (dropdown/field app — ditunda ke fase BUG)"
      BUG+=("$l")
    else
      echo "GAGAL (lihat data/log/foto-$l.log)"; GAGAL+=("$l")
    fi
  fi
done

if [ ${#GAGAL[@]} -gt 0 ] && [ "$RETRY_GAGAL" -gt 0 ]; then
  echo "Retry ${#GAGAL[@]} lead gagal (maks $RETRY_GAGAL putaran)..."
  for putaran in $(seq 1 "$RETRY_GAGAL"); do
    [ ${#GAGAL[@]} -eq 0 ] && break
    SISA=()
    for l in "${GAGAL[@]}"; do
      log="data/log/foto-$l.log"
      if permanen_gagal "$log"; then
        PERLU_MANUAL+=("$l")
        continue
      fi
      echo "  retry $putaran: $l"
      # Soft reset: aplikasi kadang macet setelah satu kegagalan.
      adb -s "$DEV" shell am force-stop com.huawei.matelinex.mobile >/dev/null 2>&1 || true
      sleep 2
      if "$FLOW_DIR/visit-foto.sh" "$l" > "$log" 2>&1; then
        OK=$((OK+1))
        echo "    OK setelah retry"
      else
        SISA+=("$l")
      fi
    done
    GAGAL=("${SISA[@]+"${SISA[@]}"}")
  done
fi

# Fase BUG: lead yang kena bug form dicoba lagi SETELAH lead lain selesai.
if [ ${#BUG[@]} -gt 0 ]; then
  echo "Fase BUG: ${#BUG[@]} lead (dijalankan setelah lead lain selesai)..."
  for l in "${BUG[@]}"; do
    echo "  bug-flow: $l"
    adb -s "$DEV" shell am force-stop com.huawei.matelinex.mobile >/dev/null 2>&1 || true
    sleep 2
    if RMP_BUG_LADDER=1 "$FLOW_DIR/visit-foto.sh" "$l" > "data/log/foto-$l.log" 2>&1; then
      OK=$((OK+1))
      echo "    OK lewat bug flow"
    else
      PERLU_MANUAL+=("$l")
      echo "    masih gagal -> perlu manual"
    fi
  done
fi

if [ ${#PERLU_MANUAL[@]} -gt 0 ]; then
  mkdir -p data/log
  printf '%s\n' "${PERLU_MANUAL[@]}" > "data/log/perlu-manual-$(date +%Y%m%d).txt"
fi

if [ "${KIRIM:-0}" = "1" ]; then
  echo "Selesai: $OK berhasil, ${#GAGAL[@]} gagal, ${#PERLU_MANUAL[@]} perlu manual. Kirim otomatis dijalankan."
else
  echo "Selesai: $OK berhasil, ${#GAGAL[@]} gagal, ${#PERLU_MANUAL[@]} perlu manual. Kirim tetap manual."
fi
[ ${#GAGAL[@]} -eq 0 ] || printf 'Gagal: %s\n' "${GAGAL[@]}"
[ ${#PERLU_MANUAL[@]} -eq 0 ] || printf 'Perlu manual (bug app): %s\n' "${PERLU_MANUAL[@]}"
if [ "$BUG_OPSI" -gt 0 ]; then
  echo "Bug opsi app: $BUG_OPSI lead (rekap: data/log/bug-opsi-dropdown.csv; bukti: data/log/gagal-opsi-*.png)"
fi

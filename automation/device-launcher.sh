#!/usr/bin/env bash
# Nyalakan beberapa emulator sekaligus, masing-masing dengan kamera imagefile
# dan file staging sendiri (tidak saling menimpa).
#
# Format devices.conf (spasi, # untuk komentar):
#   pixel8_api35        5554
#   pixel8_api35_b      5556   data/devices/emulator-5556/stage.jpg
#
# Pemakaian:
#   cp devices.conf.example devices.conf   # lalu sunting
#   ./device-launcher.sh
#   AVD=pixel8_api35 PORT=5554 ./device-launcher.sh   # satu device saja
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
CONF="${RMP_DEVICES_CONF:-$ROOT/devices.conf}"
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1
SDK="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export ANDROID_HOME="$SDK" ANDROID_SDK_ROOT="$SDK"
export PATH="$SDK/platform-tools:$SDK/emulator:$PATH"

mkdir -p "$ROOT/data/devices" "$ROOT/data/log"
SEEN="$ROOT/data/devices/.avd-seen"
: > "$SEEN"

siapkan_stage() {
  local stage="$1"
  [ -s "$stage" ] && return 0
  mkdir -p "$(dirname "$stage")"
  local kandidat
  kandidat="$(find "$ROOT/picture" -type f \( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' \) 2>/dev/null | head -n1 || true)"
  [ -n "$kandidat" ] || kandidat="$ROOT/picture/barcode-bandung-fit.png"
  cp "$kandidat" "$stage"
}

nyalakan() {
  local avd="$1" port="$2" stage="$3"
  local serial="emulator-$port"
  local dir="$ROOT/data/devices/$serial"
  local log="$ROOT/data/log/emulator-$serial.log"
  local pidfile="$dir/emulator.pid"
  mkdir -p "$dir"

  if [ "$DRY" = "1" ]; then
    siapkan_stage "$stage"
    echo "[dry-run] emulator -avd $avd -port $port -camera-back imagefile:$stage"
    return 0
  fi

  if adb -s "$serial" get-state >/dev/null 2>&1; then
    echo "[$serial] sudah jalan; dilewati."
    return 0
  fi
  if pgrep -f -- "-port $port" >/dev/null 2>&1; then
    echo "[$serial] proses emulator sudah ada; menunggu adb..."
    adb -s "$serial" wait-for-device || true
    return 0
  fi

  siapkan_stage "$stage"

  local ro=""
  if pgrep -f -- "-avd $avd" >/dev/null 2>&1; then
    ro="-read-only"
    echo "[$serial] AVD $avd sudah dipakai proses lain → -read-only." >&2
  elif grep -qx "$avd" "$SEEN"; then
    ro="-read-only"
    echo "[$serial] AVD $avd sudah dipakai device lain → -read-only." >&2
    echo "           Untuk sesi yang persisten, clone AVD: ./avd-clone.sh $avd ${avd}_$port" >&2
  else
    echo "$avd" >> "$SEEN"
  fi

  echo "[$serial] menjalankan AVD $avd (kamera: $stage)"
  nohup "$SDK/emulator/emulator" -avd "$avd" -port "$port" \
    -gpu "${GPU:-host}" \
    -camera-back "imagefile:$stage" -camera-front "${CAMERA_FRONT:-none}" \
    -dns-server "${DNS_SERVER:-1.1.1.1,8.8.8.8}" \
    -timezone "${TZ_WAKTU:-Asia/Makassar}" \
    -no-snapshot-load \
    -adb-path "$SDK/platform-tools/adb" \
    -prop "persist.sys.usb.config=adb" -skip-adb-auth \
    $ro >"$log" 2>&1 &
  echo $! > "$pidfile"
  disown || true

  echo -n "[$serial] menunggu boot"
  adb -s "$serial" wait-for-device
  for _ in $(seq 1 150); do
    if [ "$(adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; then
      echo " OK"
      break
    fi
    echo -n "."
    sleep 2
  done
  if [ "$(adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != "1" ]; then
    echo
    echo "[$serial] GAGAL boot; lihat $log" >&2
    return 1
  fi

  if ! ps -Ao command= | grep -F -- "-port $port" | grep -F -- "-camera-back imagefile:$stage" >/dev/null; then
    echo "[$serial] PERINGATAN: kamera imagefile tidak terverifikasi." >&2
  else
    echo "[$serial] kamera terverifikasi."
  fi
}

jumlah=0
if [ -n "${AVD:-}" ] && [ -n "${PORT:-}" ]; then
  nyalakan "$AVD" "$PORT" "${FOTO_STAGE:-$ROOT/data/devices/emulator-$PORT/stage.jpg}"
  jumlah=1
elif [ -f "$CONF" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%%#*}"
    # shellcheck disable=SC2086
    set -- $line
    [ $# -ge 2 ] || continue
    case "$2" in ''|*[!0-9]*) continue ;; esac
    stage="${3:-$ROOT/data/devices/emulator-$2/stage.jpg}"
    nyalakan "$1" "$2" "$stage"
    jumlah=$((jumlah + 1))
  done < "$CONF"
else
  echo "Tidak ada $CONF. Salin dulu: cp devices.conf.example devices.conf" >&2
  exit 1
fi

if [ "$jumlah" -eq 0 ]; then
  echo "Tidak ada device di $CONF" >&2
  exit 1
fi

# Daftarkan ke DB kalau dashboard sudah dipasang.
if [ -d "$ROOT/web" ] && [ "$DRY" = "0" ]; then
  ( cd "$ROOT" && python3 -m web.admin sync-devices ) || true
fi

echo
echo "Selesai. Jalankan satu worker per device:"
now=0
if [ -f "$CONF" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%%#*}"
    set -- $line
    [ $# -ge 2 ] || continue
    case "$2" in ''|*[!0-9]*) continue ;; esac
    printf '  python3 -m web.worker --device emulator-%s\n' "$2"
    now=$((now + 1))
  done < "$CONF"
fi
[ "$now" -gt 0 ] || echo "  python3 -m web.worker --device emulator-${PORT:-5554}"

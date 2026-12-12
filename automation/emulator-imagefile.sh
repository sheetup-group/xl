#!/usr/bin/env bash
# Jalankan emulator SEKALI dengan kamera belakang = file gambar.
# Setelah ini, ganti foto per lead cukup dengan menimpa file staging; emulator
# membaca ulang gambar saat kamera dibuka, jadi TIDAK perlu restart lagi.
#
# Pemakaian:
#   ./emulator-imagefile.sh                 # AVD pixel8_api35, GPU host
#   AVD=pixel8_api35 ./emulator-imagefile.sh
#   FOTO_STAGE=/path/foto.jpg ./emulator-imagefile.sh
#
# Data app (login, draft, dsb.) tidak dihapus. Emulator hanya cold boot.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"
# ANDROID_HOME di mesin ini bisa menunjuk ke commandlinetools Homebrew yang
# tidak punya binary emulator. Pakai SDK resmi kalau ada.
SDK="${ANDROID_HOME:-}"
[ -x "$SDK/emulator/emulator" ] || SDK="$HOME/Library/Android/sdk"
export ANDROID_HOME="$SDK"
export ANDROID_SDK_ROOT="$SDK"
export PATH="$SDK/platform-tools:$SDK/emulator:$PATH"

STAGE="${FOTO_STAGE:-$ROOT/data/foto/_stage/mateline-foto.jpg}"
mkdir -p "$(dirname "$STAGE")" "$ROOT/data/log"
if [ ! -s "$STAGE" ]; then
  cp "$ROOT/data/foto/contoh-1.jpg" "$STAGE"
  echo "Staging awal dibuat: $STAGE"
fi
STAGE="$(cd "$(dirname "$STAGE")" && pwd)/$(basename "$STAGE")"

# Nama AVD: dari emulator yang sedang jalan, atau env/default.
AVD="${AVD:-}"
if [ -z "$AVD" ] && adb get-state >/dev/null 2>&1; then
  AVD="$(adb emu avd name 2>/dev/null | head -n1 | tr -d '\r')"
fi
AVD="${AVD:-pixel8_api35}"
GPU="${GPU:-host}"

qemu_pids() { pgrep -f "qemu-system.*-avd $AVD" || true; }
kamera_kita() {
  ps -Ao command= | grep -F "qemu-system" | grep -F -- "-avd $AVD" \
    | grep -F -- "-camera-back imagefile:$STAGE" >/dev/null
}
emu_dev() { adb devices | awk 'NR>1 && $2=="device" && $1 ~ /^emulator-/{print $1; exit}'; }
LOG="$ROOT/data/log/emulator.log"

verifikasi_kamera() {
  if ! kamera_kita; then
    echo "GAGAL: emulator tidak memakai -camera-back imagefile:$STAGE"
    echo "Perintah emulator yang jalan:"
    ps -Ao command= | grep -F "qemu-system" | grep -F -- "-avd $AVD" | head -n 1
    echo "Lihat log: $LOG"
    exit 1
  fi
  [ -s "$STAGE" ] || { echo "GAGAL: file staging kosong/tidak ada: $STAGE"; exit 1; }
  echo "Kamera terverifikasi: -camera-back imagefile:$STAGE"
}

cek_login() {
  adb -s "$DEV" shell am start -f 0x10008000 \
    -n com.huawei.matelinex.mobile/com.huawei.mateline.uiframework.temp1.SplashActivity \
    >/dev/null 2>&1 || true
  sleep 6
  if adb -s "$DEV" shell dumpsys window | grep -q "LoginIndexActivity"; then
    echo "PERHATIAN: MateLine minta login. Worker akan login otomatis;"
    echo "           manual: python3 tools/login.py login --device $DEV --email ..."
  else
    echo "MateLine siap (tidak minta login)."
  fi
}

# Kalau emulator sudah jalan dengan metode kita (AVD + imagefile + staging yang
# sama), JANGAN restart: login dan state aplikasi tetap utuh. Restart hanya
# dilakukan kalau emulator belum jalan atau kameranya bukan imagefile.
if [ -n "$(qemu_pids)" ] && kamera_kita; then
  echo "Emulator $AVD sudah berjalan dengan metode kita; tidak di-restart."
  adb wait-for-device
  for _ in $(seq 1 60); do
    [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ] && break
    sleep 2
  done
  DEV="$(emu_dev)"
  [ -n "$DEV" ] || { echo "GAGAL: emulator tidak terdeteksi di adb (adb devices kosong)"; exit 1; }
  verifikasi_kamera
  echo "Emulator siap: $DEV"
  cek_login
  exit 0
fi

CUR_DEV="$(emu_dev)"
if [ -n "$(qemu_pids)" ] || [ -n "$CUR_DEV" ]; then
  echo "Mematikan emulator $AVD (data tetap disimpan)..."
  [ -n "$CUR_DEV" ] && adb -s "$CUR_DEV" emu kill >/dev/null 2>&1 || true
  for _ in $(seq 1 60); do
    pgrep -f "qemu-system.*-avd $AVD" >/dev/null || break
    sleep 1
  done
  if [ -n "$(qemu_pids)" ]; then
    echo "Emulator belum berhenti, kirim TERM..."
    qemu_pids | xargs kill -TERM || true
    for _ in $(seq 1 20); do
      pgrep -f "qemu-system.*-avd $AVD" >/dev/null || break
      sleep 1
    done
  fi
fi

# Pastikan adb tidak menunjuk ke device lama, dan bersihkan lock AVD yang tertinggal.
for _ in $(seq 1 20); do
  [ -z "$(adb devices | awk 'NR>1 && $2=="device"{print $1}')" ] && break
  sleep 0.5
done
if [ -z "$(qemu_pids)" ]; then
  rm -f "$HOME/.android/avd/$AVD.avd/"*.lock 2>/dev/null || true
fi

echo "Menjalankan $AVD dengan kamera imagefile: $STAGE"
# DNS eksplisit: resolver bawaan emulator kadang gagal (login MateLine
# jadi "Unable to resolve host").
DNS="${DNS_SERVER:-1.1.1.1,8.8.8.8}"
EXTRA=(-no-snapshot-load -adb-path "$ANDROID_HOME/platform-tools/adb" -prop "persist.sys.usb.config=adb" -skip-adb-auth -dns-server "$DNS" -timezone "${TZ_WAKTU:-Asia/Makassar}")
[ "${NO_SNAPSHOT_SAVE:-0}" = "1" ] && EXTRA+=(-no-snapshot-save)
nohup "$ANDROID_HOME/emulator/emulator" -avd "$AVD" -gpu "$GPU" \
  -camera-back "imagefile:$STAGE" -camera-front "${CAMERA_FRONT:-none}" \
  "${EXTRA[@]}" >"$LOG" 2>&1 &
echo $! > "$ROOT/data/emulator.pid"
disown || true

echo -n "Menunggu boot"
adb wait-for-device
for _ in $(seq 1 150); do
  if [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; then
    echo " OK"
    break
  fi
  echo -n "."
  sleep 2
done
if [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != "1" ]; then
  echo
  echo "GAGAL: emulator belum selesai boot. Lihat $LOG"
  exit 1
fi

DEV="$(emu_dev)"
[ -n "$DEV" ] || { echo "GAGAL: emulator tidak terdeteksi di adb (adb devices kosong)"; exit 1; }

# Verifikasi: emulator yang baru dijalankan WAJIB memakai metode kita, yaitu
# kamera belakang = imagefile ke file staging yang sama. Kalau tidak, automation
# akan memotret pemandangan virtual, bukan foto yang disiapkan.
verifikasi_kamera

AVD_AKTIF="$(adb -s "$DEV" emu avd name 2>/dev/null | head -n1 | tr -d '\r')"
if [ -n "$AVD_AKTIF" ] && [ "$AVD_AKTIF" != "$AVD" ]; then
  echo "GAGAL: device $DEV bukan AVD $AVD (yang aktif: $AVD_AKTIF)"
  exit 1
fi

echo "Emulator siap: $DEV"
grep -i -E 'camera.*imagefile|imagefile.*camera' "$LOG" | tail -n 3 || true

# Cek sesi login tanpa mengubah apa pun.
cek_login

#!/usr/bin/env bash
# Buka MateLine dan tunggu Homepage (MainActivity) benar-benar tampil.
# Dipakai buka-kamera.sh dan run-semua.sh. Sesi login tidak diubah.
#
# Activity MateLine kadang gagal tampil sesudah cold boot atau sesudah kamera
# (launcher menimpa), jadi percobaan diulang beberapa kali.
#
# Pemakaian: tools/buka-aplikasi.sh [device]
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEV="${1:-${DEVICE:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}}"
[ -n "$DEV" ] || { echo "HP/emulator belum tersambung"; exit 1; }
APP=com.huawei.matelinex.mobile

# Google Autofill bisa menyisipkan nama akun emulator (mis. "maaullnit") ke
# kolom "Nama Depan" begitu kolom difokuskan, sehingga isian automation
# tertimpa. Matikan hanya di emulator supaya HP asli tidak berubah.
case "$DEV" in
  emulator-*)
    adb -s "$DEV" shell settings put secure autofill_service null >/dev/null 2>&1 || true
    # Gboard bisa macet di mode keyboard melayang (floating). Panelnya menutupi
    # label di kiri layar sehingga OCR membaca "Nama Depan" sebagai "epan" dan
    # pengisian form gagal. Restart proses IME di awal supaya keyboard menempel
    # kembali di bawah.
    adb -s "$DEV" shell am force-stop com.google.android.inputmethod.latin >/dev/null 2>&1 || true
    ;;
esac

# Proses lama bisa menyimpan status izin lokasi WebView yang basi; matikan dulu
# supaya prompt "Allow access to your geolocation" muncul dan koordinat terisi.
adb -s "$DEV" shell am force-stop "$APP" >/dev/null 2>&1 || true

for coba in 1 2 3; do
  adb -s "$DEV" shell am start -f 0x10008000 \
    -n "$APP/com.huawei.mateline.uiframework.temp1.SplashActivity" >/dev/null 2>&1 || true
  for _ in $(seq 1 25); do
    sleep 2
    FOKUS="$(adb -s "$DEV" shell dumpsys window | grep mCurrentFocus || true)"
    case "$FOKUS" in
      *LoginIndexActivity*)
        echo "MateLine minta login ulang: login manual dulu, lalu jalankan lagi."
        exit 1
        ;;
      *GuideActivity*|*PrivacyStatementActivity*)
        python3 "$HERE/login.py" skip-guide --device "$DEV" >/dev/null 2>&1 || true
        sleep 2
        continue
        ;;
      *MFAActivity*)
        echo "MateLine minta MFA: login manual (kode OTP) dulu."
        exit 1
        ;;
      *temp1.main.MainActivity*)
        sleep 2
        echo "MateLine siap di Homepage."
        exit 0
        ;;
    esac
  done
  echo "Percobaan $coba: MateLine belum tampil, ulangi..."
done

echo "GAGAL: MateLine tidak mau terbuka (lihat layar emulator)"
exit 1

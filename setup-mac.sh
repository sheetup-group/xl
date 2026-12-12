#!/usr/bin/env bash
# setup-mac.sh — setup satu perintah untuk RMP (MateLine XL Home) di macOS.
#
# Yang dilakukan:
#   1. Xcode Command Line Tools, Homebrew, Python + Pillow, Java + Maestro
#   2. Android SDK (platform-tools, emulator, API 35) + AVD pixel8_api35
#   3. Build OCR macOS Vision, siapkan folder data + foto staging
#   4. Jalankan emulator dengan kamera imagefile, install APK MateLine
#   5. Pasang command `run`, jalankan tes, dan smoke test `run rmp`
#
# Pemakaian:
#   ./setup-mac.sh                 # setup interaktif (login MateLine diminta manual)
#   ./setup-mac.sh --yes           # tanpa konfirmasi; login tetap manual
#   ./setup-mac.sh --no-emulator   # lewati boot emulator (untuk cek/CI)
#   ./setup-mac.sh --sdk DIR       # pakai Android SDK tertentu
#   ./setup-mac.sh --avd NAMA      # nama AVD (default: pixel8_api35)
#   ./setup-mac.sh --apk FILE      # pakai APK MateLine tertentu
#
# Script aman dijalankan berulang: komponen yang sudah ada dilewati.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTO=0
NO_EMULATOR=0
AVD_NAME="${AVD:-pixel8_api35}"
SDK_FLAG=""
APK_ARG=""

if [ -t 1 ]; then
  B=$'\033[1m'; G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; N=$'\033[0m'
else
  B=''; G=''; Y=''; R=''; N=''
fi
info() { printf '%s==>%s %s\n' "$B" "$N" "$*"; }
ok()   { printf '%s  OK%s  %s\n' "$G" "$N" "$*"; }
warn() { printf '%s  ! %s%s\n' "$Y" "$*" "$N"; }
die()  { printf '%s  X  %s%s\n' "$R" "$*" "$N" >&2; exit 1; }

confirm() {
  [ "$AUTO" = "1" ] && return 0
  printf '%s?%s %s [Y/n] ' "$Y" "$N" "$1"
  local ans
  read -r ans
  case "$ans" in
    n|N|no|NO|tidak|Tidak) return 1 ;;
    *) return 0 ;;
  esac
}

usage() {
  cat <<'EOF'
Setup RMP (MateLine XL Home) di macOS.

Pemakaian:
  ./setup-mac.sh                 setup interaktif
  ./setup-mac.sh --yes           tanpa konfirmasi (login MateLine tetap manual)
  ./setup-mac.sh --no-emulator   lewati boot emulator
  ./setup-mac.sh --sdk DIR       pakai Android SDK tertentu
  ./setup-mac.sh --avd NAMA      nama AVD (default: pixel8_api35)
  ./setup-mac.sh --apk FILE      pakai APK MateLine tertentu

Butuh koneksi internet (unduhan Xcode CLT, Homebrew, Android SDK, Maestro).
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) AUTO=1 ;;
    --no-emulator) NO_EMULATOR=1 ;;
    --avd) AVD_NAME="${2:?--avd butuh nama AVD}"; shift ;;
    --sdk) SDK_FLAG="${2:?--sdk butuh path SDK}"; shift ;;
    --apk) APK_ARG="${2:?--apk butuh path file}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "Argumen tidak dikenal: $1 (pakai --help)" ;;
  esac
  shift
done

[ "$(uname -s)" = "Darwin" ] || die "Script ini hanya untuk macOS."

printf '\n%sRMP — setup macOS%s\n' "$B" "$N"
printf 'Project: %s\n\n' "$ROOT"

# ---------------------------------------------------------------------------
# 0. Xcode Command Line Tools
# ---------------------------------------------------------------------------
info "Memeriksa Xcode Command Line Tools"
if ! xcode-select -p >/dev/null 2>&1; then
  warn "Xcode Command Line Tools belum terpasang."
  confirm "Pasang sekarang? Dialog macOS akan muncul." || die "Xcode CLT dibutuhkan."
  xcode-select --install >/dev/null 2>&1 || true
  printf '  Menunggu instalasi Xcode CLT selesai (dialog macOS)...'
  for _ in $(seq 1 240); do
    xcode-select -p >/dev/null 2>&1 && break
    printf '.'
    sleep 5
  done
  printf '\n'
  xcode-select -p >/dev/null 2>&1 \
    || die "Xcode CLT belum selesai. Selesaikan dialognya lalu jalankan script lagi."
fi
command -v swiftc >/dev/null 2>&1 || die "swiftc tidak ditemukan setelah Xcode CLT dipasang."
ok "Xcode CLT siap ($(xcode-select -p))"

# ---------------------------------------------------------------------------
# 1. Homebrew
# ---------------------------------------------------------------------------
info "Memeriksa Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  if [ -x /opt/homebrew/bin/brew ]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  elif [ -x /usr/local/bin/brew ]; then
    eval "$(/usr/local/bin/brew shellenv)"
  fi
fi
if ! command -v brew >/dev/null 2>&1; then
  warn "Homebrew belum terpasang."
  confirm "Pasang Homebrew sekarang? (butuh password admin)" || die "Homebrew dibutuhkan."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" \
    || die "Instalasi Homebrew gagal."
  if [ -x /opt/homebrew/bin/brew ]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  elif [ -x /usr/local/bin/brew ]; then
    eval "$(/usr/local/bin/brew shellenv)"
  fi
  command -v brew >/dev/null 2>&1 || die "brew tidak ditemukan setelah instalasi."
fi
ok "Homebrew: $(brew --prefix)"

# ---------------------------------------------------------------------------
# 2. Python + Pillow
# ---------------------------------------------------------------------------
info "Memeriksa Python 3"
command -v python3 >/dev/null 2>&1 || die "python3 tidak ditemukan."
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || die "Butuh Python 3.9+ (sekarang: $(python3 --version 2>&1))."
ok "Python: $(python3 --version 2>&1)"

if ! python3 -c 'import PIL' >/dev/null 2>&1; then
  info "Memasang Pillow (dipakai resize/EXIF foto)"
  if ! python3 -m pip install --user --quiet --disable-pip-version-check 'Pillow>=10,<12'; then
    # Homebrew Python 3.12+ menandai environment sebagai externally managed.
    warn "pip --user ditolak; mencoba dengan --break-system-packages"
    python3 -m pip install --user --break-system-packages --quiet \
      --disable-pip-version-check 'Pillow>=10,<12' \
      || die "Gagal memasang Pillow. Coba: python3 -m pip install --user Pillow"
  fi
fi
python3 -c 'import PIL' >/dev/null 2>&1 || die "Pillow masih belum bisa diimpor."
ok "Pillow: $(python3 -c 'import PIL; print(PIL.__version__)')"

# ---------------------------------------------------------------------------
# 3. Java + Maestro
# ---------------------------------------------------------------------------
info "Memeriksa Java + Maestro"
java_ok() {
  command -v java >/dev/null 2>&1 || return 1
  java -version 2>&1 | grep -qE 'version "(1[7-9]|[2-9][0-9])'
}
if ! java_ok; then
  # sdkmanager dan Maestro butuh Java 17+; Java 8 dari sistem tidak cukup.
  if ! brew list --formula openjdk >/dev/null 2>&1; then
    info "Memasang Java 17+ (openjdk)"
    brew install openjdk
  fi
  JAVA_PREFIX="$(brew --prefix openjdk)"
  export PATH="$JAVA_PREFIX/bin:$PATH"
fi
java_ok || die "Java 17+ tidak ditemukan. Pasang dengan: brew install openjdk"

if ! command -v maestro >/dev/null 2>&1; then
  info "Memasang Maestro"
  brew install maestro || die "Instalasi Maestro gagal."
fi
# `maestro --version` bisa menggantung karena memanggil flutter (lihat
# PETUNJUK-FOTO.md). Jalankan dengan shim flutter + batas waktu 20 detik.
maestro_version() {
  PATH="$ROOT/automation/tools/shim:$PATH" \
    perl -e 'alarm 20; exec @ARGV' maestro --version 2>&1 || true
}
MAESTRO_VER="$(maestro_version | tr -d '\r' | tail -n 1)"
if printf '%s' "$MAESTRO_VER" | grep -qE '[0-9]+\.[0-9]+'; then
  ok "Maestro: $MAESTRO_VER"
else
  warn "Maestro tidak merespons dalam 20 detik. Navigasi native tetap bisa dipakai."
fi

# ---------------------------------------------------------------------------
# 4. Android SDK + emulator + AVD
# ---------------------------------------------------------------------------
sdk_valid() {
  local cand="${1:-}"
  [ -n "$cand" ] && [ -d "$cand" ] || return 1
  [ -x "$cand/platform-tools/adb" ] || [ -d "$cand/cmdline-tools" ] \
    || [ -x "$cand/emulator/emulator" ]
}

find_sdk() {
  local cand
  # ~/Library/Android/sdk didahulukan supaya cocok dengan emulator yang biasanya
  # sudah jalan dan dengan default skrip lain di project ini.
  for cand in "$HOME/Library/Android/sdk" "${ANDROID_HOME:-}" \
              "$(brew --prefix 2>/dev/null)/share/android-commandlinetools"; do
    sdk_valid "$cand" && { printf '%s\n' "$cand"; return 0; }
  done
  return 1
}

info "Memeriksa Android SDK"
if [ -n "$SDK_FLAG" ]; then
  sdk_valid "$SDK_FLAG" \
    || die "SDK '$SDK_FLAG' tidak valid (tidak ada platform-tools/emulator/cmdline-tools)."
  SDK="$SDK_FLAG"
else
  SDK="$(find_sdk || true)"
  if [ -z "$SDK" ]; then
    info "Memasang Android command-line tools"
    brew install --cask android-commandlinetools || die "Instalasi Android SDK gagal."
    SDK="$(brew --prefix)/share/android-commandlinetools"
    [ -d "$SDK" ] || die "Folder SDK tidak ditemukan: $SDK"
  fi
fi
export ANDROID_HOME="$SDK"
export ANDROID_SDK_ROOT="$SDK"
export PATH="$SDK/platform-tools:$SDK/emulator:$SDK/cmdline-tools/latest/bin:$PATH"
ok "Android SDK: $SDK"

find_sdk_tool() {
  local tool="$1" p brew_sdk
  brew_sdk="$(brew --prefix 2>/dev/null)/share/android-commandlinetools"
  for p in "$SDK/cmdline-tools/latest/bin/$tool" "$SDK"/cmdline-tools/*/bin/"$tool" \
           "$SDK/tools/bin/$tool" \
           "$brew_sdk/cmdline-tools/latest/bin/$tool" \
           "$brew_sdk"/cmdline-tools/*/bin/"$tool"; do
    [ -x "$p" ] && { printf '%s\n' "$p"; return 0; }
  done
  command -v "$tool" 2>/dev/null || return 1
}

if ! SDKMANAGER="$(find_sdk_tool sdkmanager)"; then
  info "Memasang Android command-line tools (sdkmanager)"
  brew install --cask android-commandlinetools || die "Instalasi sdkmanager gagal."
  SDKMANAGER="$(find_sdk_tool sdkmanager)" || die "sdkmanager tidak ditemukan di $SDK."
fi
case "$(uname -m)" in
  arm64) ARCH_TAG="arm64-v8a" ;;
  x86_64) ARCH_TAG="x86_64" ;;
  *) die "Arsitektur tidak didukung: $(uname -m)" ;;
esac
IMAGE_ID="system-images;android-35;google_apis_playstore;$ARCH_TAG"

NEED_SDK=0
[ -x "$SDK/platform-tools/adb" ] || NEED_SDK=1
[ -x "$SDK/emulator/emulator" ] || NEED_SDK=1
[ -d "$SDK/platforms/android-35" ] || NEED_SDK=1
[ -d "$SDK/system-images/android-35/google_apis_playstore/$ARCH_TAG" ] || NEED_SDK=1

if [ "$NEED_SDK" = "1" ]; then
  info "Menerima lisensi Android SDK"
  yes | "$SDKMANAGER" --sdk_root="$SDK" --licenses >/dev/null 2>&1 || true

  info "Memasang komponen SDK (platform-tools, emulator, API 35)"
  info "Ini bisa mengunduh beberapa GB pada run pertama."
  "$SDKMANAGER" --sdk_root="$SDK" --install \
    "platform-tools" "emulator" "platforms;android-35" "$IMAGE_ID" \
    || die "sdkmanager gagal. Cek koneksi internet lalu ulangi."
else
  ok "Komponen SDK sudah lengkap"
fi
[ -x "$SDK/platform-tools/adb" ] || die "adb tidak ditemukan setelah instalasi."
[ -x "$SDK/emulator/emulator" ] || die "Binary emulator tidak ditemukan setelah instalasi."

EMULATOR="$SDK/emulator/emulator"
if "$EMULATOR" -list-avds 2>/dev/null | grep -qx "$AVD_NAME"; then
  ok "AVD $AVD_NAME sudah ada"
else
  AVDMANAGER="$(find_sdk_tool avdmanager)" || die "avdmanager tidak ditemukan."
  DEVICE_ID="pixel_8"
  if ! "$AVDMANAGER" list device 2>/dev/null | grep -q 'pixel_8'; then
    DEVICE_ID="pixel"
  fi
  info "Membuat AVD $AVD_NAME (profil $DEVICE_ID)"
  echo no | "$AVDMANAGER" create avd -n "$AVD_NAME" -k "$IMAGE_ID" -d "$DEVICE_ID" \
    || die "Gagal membuat AVD $AVD_NAME."
fi

# Simpan konfigurasi untuk terminal berikutnya (blok idempoten).
case "${SHELL:-}" in
  */zsh) RC="$HOME/.zshrc" ;;
  */bash) RC="$HOME/.bash_profile" ;;
  *) RC="$HOME/.profile" ;;
esac
touch "$RC"
python3 - "$RC" <<'PY'
import re, sys
path = sys.argv[1]
text = open(path).read()
text = re.sub(r"\n?# >>> RMP setup >>>.*?# <<< RMP setup <<<\n?", "\n", text, flags=re.S)
open(path, "w").write(text.rstrip() + "\n")
PY
{
  echo ""
  echo "# >>> RMP setup >>>"
  echo "export ANDROID_HOME=\"$SDK\""
  echo "export ANDROID_SDK_ROOT=\"\$ANDROID_HOME\""
  echo "export PATH=\"\$ANDROID_HOME/platform-tools:\$ANDROID_HOME/emulator:\$ANDROID_HOME/cmdline-tools/latest/bin:\$HOME/.local/bin:\$PATH\""
  echo "# <<< RMP setup <<<"
} >> "$RC"
ok "ANDROID_HOME + PATH ditulis ke $RC"

# ---------------------------------------------------------------------------
# 5. OCR, izin script, folder data
# ---------------------------------------------------------------------------
info "Menyiapkan OCR (macOS Vision)"
chmod +x "$ROOT/automation/run" "$ROOT/automation"/*.sh \
  "$ROOT/automation/rmp"/*.sh "$ROOT/automation/attendance"/*.sh \
  "$ROOT/gps"/*.sh 2>/dev/null || true
if [ ! -x "$ROOT/automation/tools/ocr" ] \
   || [ "$ROOT/automation/tools/ocr.swift" -nt "$ROOT/automation/tools/ocr" ]; then
  ( cd "$ROOT/automation" && swiftc -O tools/ocr.swift -o tools/ocr ) \
    || die "Gagal build tools/ocr."
fi
ok "OCR siap: automation/tools/ocr"

info "Menyiapkan folder data"
mkdir -p "$ROOT/automation/data/foto/_stage" "$ROOT/automation/data/log" \
  "$ROOT/automation/data/peta" "$ROOT/automation/data/osm" "$ROOT/gps/state"
[ -f "$ROOT/automation/data/foto.csv" ] \
  || printf 'lead_id,foto\n' > "$ROOT/automation/data/foto.csv"

STAGE="$ROOT/automation/data/foto/_stage/mateline-foto.jpg"
if [ ! -s "$STAGE" ]; then
  PHOTO="$(find "$ROOT/automation/picture/Pinterest" -type f \
    \( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' \) \
    -not -path '*/sudah dipakai/*' -print -quit 2>/dev/null || true)"
  if [ -n "$PHOTO" ]; then
    cp "$PHOTO" "$STAGE"
    ok "Foto staging diambil dari $(printf '%s' "$PHOTO" | sed "s|$ROOT/||")"
  else
    info "Membuat gambar staging contoh"
    python3 - "$STAGE" <<'PY'
import sys
from PIL import Image, ImageDraw, ImageFont

path = sys.argv[1]
w, h = 1800, 2400
im = Image.new("RGB", (w, h), (232, 236, 240))
d = ImageDraw.Draw(im)
d.rectangle([40, 40, w - 40, h - 40], outline=(150, 160, 170), width=8)

font = None
for f in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf",
          "/System/Library/Fonts/Supplemental/Arial.ttf"):
    try:
        font = ImageFont.truetype(f, 150)
        break
    except OSError:
        pass
text = "FOTO LOKASI"
if font:
    box = d.textbbox((0, 0), text, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    d.text(((w - tw) / 2, (h - th) / 2), text, fill=(90, 100, 110), font=font)
else:
    d.text((w / 2 - 200, h / 2), text, fill=(90, 100, 110))
im.save(path, "JPEG", quality=90)
PY
    ok "Gambar staging contoh dibuat"
  fi
fi

FOTO_TOTAL="$(find "$ROOT/automation/picture/Pinterest" -type f \
  \( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' \) \
  -not -path '*/sudah dipakai/*' 2>/dev/null | wc -l | tr -d ' ')"
if [ "${FOTO_TOTAL:-0}" = "0" ]; then
  warn "Belum ada foto lead di picture/Pinterest/Siang Start 10.00 atau Malam Start 19.00."
  warn "Tambahkan foto, atau isi automation/data/foto.csv sebelum run rmp."
fi

# ---------------------------------------------------------------------------
# 6. Emulator + APK + login
# ---------------------------------------------------------------------------
if [ "$NO_EMULATOR" = "1" ]; then
  warn "Melewati emulator (--no-emulator)."
else
  info "Menjalankan emulator dengan kamera imagefile (cold boot, 1-3 menit)"
  ( cd "$ROOT/automation" && AVD="$AVD_NAME" ./emulator-imagefile.sh ) \
    || die "Emulator gagal dijalankan. Lihat automation/data/log/emulator.log"
fi

DEV="$(adb devices 2>/dev/null | awk 'NR>1 && $2=="device" {print $1; exit}')"
if [ -z "$DEV" ]; then
  warn "Tidak ada emulator/perangkat di adb; langkah APK & login dilewati."
else
  ok "Perangkat: $DEV"

  if [ -n "$APK_ARG" ]; then
    APK="$APK_ARG"
  else
    APK="$(find "$ROOT/automation" -maxdepth 1 -name 'sec_matelinex-*.apk' -print -quit)"
  fi

  if [ -z "$APK" ] || [ ! -f "$APK" ]; then
    warn "APK MateLine tidak ditemukan (automation/sec_matelinex-*.apk)."
  elif adb -s "$DEV" shell pm list packages 2>/dev/null \
       | grep -q 'com.huawei.matelinex.mobile'; then
    ok "MateLine sudah terpasang"
  else
    info "Memasang MateLine: $(basename "$APK")"
    adb -s "$DEV" install -r "$APK" || die "Gagal memasang APK MateLine."
    ok "MateLine terpasang"
  fi

  if adb -s "$DEV" shell pm list packages 2>/dev/null \
       | grep -q 'com.huawei.matelinex.mobile'; then
    adb -s "$DEV" shell am start -f 0x10008000 \
      -n com.huawei.matelinex.mobile/com.huawei.mateline.uiframework.temp1.SplashActivity \
      >/dev/null 2>&1 || true
    sleep 6

    if adb -s "$DEV" shell dumpsys window 2>/dev/null | grep -q 'LoginIndexActivity'; then
      warn "MateLine meminta login."
      if [ "$AUTO" = "1" ]; then
        warn "Mode --yes: login manual di emulator setelah script selesai."
      else
        info "Login manual di jendela emulator, lalu kembali ke terminal ini."
        printf '  Tekan Enter setelah berhasil login... '
        read -r _
      fi
    fi

    LOGIN_OK=0
    for _ in $(seq 1 15); do
      if adb -s "$DEV" shell dumpsys window 2>/dev/null | grep -q 'temp1.main.MainActivity'; then
        LOGIN_OK=1
        break
      fi
      sleep 2
    done
    if [ "$LOGIN_OK" = "1" ]; then
      ok "MateLine siap di Homepage"
    else
      warn "Belum terdeteksi di Homepage. Buka aplikasi manual dan login bila perlu."
    fi
  fi
fi

# ---------------------------------------------------------------------------
# 7. Command `run`
# ---------------------------------------------------------------------------
info "Memasang command 'run'"
mkdir -p "$HOME/.local/bin"
ln -sf "$ROOT/automation/run" "$HOME/.local/bin/run"
export PATH="$HOME/.local/bin:$PATH"
ok "run -> $ROOT/automation/run"

# ---------------------------------------------------------------------------
# 8. Tes + smoke test
# ---------------------------------------------------------------------------
info "Menjalankan tes unit"
if ( cd "$ROOT/automation" && python3 -m unittest discover -s tools -p 'test_*.py' ); then
  ok "Tes tools lulus"
else
  warn "Sebagian tes tools gagal (biasanya tidak menghalangi setup)."
fi
if ( cd "$ROOT/automation" && python3 -m unittest discover -s attendance -p 'test_*.py' ); then
  ok "Tes attendance lulus"
else
  warn "Sebagian tes attendance gagal (biasanya tidak menghalangi setup)."
fi
if ( cd "$ROOT/automation" && python3 -m unittest discover -s web/tests -t . ); then
  ok "Tes dashboard/antrian lulus"
else
  warn "Sebagian tes dashboard gagal; cek manual."
fi

if "$ROOT/automation/run" rmp -1 --dry-run >/dev/null 2>&1; then
  ok "Smoke test 'run rmp -1 --dry-run' lulus"
else
  warn "Smoke test 'run rmp' gagal; cek manual."
fi

# ---------------------------------------------------------------------------
# Ringkasan
# ---------------------------------------------------------------------------
printf '\n%sSetup selesai.%s\n\n' "$B$G" "$N"
printf '  Project     : %s\n' "$ROOT"
printf '  Android SDK : %s\n' "$SDK"
printf '  AVD         : %s\n' "$AVD_NAME"
printf '  Perangkat   : %s\n' "${DEV:-tidak tersambung}"
printf '  Command run : %s\n\n' "$HOME/.local/bin/run"

cat <<'EOF'
Langkah berikutnya:
  1. Tambahkan foto lead ke:
       automation/picture/Pinterest/Siang Start 10.00/
       automation/picture/Pinterest/Malam Start 19.00/
     atau isi automation/data/foto.csv.
  2. Buka terminal baru (agar PATH dari file rc shell aktif), lalu coba:
       run rmp -1 --dry-run
       run rmp -1
  3. Ambil koordinat lead untuk GPS:
       cd automation && rmp/run-semua.sh
  4. Absensi opsional:
       cd automation/attendance && ./schedule.sh install
  5. Multi-user / multi-device (dashboard + antrian):
       cd automation
       cp devices.conf.example devices.conf
       ./device-launcher.sh
       ./web/start.sh all
       open http://127.0.0.1:8787
     Panduan: automation/web/README.md

Catatan:
  - Login MateLine bisa diotomasi (email + password) setelah UI dikalibrasi
    dengan `python3 tools/login.py probe`; verifikasi manual sekali.
  - Emulator memakai foto statis: JANGAN pakai untuk klaim kunjungan nyata.
  - Data lead/koordinat/foto/log bersifat sensitif; jangan di-commit/publikasikan.
EOF

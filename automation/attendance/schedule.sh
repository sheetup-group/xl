#!/usr/bin/env bash
# Pasang / hapus / cek jadwal macOS launchd untuk flow Attendance:
# aktif 1x setiap hari di antara 08:00-09:00 WITA (dijadwalkan pukul 08:05 WITA).
# launchd memakai jam lokal Mac, jadi jam di plist dihitung otomatis dari WITA.
#
# Pemakaian:
#   ./schedule.sh install     # aktifkan jadwal harian 08:05 WITA
#   ./schedule.sh uninstall   # matikan dan hapus jadwal
#   ./schedule.sh status      # cek status jadwal
set -euo pipefail

FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
LABEL="com.automation.mateline.attendance"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG_DIR="$AUTOMATION_DIR/data/log"
TZ_ABSEN="${ABSEN_TZ:-Asia/Makassar}"

# Jam lokal Mac yang setara dengan 08:05 WITA (zona absensi).
read -r JAM MENIT <<<"$(TZ_ABSEN="$TZ_ABSEN" python3 - <<'PY'
import datetime
import os
import zoneinfo

tz = zoneinfo.ZoneInfo(os.environ["TZ_ABSEN"])
target = datetime.datetime.now(tz).replace(hour=8, minute=5, second=0, microsecond=0)
local = target.astimezone()
print(local.hour, local.minute)
PY
)"

case "${1:-status}" in
  install)
    mkdir -p "$HOME/Library/LaunchAgents" "$LOG_DIR"
    cat >"$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$FLOW_DIR/attendance.sh</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$AUTOMATION_DIR</string>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>$JAM</integer>
    <key>Minute</key>
    <integer>$MENIT</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>$LOG_DIR/attendance-schedule.log</string>
  <key>StandardErrorPath</key>
  <string>$LOG_DIR/attendance-schedule.err.log</string>
</dict>
</plist>
EOF
    launchctl unload "$PLIST" >/dev/null 2>&1 || true
    launchctl load "$PLIST"
    echo "Jadwal attendance terpasang ($PLIST) — jalan setiap hari pukul 08:05 WITA ($(printf '%02d:%02d' "$JAM" "$MENIT") waktu Mac; guard 08:00-09:00 WITA, 1x/hari)."
    ;;
  uninstall)
    launchctl unload "$PLIST" >/dev/null 2>&1 || true
    rm -f "$PLIST"
    echo "Jadwal attendance dihapus."
    ;;
  status)
    if [ -f "$PLIST" ]; then
      echo "Plist ada: $PLIST"
      launchctl list | grep "$LABEL" || echo "Belum ter-load di launchctl."
    else
      echo "Jadwal belum dipasang. Jalankan: ./schedule.sh install"
    fi
    ;;
  *)
    echo "Pemakaian: ./schedule.sh <install|uninstall|status>"
    exit 1
    ;;
esac

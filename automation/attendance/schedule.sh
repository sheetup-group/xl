#!/usr/bin/env bash
# Pasang / hapus / cek jadwal macOS launchd untuk flow Attendance:
# aktif 1x setiap hari di antara 07:00-08:00 WIB (dijadwalkan pukul 07:05).
#
# Pemakaian:
#   ./schedule.sh install     # aktifkan jadwal harian 07:05
#   ./schedule.sh uninstall   # matikan dan hapus jadwal
#   ./schedule.sh status      # cek status jadwal
set -euo pipefail

FLOW_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOMATION_DIR="$(cd "$FLOW_DIR/.." && pwd)"
LABEL="com.automation.mateline.attendance"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG_DIR="$AUTOMATION_DIR/data/log"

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
    <integer>7</integer>
    <key>Minute</key>
    <integer>5</integer>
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
    echo "Jadwal attendance terpasang ($PLIST) — jalan setiap hari pukul 07:05 (guard 07:00-08:00 WIB, 1x/hari)."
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

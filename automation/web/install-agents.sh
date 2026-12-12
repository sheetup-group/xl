#!/usr/bin/env bash
# Pasang/lepas launchd (KeepAlive) untuk dashboard, scheduler, dan worker.
#
# Pemakaian:
#   ./web/install-agents.sh install
#   ./web/install-agents.sh status
#   ./web/install-agents.sh uninstall
#
# Worker dibaca dari automation/devices.conf (format: <avd> <port> [stage]).
set -uo pipefail

WEB_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$WEB_DIR/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
LOG="$ROOT/data/log"
SDK="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
PY="$(command -v python3 || echo /usr/bin/python3)"
PREFIX="com.rmp"

plist_header() {
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$1</string>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>$SDK/platform-tools:$ROOT/tools/shim:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>ANDROID_HOME</key><string>$SDK</string>
    <key>ANDROID_SDK_ROOT</key><string>$SDK</string>
  </dict>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>-m</string>
EOF
}

pasang() {
  local label="$1"; shift
  local plist="$AGENTS/$label.plist"
  mkdir -p "$AGENTS" "$LOG"
  plist_header "$label" > "$plist"
  for arg in "$@"; do
    echo "    <string>$arg</string>" >> "$plist"
  done
  cat >> "$plist" <<EOF
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOG/$label.log</string>
  <key>StandardErrorPath</key><string>$LOG/$label.err.log</string>
</dict>
</plist>
EOF
  launchctl unload "$plist" >/dev/null 2>&1 || true
  launchctl load "$plist"
  echo "terpasang: $label"
}

install() {
  pasang "$PREFIX.dashboard" web.server --host 127.0.0.1 --port 8787
  pasang "$PREFIX.scheduler" web.scheduler
  if [ -f "$ROOT/devices.conf" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line%%#*}"
      set -- $line
      [ $# -ge 2 ] || continue
      case "$2" in ''|*[!0-9]*) continue ;; esac
      pasang "$PREFIX.worker.$2" web.worker --device "emulator-$2"
    done < "$ROOT/devices.conf"
  else
    echo "PERINGATAN: $ROOT/devices.conf tidak ada; worker tidak dipasang." >&2
  fi
}

uninstall() {
  for plist in "$AGENTS/$PREFIX".*.plist; do
    [ -e "$plist" ] || continue
    launchctl unload "$plist" >/dev/null 2>&1 || true
    rm -f "$plist"
    echo "dihapus: $(basename "$plist")"
  done
}

status() {
  launchctl list | grep "$PREFIX" || echo "Belum ada agent $PREFIX terpasang."
}

case "${1:-status}" in
  install) install ;;
  uninstall) uninstall ;;
  status) status ;;
  *) echo "Pemakaian: $0 {install|uninstall|status}"; exit 2 ;;
esac

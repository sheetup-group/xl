#!/usr/bin/env bash
# Start/stop dashboard + scheduler + satu worker per device.
#
#   ./web/start.sh all
#   ./web/start.sh dashboard
#   ./web/start.sh workers
#   ./web/start.sh status
#   ./web/start.sh stop
#
# Env: RMP_HOST (default 127.0.0.1), RMP_PORT (8787)
set -euo pipefail
WEB_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$WEB_DIR/.." && pwd)"
RUN="$ROOT/data/run"
LOG="$ROOT/data/log"
mkdir -p "$RUN" "$LOG"
export RMP_HOST="${RMP_HOST:-127.0.0.1}"
export RMP_PORT="${RMP_PORT:-8787}"

cd "$ROOT"

mulai() {
  local name="$1"; shift
  local pidfile="$RUN/$name.pid"
  if [ -f "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
    echo "[$name] sudah jalan (PID $(cat "$pidfile"))"
    return 0
  fi
  nohup "$@" >>"$LOG/$name.out.log" 2>&1 &
  echo $! > "$pidfile"
  echo "[$name] mulai (PID $!) → $LOG/$name.out.log"
}

henti() {
  local name="$1"
  local pidfile="$RUN/$name.pid"
  [ -f "$pidfile" ] || return 0
  local pid
  pid="$(cat "$pidfile")"
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    echo "[$name] dihentikan (PID $pid)"
  fi
  rm -f "$pidfile"
}

dashboard() {
  mulai dashboard python3 -m web.server --host "$RMP_HOST" --port "$RMP_PORT"
}

scheduler() {
  mulai scheduler python3 -m web.scheduler
}

workers() {
  local conf="$ROOT/devices.conf"
  [ -f "$conf" ] || { echo "Tidak ada $conf" >&2; return 1; }
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%%#*}"
    # shellcheck disable=SC2086
    set -- $line
    [ $# -ge 2 ] || continue
    case "$2" in ''|*[!0-9]*) continue ;; esac
    local serial="emulator-$2"
    mulai "worker-$serial" python3 -m web.worker --device "$serial"
  done < "$conf"
}

status() {
  for pidfile in "$RUN"/*.pid; do
    [ -e "$pidfile" ] || continue
    name="$(basename "$pidfile" .pid)"
    pid="$(cat "$pidfile")"
    if kill -0 "$pid" 2>/dev/null; then
      echo "[$name] jalan (PID $pid)"
    else
      echo "[$name] mati (PID $pid)"
    fi
  done
}

stop_all() {
  for pidfile in "$RUN"/*.pid; do
    [ -e "$pidfile" ] || continue
    henti "$(basename "$pidfile" .pid)"
  done
}

case "${1:-all}" in
  all) dashboard; scheduler; workers ;;
  dashboard) dashboard ;;
  scheduler) scheduler ;;
  workers) workers ;;
  status) status ;;
  stop) stop_all ;;
  restart) stop_all; sleep 1; dashboard; scheduler; workers ;;
  *) echo "Pemakaian: $0 {all|dashboard|scheduler|workers|status|stop|restart}" >&2; exit 1 ;;
esac

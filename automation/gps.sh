#!/usr/bin/env bash
# Wrapper ke program GPS terpusat di /Users/maaullntech/Projects/work/RMP/gps.
set -euo pipefail
AUTOMATION_DIR="$(cd "$(dirname "$0")" && pwd)"
GPS_DIR="${GPS_DIR:-$(cd "$AUTOMATION_DIR/../gps" && pwd)}"
export AUTOMATION_DIR
exec "$GPS_DIR/gps.sh" "$@"

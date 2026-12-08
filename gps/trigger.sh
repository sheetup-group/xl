#!/usr/bin/env bash
# Trigger GPS saat automation membuka lead pending (mode blocking / sinkron).
# Pemakaian: ./trigger.sh <LEAD-ID> [--device emulator-5554] [--status OPEN] [--tunggu 8] [--tahan 150]
set -euo pipefail
GPS_DIR="$(cd "$(dirname "$0")" && pwd)"
exec "$GPS_DIR/gps.sh" trigger "$@"

#!/usr/bin/env bash
# Clone AVD agar beberapa emulator punya data/login sendiri-sendiri.
#
#   ./avd-clone.sh pixel8_api35 pixel8_api35_b
#
# Memakai APFS clone (instan, hemat ruang) bila tersedia.
set -euo pipefail
SRC="${1:?Pemakaian: ./avd-clone.sh <avd_sumber> <avd_baru>}"
DST="${2:?Pemakaian: ./avd-clone.sh <avd_sumber> <avd_baru>}"
BASE="${ANDROID_AVD_HOME:-$HOME/.android/avd}"
[ -d "$BASE/$SRC.avd" ] || { echo "AVD sumber tidak ada: $BASE/$SRC.avd" >&2; exit 1; }
[ -e "$BASE/$DST.avd" ] && { echo "AVD tujuan sudah ada: $DST" >&2; exit 1; }

echo "Clone $SRC → $DST"
cp -cR "$BASE/$SRC.avd" "$BASE/$DST.avd" 2>/dev/null || cp -R "$BASE/$SRC.avd" "$BASE/$DST.avd"
cp "$BASE/$SRC.ini" "$BASE/$DST.ini"

# Snapshot lama membawa identitas AVD sumber; buang agar dibuat ulang.
rm -rf "$BASE/$DST.avd/snapshots"
rm -f "$BASE/$DST.avd"/*.lock 2>/dev/null || true
rm -f "$BASE/$DST.avd/hardware-qemu.ini" \
      "$BASE/$DST.avd/hardware-qemu.ini.lock" \
      "$BASE/$DST.avd/emu-launch-params.txt" \
      "$BASE/$DST.avd/multiinstance.lock" \
      "$BASE/$DST.avd/tmpAdbCmds" \
      "$BASE/$DST.avd/bootcompleted.ini" \
      "$BASE/$DST.avd/read-snapshot.txt" \
      "$BASE/$DST.avd/emulator-user.ini" 2>/dev/null || true

python3 - "$BASE" "$DST" <<'PY'
import sys
from pathlib import Path

base = Path(sys.argv[1])
dst = sys.argv[2]
ini = base / f"{dst}.ini"
text = ini.read_text()
lines = []
for line in text.splitlines():
    if line.startswith("path="):
        lines.append(f"path={base / (dst + '.avd')}")
    elif line.startswith("path.rel="):
        lines.append(f"path.rel=avd/{dst}.avd")
    else:
        lines.append(line)
ini.write_text("\n".join(lines) + "\n")

cfg = base / f"{dst}.avd" / "config.ini"
if cfg.is_file():
    out, seen_id, seen_name = [], False, False
    for line in cfg.read_text().splitlines():
        if line.startswith("AvdId="):
            out.append(f"AvdId={dst}")
            seen_id = True
        elif line.startswith("avd.ini.displayname="):
            out.append(f"avd.ini.displayname={dst}")
            seen_name = True
        else:
            out.append(line)
    if not seen_id:
        out.append(f"AvdId={dst}")
    if not seen_name:
        out.append(f"avd.ini.displayname={dst}")
    cfg.write_text("\n".join(out) + "\n")
print("OK:", ini, cfg)
PY

echo "Selesai. Tambahkan ke devices.conf, mis.:"
echo "  $DST 5556"

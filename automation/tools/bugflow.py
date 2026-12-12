#!/usr/bin/env python3
"""Katalog flow untuk kasus bug UI MateLine + aksi pemulihannya.

Setiap bug punya deteksi dan langkah. `auto: False` berarti tidak dipaksa:
lead ditandai perlu manual (mis. MFA, My Leads yang tidak bisa dibuka).

Pemakaian:
    python3 tools/bugflow.py list
    python3 tools/bugflow.py run xl_home_hilang --device emulator-5554
    python3 tools/bugflow.py run webview_macet --device emulator-5554
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import login  # noqa: E402

BUG_CATALOG = {
    "dropdown_kosong": {
        "deteksi": "field wajib, opsi tidak muncul setelah tap standar",
        "auto": True,
        "langkah": ["tap_sekali", "tap_panah", "tap_label", "keyboard_dpad",
                    "long_press", "tap_ganda"],
        "lokasi": "tools/isi_form.py (buka_dropdown, RMP_BUG_LADDER=1)",
    },
    "webview_macet": {
        "deteksi": "dua tap berturut tidak mengubah layar/aktivitas",
        "auto": True,
        "langkah": ["force_stop_app", "start_app", "navigasi_ulang"],
        "lokasi": "tools/bugflow.py",
    },
    "xl_home_hilang": {
        "deteksi": "teks 'XL Home' tidak ada di My tools",
        "auto": True,
        "langkah": ["buka_Add", "pilih_XL_Home", "Save"],
        "lokasi": "tools/login.py pastikan_xl_home",
    },
    "tile_lead_belum_muat": {
        "deteksi": "dashboard punya 'LEADS' tapi tile 'LEAD' belum muncul",
        "auto": True,
        "langkah": ["tunggu_18_detik", "scroll", "tap_tile"],
        "lokasi": "tools/peta.py navigasi",
    },
    "login_atau_mfa": {
        "deteksi": "LoginIndexActivity / MFAActivity",
        "auto": False,
        "langkah": ["stop", "status_NEEDS_MFA"],
        "lokasi": "run-rmp preflight",
    },
    "foto_di_luar_jadwal": {
        "deteksi": "jam di luar 10:00-17:59 / 18:00-22:00",
        "auto": True,
        "langkah": ["pilih_mode_terdekat"],
        "lokasi": "run-rmp / tools/foto.py",
    },
    "my_leads_tidak_bisa_dibuka": {
        "deteksi": "tap kartu My Leads hanya memuat ulang daftar",
        "auto": False,
        "langkah": ["tandai_perlu_manual"],
        "lokasi": "belum ada solusi UI",
    },
}


def daftar() -> list[dict]:
    return [{"id": k, **v} for k, v in BUG_CATALOG.items()]


def attempt(bug_id: str, device: str) -> dict:
    """Jalankan aksi pemulihan untuk bug level aplikasi."""
    if bug_id not in BUG_CATALOG:
        return {"ok": False, "error": f"bug tidak dikenal: {bug_id}"}
    if not BUG_CATALOG[bug_id]["auto"]:
        return {"ok": False, "bug": bug_id, "hasil": "perlu manual"}

    if bug_id == "webview_macet":
        login.start_app(device, wait=9.0)
        login.grant_permissions(device)
        return {"ok": True, "bug": bug_id, "hasil": "app di-restart"}
    if bug_id == "xl_home_hilang":
        ok = login.pastikan_xl_home(device, login.load_ui())
        return {"ok": ok, "bug": bug_id,
                "hasil": "XL Home ditambahkan" if ok else "gagal menambah"}
    if bug_id == "tile_lead_belum_muat":
        from peta import navigasi  # impor lokal agar tidak berat di awal
        ok = navigasi(device)
        return {"ok": ok, "bug": bug_id,
                "hasil": "navigasi ulang" if ok else "navigasi gagal"}
    if bug_id == "dropdown_kosong":
        # Ditangani di isi_form saat mengisi form (RMP_BUG_LADDER=1).
        os.environ["RMP_BUG_LADDER"] = "1"
        return {"ok": True, "bug": bug_id, "hasil": "ladder aktif"}
    if bug_id == "foto_di_luar_jadwal":
        return {"ok": False, "bug": bug_id,
                "hasil": "atur FOTO_MODE=siang|malam"}
    return {"ok": False, "bug": bug_id, "hasil": "belum ada aksi"}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("aksi", choices=["list", "run"])
    p.add_argument("bug", nargs="?")
    p.add_argument("--device", default=os.environ.get("DEVICE", ""))
    args = p.parse_args(argv)

    if args.aksi == "list":
        print(json.dumps(daftar(), ensure_ascii=False, indent=2))
        return 0
    if not args.bug:
        print(json.dumps({"ok": False, "error": "bug wajib"}))
        return 2
    device = args.device or os.environ.get("DEVICE", "")
    if not device:
        print(json.dumps({"ok": False, "error": "device kosong"}))
        return 2
    hasil = attempt(args.bug, device)
    print(json.dumps(hasil, ensure_ascii=False))
    return 0 if hasil.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

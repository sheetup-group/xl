#!/usr/bin/env python3
"""Automasi Attendance (Check In) MateLine di emulator Android.

Alur:
  1. Pastikan koordinat GPS emulator berada di (-8.714533, 115.185941).
     Jika tidak sesuai (atau belum terbaca), set lokasi emulator ke koordinat tersebut.
  2. Stage gambar barcode (picture/barcode-bandung-fit.png — kartu sudah
     diskalakan agar QR utuh di kotak pandu kamera emulator) ke file kamera
     belakang emulator (-camera-back imagefile:...).
  3. Buka MateLine -> menu Attendance -> jawab izin lokasi jika muncul -> Check In.

Pemakaian:
  attendance.py ensure-location <device> [--lat -8.714533] [--lon 115.185941]
  attendance.py stage-barcode [--file picture/barcode-bandung-fit.png]
  attendance.py run <device> [--lat -8.714533] [--lon 115.185941] [--file ...] [--preview] [--simpan]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TOOLS_DIR = ROOT / "tools"
GPS_DIR = Path(os.environ.get("GPS_DIR", str(ROOT.parent / "gps"))).resolve()

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(GPS_DIR) not in sys.path:
    sys.path.insert(0, str(GPS_DIR))

import foto  # noqa: E402
import gps  # noqa: E402
import kamera  # noqa: E402

# Pusat: XL Center Sunset Road (XL Satu | AXIS).
TARGET_LAT = -8.714533
TARGET_LON = 115.185941
DEFAULT_TOLERANCE = 1e-4
# Versi "fit": kartu diskalakan agar QR utuh di kotak pandu kamera emulator.
# Buat ulang dengan: python3 tools/barcode-fit.py
DEFAULT_BARCODE = ROOT / "picture" / "barcode-bandung-fit.png"
# Zona absensi: WITA (Asia/Makassar, UTC+8). Ganti lewat ABSEN_TZ kalau perlu.
TZ_NAME = os.environ.get("ABSEN_TZ", "Asia/Makassar")
TZ_ABSEN = ZoneInfo(TZ_NAME)


def _menit_env(nama: str, bawaan: int) -> int:
    """Baca jam "HH:MM" dari environment; kembalikan menit sejak tengah malam."""
    try:
        jam, menit = os.environ.get(nama, "").strip().split(":")[:2]
        return int(jam) * 60 + int(menit)
    except (ValueError, AttributeError):
        return bawaan


# Jendela absensi harian: 08:00-09:00 WITA (bisa digeser lewat ABSEN_MULAI/SELESAI).
WINDOW_START_MIN = _menit_env("ABSEN_MULAI", 8 * 60)
WINDOW_END_MIN = _menit_env("ABSEN_SELESAI", 9 * 60)
WINDOW_LABEL = (f"{WINDOW_START_MIN // 60:02d}:{WINDOW_START_MIN % 60:02d}-"
                f"{WINDOW_END_MIN // 60:02d}:{WINDOW_END_MIN % 60:02d}")
STATE_FILE = Path(os.environ.get(
    "ABSENSI_STATE", str(ROOT / "data" / "log" / "attendance-last-success.json")))

ATTENDANCE_MENU_LABELS = (
    "attendance",
    "absensi",
    "check in",
    "check-in",
    "clock in",
)
CHECKIN_LABELS = (
    "check in",
    "check-in",
    "clock in",
    "checkin",
)
PERMISSION_ALLOW_TEXTS = (
    "while using the app",
    "only this time",
    "allow",
    "izinkan",
    "saat aplikasi digunakan",
    "ok",
)
# Teks yang menandakan absensi BENAR-BENAR tercatat di aplikasi.
# "no_camera" setelah Check In belum tentu sukses: QR bisa saja tidak terbaca
# dan halaman tetap "Belum Absen" (lihat riwayat 2026-12-07 07:27).
SUKSES_TEXTS = (
    "berhasil",
    "tercatat",
    "sudah absen",
    "sudah check in",
    "sudah check-in",
    "success",
)


def now_lokal(now: datetime.datetime | None = None) -> datetime.datetime:
    """Kembalikan waktu saat ini dalam zona absensi (default WITA, Asia/Makassar)."""
    if now is None:
        return datetime.datetime.now(TZ_ABSEN)
    if now.tzinfo is None:
        return now.replace(tzinfo=TZ_ABSEN)
    return now.astimezone(TZ_ABSEN)


def check_schedule_guard(
    *,
    now: datetime.datetime | None = None,
    state_file: Path = STATE_FILE,
    force: bool = False,
) -> tuple[bool, dict]:
    """Pastikan attendance hanya aktif 1x per hari di jendela WITA (08:00-09:00)."""
    t = now_lokal(now)
    today = t.strftime("%Y-%m-%d")
    hhmm = t.strftime("%H:%M")
    minutes = t.hour * 60 + t.minute

    if not force and not (WINDOW_START_MIN <= minutes <= WINDOW_END_MIN):
        return False, {
            "status": "skipped",
            "reason": "outside_window",
            "tanggal": today,
            "jam": hhmm,
            "zona": TZ_NAME,
            "window": f"{WINDOW_LABEL} {TZ_NAME}",
        }

    if not force and state_file.is_file():
        try:
            last = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = {}
        if last.get("date") == today:
            return False, {
                "status": "skipped",
                "reason": "already_checked_in_today",
                "tanggal": today,
                "jam": hhmm,
                "zona": TZ_NAME,
                "last_success": last,
            }

    return True, {"tanggal": today, "jam": hhmm, "zona": TZ_NAME, "forced": force}


def record_success(
    state_file: Path = STATE_FILE,
    *,
    now: datetime.datetime | None = None,
    details: dict | None = None,
) -> dict:
    """Simpan tanggal sukses check-in (zona absensi) agar tidak jalan dua kali di hari yang sama."""
    t = now_lokal(now)
    payload = {
        "date": t.strftime("%Y-%m-%d"),
        "timestamp": t.isoformat(),
        "lat": TARGET_LAT,
        "lon": TARGET_LON,
    }
    if details:
        payload.update(details)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def koordinat_sesuai(
    cur_lat: float | None,
    cur_lon: float | None,
    target_lat: float = TARGET_LAT,
    target_lon: float = TARGET_LON,
    tolerance: float = DEFAULT_TOLERANCE,
) -> bool:
    """True jika koordinat saat ini berada dalam toleransi titik target."""
    if cur_lat is None or cur_lon is None:
        return False
    return abs(cur_lat - target_lat) <= tolerance and abs(cur_lon - target_lon) <= tolerance


def ensure_location(
    device: str,
    target_lat: float = TARGET_LAT,
    target_lon: float = TARGET_LON,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    tunggu: float = 8.0,
    tahan: float = 150.0,
) -> dict:
    """Pastikan GPS emulator berada di (target_lat, target_lon).

    Jika belum sesuai atau belum terbaca, hentikan mock provider lain,
    kirim `geo fix <lon> <lat>`, verifikasi, dan tahan di background.
    """
    gps.pastikan_emulator(device)
    pos = gps.baca_sekarang(device)
    if pos is not None:
        provider, cur_lat, cur_lon = pos
        if koordinat_sesuai(cur_lat, cur_lon, target_lat, target_lon, tolerance):
            pid = gps.start_tahan_background(device, target_lon, target_lat, tahan) if tahan > 0 else None
            return {
                "status": "matched",
                "provider": provider,
                "lat": cur_lat,
                "lon": cur_lon,
                "target_lat": target_lat,
                "target_lon": target_lon,
                "tahan_pid": pid,
            }
        alasan = f"koordinat saat ini ({cur_lat}, {cur_lon}) != ({target_lat}, {target_lon})"
    else:
        alasan = "lokasi GPS emulator belum terbaca"

    gps.stop_tahan(device)
    gps.hentikan_mock(device)
    fix_status = gps.kirim_fix(device, target_lon, target_lat, ulang=1)
    dt = gps.tunggu_lokasi(device, target_lon, target_lat, tunggu)
    pid = gps.start_tahan_background(device, target_lon, target_lat, tahan) if tahan > 0 else None
    return {
        "status": "updated",
        "alasan": alasan,
        "fix_status": fix_status,
        "lat": target_lat,
        "lon": target_lon,
        "terverifikasi_detik": round(dt, 2) if dt is not None else None,
        "tahan_pid": pid,
    }


def stage_barcode(
    barcode_path: Path = DEFAULT_BARCODE,
    stage_path: Path | None = None,
) -> dict:
    """Stage gambar barcode ke file kamera emulator (konversi ke JPEG RGB tajam)."""
    src = Path(barcode_path).expanduser().resolve()
    if not src.is_file():
        raise SystemExit(f"GAGAL: file gambar barcode tidak ditemukan: {src}")
    return foto.stage(
        "ATTENDANCE",
        foto.DEFAULT_CSV,
        stage_path,
        str(src),
        no_normalize=False,
        max_px=2400,
    )


def _tap_ocr_item(device: str, item: dict) -> None:
    x = item["x"] + item["w"] // 2
    y = item["y"] + item["h"] // 2
    kamera.adb(device, "shell", "input", "tap", str(x), str(y))


def _find_ocr_label(items: list[dict], candidates: tuple[str, ...]) -> dict | None:
    for cand in candidates:
        exact = next((i for i in items if i["text"].strip().lower() == cand), None)
        if exact:
            return exact
    for cand in candidates:
        partial = next((i for i in items if cand in i["text"].strip().lower()), None)
        if partial:
            return partial
    return None


def _handle_permission_dialog(device: str) -> bool:
    """Jawab dialog izin lokasi jika sedang tampil (via uiautomator, fallback OCR).

    Dialog sukses absensi ("Absensi telah berhasil tercatat") juga terdeteksi
    sebagai dialog, jadi jangan pernah diketuk sebagai "Allow/OK" — cukup
    dikembalikan False supaya verifikasi bisa membaca buktinya dulu.
    """
    try:
        root = kamera.dump_ui(device)
        teks_layar = " ".join(
            ((n.get("text") or "") + " " + (n.get("content-desc") or ""))
            for n in root.iter("node")
        ).lower()
        if any(k in teks_layar for k in SUKSES_TEXTS):
            return False
        for n in root.iter("node"):
            teks = (n.get("text") or "").strip().lower()
            desc = (n.get("content-desc") or "").strip().lower()
            if teks in PERMISSION_ALLOW_TEXTS or desc in PERMISSION_ALLOW_TEXTS:
                kamera.tap_node(device, n)
                time.sleep(1.0)
                return True
    except RuntimeError:
        pass

    items = kamera.ocr_items(device)
    btn = _find_ocr_label(items, ("^allow$", "allow", "while using the app", "ok"))
    if btn and btn["text"].strip().lower() in PERMISSION_ALLOW_TEXTS:
        _tap_ocr_item(device, btn)
        time.sleep(1.0)
        return True
    return False


def _scroll_and_tap(device: str, candidates: tuple[str, ...], max_screens: int = 6) -> dict | None:
    for idx in range(max_screens):
        items = kamera.ocr_items(device)
        item = _find_ocr_label(items, candidates)
        if item:
            _tap_ocr_item(device, item)
            return item
        if idx + 1 < max_screens:
            kamera.adb(device, "shell", "input", "swipe", "540", "1700", "540", "900", "400")
            time.sleep(1.2)
    return None


def _handle_camera_or_scanner(device: str, stamp: str, simpan: bool) -> str:
    """Jika kamera/scanner terbuka setelah Check In, tangani shutter atau tunggu scan."""
    akhir = time.time() + 15
    while time.time() < akhir:
        fokus = kamera.fokus(device)
        if "CameraActivity" in fokus:
            try:
                root = kamera.dump_ui(device)
                shutter = kamera.find(root, rid="/shutter_button") or kamera.find(root, desc="Shutter button")
                if shutter is not None:
                    kamera.tap_node(device, shutter)
                    time.sleep(1.5)
                    if kamera.dialog_terbuka(device):
                        kamera.tutup_dialog(device, f"attendance-dialog-{stamp}")
                        time.sleep(1.0)
                        root = kamera.dump_ui(device)
                        shutter = kamera.find(root, rid="/shutter_button") or kamera.find(root, desc="Shutter button")
                        if shutter is not None:
                            kamera.tap_node(device, shutter)
                    if simpan:
                        kamera.simpan_png(device, ROOT / "data" / "log" / f"attendance-{stamp}-kamera.png")
                    return "camera_shutter"
            except RuntimeError:
                pass
            time.sleep(1.0)
            return "camera_scanner"
        if "scan" in fokus.lower():
            # Scanner QR terbuka: tunggu sampai selesai memindai (atau batas waktu).
            time.sleep(0.5)
            continue
        if kamera.dialog_terbuka(device):
            if _handle_permission_dialog(device):
                continue
            # Dialog selain izin (mis. "Absensi telah berhasil tercatat"):
            # biarkan verifikasi yang membaca buktinya.
            return "camera_scanner"
        time.sleep(0.5)
    return "no_camera"


def _teks_layar(device: str) -> str:
    """Gabungan teks yang sedang tampil (uiautomator + fallback OCR), huruf kecil."""
    bagian: list[str] = []
    try:
        root = kamera.dump_ui(device)
        for n in root.iter("node"):
            bagian.append(n.get("text") or "")
            bagian.append(n.get("content-desc") or "")
    except RuntimeError:
        pass
    bagian = [t.strip() for t in bagian if t and t.strip()]
    if not bagian:
        try:
            bagian.extend(i["text"] for i in kamera.ocr_items(device) if i.get("text"))
        except Exception:  # noqa: BLE001 - OCR hanya pelengkap
            pass
    return " ".join(bagian).lower()


def absensi_terkonfirmasi(device: str, batas: float = 20.0) -> tuple[bool, str]:
    """Tunggu sampai layar menunjukkan bukti absensi tercatat.

    Return (True, teks_bukti) mis. ("berhasil") kalau dialog sukses atau status
    "Sudah Absen" muncul; (False, "") kalau sampai batas waktu tidak ada.
    """
    akhir = time.time() + batas
    while True:
        teks = _teks_layar(device)
        for kata in SUKSES_TEXTS:
            if kata in teks:
                return True, kata
        if time.time() >= akhir:
            return False, ""
        time.sleep(1.0)


def _tutup_dialog_sukses(device: str) -> None:
    """Tekan OK pada dialog sukses supaya aplikasi kembali ke halaman Attendance."""
    try:
        root = kamera.dump_ui(device)
    except RuntimeError:
        return
    for n in root.iter("node"):
        teks = (n.get("text") or "").strip().lower()
        desc = (n.get("content-desc") or "").strip().lower()
        if teks in ("ok", "oke") or desc in ("ok", "oke"):
            kamera.tap_node(device, n)
            time.sleep(0.8)
            return


def run_attendance(
    device: str,
    target_lat: float = TARGET_LAT,
    target_lon: float = TARGET_LON,
    barcode_path: Path = DEFAULT_BARCODE,
    stage_path: Path | None = None,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    tunggu: float = 8.0,
    tahan: float = 150.0,
    preview: bool = False,
    simpan: bool = False,
    force: bool = False,
    now: datetime.datetime | None = None,
    state_file: Path = STATE_FILE,
    batas_konfirmasi: float = 20.0,
) -> dict:
    """Jalankan alur attendance lengkap: cek jadwal -> stage barcode -> GPS -> buka menu -> Check In."""
    if not preview:
        allowed, guard_info = check_schedule_guard(now=now, state_file=state_file, force=force)
        if not allowed:
            return guard_info

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    staged = stage_barcode(barcode_path, stage_path)
    loc = ensure_location(
        device,
        target_lat,
        target_lon,
        tolerance=tolerance,
        tunggu=tunggu,
        tahan=tahan,
    )

    menu_tapped = _scroll_and_tap(device, ATTENDANCE_MENU_LABELS, max_screens=5)
    if not menu_tapped:
        if simpan:
            kamera.simpan_png(device, ROOT / "data" / "log" / f"attendance-{stamp}-menu-not-found.png")
        raise SystemExit("GAGAL: menu Attendance/Check In tidak ditemukan di layar MateLine")

    time.sleep(2.5)
    _handle_permission_dialog(device)

    # Pastikan ulang lokasi setelah halaman Attendance meminta GPS.
    loc_after = ensure_location(
        device,
        target_lat,
        target_lon,
        tolerance=tolerance,
        tunggu=min(tunggu, 4.0),
        tahan=tahan,
    )

    if simpan:
        kamera.simpan_png(device, ROOT / "data" / "log" / f"attendance-{stamp}-sebelum-checkin.png")

    if preview:
        return {
            "status": "preview",
            "lokasi_awal": loc,
            "lokasi_siap": loc_after,
            "barcode": staged,
            "menu": menu_tapped["text"],
        }

    checkin_btn = _scroll_and_tap(device, CHECKIN_LABELS, max_screens=4)
    if not checkin_btn:
        if simpan:
            kamera.simpan_png(device, ROOT / "data" / "log" / f"attendance-{stamp}-checkin-not-found.png")
        raise SystemExit("GAGAL: tombol Check In tidak ditemukan di halaman Attendance")

    time.sleep(1.5)
    _handle_permission_dialog(device)
    camera_mode = _handle_camera_or_scanner(device, stamp, simpan)

    # Verifikasi: absensi hanya dianggap sukses kalau aplikasi menampilkan
    # buktinya (dialog "berhasil/tercatat" atau status "Sudah Absen").
    konfirmasi, bukti = absensi_terkonfirmasi(device, batas=batas_konfirmasi)

    if simpan:
        kamera.simpan_png(device, ROOT / "data" / "log" / f"attendance-{stamp}-sesudah-checkin.png")

    if not konfirmasi:
        raise SystemExit(
            f"GAGAL: absensi belum terkonfirmasi di layar (kamera: {camera_mode}). "
            "State tidak ditulis; cek manual di aplikasi."
        )

    _tutup_dialog_sukses(device)

    record_success(
        state_file,
        now=now,
        details={"lat": target_lat, "lon": target_lon, "kamera": camera_mode, "bukti": bukti},
    )

    return {
        "status": "checked_in",
        "lokasi_awal": loc,
        "lokasi_siap": loc_after,
        "barcode": staged,
        "menu": menu_tapped["text"],
        "tombol_checkin": checkin_btn["text"],
        "kamera": camera_mode,
        "bukti": bukti,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_sched = sub.add_parser("check-schedule", help="Cek apakah jadwal absensi (default 08:00-09:00 WITA) & kuota 1x/hari terpenuhi")
    p_sched.add_argument("--force", action="store_true")

    p_loc = sub.add_parser("ensure-location", help="Cek dan set lokasi GPS emulator")
    p_loc.add_argument("device")
    p_loc.add_argument("--lat", type=float, default=TARGET_LAT)
    p_loc.add_argument("--lon", type=float, default=TARGET_LON)
    p_loc.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    p_loc.add_argument("--tunggu", type=float, default=8.0)
    p_loc.add_argument("--tahan", type=float, default=150.0)

    p_stage = sub.add_parser("stage-barcode", help="Stage gambar barcode untuk kamera emulator")
    p_stage.add_argument("--file", type=Path, default=DEFAULT_BARCODE)
    p_stage.add_argument("--stage", type=Path, default=None)

    p_run = sub.add_parser("run", help="Jalankan alur attendance lengkap")
    p_run.add_argument("device")
    p_run.add_argument("--lat", type=float, default=TARGET_LAT)
    p_run.add_argument("--lon", type=float, default=TARGET_LON)
    p_run.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    p_run.add_argument("--file", type=Path, default=DEFAULT_BARCODE)
    p_run.add_argument("--stage", type=Path, default=None)
    p_run.add_argument("--tunggu", type=float, default=8.0)
    p_run.add_argument("--tahan", type=float, default=150.0)
    p_run.add_argument("--preview", action="store_true")
    p_run.add_argument("--simpan", action="store_true")
    p_run.add_argument("--force", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "check-schedule":
        allowed, info = check_schedule_guard(force=args.force)
        print(json.dumps({"allowed": allowed, **info}, ensure_ascii=False))
        return 0 if allowed else 2
    if args.cmd == "ensure-location":
        res = ensure_location(
            args.device,
            args.lat,
            args.lon,
            tolerance=args.tolerance,
            tunggu=args.tunggu,
            tahan=args.tahan,
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if args.cmd == "stage-barcode":
        res = stage_barcode(args.file, args.stage)
        print(json.dumps(res, ensure_ascii=False))
        return 0
    res = run_attendance(
        args.device,
        args.lat,
        args.lon,
        args.file,
        args.stage,
        tolerance=args.tolerance,
        tunggu=args.tunggu,
        tahan=args.tahan,
        preview=args.preview,
        simpan=args.simpan,
        force=args.force,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

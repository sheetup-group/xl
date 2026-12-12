"""Konfigurasi pusat dashboard/worker RMP.

Semua path bisa dioverride lewat environment supaya mudah dipindah ke Mac lain
atau dipakai di test.
"""
from __future__ import annotations

import datetime
import os
from pathlib import Path

# automation/ (folder induk paket web)
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("RMP_DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.environ.get("RMP_DB", DATA_DIR / "rmp.db"))
LOG_DIR = Path(os.environ.get("RMP_LOG_DIR", DATA_DIR / "log"))
SECRET_KEY_PATH = Path(os.environ.get("RMP_SECRET_KEY", DATA_DIR / "secret.key"))
SESSION_KEY_PATH = Path(os.environ.get("RMP_SESSION_KEY", DATA_DIR / "session.key"))
ADMIN_PASSWORD_PATH = DATA_DIR / "admin-password.txt"

# Folder emulator per device: data/devices/<serial>/stage.jpg
DEVICES_DIR = DATA_DIR / "devices"
DEVICES_CONF = Path(os.environ.get("RMP_DEVICES_CONF", ROOT / "devices.conf"))

PACKAGE = "com.huawei.matelinex.mobile"
SPLASH = (
    "com.huawei.matelinex.mobile/"
    "com.huawei.mateline.uiframework.temp1.SplashActivity"
)

# WITA (Asia/Makassar, UTC+8) tanpa bergantung pada tzdata sistem.
WITA = datetime.timezone(datetime.timedelta(hours=8))

DEFAULT_SETTINGS = {
    "window_start": "11:00",
    "window_end": "22:00",
    "last_batch_time": "21:00",
    "quota_min": "17",
    "quota_max": "20",
    "logout_after_batch": "1",
    "lead_retry": "1",
    "foto_pakai_ulang": "0",
    "attendance_enabled": "0",
    "attendance_start": "08:00",
    "attendance_end": "09:00",
    "login_env": "Production (HC Singapore)",
}

# Batas lease job; diperbarui setiap selesai satu lead.
JOB_LEASE_MINUTES = 30


def now() -> datetime.datetime:
    return datetime.datetime.now(WITA)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def today() -> str:
    return now().date().isoformat()


def minutes_now() -> int:
    t = now()
    return t.hour * 60 + t.minute


def hm_to_minutes(value: str, default: int = 0) -> int:
    try:
        jam, menit = str(value).strip().split(":")[:2]
        return int(jam) * 60 + int(menit)
    except (ValueError, AttributeError):
        return default


def photo_mode_for_now() -> str:
    """Siang 06:00-17:59, Malam 18:00-05:59.

    Mode dipaksa eksplisit supaya tidak jatuh ke celah di
    tools/foto.py (di sana jam di luar 10-16 / 19-22 ditolak).
    """
    return "siang" if 6 <= now().hour < 18 else "malam"


def ensure_dirs() -> None:
    for d in (DATA_DIR, LOG_DIR, DEVICES_DIR):
        d.mkdir(parents=True, exist_ok=True)


def device_stage_path(serial: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in serial)
    return DEVICES_DIR / safe / "stage.jpg"


def device_log_path(serial: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in serial)
    return LOG_DIR / f"worker-{safe}.log"

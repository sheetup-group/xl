"""Penjadwal: membuat batch harian 17-20 lead per akun.

Dijalankan sebagai proses terpisah (launchd) atau `--once` dari cron.
Scheduler hanya membuat job; worker yang mengerjakan.
"""
from __future__ import annotations

import argparse
import datetime
import time
from typing import Optional

from . import config, db


def _minutes(now: datetime.datetime) -> int:
    return now.hour * 60 + now.minute


def _cancel_stale(conn, day: str) -> int:
    rows = list(conn.execute(
        "SELECT id FROM jobs WHERE status='PENDING' AND day < ?", (day,)
    ))
    for row in rows:
        conn.execute(
            "UPDATE jobs SET status='CANCELLED', finished_at=?, "
            "error='tidak sempat dikerjakan pada harinya' WHERE id=?",
            (config.now_iso(), row["id"]),
        )
    return len(rows)


def ensure_daily_jobs(conn, now: Optional[datetime.datetime] = None) -> dict:
    """Buat batch PROSES (dan ABSEN bila aktif) untuk hari ini.

    Idempotent: aman dipanggil setiap menit.
    """
    now = now or config.now()
    day = now.date().isoformat()
    menit = _minutes(now)
    created = {"PROSES": 0, "ABSEN": 0, "cancelled": 0}
    created["cancelled"] = _cancel_stale(conn, day)
    db.reset_expired_jobs(conn)

    start = config.hm_to_minutes(db.get_setting(conn, "window_start", "11:00"))
    last = config.hm_to_minutes(db.get_setting(conn, "last_batch_time", "21:00"))

    if start <= menit <= last:
        for account in db.list_accounts(conn):
            if account["status"] != "READY":
                continue
            target = db.random_target(conn, account)
            before = conn.execute(
                "SELECT 1 FROM jobs WHERE account_id=? AND day=? AND type='PROSES'",
                (account["id"], day),
            ).fetchone()
            if before:
                continue
            db.create_job(conn, int(account["id"]), "PROSES", day=day,
                          target_leads=target)
            created["PROSES"] += 1

    if db.get_bool(conn, "attendance_enabled", False):
        a_start = config.hm_to_minutes(db.get_setting(conn, "attendance_start", "08:00"))
        a_end = config.hm_to_minutes(db.get_setting(conn, "attendance_end", "09:00"))
        if a_start <= menit <= a_end:
            for account in db.list_accounts(conn):
                if account["status"] != "READY":
                    continue
                before = conn.execute(
                    "SELECT 1 FROM jobs WHERE account_id=? AND day=? AND type='ABSEN'",
                    (account["id"], day),
                ).fetchone()
                if before:
                    continue
                db.create_job(conn, int(account["id"]), "ABSEN", day=day,
                              target_leads=0)
                created["ABSEN"] += 1

    if created["PROSES"] or created["ABSEN"] or created["cancelled"]:
        db.audit(conn, "scheduler", "ensure_daily_jobs",
                 detail=f"proses={created['PROSES']} absen={created['ABSEN']} "
                        f"stale={created['cancelled']}")
    return created


def enqueue_account(conn, account_id: int, force: bool = False) -> Optional[int]:
    """Buat batch PROSES untuk satu akun sekarang (tombol dashboard).

    Kalau sudah ada job PROSES hari ini, `force=True` mengulang job yang sama
    (bukan membuat baris baru, karena ada unique index per akun/hari).
    """
    account = db.get_account(conn, account_id)
    if account is None:
        raise ValueError("akun tidak ditemukan")
    if account["status"] not in ("READY", "NEW", "ERROR"):
        raise ValueError(f"akun berstatus {account['status']}, tidak bisa diantrikan")
    day = config.today()
    target = db.random_target(conn, account)
    row = conn.execute(
        "SELECT id, status FROM jobs WHERE account_id=? AND day=? AND type='PROSES'",
        (account_id, day),
    ).fetchone()
    if row:
        if force and row["status"] != "RUNNING":
            conn.execute(
                "UPDATE jobs SET status='PENDING', attempts=0, target_leads=?, "
                "device_id=NULL, lease_until=NULL, error=NULL, finished_at=NULL "
                "WHERE id=?",
                (target, row["id"]),
            )
        return int(row["id"])
    return db.create_job(conn, account_id, "PROSES", day=day, target_leads=target)


def run_forever(interval: float = 30.0, logger=print) -> None:
    conn = db.connect()
    db.init_db(conn)
    logger("[scheduler] jalan; Ctrl+C untuk berhenti")
    try:
        while True:
            try:
                hasil = ensure_daily_jobs(conn)
                if any(hasil.values()):
                    logger(f"[scheduler] {hasil}")
            except Exception as exc:  # keep scheduler alive
                logger(f"[scheduler] error: {exc}")
            time.sleep(interval)
    finally:
        conn.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--once", action="store_true", help="jalankan sekali lalu keluar")
    p.add_argument("--interval", type=float, default=30.0)
    args = p.parse_args(argv)
    if args.once:
        conn = db.connect()
        db.init_db(conn)
        print(ensure_daily_jobs(conn))
        conn.close()
        return 0
    run_forever(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""CLI admin untuk operasi di luar dashboard.

Contoh:
    python3 -m web.admin init
    python3 -m web.admin sync-devices
    RMP_ACCOUNT_PASSWORD='...' python3 -m web.admin add-account \
        "Sales Bandung" sales@example.com --branch Bandung
    python3 -m web.admin enqueue 3
    python3 -m web.admin list
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from . import config, db, scheduler, secrets, security


def _conn():
    conn = db.connect()
    db.init_db(conn)
    return conn


def cmd_init(args) -> int:
    conn = _conn()
    security.ensure_admin(conn)
    print("Database siap:", config.DB_PATH)
    conn.close()
    return 0


def cmd_sync_devices(args) -> int:
    from .server import sync_devices
    conn = _conn()
    jumlah = sync_devices(conn)
    conn.close()
    print(f"{jumlah} device disinkronkan dari {config.DEVICES_CONF}")
    return 0


def cmd_add_account(args) -> int:
    password = args.password or os.environ.get("RMP_ACCOUNT_PASSWORD")
    if not password:
        password = getpass.getpass("Password akun: ")
    conn = _conn()
    try:
        account_id = db.create_account(conn, args.label, args.email,
                                      args.branch, args.quota_min,
                                      args.quota_max)
    except Exception as exc:
        print(f"GAGAL: {exc}", file=sys.stderr)
        conn.close()
        return 1
    secrets.get_store().set(args.email.lower(), password)
    job_id = db.create_job(conn, account_id, "VERIFY_LOGIN")
    db.audit(conn, "cli", "account.add", target=args.email,
             detail=f"job={job_id}")
    conn.close()
    print(f"Akun #{account_id} {args.email} dibuat; job verifikasi #{job_id}")
    return 0


def cmd_verify(args) -> int:
    conn = _conn()
    account = db.get_account(conn, args.account_id)
    if not account:
        print("Akun tidak ditemukan", file=sys.stderr)
        conn.close()
        return 1
    job_id = db.create_job(conn, args.account_id, "VERIFY_LOGIN", dedupe=False)
    db.audit(conn, "cli", "account.verify", target=account["email"])
    conn.close()
    print(f"Job verifikasi #{job_id} dibuat")
    return 0


def cmd_enqueue(args) -> int:
    conn = _conn()
    job_id = scheduler.enqueue_account(conn, args.account_id, force=args.force)
    db.audit(conn, "cli", "account.enqueue", target=str(args.account_id),
             detail=f"job={job_id}")
    conn.close()
    print(f"Job #{job_id} masuk antrian")
    return 0


def cmd_list(args) -> int:
    conn = _conn()
    accounts = [dict(a) for a in db.list_accounts(conn)]
    jobs = [dict(j) for j in db.list_jobs(conn, limit=20)]
    devices = [dict(d) for d in db.list_devices(conn)]
    print(json.dumps({"accounts": accounts, "devices": devices,
                      "jobs": jobs}, ensure_ascii=False, indent=2))
    conn.close()
    return 0


def cmd_set_password(args) -> int:
    password = args.password or os.environ.get("RMP_ACCOUNT_PASSWORD")
    if not password:
        password = getpass.getpass("Password baru: ")
    conn = _conn()
    account = db.get_account(args.account_id)
    if not account:
        print("Akun tidak ditemukan", file=sys.stderr)
        conn.close()
        return 1
    secrets.get_store().set(account["email"], password)
    db.audit(conn, "cli", "account.password", target=account["email"])
    conn.close()
    print("Password diperbarui")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="buat skema + admin dashboard")
    sub.add_parser("sync-devices", help="baca devices.conf ke DB")
    sub.add_parser("list", help="tampilkan akun/device/job (JSON)")

    a = sub.add_parser("add-account", help="tambah akun + job verifikasi")
    a.add_argument("label")
    a.add_argument("email")
    a.add_argument("--password", default=None)
    a.add_argument("--branch", default="")
    a.add_argument("--quota-min", type=int, default=None)
    a.add_argument("--quota-max", type=int, default=None)

    a = sub.add_parser("verify", help="verifikasi login akun")
    a.add_argument("account_id", type=int)

    a = sub.add_parser("enqueue", help="buat batch hari ini untuk akun")
    a.add_argument("account_id", type=int)
    a.add_argument("--force", action="store_true")

    a = sub.add_parser("set-password", help="ganti password akun")
    a.add_argument("account_id", type=int)
    a.add_argument("--password", default=None)

    args = p.parse_args(argv)
    func = {
        "init": cmd_init,
        "sync-devices": cmd_sync_devices,
        "add-account": cmd_add_account,
        "verify": cmd_verify,
        "enqueue": cmd_enqueue,
        "list": cmd_list,
        "set-password": cmd_set_password,
    }[args.cmd]
    return func(args)


if __name__ == "__main__":
    raise SystemExit(main())

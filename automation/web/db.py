"""SQLite: skema, akun, device, job queue, lead, pengaturan, audit.

Database ini adalah sumber kebenaran untuk dashboard dan worker. Worker
mengklaim job dengan transaksi `BEGIN IMMEDIATE` + lease, sehingga dua device
tidak mungkin mengerjakan batch yang sama.
"""
from __future__ import annotations

import contextlib
import datetime
import os
import random
import sqlite3
from pathlib import Path
from typing import Iterable, Optional

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS dashboard_users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'admin',
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    label         TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    branch        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'NEW',
    quota_min     INTEGER NOT NULL DEFAULT 17,
    quota_max     INTEGER NOT NULL DEFAULT 20,
    last_login_at TEXT,
    last_error    TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    serial             TEXT NOT NULL UNIQUE,
    avd                TEXT NOT NULL DEFAULT '',
    stage_path         TEXT NOT NULL DEFAULT '',
    status             TEXT NOT NULL DEFAULT 'OFFLINE',
    current_account_id INTEGER,
    last_seen          TEXT,
    note               TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id    INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    device_id     INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    type          TEXT NOT NULL,
    target_lead   TEXT,
    day           TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'PENDING',
    target_leads  INTEGER,
    attempts      INTEGER NOT NULL DEFAULT 0,
    max_attempts  INTEGER NOT NULL DEFAULT 3,
    error_count   INTEGER NOT NULL DEFAULT 0,
    lease_until   TEXT,
    error         TEXT,
    result        TEXT,
    created_at    TEXT NOT NULL,
    started_at    TEXT,
    finished_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_day ON jobs(status, day, type);
CREATE INDEX IF NOT EXISTS idx_jobs_device ON jobs(device_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_job_proses_day
    ON jobs(account_id, day) WHERE type = 'PROSES';
CREATE UNIQUE INDEX IF NOT EXISTS uq_job_absen_day
    ON jobs(account_id, day) WHERE type = 'ABSEN';

CREATE TABLE IF NOT EXISTS leads (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id   INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    job_id       INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    lead_id      TEXT NOT NULL,
    day          TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'PENDING',
    attempts     INTEGER NOT NULL DEFAULT 0,
    proof        TEXT,
    error        TEXT,
    submitted_at TEXT,
    UNIQUE(account_id, lead_id, day)
);

CREATE TABLE IF NOT EXISTS attendance (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    day         TEXT NOT NULL,
    status      TEXT NOT NULL,
    checked_at  TEXT,
    screenshot  TEXT,
    error       TEXT,
    UNIQUE(account_id, day)
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    actor      TEXT NOT NULL DEFAULT 'system',
    action     TEXT NOT NULL,
    target     TEXT NOT NULL DEFAULT '',
    detail     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

JOB_TYPES = ("PROSES", "VERIFY_LOGIN", "ABSEN", "BUG")


# --------------------------------------------------------------------------
# koneksi & helper waktu
# --------------------------------------------------------------------------
def connect(path: Optional[Path] = None) -> sqlite3.Connection:
    config.ensure_dirs()
    db_path = Path(path or config.DB_PATH)
    conn = sqlite3.connect(str(db_path), timeout=30.0,
                           isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        os.chmod(db_path, 0o600)
    except OSError:
        pass
    return conn


@contextlib.contextmanager
def tx(conn: sqlite3.Connection):
    """Transaksi tulis yang aman untuk beberapa worker."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _migrate(conn: sqlite3.Connection) -> None:
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    if "target_lead" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN target_lead TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_job_bug "
        "ON jobs(account_id, day, target_lead) "
        "WHERE type='BUG' AND target_lead IS NOT NULL"
    )


def init_db(conn: Optional[sqlite3.Connection] = None) -> sqlite3.Connection:
    own = conn is None
    conn = conn or connect()
    conn.executescript(SCHEMA)
    _migrate(conn)
    for key, value in config.DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)",
                     (key, value))
    if own:
        return conn
    return conn


# --------------------------------------------------------------------------
# pengaturan
# --------------------------------------------------------------------------
def all_settings(conn: sqlite3.Connection) -> dict:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def get_int(conn: sqlite3.Connection, key: str, default: int = 0) -> int:
    try:
        return int(get_setting(conn, key, str(default)))
    except (TypeError, ValueError):
        return default


def get_bool(conn: sqlite3.Connection, key: str, default: bool = False) -> bool:
    return get_setting(conn, key, "1" if default else "0") in ("1", "true", "yes", "on")


def set_settings(conn: sqlite3.Connection, values: dict) -> None:
    with tx(conn):
        for key, value in values.items():
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )


# --------------------------------------------------------------------------
# akun
# --------------------------------------------------------------------------
def create_account(conn: sqlite3.Connection, label: str, email: str,
                   branch: str = "", quota_min: Optional[int] = None,
                   quota_max: Optional[int] = None) -> int:
    qmin = quota_min if quota_min is not None else get_int(conn, "quota_min", 17)
    qmax = quota_max if quota_max is not None else get_int(conn, "quota_max", 20)
    if qmin < 1:
        raise ValueError("kuota minimal 1 lead")
    if qmax < 0:
        raise ValueError("kuota maksimal 0 (=full) atau lebih")
    if qmax > 0 and qmin > qmax:
        qmin, qmax = qmax, qmin
    now = config.now_iso()
    cur = conn.execute(
        "INSERT INTO accounts(label, email, branch, status, quota_min, quota_max, "
        "created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
        (label.strip(), email.strip().lower(), branch.strip(), "NEW",
         qmin, qmax, now, now),
    )
    return int(cur.lastrowid)


def list_accounts(conn: sqlite3.Connection) -> list:
    return list(conn.execute("SELECT * FROM accounts ORDER BY label COLLATE NOCASE"))


def get_account(conn: sqlite3.Connection, account_id: int):
    return conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()


def get_account_by_email(conn: sqlite3.Connection, email: str):
    return conn.execute("SELECT * FROM accounts WHERE email=?",
                        (email.strip().lower(),)).fetchone()


def set_account_status(conn: sqlite3.Connection, account_id: int, status: str,
                       error: Optional[str] = None) -> None:
    conn.execute(
        "UPDATE accounts SET status=?, last_error=?, updated_at=? WHERE id=?",
        (status, error, config.now_iso(), account_id),
    )


def mark_login_ok(conn: sqlite3.Connection, account_id: int) -> None:
    now = config.now_iso()
    conn.execute(
        "UPDATE accounts SET status='READY', last_login_at=?, last_error=NULL, "
        "updated_at=? WHERE id=?",
        (now, now, account_id),
    )


# --------------------------------------------------------------------------
# device
# --------------------------------------------------------------------------
def upsert_device(conn: sqlite3.Connection, serial: str, avd: str = "",
                  stage_path: str = "", status: str = "OFFLINE") -> None:
    conn.execute(
        "INSERT INTO devices(serial, avd, stage_path, status) VALUES(?,?,?,?) "
        "ON CONFLICT(serial) DO UPDATE SET avd=excluded.avd, "
        "stage_path=excluded.stage_path",
        (serial, avd, stage_path, status),
    )


def list_devices(conn: sqlite3.Connection) -> list:
    return list(conn.execute("SELECT * FROM devices ORDER BY serial"))


def get_device(conn: sqlite3.Connection, device_id: int):
    return conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()


def get_device_by_serial(conn: sqlite3.Connection, serial: str):
    return conn.execute("SELECT * FROM devices WHERE serial=?", (serial,)).fetchone()


def heartbeat(conn: sqlite3.Connection, device_id: int, status: str = "ONLINE",
              account_id: Optional[int] = None) -> None:
    conn.execute(
        "UPDATE devices SET status=?, last_seen=?, "
        "current_account_id=COALESCE(?, current_account_id) WHERE id=?",
        (status, config.now_iso(), account_id, device_id),
    )


def set_device_status(conn: sqlite3.Connection, device_id: int, status: str) -> None:
    conn.execute("UPDATE devices SET status=?, last_seen=? WHERE id=?",
                 (status, config.now_iso(), device_id))


def clear_device_account(conn: sqlite3.Connection, device_id: int) -> None:
    conn.execute("UPDATE devices SET current_account_id=NULL WHERE id=?",
                 (device_id,))


# --------------------------------------------------------------------------
# job
# --------------------------------------------------------------------------
def create_job(conn: sqlite3.Connection, account_id: int, job_type: str,
               day: Optional[str] = None, target_leads: Optional[int] = None,
               max_attempts: int = 3, dedupe: bool = True,
               target_lead: Optional[str] = None) -> Optional[int]:
    if job_type not in JOB_TYPES:
        raise ValueError(f"tipe job tidak dikenal: {job_type}")
    day = day or config.today()
    try:
        cur = conn.execute(
            "INSERT INTO jobs(account_id, type, target_lead, day, target_leads, "
            "max_attempts, created_at) VALUES(?,?,?,?,?,?,?)",
            (account_id, job_type, target_lead, day, target_leads,
             max_attempts, config.now_iso()),
        )
        return int(cur.lastrowid)
    except sqlite3.IntegrityError:
        if not dedupe:
            raise
        if job_type == "BUG" and target_lead:
            row = conn.execute(
                "SELECT id FROM jobs WHERE account_id=? AND day=? AND type='BUG' "
                "AND target_lead=?", (account_id, day, target_lead),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id FROM jobs WHERE account_id=? AND day=? AND type=?",
                (account_id, day, job_type),
            ).fetchone()
        return int(row["id"]) if row else None


def get_job(conn: sqlite3.Connection, job_id: int):
    return conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()


def list_jobs(conn: sqlite3.Connection, limit: int = 200,
              day: Optional[str] = None, status: Optional[str] = None) -> list:
    sql = ("SELECT j.*, a.label AS account_label, a.email AS account_email, "
           "d.serial AS device_serial FROM jobs j "
           "JOIN accounts a ON a.id=j.account_id "
           "LEFT JOIN devices d ON d.id=j.device_id")
    where, params = [], []
    if day:
        where.append("j.day=?")
        params.append(day)
    if status:
        where.append("j.status=?")
        params.append(status)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY j.id DESC LIMIT ?"
    params.append(limit)
    return list(conn.execute(sql, params))


def claim_job(conn: sqlite3.Connection, device_id: int,
              types: Iterable[str] = JOB_TYPES,
              day: Optional[str] = None) -> Optional[sqlite3.Row]:
    """Ambil satu job PENDING untuk device ini, atomik.

    Satu device hanya boleh punya satu job RUNNING. Job VERIFY_LOGIN didahulukan
    supaya akun baru cepat siap.
    """
    day = day or config.today()
    types = tuple(types)
    if not types:
        return None
    mark = ",".join("?" for _ in types)
    now = config.now_iso()
    lease = (config.now() + datetime.timedelta(minutes=config.JOB_LEASE_MINUTES))
    lease_iso = lease.isoformat(timespec="seconds")
    order = ("CASE j.type WHEN 'VERIFY_LOGIN' THEN 0 "
             "WHEN 'ABSEN' THEN 1 WHEN 'BUG' THEN 2 ELSE 3 END")
    with tx(conn):
        busy = conn.execute(
            "SELECT 1 FROM jobs WHERE device_id=? AND status='RUNNING'",
            (device_id,),
        ).fetchone()
        if busy:
            return None
        row = conn.execute(
            f"SELECT j.* FROM jobs j JOIN accounts a ON a.id=j.account_id "
            f"WHERE j.status='PENDING' AND j.day=? AND j.type IN ({mark}) "
            f"AND a.status != 'SUSPENDED' "
            f"AND (j.type='VERIFY_LOGIN' OR a.status='READY') "
            f"ORDER BY {order}, j.created_at, j.id LIMIT 1",
            (day, *types),
        ).fetchone()
        if not row:
            return None
        cur = conn.execute(
            "UPDATE jobs SET status='RUNNING', device_id=?, started_at=?, "
            "attempts=attempts+1, lease_until=? WHERE id=? AND status='PENDING'",
            (device_id, now, lease_iso, row["id"]),
        )
        if cur.rowcount != 1:
            return None
        return get_job(conn, int(row["id"]))


def renew_lease(conn: sqlite3.Connection, job_id: int,
                minutes: int = config.JOB_LEASE_MINUTES) -> None:
    lease = config.now() + datetime.timedelta(minutes=minutes)
    conn.execute("UPDATE jobs SET lease_until=? WHERE id=? AND status='RUNNING'",
                 (lease.isoformat(timespec="seconds"), job_id))


def finish_job(conn: sqlite3.Connection, job_id: int,
               result: str = "") -> None:
    now = config.now_iso()
    conn.execute(
        "UPDATE jobs SET status='DONE', result=?, error=NULL, lease_until=NULL, "
        "finished_at=? WHERE id=? AND status='RUNNING'",
        (result[:4000], now, job_id),
    )


def fail_job(conn: sqlite3.Connection, job_id: int, error: str,
             retry: bool = True) -> str:
    """Tandai job gagal. Return status akhir (PENDING/FAILED)."""
    row = get_job(conn, job_id)
    if row is None:
        return "MISSING"
    if row["status"] != "RUNNING":
        return row["status"]
    attempts = int(row["attempts"] or 0)
    max_attempts = int(row["max_attempts"] or 1)
    now = config.now_iso()
    if retry and attempts < max_attempts:
        conn.execute(
            "UPDATE jobs SET status='PENDING', device_id=NULL, lease_until=NULL, "
            "error=?, error_count=error_count+1 WHERE id=?",
            (error[:4000], job_id),
        )
        return "PENDING"
    conn.execute(
        "UPDATE jobs SET status='FAILED', lease_until=NULL, error=?, "
        "error_count=error_count+1, finished_at=? WHERE id=?",
        (error[:4000], now, job_id),
    )
    return "FAILED"


def retry_job(conn: sqlite3.Connection, job_id: int) -> None:
    conn.execute(
        "UPDATE jobs SET status='PENDING', device_id=NULL, lease_until=NULL, "
        "error=NULL, finished_at=NULL, attempts=0 WHERE id=? AND status IN "
        "('FAILED','CANCELLED')",
        (job_id,),
    )


def cancel_job(conn: sqlite3.Connection, job_id: int,
               reason: Optional[str] = None) -> None:
    conn.execute(
        "UPDATE jobs SET status='CANCELLED', lease_until=NULL, finished_at=?, "
        "error=? WHERE id=? AND status IN ('PENDING','RUNNING','FAILED')",
        (config.now_iso(), (reason or "dibatalkan")[:4000], job_id),
    )


def reset_expired_jobs(conn: sqlite3.Connection) -> int:
    """Kembalikan job RUNNING yang lease-nya habis (worker mati) ke antrian."""
    now = config.now_iso()
    rows = list(conn.execute(
        "SELECT id, attempts, max_attempts FROM jobs "
        "WHERE status='RUNNING' AND lease_until IS NOT NULL AND lease_until < ?",
        (now,),
    ))
    for row in rows:
        if int(row["attempts"] or 0) < int(row["max_attempts"] or 1):
            conn.execute(
                "UPDATE jobs SET status='PENDING', device_id=NULL, lease_until=NULL, "
                "error='lease habis; dikembalikan ke antrian' WHERE id=?",
                (row["id"],),
            )
        else:
            conn.execute(
                "UPDATE jobs SET status='FAILED', lease_until=NULL, "
                "finished_at=?, error='lease habis' WHERE id=?",
                (now, row["id"]),
            )
    if rows:
        conn.execute("UPDATE devices SET current_account_id=NULL "
                     "WHERE id NOT IN (SELECT device_id FROM jobs "
                     "WHERE status='RUNNING' AND device_id IS NOT NULL)")
    return len(rows)


def pending_count(conn: sqlite3.Connection, day: Optional[str] = None) -> int:
    day = day or config.today()
    return int(conn.execute(
        "SELECT COUNT(*) AS n FROM jobs WHERE status='PENDING' AND day=?",
        (day,),
    ).fetchone()["n"])


# --------------------------------------------------------------------------
# lead
# --------------------------------------------------------------------------
def lead_done(conn: sqlite3.Connection, account_id: int, lead_id: str,
              day: Optional[str] = None) -> bool:
    day = day or config.today()
    row = conn.execute(
        "SELECT status FROM leads WHERE account_id=? AND lead_id=? AND day=?",
        (account_id, lead_id, day),
    ).fetchone()
    return bool(row and row["status"] == "DONE")


def record_lead(conn: sqlite3.Connection, account_id: int, job_id: int,
                lead_id: str, status: str, day: Optional[str] = None,
                proof: Optional[str] = None, error: Optional[str] = None) -> None:
    day = day or config.today()
    now = config.now_iso()
    conn.execute(
        "INSERT INTO leads(account_id, job_id, lead_id, day, status, attempts, "
        "proof, error, submitted_at) VALUES(?,?,?,?,?,1,?,?,?) "
        "ON CONFLICT(account_id, lead_id, day) DO UPDATE SET "
        "status=excluded.status, attempts=leads.attempts+1, "
        "proof=excluded.proof, error=excluded.error, "
        "submitted_at=excluded.submitted_at",
        (account_id, job_id, lead_id, day, status, proof, error,
         now if status == "DONE" else None),
    )


def list_leads(conn: sqlite3.Connection, limit: int = 200,
               day: Optional[str] = None) -> list:
    sql = ("SELECT l.*, a.label AS account_label FROM leads l "
           "JOIN accounts a ON a.id=l.account_id")
    params = []
    if day:
        sql += " WHERE l.day=?"
        params.append(day)
    sql += " ORDER BY l.id DESC LIMIT ?"
    params.append(limit)
    return list(conn.execute(sql, params))


def record_attendance(conn: sqlite3.Connection, account_id: int, day: str,
                      status: str, checked_at: Optional[str] = None,
                      screenshot: Optional[str] = None,
                      error: Optional[str] = None) -> None:
    conn.execute(
        "INSERT INTO attendance(account_id, day, status, checked_at, screenshot, "
        "error) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(account_id, day) DO UPDATE SET status=excluded.status, "
        "checked_at=excluded.checked_at, screenshot=excluded.screenshot, "
        "error=excluded.error",
        (account_id, day, status, checked_at or config.now_iso(),
         screenshot, error),
    )


def list_attendance(conn: sqlite3.Connection, start: Optional[str] = None,
                    end: Optional[str] = None, limit: int = 500) -> list:
    sql = ("SELECT t.*, a.label AS account_label, a.email AS account_email "
           "FROM attendance t JOIN accounts a ON a.id=t.account_id")
    where, params = [], []
    if start:
        where.append("t.day >= ?"); params.append(start)
    if end:
        where.append("t.day <= ?"); params.append(end)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY t.day DESC, a.label LIMIT ?"
    params.append(limit)
    return list(conn.execute(sql, params))


def leads_summary(conn: sqlite3.Connection, start: str, end: str) -> list:
    return list(conn.execute(
        "SELECT l.day, l.account_id, a.label AS account_label, "
        "COUNT(*) AS total, "
        "SUM(CASE WHEN l.status='DONE' THEN 1 ELSE 0 END) AS done, "
        "SUM(CASE WHEN l.status='FAILED' THEN 1 ELSE 0 END) AS failed "
        "FROM leads l JOIN accounts a ON a.id=l.account_id "
        "WHERE l.day >= ? AND l.day <= ? "
        "GROUP BY l.day, l.account_id ORDER BY l.day DESC, a.label",
        (start, end),
    ))


def mark_lead_skip(conn: sqlite3.Connection, lead_row_id: int) -> None:
    conn.execute("UPDATE leads SET status='SKIPPED' WHERE id=?", (lead_row_id,))


def list_leads_manual(conn: sqlite3.Connection, limit: int = 200) -> list:
    """Lead FAILED yang perlu ditangani manual (mis. bug form)."""
    return list(conn.execute(
        "SELECT l.*, a.label AS account_label, a.email AS account_email "
        "FROM leads l JOIN accounts a ON a.id=l.account_id "
        "WHERE l.status='FAILED' ORDER BY l.id DESC LIMIT ?", (limit,)))


def leads_done_for_job(conn: sqlite3.Connection, job_id: int) -> int:
    return int(conn.execute(
        "SELECT COUNT(*) AS n FROM leads WHERE job_id=? AND status='DONE'",
        (job_id,),
    ).fetchone()["n"])


def leads_done_count(conn: sqlite3.Connection, day: Optional[str] = None) -> int:
    day = day or config.today()
    return int(conn.execute(
        "SELECT COUNT(*) AS n FROM leads WHERE day=? AND status='DONE'",
        (day,),
    ).fetchone()["n"])


# --------------------------------------------------------------------------
# audit & statistik
# --------------------------------------------------------------------------
def audit(conn: sqlite3.Connection, actor: str, action: str,
          target: str = "", detail: str = "") -> None:
    conn.execute(
        "INSERT INTO audit_log(actor, action, target, detail, created_at) "
        "VALUES(?,?,?,?,?)",
        (actor, action, target, detail[:1000], config.now_iso()),
    )


def list_audit(conn: sqlite3.Connection, limit: int = 200) -> list:
    return list(conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                             (limit,)))


def dashboard_stats(conn: sqlite3.Connection, day: Optional[str] = None) -> dict:
    day = day or config.today()
    jobs = {r["status"]: int(r["n"]) for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM jobs WHERE day=? GROUP BY status",
        (day,),
    )}
    accounts = {r["status"]: int(r["n"]) for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM accounts GROUP BY status")}
    devices = {r["status"]: int(r["n"]) for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM devices GROUP BY status")}
    att = {r["status"]: int(r["n"]) for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM attendance WHERE day=? GROUP BY status",
        (day,),
    )}
    return {
        "day": day,
        "jobs": jobs,
        "attendance": att,
        "accounts": accounts,
        "devices": devices,
        "leads_done": leads_done_count(conn, day),
        "pending": pending_count(conn, day),
        "running": jobs.get("RUNNING", 0),
    }


def random_target(conn: sqlite3.Connection, account) -> int:
    """Jumlah lead acak quota_min..quota_max.

    quota_max = 0 berarti "full": ambil semua lead OPEN yang tersedia
    (worker memakai target -1 sebagai penanda tanpa batas).
    """
    low = int(account["quota_min"]) if account["quota_min"] is not None \
        else get_int(conn, "quota_min", 17)
    high = int(account["quota_max"]) if account["quota_max"] is not None \
        else get_int(conn, "quota_max", 20)
    low = max(1, low)
    if high <= 0:
        return -1
    high = max(low, high)
    return random.randint(low, high)

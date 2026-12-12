#!/usr/bin/env python3
"""Otomasi login MateLine dari database akun (tanpa input manual).

Sumber akun (kolom: email/nomor hp + password; opsional label & branch):

  * CSV/TSV  — hasil export Google Sheet/Excel: File > Download > CSV
  * JSON     — list objek {"email": "...", "password": "..."}
  * SQLite   — tabel `users` (atau `accounts`) berisi email + password

Password TIDAK disimpan plaintext. Setelah import, password dienkripsi lewat
`web.secrets` (AES-256 + kunci 0600, atau Keychain di macOS) dan hanya
dibaca lagi saat login. File sumber sebaiknya dihapus setelah import.

Perintah:

  python3 tools/login_auto.py import --sumber users.csv [--db data/rmp.db]
  python3 tools/login_auto.py daftar [--db data/rmp.db]
  python3 tools/login_auto.py login  --device emulator-5554 --email a@b.c
  python3 tools/login_auto.py login-semua --device emulator-5554 [--batas 3] [--logout]
  python3 tools/login_auto.py logout --device emulator-5554 [--mode auto|ui|clear]
  python3 tools/login_auto.py status --device emulator-5554

Alur yang disarankan:

  python3 tools/login_auto.py import --sumber data/users-2026-12-09.csv
  python3 tools/login_auto.py login-semua --device emulator-5554 --batas 2

`login-semua` memakai akun yang sudah punya password tersimpan, urut label,
dan bisa logout otomatis sebelum berganti akun.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # automation/
sys.path.insert(0, str(ROOT))

from web import config, db as webdb, secrets  # noqa: E402

LOGIN_PY = ROOT / "tools" / "login.py"

# Nama kolom yang diterima (dinormalisasi: lowercase, "_" -> spasi).
KOLOM = {
    "email": ["email", "e mail", "surel", "alamat email", "username",
              "no hp", "nomor hp", "no. hp", "phone", "akun"],
    "password": ["password", "pass", "sandi", "kata sandi", "pin"],
    "label": ["label", "nama", "name", "keterangan"],
    "branch": ["branch", "cabang", "wilayah", "area"],
}
TABEL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def norm_key(value) -> str:
    return " ".join(str(value or "").strip().lower().replace("_", " ").split())


def ambil(row: dict, field: str) -> str:
    """Ambil nilai dari baris berdasarkan daftar alias kolom."""
    kunci = {norm_key(k): v for k, v in row.items()}
    for alias in KOLOM[field]:
        if alias in kunci and str(kunci[alias] or "").strip():
            return str(kunci[alias]).strip()
    return ""


def baca_csv(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        contoh = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(contoh, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        return [dict(r) for r in csv.DictReader(f, dialect=dialect)]


def baca_json(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("users") or data.get("akun") or data.get("data") or []
    if not isinstance(data, list):
        raise SystemExit("JSON harus berupa list objek {email, password}")
    return [dict(x) for x in data if isinstance(x, dict)]


def baca_sqlite(path: Path, tabel: str) -> list[dict]:
    if not TABEL_RE.match(tabel):
        raise SystemExit(f"nama tabel tidak valid: {tabel!r}")
    uri = f"file:{path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        baris = conn.execute(f"SELECT * FROM {tabel}").fetchall()
    except sqlite3.Error as exc:
        raise SystemExit(f"gagal membaca tabel {tabel!r} di {path}: {exc}")
    finally:
        conn.close()
    return [dict(r) for r in baris]


def baca_sumber(path: Path, tabel: str) -> list[dict]:
    suffix = path.suffix.lower()
    if not path.is_file():
        raise SystemExit(f"sumber tidak ditemukan: {path}")
    if suffix in (".csv", ".tsv", ".txt"):
        return baca_csv(path)
    if suffix == ".json":
        return baca_json(path)
    if suffix in (".db", ".sqlite", ".sqlite3"):
        return baca_sqlite(path, tabel)
    raise SystemExit(
        f"format {suffix or '(tanpa ekstensi)'} tidak didukung; "
        "pakai CSV, JSON, atau SQLite"
    )


def periksa_izin_file(path: Path) -> str | None:
    """Peringatkan kalau file sumber berisi password bisa dibaca orang lain."""
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return None
    if mode & 0o077:
        return (f"PERINGATAN: {path} bisa dibaca pengguna lain "
                f"(mode {mode:o}); setelah import, hapus file atau chmod 600")
    return None


def impor(conn, store, baris: list[dict], dry_run: bool = False) -> dict:
    """Masukkan/ perbarui akun + password terenkripsi dari baris sumber."""
    hasil = {"ditambah": 0, "diperbarui": 0, "dilewati": []}
    for row in baris:
        email = ambil(row, "email").strip().lower()
        password = ambil(row, "password")
        label = ambil(row, "label") or email
        branch = ambil(row, "branch")
        if not email:
            hasil["dilewati"].append({"alasan": "email kosong", "baris": row})
            continue
        if not password:
            hasil["dilewati"].append({"alasan": "password kosong", "email": email})
            continue

        akun = webdb.get_account_by_email(conn, email)
        if dry_run:
            hasil["diperbarui" if akun else "ditambah"] += 1
            continue

        if akun:
            conn.execute(
                "UPDATE accounts SET label=COALESCE(NULLIF(?,''), label), "
                "branch=COALESCE(NULLIF(?,''), branch), updated_at=? WHERE id=?",
                (label if label != email else "", branch, config.now_iso(),
                 int(akun["id"])),
            )
            hasil["diperbarui"] += 1
            akun_id = int(akun["id"])
        else:
            akun_id = webdb.create_account(conn, label, email, branch)
            hasil["ditambah"] += 1
            hasil.setdefault("job_verifikasi", 0)
            hasil["job_verifikasi"] += 1
        store.set(email, password)
        # Akun baru / perlu login ulang harus diverifikasi worker dulu supaya
        # statusnya jadi READY dan scheduler membuat batch harian untuknya.
        status_akun = webdb.get_account(conn, akun_id)["status"]
        if status_akun.upper() in ("NEW", "ERROR", "NEEDS_LOGIN"):
            webdb.create_job(conn, akun_id, "VERIFY_LOGIN")
    if not dry_run:
        conn.commit()
    hasil["total"] = len(baris)
    return hasil


def daftar(conn, store) -> list[dict]:
    hasil = []
    for akun in webdb.list_accounts(conn):
        email = akun["email"]
        hasil.append({
            "id": int(akun["id"]),
            "label": akun["label"],
            "email": email,
            "branch": akun["branch"],
            "status": akun["status"],
            "last_login_at": akun["last_login_at"],
            "punya_password": bool(store.get(email)),
        })
    return hasil


def jalankan_login_py(args: list[str], password: str | None = None,
                      timeout: int = 180) -> dict:
    env = dict(os.environ)
    if password is not None:
        env["RMP_PASSWORD"] = password
    proc = subprocess.run(
        [sys.executable, str(LOGIN_PY), *args],
        capture_output=True, text=True, timeout=timeout, env=env,
    )
    hasil = {}
    for baris in reversed((proc.stdout or "").strip().splitlines()):
        try:
            hasil = json.loads(baris)
            break
        except ValueError:
            continue
    if not hasil:
        hasil = {"ok": False, "error": (proc.stderr or proc.stdout or "").strip()}
    return hasil


def login_satu(device: str, conn, store, email: str,
               timeout: int = 180, logout_dulu: bool = False,
               mode_logout: str = "auto") -> dict:
    akun = webdb.get_account_by_email(conn, email.strip().lower())
    if not akun:
        return {"ok": False, "email": email,
                "error": "akun belum ada di database; jalankan 'import' dulu"}
    password = store.get(email.strip().lower())
    if not password:
        return {"ok": False, "email": email,
                "error": "password belum tersimpan; jalankan 'import' dulu"}

    if logout_dulu:
        jalankan_login_py(["logout", "--device", device, "--mode", mode_logout])

    hasil = jalankan_login_py(
        ["login", "--device", device, "--email", email.strip().lower()],
        password=password, timeout=timeout,
    )
    if hasil.get("ok"):
        webdb.mark_login_ok(conn, int(akun["id"]))
        conn.commit()
    else:
        webdb.set_account_status(conn, int(akun["id"]), "FAILED",
                                 str(hasil.get("hasil") or hasil.get("error") or "")[:300])
        conn.commit()
    hasil["email"] = email.strip().lower()
    return hasil


def login_semua(device: str, conn, store, batas: int | None = None,
                logout: bool = False, mode_logout: str = "auto",
                status: str = "NEW,READY", timeout: int = 180) -> dict:
    diizinkan = {s.strip().upper() for s in status.split(",") if s.strip()}
    antre = [a for a in webdb.list_accounts(conn)
             if a["status"].upper() in diizinkan and store.get(a["email"])]
    butuh_password = [a["email"] for a in webdb.list_accounts(conn)
                      if a["status"].upper() in diizinkan
                      and not store.get(a["email"])]
    if batas:
        antre = antre[:batas]

    hasil = {"device": device, "dicoba": [], "berhasil": 0, "gagal": 0,
             "tanpa_password": butuh_password}
    for i, akun in enumerate(antre):
        satu = login_satu(device, conn, store, akun["email"],
                          timeout=timeout, logout_dulu=False,
                          mode_logout=mode_logout)
        hasil["dicoba"].append({
            "email": akun["email"], "ok": bool(satu.get("ok")),
            "hasil": satu.get("hasil") or satu.get("error"),
        })
        hasil["berhasil" if satu.get("ok") else "gagal"] += 1
        if logout and i < len(antre) - 1:
            jalankan_login_py(
                ["logout", "--device", device, "--mode", mode_logout])
    return hasil


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("aksi", choices=["import", "daftar", "login", "login-semua",
                                    "logout", "status"])
    p.add_argument("--sumber", help="file CSV/JSON/SQLite berisi akun")
    p.add_argument("--tabel", default="users",
                   help="nama tabel untuk sumber SQLite (default: users)")
    p.add_argument("--db", default=str(config.DB_PATH),
                   help="database RMP (default: data/rmp.db)")
    p.add_argument("--device", default=os.environ.get("DEVICE", ""))
    p.add_argument("--email", default=os.environ.get("RMP_EMAIL", ""))
    p.add_argument("--batas", type=int, default=None,
                   help="jumlah akun maksimum untuk login-semua")
    p.add_argument("--status", default="NEW,READY",
                   help="status akun yang diproses login-semua (default: NEW,READY)")
    p.add_argument("--logout", action="store_true",
                   help="logout sebelum berganti akun di login-semua")
    p.add_argument("--mode", default="auto", help="mode logout: auto|ui|clear")
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--dry-run", action="store_true",
                   help="import: hitung saja, jangan tulis")
    p.add_argument("--pretty", action="store_true")
    args = p.parse_args(argv)

    if args.aksi == "import":
        if not args.sumber:
            print(json.dumps({"ok": False, "error": "--sumber wajib"}))
            return 2
        path = Path(args.sumber).expanduser().resolve()
        baris = baca_sumber(path, args.tabel)
        conn = webdb.init_db(webdb.connect(Path(args.db)))
        store = secrets.get_store()
        hasil = impor(conn, store, baris, dry_run=args.dry_run)
        peringatan = periksa_izin_file(path)
        if peringatan:
            hasil["peringatan"] = peringatan
        hasil["ok"] = True
        hasil["sumber"] = str(path)
    else:
        conn = webdb.init_db(webdb.connect(Path(args.db)))
        store = secrets.get_store()
        if args.aksi == "daftar":
            hasil = {"ok": True, "device": None, "akun": daftar(conn, store)}
        else:
            device = args.device or (subprocess.run(
                ["adb", "devices"], capture_output=True, text=True
            ).stdout.splitlines()[1:2] or [""])[0].split("\t")[0]
            if not device:
                print(json.dumps({"ok": False, "error": "device tidak ditemukan"}))
                return 2

            if args.aksi == "status":
                hasil = jalankan_login_py(["status", "--device", device])
            elif args.aksi == "logout":
                hasil = jalankan_login_py(
                    ["logout", "--device", device, "--mode", args.mode])
            elif args.aksi == "login":
                if not args.email:
                    print(json.dumps({"ok": False, "error": "--email wajib"}))
                    return 2
                hasil = login_satu(device, conn, store, args.email,
                                   timeout=args.timeout)
            else:
                hasil = login_semua(device, conn, store, args.batas, args.logout,
                                    args.mode, args.status, args.timeout)
                hasil["ok"] = hasil["gagal"] == 0

    print(json.dumps(hasil, ensure_ascii=False,
                     indent=2 if args.pretty else None))
    return 0 if hasil.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Dashboard web RMP (stdlib: http.server + sqlite3).

Jalankan:
    python3 -m web.server --host 127.0.0.1 --port 8787

Untuk diakses dari komputer lain lewat Tailscale:
    python3 -m web.server --host 0.0.0.0 --port 8787
"""
from __future__ import annotations

import argparse
import datetime
import hmac
import os
import re
import threading
import time
import traceback
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, quote, urlparse

from . import config, db, scheduler, secrets, security, views

LOGIN_WINDOW = 60
LOGIN_MAX = 10


def _flash(parsed) -> dict:
    q = parse_qs(parsed.query)
    return {"ok": q.get("ok", [""])[0], "err": q.get("err", [""])[0]}


def _qs(value: dict) -> str:
    return quote(str(value), safe="")


def _rentang(parsed) -> tuple[str, str]:
    q = parse_qs(parsed.query)
    def _tgl(nama: str, bawaan: datetime.date) -> datetime.date:
        try:
            return datetime.date.fromisoformat(q.get(nama, [""])[0])
        except ValueError:
            return bawaan
    sampai = _tgl("sampai", datetime.date.fromisoformat(config.today()))
    mulai = _tgl("dari", sampai - datetime.timedelta(days=6))
    return mulai.isoformat(), sampai.isoformat()


def _csv_laporan(attendance, ringkas) -> bytes:
    baris = ["jenis,tanggal,akun,status,detail"]
    for a in attendance:
        detail = (a["checked_at"] or "")[:19]
        baris.append(f"absensi,{a['day']},{a['account_label']},{a['status']},{detail}")
    for l in ringkas:
        baris.append(
            f"lead,{l['day']},{l['account_label']},"
            f"total={int(l['total'])};done={int(l['done'])};"
            f"failed={int(l['failed'])},")
    return ("\n".join(baris) + "\n").encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "RMPControl/1.0"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------------
    # util HTTP
    # ------------------------------------------------------------------
    def log_message(self, fmt, *args):  # ringkas
        print(f"{self.address_string()} - {fmt % args}")

    def _send(self, status: int, body: bytes, content_type: str,
              extra_headers: Optional[list] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        for header in extra_headers or []:
            self.send_header(*header)
        self.end_headers()
        self.wfile.write(body)

    def _html(self, body: str, status: int = 200,
              extra_headers: Optional[list] = None) -> None:
        self._send(status, body.encode("utf-8"), "text/html; charset=utf-8",
                   extra_headers)

    def _evidence(self, path: str, headers) -> None:
        from urllib.parse import unquote
        nama = unquote(path[len("/evidence/"):])
        if not nama or "/" in nama or ".." in nama or nama.startswith("."):
            self._html("<h1>403</h1>", 403, extra_headers=headers)
            return
        berkas = config.LOG_DIR / nama
        if not berkas.is_file():
            self._html("<h1>404</h1><p>Bukti tidak ditemukan.</p>", 404,
                       extra_headers=headers)
            return
        tipe = {".png": "image/png", ".json": "application/json",
                ".xml": "text/plain; charset=utf-8",
                ".txt": "text/plain; charset=utf-8",
                ".csv": "text/csv; charset=utf-8"}.get(
            berkas.suffix.lower(), "application/octet-stream")
        self._send(200, berkas.read_bytes(), tipe, extra_headers=headers)

    def _redirect(self, location: str, extra_headers=None) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        for header in extra_headers or []:
            self.send_header(*header)
        self.end_headers()

    def _cookie(self, name: str) -> str:
        raw = self.headers.get("Cookie")
        if not raw:
            return ""
        jar = cookies.SimpleCookie()
        try:
            jar.load(raw)
        except cookies.CookieError:
            return ""
        return jar[name].value if name in jar else ""

    def _cookie_header(self, name: str, value: str, max_age: Optional[int] = None) -> tuple:
        jar = cookies.SimpleCookie()
        jar[name] = value
        morsel = jar[name]
        morsel["path"] = "/"
        morsel["httponly"] = True
        morsel["samesite"] = "Lax"
        if max_age is not None:
            morsel["max-age"] = str(max_age)
        return ("Set-Cookie", morsel.OutputString())

    def _form(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        data = parse_qs(raw)
        return {k: v[0] for k, v in data.items()}

    def _user(self, conn):
        token = self._cookie("rmp_session")
        info = security.read_session(token)
        if not info:
            return None
        row = conn.execute(
            "SELECT * FROM dashboard_users WHERE id=?", (info["user_id"],)
        ).fetchone()
        return row

    def _csrf(self) -> str:
        token = self._cookie("rmp_csrf")
        if not token:
            token = security.new_csrf()
        return token

    def _check_csrf(self, form: dict) -> bool:
        token = self._cookie("rmp_csrf")
        return bool(token and form.get("csrf")
                    and hmac.compare_digest(token, form["csrf"]))

    def _rate_ok(self) -> bool:
        ip = self.client_address[0]
        now = time.time()
        with self.server.rate_lock:
            hits = [t for t in self.server.rate_limit.get(ip, []) if now - t < LOGIN_WINDOW]
            if len(hits) >= LOGIN_MAX:
                self.server.rate_limit[ip] = hits
                return False
            hits.append(now)
            self.server.rate_limit[ip] = hits
        return True

    # ------------------------------------------------------------------
    # dispatch
    # ------------------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        csrf = self._csrf()
        headers = [self._cookie_header("rmp_csrf", csrf, 12 * 3600)]
        try:
            if path == "/static/app.css":
                self._send(200, views.CSS.encode("utf-8"), "text/css; charset=utf-8")
                return
            if path == "/healthz":
                self._html("ok")
                return
            if path == "/login":
                conn = db.connect()
                try:
                    if self._user(conn):
                        self._redirect("/")
                        return
                    self._html(views.login_page(csrf), extra_headers=headers)
                finally:
                    conn.close()
                return

            conn = db.connect()
            try:
                user = self._user(conn)
                if not user:
                    self._redirect("/login")
                    return
                flash = _flash(parsed)
                if path == "/":
                    self._html(views.dashboard(
                        db.dashboard_stats(conn), db.list_jobs(conn, limit=15),
                        db.list_devices(conn), db.all_settings(conn),
                        user=user, csrf=csrf, flash=flash), extra_headers=headers)
                elif path == "/accounts":
                    self._html(views.accounts_page(
                        db.list_accounts(conn), db.all_settings(conn),
                        user=user, csrf=csrf, flash=flash), extra_headers=headers)
                elif path == "/devices":
                    self._html(views.devices_page(
                        db.list_devices(conn), user=user, csrf=csrf, flash=flash),
                        extra_headers=headers)
                elif path == "/jobs":
                    self._html(views.jobs_page(
                        db.list_jobs(conn, limit=200), user=user, csrf=csrf,
                        flash=flash), extra_headers=headers)
                elif path == "/laporan":
                    mulai, sampai = _rentang(parsed)
                    att = db.list_attendance(conn, mulai, sampai)
                    ringkas = db.leads_summary(conn, mulai, sampai)
                    self._html(views.report_page(
                        att, ringkas, mulai, sampai, user=user, csrf=csrf,
                        flash=flash), extra_headers=headers)
                elif path == "/laporan.csv":
                    mulai, sampai = _rentang(parsed)
                    att = db.list_attendance(conn, mulai, sampai)
                    ringkas = db.leads_summary(conn, mulai, sampai)
                    self._send(200, _csv_laporan(att, ringkas),
                               "text/csv; charset=utf-8")
                elif path.startswith("/evidence/"):
                    self._evidence(path, headers)
                elif path == "/manual":
                    self._html(views.manual_page(
                        db.list_leads_manual(conn), user=user, csrf=csrf,
                        flash=flash), extra_headers=headers)
                elif path == "/leads":
                    self._html(views.leads_page(
                        db.list_leads(conn, limit=200), user=user,
                        flash=flash, csrf=csrf), extra_headers=headers)
                elif path == "/settings":
                    self._html(views.settings_page(
                        db.all_settings(conn), user=user, csrf=csrf, flash=flash),
                        extra_headers=headers)
                elif path == "/audit":
                    self._html(views.audit_page(db.list_audit(conn), user=user,
                                                csrf=csrf),
                               extra_headers=headers)
                else:
                    self._html("<h1>404</h1><p>Tidak ditemukan.</p>", 404,
                               extra_headers=headers)
            finally:
                conn.close()
        except Exception:
            traceback.print_exc()
            self._html("<h1>500</h1><p>Kesalahan server.</p>", 500,
                       extra_headers=headers)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        form = self._form()
        csrf = self._csrf()
        headers = [self._cookie_header("rmp_csrf", csrf, 12 * 3600)]

        if path == "/login":
            if not self._check_csrf(form):
                self._html(views.login_page(csrf, "Sesi form kedaluwarsa. Coba lagi."),
                           400, extra_headers=headers)
                return
            if not self._rate_ok():
                self._html(views.login_page(csrf, "Terlalu banyak percobaan. Tunggu 1 menit."),
                           429, extra_headers=headers)
                return
            conn = db.connect()
            try:
                row = conn.execute(
                    "SELECT * FROM dashboard_users WHERE username=?",
                    (form.get("username", "").strip(),),
                ).fetchone()
                if row and security.verify_password(form.get("password", ""),
                                                    row["password_hash"]):
                    token = security.make_session(int(row["id"]), csrf)
                    db.audit(conn, row["username"], "login", target="dashboard")
                    self._redirect(
                        "/",
                        extra_headers=headers + [
                            self._cookie_header("rmp_session", token, 12 * 3600)
                        ],
                    )
                else:
                    self._html(views.login_page(
                        csrf, "Username atau password salah.",
                        username=form.get("username", "")), 401,
                        extra_headers=headers)
            finally:
                conn.close()
            return

        conn = db.connect()
        try:
            user = self._user(conn)
            if not user:
                self._redirect("/login")
                return
            if not self._check_csrf(form):
                self._redirect("/?err=" + _qs("Sesi form kedaluwarsa; ulangi aksi."))
                return

            if path == "/logout":
                self._redirect("/login", extra_headers=headers + [
                    self._cookie_header("rmp_session", "", 0)
                ])
                return

            actor = user["username"]
            ok, err = self._aksi(conn, path, form, actor)
            target = "/"
            if path.startswith("/accounts"):
                target = "/accounts"
            elif path.startswith("/jobs"):
                target = "/jobs"
            elif path.startswith("/manual"):
                target = "/manual"
            elif path.startswith("/run"):
                target = "/accounts"
            elif path.startswith("/devices"):
                target = "/devices"
            elif path.startswith("/settings"):
                target = "/settings"
            q = ("ok=" + _qs(ok)) if ok else ("err=" + _qs(err))
            self._redirect(f"{target}?{q}", extra_headers=headers)
        except Exception as exc:
            traceback.print_exc()
            self._redirect("/?err=" + _qs(f"{type(exc).__name__}: {exc}"),
                           extra_headers=headers)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # aksi POST
    # ------------------------------------------------------------------
    def _aksi(self, conn, path: str, form: dict, actor: str):
        if path == "/accounts":
            label = form.get("label", "").strip()
            email = form.get("email", "").strip().lower()
            password = form.get("password", "")
            if not label or not email or not password:
                return None, "Label, email, dan password wajib diisi."
            if db.get_account_by_email(conn, email):
                return None, f"Akun {email} sudah terdaftar."
            try:
                qmin = int(form.get("quota_min") or 17)
                qmax = int(form.get("quota_max") or 20)
            except ValueError:
                return None, "Kuota harus berupa angka."
            account_id = db.create_account(
                conn, label, email, form.get("branch", ""), qmin, qmax)
            secrets.get_store().set(email, password)
            db.create_job(conn, account_id, "VERIFY_LOGIN")
            db.audit(conn, actor, "account.add", target=email,
                     detail=f"label={label} quota={qmin}-{qmax}")
            return f"Akun {email} ditambahkan; verifikasi login masuk antrian.", None

        m = re.match(r"^/accounts/(\d+)/absen$", path)
        if m:
            account = db.get_account(conn, int(m.group(1)))
            if not account:
                return None, "Akun tidak ditemukan."
            day = config.today()
            job_id = db.create_job(conn, int(account["id"]), "ABSEN",
                                   day=day, target_leads=0)
            conn.execute("UPDATE jobs SET status='PENDING', device_id=NULL, "
                         "lease_until=NULL, error=NULL, finished_at=NULL "
                         "WHERE id=? AND status!='RUNNING'", (job_id,))
            db.audit(conn, actor, "account.absen", target=account["email"],
                     detail=f"job={job_id}")
            return f"Absen {account['email']} masuk antrian (job #{job_id}).", None

        m = re.match(r"^/accounts/(\d+)/rmp$", path)
        if m:
            account = db.get_account(conn, int(m.group(1)))
            if not account:
                return None, "Akun tidak ditemukan."
            mentah = (form.get("quota") or "").strip().lower()
            if mentah in ("", "default"):
                target = db.random_target(conn, account)
            elif mentah in ("full", "penuh", "0"):
                target = -1
            else:
                try:
                    target = max(-1, int(mentah))
                except ValueError:
                    return None, "Kuota harus angka, 'full', atau kosong."
                if target == 0:
                    target = -1
            day = config.today()
            job_id = db.create_job(conn, int(account["id"]), "PROSES",
                                   day=day, target_leads=target)
            conn.execute("UPDATE jobs SET status='PENDING', device_id=NULL, "
                         "lease_until=NULL, error=NULL, finished_at=NULL, "
                         "target_leads=? WHERE id=? AND status!='RUNNING'",
                         (target, job_id))
            db.audit(conn, actor, "account.rmp", target=account["email"],
                     detail=f"job={job_id} target={target}")
            return (f"RMP {account['email']} masuk antrian (job #{job_id}, "
                    f"target {'full' if target <= 0 else target}).", None)

        if path == "/run/absen-all":
            jumlah = 0
            for account in db.list_accounts(conn):
                if account["status"] != "READY":
                    continue
                job_id = db.create_job(conn, int(account["id"]), "ABSEN",
                                       day=config.today(), target_leads=0)
                conn.execute("UPDATE jobs SET status='PENDING', device_id=NULL, "
                             "lease_until=NULL, error=NULL, finished_at=NULL "
                             "WHERE id=? AND status!='RUNNING'", (job_id,))
                jumlah += 1
            db.audit(conn, actor, "run.absen_all", detail=f"{jumlah} akun")
            return f"Absen massal: {jumlah} akun masuk antrian.", None

        if path == "/run/rmp-all":
            jumlah = 0
            for account in db.list_accounts(conn):
                if account["status"] != "READY":
                    continue
                target = db.random_target(conn, account)
                job_id = db.create_job(conn, int(account["id"]), "PROSES",
                                       day=config.today(), target_leads=target)
                conn.execute("UPDATE jobs SET status='PENDING', device_id=NULL, "
                             "lease_until=NULL, error=NULL, finished_at=NULL, "
                             "target_leads=? WHERE id=? AND status!='RUNNING'",
                             (target, job_id))
                jumlah += 1
            db.audit(conn, actor, "run.rmp_all", detail=f"{jumlah} akun")
            return f"RMP massal: {jumlah} akun masuk antrian.", None

        if path == "/stop-all":
            day = config.today()
            cur = conn.execute(
                "UPDATE jobs SET status='CANCELLED', lease_until=NULL, "
                "finished_at=?, error='dihentikan dari dashboard' "
                "WHERE day=? AND status IN ('PENDING','RUNNING')",
                (config.now_iso(), day))
            db.audit(conn, actor, "run.stop_all", detail=f"{cur.rowcount} job")
            return f"{cur.rowcount} job hari ini dihentikan.", None

        m = re.match(r"^/accounts/(\d+)/verify$", path)
        if m:
            account = db.get_account(conn, int(m.group(1)))
            if not account:
                return None, "Akun tidak ditemukan."
            if not secrets.get_store().get(account["email"]):
                return None, "Password akun tidak tersimpan; tambahkan ulang akun."
            db.create_job(conn, int(account["id"]), "VERIFY_LOGIN", dedupe=False)
            db.audit(conn, actor, "account.verify", target=account["email"])
            return "Job verifikasi login dibuat.", None

        m = re.match(r"^/accounts/(\d+)/enqueue$", path)
        if m:
            account = db.get_account(conn, int(m.group(1)))
            if not account:
                return None, "Akun tidak ditemukan."
            job_id = scheduler.enqueue_account(conn, int(account["id"]), force=True)
            db.audit(conn, actor, "account.enqueue", target=account["email"],
                     detail=f"job={job_id}")
            return f"Batch akun {account['email']} masuk antrian (job #{job_id}).", None

        m = re.match(r"^/accounts/(\d+)/status$", path)
        if m:
            account = db.get_account(conn, int(m.group(1)))
            if not account:
                return None, "Akun tidak ditemukan."
            if account["status"] != "SUSPENDED":
                baru = "SUSPENDED"
            elif account["last_login_at"]:
                baru = "READY"
            else:
                baru = "NEW"
            db.set_account_status(conn, int(account["id"]), baru)
            db.audit(conn, actor, "account.status", target=account["email"],
                     detail=baru)
            return f"Status {account['email']} → {baru}.", None

        m = re.match(r"^/jobs/(\d+)/retry$", path)
        if m:
            db.retry_job(conn, int(m.group(1)))
            db.audit(conn, actor, "job.retry", target=m.group(1))
            return f"Job #{m.group(1)} dikembalikan ke antrian.", None

        m = re.match(r"^/jobs/(\d+)/cancel$", path)
        if m:
            db.cancel_job(conn, int(m.group(1)))
            db.audit(conn, actor, "job.cancel", target=m.group(1))
            return f"Job #{m.group(1)} dibatalkan.", None

        if path == "/devices/sync":
            jumlah = sync_devices(conn)
            db.audit(conn, actor, "devices.sync", detail=f"{jumlah} device")
            return f"{jumlah} device disinkronkan dari devices.conf.", None

        if path == "/manual/skip":
            try:
                lead_row = int(form.get("lead_id") or 0)
            except ValueError:
                return None, "Lead tidak valid."
            db.mark_lead_skip(conn, lead_row)
            db.audit(conn, actor, "manual.skip", target=str(lead_row))
            return "Lead ditandai selesai (skip).", None

        if path == "/manual/retry-all":
            baris = db.list_leads_manual(conn)
            jumlah = 0
            for l in baris:
                db.create_job(conn, int(l["account_id"]), "BUG",
                              target_lead=l["lead_id"])
                jumlah += 1
            db.audit(conn, actor, "manual.retry_all", detail=f"{jumlah} lead")
            return f"{jumlah} lead dimasukkan ke antrean BUG.", None

        if path == "/manual/bug":
            try:
                account_id = int(form.get("account_id") or 0)
            except ValueError:
                return None, "Akun tidak valid."
            lead = form.get("lead", "").strip()
            account = db.get_account(conn, account_id)
            if not account or not lead:
                return None, "Akun/lead tidak valid."
            job_id = db.create_job(conn, account_id, "BUG", target_lead=lead)
            db.audit(conn, actor, "manual.bug", target=lead,
                     detail=f"job={job_id}")
            return (f"BUG flow {lead} masuk antrian (job #{job_id}).", None)

        if path == "/settings":
            values = {}
            for key in ("window_start", "window_end", "last_batch_time",
                        "quota_min", "quota_max", "lead_retry"):
                if key in form:
                    values[key] = form[key].strip()
            values["logout_after_batch"] = "1" if form.get("logout_after_batch") else "0"
            values["attendance_enabled"] = "1" if form.get("attendance_enabled") else "0"
            values["foto_pakai_ulang"] = "1" if form.get("foto_pakai_ulang") else "0"
            db.set_settings(conn, values)
            db.audit(conn, actor, "settings.update", detail=str(values))
            return "Pengaturan disimpan.", None

        return None, f"Aksi tidak dikenal: {path}"


# --------------------------------------------------------------------------
# devices.conf
# --------------------------------------------------------------------------
def read_devices_conf():
    """Format: <avd> <port> [stage_path]  (baris # diabaikan)."""
    result = []
    if not config.DEVICES_CONF.is_file():
        return result
    for line in config.DEVICES_CONF.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        avd, port = parts[0], parts[1]
        if not port.isdigit():
            continue
        serial = f"emulator-{port}"
        stage = parts[2] if len(parts) > 2 else str(
            config.device_stage_path(serial))
        result.append({"avd": avd, "port": int(port), "serial": serial,
                       "stage": stage})
    return result


def sync_devices(conn) -> int:
    jumlah = 0
    for item in read_devices_conf():
        db.upsert_device(conn, item["serial"], item["avd"], item["stage"])
        jumlah += 1
    return jumlah


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def serve(host: str = "127.0.0.1", port: int = 8787) -> None:
    config.ensure_dirs()
    conn = db.connect()
    db.init_db(conn)
    security.ensure_admin(conn)
    jumlah = sync_devices(conn)
    conn.close()
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.rate_limit = {}
    httpd.rate_lock = threading.Lock()
    print(f"[RMP] Dashboard: http://{host}:{port}  ({jumlah} device di devices.conf)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", default=os.environ.get("RMP_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("RMP_PORT", "8787")))
    args = p.parse_args(argv)
    serve(args.host, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

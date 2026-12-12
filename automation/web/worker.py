"""Worker per emulator.

Satu proses = satu device. Worker mengklaim satu job, memastikan akun login,
memproses 17-20 lead secara serial, lalu mengembalikan hasil ke DB.

Contoh:
    python3 -m web.worker --device emulator-5554
    python3 -m web.worker --device emulator-5554 --once
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from . import config, db, notify, secrets

LEAD_RE = re.compile(r"LEAD-\d{8}-\d+")
STAGE_RE = re.compile(r"-camera-back\s+imagefile:(.+?)(?=\s+-[a-z]|$)")


def live_stage(serial: str) -> Optional[Path]:
    """Baca -camera-back imagefile:<path> milik emulator ini (kalau jalan)."""
    try:
        out = subprocess.run(["ps", "-Ao", "command="], capture_output=True,
                             text=True).stdout
    except OSError:
        return None
    port = serial.rsplit("-", 1)[-1] if serial.startswith("emulator-") else None
    lines = [l for l in out.splitlines() if "-camera-back imagefile:" in l]
    if port:
        cocok = [l for l in lines if f"-port {port}" in l]
        if cocok:
            lines = cocok
        elif len(lines) != 1:
            # lebih dari satu emulator dan tidak ada -port yang cocok: jangan menebak
            return None
    for line in lines:
        m = STAGE_RE.search(line)
        if m:
            path = Path(m.group(1).strip().strip('"\''))
            if path.is_absolute():
                return path
    return None


def log(serial: str, message: str) -> None:
    line = f"{config.now_iso()} [{serial}] {message}"
    print(line, flush=True)
    try:
        path = config.device_log_path(serial)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def tail(text: str, limit: int = 2000) -> str:
    text = (text or "").strip()
    return text[-limit:]


def sukses_terkirim(output: str) -> bool:
    """Benar hanya kalau ada status JSON 'terkirim' atau pesan sukses eksplisit."""
    for line in (output or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if data.get("status") == "terkirim":
            return True
    return "sudah dikirim otomatis" in (output or "")


class Worker:
    def __init__(self, serial: str, automation_dir: Optional[Path] = None,
                 stage: Optional[Path] = None) -> None:
        self.serial = serial
        self.automation = Path(automation_dir or config.ROOT)
        self.conn = db.connect()
        db.init_db(self.conn)
        db.upsert_device(self.conn, serial,
                         stage_path=str(stage or config.device_stage_path(serial)))
        self.device = db.get_device_by_serial(self.conn, serial)
        self.device_id = int(self.device["id"])
        self.current_account_id = (int(self.device["current_account_id"])
                                   if self.device["current_account_id"] else None)
        self.stage = Path(stage or self.device["stage_path"]
                          or config.device_stage_path(serial))
        self.stage.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_stage()
        live = live_stage(serial)
        if live and live != self.stage:
            log(serial, f"stage kamera emulator = {live}; memakai itu "
                        f"(default {self.stage})")
            if "/data/foto/_stage/" in str(live):
                log(serial, "PERINGATAN: stage kamera global; untuk multi-device "
                            "jalankan device-launcher.sh agar tiap device punya stage.")
            self.stage = live
            db.upsert_device(self.conn, serial,
                             self.device["avd"] or "", str(live))
        self.env = self._base_env()
        self._lock = None

    # ------------------------------------------------------------------
    # infrastruktur
    # ------------------------------------------------------------------
    def _ensure_stage(self) -> None:
        if self.stage.is_file() and self.stage.stat().st_size:
            return
        kandidat = [
            self.automation / "picture" / "barcode.jpeg",
            self.automation / "picture" / "barcode-bandung-fit.png",
        ]
        for src in kandidat:
            if src.is_file():
                self.stage.write_bytes(src.read_bytes())
                return
        # fallback: JPEG abu-abu 1x1 (cukup agar emulator bisa boot)
        self.stage.write_bytes(bytes.fromhex(
            "ffd8ffe000104a46494600010100000100010000ffdb004300"
            "080606070605080707070909080a0c140d0c0b0b0c1912130f"
            "141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c3031"
            "3434341f27393d38323c2e333432ffc0000b080001000101011100"
            "ffc4001f0000010501010101010100000000000000000102030405"
            "060708090a0bffc400b5100002010303020403050504040000017d"
            "01020300041105122131410613516107227114328191a1082342b1"
            "c11552d1f02433627282090a161718191a25262728292a34353637"
            "38393a434445464748494a535455565758595a636465666768696a"
            "737475767778797a838485868788898a92939495969798999aa2a3"
            "a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2"
            "d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8"
            "f9faffda0008010100003f00d2cf20ffd9"
        ))

    def _base_env(self) -> dict:
        env = os.environ.copy()
        sdk = env.get("ANDROID_HOME") or str(Path.home() / "Library/Android/sdk")
        env["ANDROID_HOME"] = sdk
        env["ANDROID_SDK_ROOT"] = sdk
        env["ANDROID_SERIAL"] = self.serial
        env["DEVICE"] = self.serial
        env["FOTO_STAGE"] = str(self.stage)
        env["FOTO_MODE"] = config.photo_mode_for_now()
        env["PATH"] = (
            f"{sdk}/platform-tools:{self.automation / 'tools' / 'shim'}:"
            f"{env.get('PATH', '')}"
        )
        return env

    def acquire_lock(self) -> None:
        path = config.DATA_DIR / f"worker-{self.serial}.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = path.open("w")
        try:
            fcntl.flock(self._lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit(f"Worker untuk {self.serial} sudah berjalan")

    def refresh_stage(self) -> None:
        """Ikuti file kamera emulator bila berubah (mis. emulator di-restart)."""
        live = live_stage(self.serial)
        if live and live != self.stage:
            log(self.serial, f"stage kamera berubah → {live}")
            self.stage = live
            self.env["FOTO_STAGE"] = str(live)
            db.upsert_device(self.conn, self.serial,
                             self.device["avd"] or "", str(live))

    def device_online(self) -> bool:
        proc = subprocess.run(
            ["adb", "-s", self.serial, "get-state"],
            capture_output=True, text=True,
        )
        return proc.returncode == 0 and proc.stdout.strip() == "device"

    # ------------------------------------------------------------------
    # perintah
    # ------------------------------------------------------------------
    def run(self, cmd: list, timeout: int = 900,
            extra_env: Optional[dict] = None) -> tuple[int, str]:
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        log(self.serial, "jalankan: " + " ".join(cmd))
        try:
            proc = subprocess.run(
                cmd, cwd=str(self.automation), env=env, capture_output=True,
                text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "") + (exc.stderr or "")
            return 124, tail(str(out)) + f"\nTIMEOUT {timeout}s"
        out = proc.stdout or ""
        if proc.stderr:
            out = (out + "\n" + proc.stderr) if out else proc.stderr
        if out.strip():
            log(self.serial, tail(out, 800))
        return proc.returncode, out

    def py(self, script: Path, *args: str, timeout: int = 300) -> tuple[int, str]:
        return self.run([sys.executable, str(script), *args], timeout=timeout)

    def shell_script(self, script: str, *args: str,
                     timeout: int = 900, extra_env: Optional[dict] = None):
        return self.run([str(self.automation / script), *args],
                        timeout=timeout, extra_env=extra_env)

    # ------------------------------------------------------------------
    # akun
    # ------------------------------------------------------------------
    def password_for(self, email: str) -> str:
        value = secrets.get_store().get(email)
        if not value:
            raise RuntimeError(f"password akun {email} belum tersimpan")
        return value

    def login(self, account) -> tuple[bool, str]:
        email = account["email"]
        # Label bisa menyimpan username asli (mis. XLS-DTD-7351) sementara
        # kolom email dinormalisasi huruf kecil; MateLine memakai username.
        label = (account["label"] or "").strip()
        username = label if label and label.lower() == email.lower() else email
        password = self.password_for(email)

        code, out = self.py(
            self.automation / "tools" / "login.py", "status",
            "--device", self.serial, timeout=120,
        )
        try:
            status = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            status = {"logged_in": False}

        # Logout hanya kalau memang ada sesi akun LAIN. Kalau app sedang
        # logout/pra-login, jangan pm clear (itu membuang sesi baik & memicu MFA).
        if status.get("logged_in") and self.current_account_id != int(account["id"]):
            self.logout(force=True)
            status = {"logged_in": False}

        if status.get("logged_in"):
            self.current_account_id = int(account["id"])
            db.heartbeat(self.conn, self.device_id, "ONLINE", int(account["id"]))
            # XL Home hilang setelah logout; tanpa itu menu Pending Saya tidak ada.
            self.py(self.automation / "tools" / "login.py", "ensure-xl-home",
                    "--device", self.serial, timeout=180)
            return True, "sudah login"

        code, out = self.run(
            [sys.executable, str(self.automation / "tools" / "login.py"),
             "login", "--device", self.serial, "--email", username],
            timeout=180,
            extra_env={"RMP_PASSWORD": password, "RMP_EMAIL": email,
                       "RMP_ENV": db.get_setting(self.conn, "login_env",
                                                "Production (HC Singapore)")},
        )
        hasil = {}
        for line in reversed(out.strip().splitlines()):
            try:
                hasil = json.loads(line)
                break
            except ValueError:
                continue
        if hasil.get("ok"):
            db.mark_login_ok(self.conn, int(account["id"]))
            self.current_account_id = int(account["id"])
            db.heartbeat(self.conn, self.device_id, "ONLINE", int(account["id"]))
            return True, hasil.get("hasil", "login sukses")
        return False, hasil.get("hasil", tail(out, 500)) or "login gagal"

    def logout(self, force: bool = False) -> None:
        if not force and not db.get_bool(self.conn, "logout_after_batch", True):
            return
        mode = db.get_setting(self.conn, "logout_mode", "auto") or "auto"
        code, out = self.py(
            self.automation / "tools" / "login.py", "logout",
            "--device", self.serial, "--mode", mode, timeout=180,
        )
        log(self.serial, f"logout: rc={code} {tail(out, 200)}")
        ok = False
        try:
            ok = bool(json.loads(out.strip().splitlines()[-1]).get("ok"))
        except (ValueError, IndexError):
            pass
        if force and not ok:
            # Session harus benar-benar hilang sebelum akun lain dipakai.
            code, out = self.py(
                self.automation / "tools" / "login.py", "logout",
                "--device", self.serial, "--mode", "clear", timeout=180,
            )
            log(self.serial, f"logout paksa: rc={code} {tail(out, 200)}")
        self.current_account_id = None
        db.clear_device_account(self.conn, self.device_id)

    # ------------------------------------------------------------------
    # lead
    # ------------------------------------------------------------------
    def daftar_open(self) -> list[str]:
        code, out = self.shell_script("tools/ke-pending-saya.sh", self.serial,
                                      timeout=180)
        if code != 0:
            raise RuntimeError("gagal membuka Pending Saya: " + tail(out, 400))
        code, out = self.py(
            self.automation / "tools" / "ambil_koordinat.py",
            "daftar-open", self.serial, timeout=900,
        )
        if code != 0:
            raise RuntimeError("gagal membaca daftar lead: " + tail(out, 400))
        seen, hasil = set(), []
        for lead in LEAD_RE.findall(out):
            if lead not in seen:
                seen.add(lead)
                hasil.append(lead)
        return hasil

    def pilih_lead(self, semua: list[str], target: int, account_id: int,
                   day: str) -> list[str]:
        kandidat = [l for l in semua if not db.lead_done(self.conn, account_id, l, day)]
        if not kandidat:
            return []
        if int(target) <= 0:
            return list(kandidat)  # full: semua lead OPEN
        n = max(1, min(int(target), len(kandidat)))
        return random.SystemRandom().sample(kandidat, n)

    def proses_lead(self, account, job, lead: str, day: str,
                    bug: bool = False) -> bool:
        retry = max(0, db.get_int(self.conn, "lead_retry", 1))
        last = ""
        status_akhir = "FAILED"
        for percobaan in range(retry + 1):
            code, out = self.shell_script(
                "rmp/visit-foto.sh", lead, timeout=1200,
                extra_env={
                    "KIRIM": "1",
                    "FOTO_MODE": config.photo_mode_for_now(),
                    "FOTO_PAKAI_ULANG": "1" if db.get_bool(
                        self.conn, "foto_pakai_ulang", False) else "0",
                    **({"RMP_BUG_LADDER": "1"} if bug else {}),
                },
            )
            sukses = code == 0 and sukses_terkirim(out)
            if sukses:
                db.record_lead(self.conn, int(account["id"]), int(job["id"]),
                               lead, "DONE", day=day,
                               proof=tail(out, 1500))
                db.renew_lease(self.conn, int(job["id"]))
                return True
            last = tail(out, 1500)
            # kalau lead sudah punya foto + terkirim, visit-foto menganggap sukses
            if "sudah punya foto" in out and code == 0:
                db.record_lead(self.conn, int(account["id"]), int(job["id"]),
                               lead, "DONE", day=day, proof=tail(out, 1500))
                db.renew_lease(self.conn, int(job["id"]))
                return True
            # Submit timeout = status tidak diketahui. Jangan ulangi: bisa
            # menyebabkan dobel submit kalau ternyata sudah masuk.
            if "tidak terkonfirmasi" in out or "timeout" in out.lower():
                status_akhir = "UNKNOWN"
                break
            log(self.serial, f"{lead} gagal percobaan {percobaan + 1}: {tail(out, 300)}")
            time.sleep(2)
        db.record_lead(self.conn, int(account["id"]), int(job["id"]), lead,
                       status_akhir, day=day, error=last)
        db.renew_lease(self.conn, int(job["id"]))
        return False

    # ------------------------------------------------------------------
    # job
    # ------------------------------------------------------------------
    def _lead_kena_bug(self, job_id: int, lead: str) -> bool:
        """True kalau kegagalan lead terakhir karena bug form (BUG_FORM)."""
        row = self.conn.execute(
            "SELECT error FROM leads WHERE job_id=? AND lead_id=? "
            "ORDER BY id DESC LIMIT 1", (job_id, lead)).fetchone()
        return "BUG_FORM" in ((row["error"] if row else "") or "")

    def _lead_boleh_retry(self, job_id: int, lead: str) -> bool:
        """False untuk kegagalan permanen (bug app/data), supaya tidak looping."""
        row = self.conn.execute(
            "SELECT error FROM leads WHERE job_id=? AND lead_id=? "
            "ORDER BY id DESC LIMIT 1", (job_id, lead)).fetchone()
        teks = ((row["error"] if row else "") or "").lower()
        return not any(k in teks for k in (
            "field wajib", "app bug", "tidak ada foto", "tidak ditemukan"))

    def kerja_proses(self, job, account) -> None:
        day = job["day"]
        ok_login, info = self.login(account)
        if not ok_login:
            db.set_account_status(self.conn, int(account["id"]), "NEEDS_LOGIN", info)
            db.fail_job(self.conn, int(job["id"]), "login gagal: " + info)
            return

        semua = self.daftar_open()
        target = int(job["target_leads"] or 0)
        sudah = db.leads_done_for_job(self.conn, int(job["id"]))
        sisa = len(semua) if target <= 0 else max(0, target - sudah)
        if sisa == 0:
            db.finish_job(self.conn, int(job["id"]),
                          f"target {target} lead sudah selesai")
            self.logout()
            return
        dipilih = self.pilih_lead(semua, sisa, int(account["id"]), day)
        if not dipilih:
            db.finish_job(self.conn, int(job["id"]),
                          f"tidak ada lead OPEN baru dari {len(semua)} lead terlihat")
            self.logout()
            return

        log(self.serial, f"batch {account['email']}: {len(dipilih)} lead "
                         f"dari {len(semua)} OPEN")
        sukses = gagal = 0
        gagal_leads = []
        bug_leads = []
        for i, lead in enumerate(dipilih, 1):
            # Kalau admin membatalkan job, berhenti sebelum lead berikutnya.
            terkini = db.get_job(self.conn, int(job["id"]))
            if terkini is None or terkini["status"] != "RUNNING":
                log(self.serial, f"job #{job['id']} dihentikan "
                                 f"(status={terkini['status'] if terkini else 'hilang'})")
                return
            db.heartbeat(self.conn, self.device_id, "ONLINE", int(account["id"]))
            lead_ok = self.proses_lead(account, job, lead, day)
            if lead_ok:
                sukses += 1
            else:
                gagal += 1
                if self._lead_kena_bug(int(job["id"]), lead):
                    bug_leads.append(lead)
                else:
                    gagal_leads.append(lead)
            log(self.serial, f"[{i}/{len(dipilih)}] {lead} "
                             f"{'OK' if lead_ok else 'gagal'} "
                             f"(sukses={sukses} gagal={gagal})")

        # Pass kedua: lead yang gagal dicoba sekali lagi. Kegagalan permanen
        # (field wajib app bug, foto habis) tidak diulang supaya tidak looping.
        retry = 0
        if gagal_leads:
            log(self.serial, f"retry {len(gagal_leads)} lead gagal sekali")
            for lead in list(gagal_leads):
                if not self._lead_boleh_retry(int(job["id"]), lead):
                    log(self.serial, f"{lead} dilewati: gagal permanen")
                    continue
                terkini = db.get_job(self.conn, int(job["id"]))
                if terkini is None or terkini["status"] != "RUNNING":
                    return
                db.heartbeat(self.conn, self.device_id, "ONLINE",
                             int(account["id"]))
                retry += 1
                if self.proses_lead(account, job, lead, day):
                    sukses += 1
                    gagal -= 1
                    gagal_leads.remove(lead)
                    log(self.serial, f"retry {lead} OK")
                else:
                    log(self.serial, f"retry {lead} masih gagal")

        # Fase BUG: dijalankan setelah lead lain selesai (sesuai permintaan).
        bug_manual = 0
        if bug_leads:
            log(self.serial, f"fase BUG: {len(bug_leads)} lead dengan ladder")
            for lead in bug_leads:
                terkini = db.get_job(self.conn, int(job["id"]))
                if terkini is None or terkini["status"] != "RUNNING":
                    return
                db.heartbeat(self.conn, self.device_id, "ONLINE",
                             int(account["id"]))
                if self.proses_lead(account, job, lead, day, bug=True):
                    sukses += 1
                    gagal -= 1
                    log(self.serial, f"bug-flow {lead} OK")
                else:
                    bug_manual += 1
                    log(self.serial, f"bug-flow {lead} masih gagal (manual)")

        hasil = {
            "akun": account["email"],
            "target": len(dipilih),
            "sukses": sukses,
            "gagal": gagal,
            "retry": retry,
            "bug_pass": len(bug_leads),
            "bug_manual": bug_manual,
            "lead": dipilih,
        }
        if sukses == 0 and gagal > 0:
            db.fail_job(self.conn, int(job["id"]),
                        "semua lead gagal: " + json.dumps(hasil))
        else:
            db.finish_job(self.conn, int(job["id"]), json.dumps(hasil))
        self.logout()

    def kerja_verifikasi(self, job, account) -> None:
        ok, info = self.login(account)
        if ok:
            db.mark_login_ok(self.conn, int(account["id"]))
            db.finish_job(self.conn, int(job["id"]), info)
        else:
            db.set_account_status(self.conn, int(account["id"]), "ERROR", info)
            db.fail_job(self.conn, int(job["id"]), "verifikasi login: " + info,
                        retry=False)

    def kerja_absen(self, job, account) -> None:
        menit = config.minutes_now()
        awal_jam = db.get_setting(self.conn, "attendance_start", "08:00")
        akhir_jam = db.get_setting(self.conn, "attendance_end", "09:00")
        awal = config.hm_to_minutes(awal_jam)
        akhir = config.hm_to_minutes(akhir_jam)
        if not (awal <= menit <= akhir):
            db.fail_job(self.conn, int(job["id"]),
                        f"di luar jendela absensi {awal_jam}-{akhir_jam} WITA",
                        retry=False)
            return
        ok, info = self.login(account)
        if not ok:
            db.set_account_status(self.conn, int(account["id"]), "NEEDS_LOGIN",
                                  info[:300])
            db.record_attendance(self.conn, int(account["id"]), job["day"],
                                 "FAILED", error=info[:500])
            notify.kirim(f"{self.serial} absen gagal login: {account['email']}",
                         level="error")
            db.fail_job(self.conn, int(job["id"]), "login absensi gagal: " + info)
            return
        aman = re.sub(r"[^A-Za-z0-9._-]", "_", account["email"])
        state = config.DATA_DIR / "log" / f"attendance-{aman}.json"
        code, out = self.shell_script(
            "attendance/attendance.sh", timeout=600,
            extra_env={"ABSENSI_STATE": str(state), "SIMPAN": "1"},
        )
        # Bukti screenshot terbaru (attendance.sh menyimpan *-sesudah-checkin.png).
        bukti = ""
        kandidat = sorted(
            (config.DATA_DIR / "log").glob("attendance-*-sesudah-checkin.png"),
            key=lambda f: f.stat().st_mtime, reverse=True)
        if kandidat:
            bukti = str(kandidat[0].relative_to(config.DATA_DIR))
        day = job["day"]
        if code == 0:
            db.record_attendance(self.conn, int(account["id"]), day, "DONE",
                                 screenshot=bukti)
            db.finish_job(self.conn, int(job["id"]), tail(out, 800))
        else:
            db.record_attendance(self.conn, int(account["id"]), day, "FAILED",
                                 error=tail(out, 500), screenshot=bukti)
            db.fail_job(self.conn, int(job["id"]), tail(out, 800))
            notify.kirim(f"{self.serial} absen gagal: {account['email']}",
                         level="error")
        self.logout()

    def kerja_bug(self, job, account) -> None:
        """Satu lead lewat flow BUG (tangga pemulihan), lalu Kirim."""
        lead = (job["target_lead"] or "").strip()
        if not lead:
            db.fail_job(self.conn, int(job["id"]), "job BUG tanpa target_lead",
                        retry=False)
            return
        ok, info = self.login(account)
        if not ok:
            db.fail_job(self.conn, int(job["id"]), "login bug-flow gagal: " + info)
            return
        day = job["day"]
        code, out = self.shell_script(
            "rmp/visit-foto.sh", lead, timeout=1200,
            extra_env={
                "KIRIM": "1",
                "FOTO_MODE": config.photo_mode_for_now(),
                "FOTO_PAKAI_ULANG": "1" if db.get_bool(
                    self.conn, "foto_pakai_ulang", False) else "0",
                "RMP_BUG_LADDER": "1",
            },
        )
        sukses = code == 0 and (sukses_terkirim(out) or "terkirim" in out)
        if sukses:
            db.record_lead(self.conn, int(account["id"]), int(job["id"]), lead,
                           "DONE", day=day, proof=tail(out, 1500))
            db.finish_job(self.conn, int(job["id"]), tail(out, 800))
        else:
            db.record_lead(self.conn, int(account["id"]), int(job["id"]), lead,
                           "FAILED", day=day, error=tail(out, 1500))
            db.fail_job(self.conn, int(job["id"]), tail(out, 800), retry=False)

    def proses_job(self, job) -> None:
        account = db.get_account(self.conn, int(job["account_id"]))
        if account is None:
            db.fail_job(self.conn, int(job["id"]), "akun hilang", retry=False)
            return
        if account["status"] == "SUSPENDED":
            db.cancel_job(self.conn, int(job["id"]),
                          "akun dinonaktifkan sebelum job jalan")
            return
        log(self.serial, f"job #{job['id']} {job['type']} akun {account['email']}")
        tipe = job["type"]
        try:
            if tipe == "PROSES":
                self.kerja_proses(job, account)
            elif tipe == "VERIFY_LOGIN":
                self.kerja_verifikasi(job, account)
            elif tipe == "ABSEN":
                self.kerja_absen(job, account)
            elif tipe == "BUG":
                self.kerja_bug(job, account)
            else:
                db.fail_job(self.conn, int(job["id"]), f"tipe tidak dikenal: {tipe}",
                            retry=False)
        except Exception as exc:  # jangan biarkan worker mati
            log(self.serial, f"job #{job['id']} error: {exc}")
            db.fail_job(self.conn, int(job["id"]), f"{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------
    # loop
    # ------------------------------------------------------------------
    def tick(self) -> bool:
        """Kerjakan satu job. Return True bila ada job yang diproses."""
        db.reset_expired_jobs(self.conn)
        if not self.device_online():
            db.set_device_status(self.conn, self.device_id, "OFFLINE")
            log(self.serial, "device offline")
            return False
        self.refresh_stage()
        db.heartbeat(self.conn, self.device_id, "ONLINE")
        job = db.claim_job(self.conn, self.device_id)
        if job is None:
            return False
        akhir = config.hm_to_minutes(
            db.get_setting(self.conn, "window_end", "22:00"), 22 * 60)
        if job["type"] == "PROSES" and config.minutes_now() > akhir:
            db.cancel_job(self.conn, int(job["id"]),
                          "lewat jendela operasi; akan dibuat ulang besok")
            db.audit(self.conn, "worker", "job.lewat_jendela",
                     target=str(job["id"]), detail=self.serial)
            db.heartbeat(self.conn, self.device_id, "ONLINE")
            return True
        try:
            self.proses_job(job)
        finally:
            db.set_device_status(self.conn, self.device_id, "ONLINE")
            db.heartbeat(self.conn, self.device_id, "ONLINE")
        try:
            akhir = db.get_job(self.conn, int(job["id"]))
            if akhir is not None and akhir["status"] in ("DONE", "FAILED"):
                notify.kirim(notify.ringkas_job(self.serial, akhir,
                                                akhir["status"]),
                             level="info" if akhir["status"] == "DONE" else "error")
        except Exception:
            pass
        return True

    def loop(self, poll: float = 10.0) -> None:
        self.acquire_lock()
        log(self.serial, f"worker mulai; stage={self.stage}")
        while True:
            try:
                dikerjakan = self.tick()
            except Exception as exc:
                log(self.serial, f"tick error: {exc}")
                dikerjakan = False
            if not dikerjakan:
                time.sleep(poll)

    def once(self) -> int:
        self.acquire_lock()
        return 0 if self.tick() else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--device", required=True, help="serial, mis. emulator-5554")
    p.add_argument("--stage", default=None)
    p.add_argument("--poll", type=float, default=10.0)
    p.add_argument("--once", action="store_true")
    p.add_argument("--automation-dir", default=None)
    args = p.parse_args(argv)

    w = Worker(args.device, automation_dir=args.automation_dir, stage=args.stage)
    if args.once:
        return w.once()
    w.loop(args.poll)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Rotasi akun: satu device mengerjakan akun 1, logout, lalu akun 2.

Dua hal yang diuji:
  * ABSEN 08:00-09:00 WITA: job dibuat untuk semua akun READY dan diklaim
    bergantian oleh satu device.
  * PROSES (RMP) mulai 11:00 WITA: kuota acak 17..quota_max, di sini 1 lead
    per akun supaya rotasinya kelihatan.
"""
from __future__ import annotations

import datetime
import unittest

from web import config, db, scheduler
from web.tests.base import TmpEnv


def wita(hour: int, minute: int = 0) -> datetime.datetime:
    return datetime.datetime(2026, 12, 10, hour, minute, tzinfo=config.WITA)


class RotasiAkunTest(TmpEnv):
    def setUp(self):
        super().setUp()
        self.a1 = db.create_account(self.conn, "User 1", "u1@example.com", "", 1, 1)
        self.a2 = db.create_account(self.conn, "User 2", "u2@example.com", "", 1, 1)
        for aid in (self.a1, self.a2):
            db.set_account_status(self.conn, aid, "READY")
        db.upsert_device(self.conn, "emulator-5554", "pixel8_api35", "/tmp/stage.jpg")
        self.dev = int(db.get_device_by_serial(self.conn, "emulator-5554")["id"])
        # Hari yang sama dengan now=wita(...) di test, tidak bergantung jam asli.
        self.day = wita(11, 5).date().isoformat()

    def _klaim(self):
        job = db.claim_job(self.conn, self.dev, day=self.day)
        if job is None:
            return None
        return db.get_account(self.conn, int(job["account_id"]))

    def test_absen_rotasi_antar_akun(self):
        db.set_settings(self.conn, {"attendance_enabled": "1",
                                    "attendance_start": "08:00",
                                    "attendance_end": "09:00"})
        hasil = scheduler.ensure_daily_jobs(self.conn, now=wita(8, 15))
        self.assertEqual(hasil["ABSEN"], 2)
        self.assertEqual(hasil["PROSES"], 0)

        urutan = []
        while True:
            akun = self._klaim()
            if akun is None:
                break
            urutan.append(akun["email"])
            self.conn.execute("UPDATE jobs SET status='DONE' WHERE status='RUNNING'")
            db.clear_device_account(self.conn, self.dev)
        self.assertEqual(urutan, ["u1@example.com", "u2@example.com"])

    def test_rmp_satu_lead_dan_rotasi(self):
        hasil = scheduler.ensure_daily_jobs(self.conn, now=wita(11, 5))
        self.assertEqual(hasil["PROSES"], 2)

        jobs = {j["account_id"]: j for j in db.list_jobs(self.conn)}
        for aid in (self.a1, self.a2):
            self.assertEqual(jobs[aid]["target_leads"], 1)

        urutan = []
        for _ in range(2):
            akun = self._klaim()
            self.assertIsNotNone(akun)
            urutan.append(akun["email"])
            # Selesai satu akun: logout lalu device siap akun berikutnya.
            self.conn.execute("UPDATE jobs SET status='DONE' WHERE status='RUNNING'")
            db.clear_device_account(self.conn, self.dev)
        self.assertEqual(urutan, ["u1@example.com", "u2@example.com"])

    def test_jam_11_wita_baru_membuat_batch(self):
        self.assertEqual(
            scheduler.ensure_daily_jobs(self.conn, now=wita(10, 59))["PROSES"], 0)
        self.assertEqual(
            scheduler.ensure_daily_jobs(self.conn, now=wita(11, 0))["PROSES"], 2)


if __name__ == "__main__":
    unittest.main()

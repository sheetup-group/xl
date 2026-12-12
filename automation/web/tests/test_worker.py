from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from web import config, db
from web.tests.base import TmpEnv
from web.worker import LEAD_RE, Worker, live_stage, sukses_terkirim


class WorkerTest(TmpEnv):
    def test_live_stage_memilih_port_yang_benar(self):
        fake = (
            "qemu-system-aarch64 -avd a -port 5554 "
            "-camera-back imagefile:/tmp/a.jpg -no-snapshot-load\n"
            "qemu-system-aarch64 -avd b -port 5556 "
            "-camera-back imagefile:/tmp/b.jpg -no-snapshot-load\n"
        )
        with mock.patch("web.worker.subprocess.run",
                        return_value=SimpleNamespace(stdout=fake)):
            self.assertEqual(live_stage("emulator-5556"), Path("/tmp/b.jpg"))
            self.assertEqual(live_stage("emulator-5554"), Path("/tmp/a.jpg"))
            self.assertIsNone(live_stage("emulator-5558"))

    def test_sukses_terkirim(self):
        self.assertTrue(sukses_terkirim('{"status": "terkirim", "lead_id": "x"}'))
        self.assertTrue(sukses_terkirim("Selesai: LEAD sudah dikirim otomatis."))
        self.assertFalse(sukses_terkirim('{"status": "tidak terkonfirmasi"}'))
        self.assertFalse(sukses_terkirim("Lead tidak terkirim"))

    def test_lead_regex(self):
        teks = "LEAD-20261208-166339 dan LEAD-20261208-166339\nLEAD-20261208-92153"
        self.assertEqual(LEAD_RE.findall(teks),
                         ["LEAD-20261208-166339", "LEAD-20261208-166339",
                          "LEAD-20261208-92153"])

    def test_pilih_lead_menghormati_batas_dan_yang_sudah_done(self):
        aid = db.create_account(self.conn, "A", "a@example.com", "", 17, 20)
        job = db.create_job(self.conn, aid, "PROSES", target_leads=3)
        day = config.today()
        semua = [f"LEAD-20261208-{i}" for i in range(1, 11)]
        db.record_lead(self.conn, aid, job, semua[0], "DONE", day=day)

        w = Worker("emulator-5554")
        hasil = w.pilih_lead(semua, 3, aid, day)
        self.assertEqual(len(hasil), 3)
        self.assertNotIn(semua[0], hasil)
        self.assertEqual(len(set(hasil)), 3)
        w.conn.close()

    def test_lead_gagal_diulang_sekali_di_pass_kedua(self):
        aid = db.create_account(self.conn, "A", "a@example.com", "", 1, 1)
        db.set_account_status(self.conn, aid, "READY")
        job = db.create_job(self.conn, aid, "PROSES", target_leads=2)
        self.conn.execute("UPDATE jobs SET status='RUNNING' WHERE id=?", (job,))
        akun = db.get_account(self.conn, aid)

        w = Worker("emulator-5554")
        with mock.patch.object(w, "login", return_value=(True, "sudah login")), \
             mock.patch.object(w, "daftar_open",
                               return_value=["LEAD-A", "LEAD-B"]), \
             mock.patch.object(w, "pilih_lead",
                               return_value=["LEAD-A", "LEAD-B"]), \
             mock.patch.object(w, "proses_lead",
                               side_effect=[False, True, True]) as m_proses, \
             mock.patch.object(w, "logout"):
            w.kerja_proses(db.get_job(self.conn, job), akun)

        self.assertEqual(m_proses.call_count, 3)  # 2 lead + 1 retry
        hasil = db.get_job(self.conn, job)
        self.assertEqual(hasil["status"], "DONE")
        self.assertIn('"sukses": 2', hasil["result"])
        self.assertIn('"retry": 1', hasil["result"])
        w.conn.close()

    def test_bug_form_dijalankan_setelah_lead_lain(self):
        aid = db.create_account(self.conn, "A", "a@example.com", "", 1, 1)
        db.set_account_status(self.conn, aid, "READY")
        job = db.create_job(self.conn, aid, "PROSES", target_leads=1)
        self.conn.execute("UPDATE jobs SET status='RUNNING' WHERE id=?", (job,))
        # Baris lead lama menandai bug form untuk lead ini.
        db.record_lead(self.conn, aid, job, "LEAD-A", "FAILED",
                       error="BUG_FORM: field wajib 'apakah pernah berlangganan'")
        akun = db.get_account(self.conn, aid)

        w = Worker("emulator-5554")
        with mock.patch.object(w, "login", return_value=(True, "sudah login")), \
             mock.patch.object(w, "daftar_open", return_value=["LEAD-A"]), \
             mock.patch.object(w, "pilih_lead", return_value=["LEAD-A"]), \
             mock.patch.object(w, "proses_lead",
                               side_effect=[False, True]) as m_proses, \
             mock.patch.object(w, "logout"):
            w.kerja_proses(db.get_job(self.conn, job), akun)

        self.assertEqual(m_proses.call_count, 2)
        self.assertTrue(m_proses.call_args.kwargs.get("bug") is True)
        hasil = db.get_job(self.conn, job)
        self.assertIn('"bug_pass": 1', hasil["result"])
        self.assertIn('"sukses": 1', hasil["result"])
        w.conn.close()

    def test_gagal_permanen_tidak_diulang(self):
        aid = db.create_account(self.conn, "A", "a@example.com", "", 1, 1)
        db.set_account_status(self.conn, aid, "READY")
        job = db.create_job(self.conn, aid, "PROSES", target_leads=1)
        self.conn.execute("UPDATE jobs SET status='RUNNING' WHERE id=?", (job,))
        db.record_lead(self.conn, aid, job, "LEAD-A", "FAILED",
                       error="field wajib 'apakah pernah berlangganan' (app bug)")
        akun = db.get_account(self.conn, aid)

        w = Worker("emulator-5554")
        with mock.patch.object(w, "login", return_value=(True, "sudah login")), \
             mock.patch.object(w, "daftar_open", return_value=["LEAD-A"]), \
             mock.patch.object(w, "pilih_lead", return_value=["LEAD-A"]), \
             mock.patch.object(w, "proses_lead", return_value=False) as m_proses, \
             mock.patch.object(w, "logout"):
            w.kerja_proses(db.get_job(self.conn, job), akun)

        self.assertEqual(m_proses.call_count, 1)  # tidak di-retry
        w.conn.close()

    def test_pilih_lead_target_full_mengambil_semua(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        day = config.today()
        semua = [f"LEAD-20261208-{i}" for i in range(1, 6)]
        w = Worker("emulator-5554")
        hasil = w.pilih_lead(semua, -1, aid, day)
        self.assertEqual(sorted(hasil), sorted(semua))
        w.conn.close()

    def test_random_target_full_saat_quota_max_nol(self):
        aid = db.create_account(self.conn, "A", "a@example.com", "", 17, 0)
        akun = db.get_account(self.conn, aid)
        self.assertEqual(db.random_target(self.conn, akun), -1)

    def test_pilih_lead_lebih_sedikit_dari_target(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        day = config.today()
        w = Worker("emulator-5554")
        hasil = w.pilih_lead(["LEAD-20261208-1", "LEAD-20261208-2"], 17, aid, day)
        self.assertEqual(len(hasil), 2)
        w.conn.close()

    def test_tick_menghormati_sisa_target(self):
        aid = db.create_account(self.conn, "A", "a@example.com", "", 17, 20)
        db.set_account_status(self.conn, aid, "READY")
        db.upsert_device(self.conn, "emulator-5554", "avd")
        day = config.today()
        job = db.create_job(self.conn, aid, "PROSES", day=day, target_leads=3)
        db.record_lead(self.conn, aid, job, "LEAD-20261208-1", "DONE", day=day)

        w = Worker("emulator-5554")
        w.device_online = lambda: True
        w.login = lambda account: (True, "ok")
        w.logout = lambda force=False: None
        w.daftar_open = lambda: [f"LEAD-20261208-{i}" for i in range(1, 6)]
        diproses = []

        def fake_proses(account, job_row, lead, day_):
            diproses.append(lead)
            db.record_lead(self.conn, int(account["id"]), int(job_row["id"]),
                           lead, "DONE", day=day_)
            return True

        w.proses_lead = fake_proses
        self.assertTrue(w.tick())
        self.assertEqual(len(diproses), 2)  # target 3 - sudah 1
        self.assertEqual(db.get_job(self.conn, job)["status"], "DONE")
        self.assertEqual(db.leads_done_for_job(self.conn, job), 3)
        w.conn.close()

    def test_tick_login_gagal_menandai_akun(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        db.set_account_status(self.conn, aid, "READY")
        db.upsert_device(self.conn, "emulator-5554", "avd")
        job = db.create_job(self.conn, aid, "PROSES", target_leads=3)

        w = Worker("emulator-5554")
        w.device_online = lambda: True
        w.login = lambda account: (False, "password salah")
        w.logout = lambda force=False: None
        self.assertTrue(w.tick())
        self.assertEqual(db.get_account(self.conn, aid)["status"], "NEEDS_LOGIN")
        self.assertEqual(db.get_job(self.conn, job)["status"], "PENDING")
        w.conn.close()


    def test_kerja_bug_menjalankan_visit_foto_dengan_ladder(self):
        aid = db.create_account(self.conn, "A", "a@example.com", "", 1, 1)
        db.set_account_status(self.conn, aid, "READY")
        job = db.create_job(self.conn, aid, "BUG", target_lead="LEAD-X")
        self.conn.execute("UPDATE jobs SET status='RUNNING' WHERE id=?", (job,))
        akun = db.get_account(self.conn, aid)

        w = Worker("emulator-5554")
        with mock.patch.object(w, "login", return_value=(True, "sudah login")), \
             mock.patch.object(w, "shell_script",
                               return_value=(0, '{"status": "terkirim"}')) as m_sh:
            w.kerja_bug(db.get_job(self.conn, job), akun)

        extra = m_sh.call_args.kwargs["extra_env"]
        self.assertEqual(extra.get("RMP_BUG_LADDER"), "1")
        self.assertEqual(db.get_job(self.conn, job)["status"], "DONE")
        w.conn.close()


if __name__ == "__main__":
    unittest.main()

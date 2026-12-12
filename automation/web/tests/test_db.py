from __future__ import annotations

import sqlite3
import unittest

from web import config, db
from web.tests.base import TmpEnv


class DbTest(TmpEnv):
    def test_account_and_job_dedupe(self):
        aid = db.create_account(self.conn, "Sales A", "a@example.com",
                                "Bandung", 17, 20)
        self.assertGreater(aid, 0)
        with self.assertRaises(sqlite3.IntegrityError):
            db.create_account(self.conn, "Sales A2", "a@example.com")

        j1 = db.create_job(self.conn, aid, "PROSES", target_leads=17)
        j2 = db.create_job(self.conn, aid, "PROSES", target_leads=18)
        self.assertEqual(j1, j2)
        self.assertEqual(db.pending_count(self.conn), 1)

    def test_claim_only_one_device_and_reset_lease(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        db.set_account_status(self.conn, aid, "READY")
        db.upsert_device(self.conn, "emulator-5554", "avd")
        db.upsert_device(self.conn, "emulator-5556", "avd")
        dev1 = db.get_device_by_serial(self.conn, "emulator-5554")
        dev2 = db.get_device_by_serial(self.conn, "emulator-5556")
        db.create_job(self.conn, aid, "PROSES", target_leads=17)

        job = db.claim_job(self.conn, int(dev1["id"]))
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "RUNNING")
        self.assertIsNone(db.claim_job(self.conn, int(dev2["id"])))

        # lease habis → kembali PENDING
        self.conn.execute("UPDATE jobs SET lease_until='2000-01-01T00:00:00+07:00'")
        self.assertEqual(db.reset_expired_jobs(self.conn), 1)
        row = db.get_job(self.conn, int(job["id"]))
        self.assertEqual(row["status"], "PENDING")

    def test_claim_skips_unready_account(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        db.upsert_device(self.conn, "emulator-5554", "avd")
        dev = db.get_device_by_serial(self.conn, "emulator-5554")
        db.create_job(self.conn, aid, "PROSES", target_leads=17)
        self.assertIsNone(db.claim_job(self.conn, int(dev["id"])))

    def test_verifikasi_login_allowed_for_new_account(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        db.upsert_device(self.conn, "emulator-5554", "avd")
        dev = db.get_device_by_serial(self.conn, "emulator-5554")
        db.create_job(self.conn, aid, "VERIFY_LOGIN")
        self.assertIsNotNone(db.claim_job(self.conn, int(dev["id"])))

    def test_lead_idempotent(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        job = db.create_job(self.conn, aid, "PROSES", target_leads=2)
        day = config.today()
        self.assertFalse(db.lead_done(self.conn, aid, "LEAD-20261208-1", day))
        db.record_lead(self.conn, aid, job, "LEAD-20261208-1", "DONE", day=day)
        self.assertTrue(db.lead_done(self.conn, aid, "LEAD-20261208-1", day))
        db.record_lead(self.conn, aid, job, "LEAD-20261208-1", "DONE", day=day)
        rows = db.list_leads(self.conn, day=day)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["attempts"], 2)

    def test_random_target_range(self):
        aid = db.create_account(self.conn, "A", "a@example.com", "", 17, 20)
        account = db.get_account(self.conn, aid)
        for _ in range(50):
            self.assertIn(db.random_target(self.conn, account), range(17, 21))

    def test_fail_job_retries_then_fails(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        job = db.create_job(self.conn, aid, "PROSES", target_leads=1,
                            max_attempts=2)
        self.conn.execute("UPDATE jobs SET status='RUNNING' WHERE id=?", (job,))
        self.assertEqual(db.fail_job(self.conn, job, "x"), "PENDING")
        self.conn.execute("UPDATE jobs SET status='RUNNING', attempts=2 WHERE id=?",
                          (job,))
        self.assertEqual(db.fail_job(self.conn, job, "x"), "FAILED")
        row = db.get_job(self.conn, job)
        self.assertEqual(row["status"], "FAILED")


    def test_job_bug_dedupe_per_lead(self):
        aid = db.create_account(self.conn, "A", "a@example.com")
        j1 = db.create_job(self.conn, aid, "BUG", target_lead="LEAD-X")
        j2 = db.create_job(self.conn, aid, "BUG", target_lead="LEAD-X")
        j3 = db.create_job(self.conn, aid, "BUG", target_lead="LEAD-Y")
        self.assertEqual(j1, j2)
        self.assertNotEqual(j1, j3)


if __name__ == "__main__":
    unittest.main()

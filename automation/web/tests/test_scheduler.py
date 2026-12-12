from __future__ import annotations

import datetime
import unittest

from web import config, db, scheduler
from web.tests.base import TmpEnv


def wib(hour: int, minute: int = 0) -> datetime.datetime:
    return datetime.datetime(2026, 12, 8, hour, minute, tzinfo=config.WITA)


class SchedulerTest(TmpEnv):
    def setUp(self):
        super().setUp()
        self.aid = db.create_account(self.conn, "A", "a@example.com", "", 17, 20)
        db.set_account_status(self.conn, self.aid, "READY")

    def test_creates_one_batch_in_window(self):
        hasil = scheduler.ensure_daily_jobs(self.conn, now=wib(11, 30))
        self.assertEqual(hasil["PROSES"], 1)
        job = db.list_jobs(self.conn)[0]
        self.assertIn(job["target_leads"], range(17, 21))
        # idempotent
        hasil2 = scheduler.ensure_daily_jobs(self.conn, now=wib(12, 0))
        self.assertEqual(hasil2["PROSES"], 0)
        self.assertEqual(len(db.list_jobs(self.conn)), 1)

    def test_outside_window_no_batch(self):
        self.assertEqual(
            scheduler.ensure_daily_jobs(self.conn, now=wib(10, 0))["PROSES"], 0)
        self.assertEqual(
            scheduler.ensure_daily_jobs(self.conn, now=wib(21, 30))["PROSES"], 0)

    def test_unready_account_skipped(self):
        db.set_account_status(self.conn, self.aid, "NEW")
        self.assertEqual(
            scheduler.ensure_daily_jobs(self.conn, now=wib(12, 0))["PROSES"], 0)

    def test_stale_pending_cancelled(self):
        yesterday = (wib(12, 0).date() -
                     datetime.timedelta(days=1)).isoformat()
        job = db.create_job(self.conn, self.aid, "PROSES", day=yesterday,
                            target_leads=17)
        scheduler.ensure_daily_jobs(self.conn, now=wib(12, 0))
        self.assertEqual(db.get_job(self.conn, job)["status"], "CANCELLED")

    def test_attendance_only_in_window(self):
        db.set_settings(self.conn, {"attendance_enabled": "1"})
        self.assertEqual(
            scheduler.ensure_daily_jobs(self.conn, now=wib(8, 15))["ABSEN"], 1)
        self.assertEqual(
            scheduler.ensure_daily_jobs(self.conn, now=wib(9, 30))["ABSEN"], 0)

    def test_enqueue_account_manual(self):
        job = scheduler.enqueue_account(self.conn, self.aid)
        self.assertIsNotNone(job)
        # dedupe: enqueue lagi mengembalikan job yang sama
        self.assertEqual(scheduler.enqueue_account(self.conn, self.aid), job)
        # force mengulang job yang sama, bukan membuat baris baru
        self.conn.execute("UPDATE jobs SET status='DONE' WHERE id=?", (job,))
        lagi = scheduler.enqueue_account(self.conn, self.aid, force=True)
        self.assertEqual(lagi, job)
        self.assertEqual(db.get_job(self.conn, job)["status"], "PENDING")


if __name__ == "__main__":
    unittest.main()

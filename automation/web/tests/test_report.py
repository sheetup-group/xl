from __future__ import annotations

import unittest

from web import server, views


class ReportTest(unittest.TestCase):
    def test_csv_laporan_absensi_dan_lead(self):
        att = [{"day": "2026-12-10", "account_label": "XLS-DTD-7351",
                "status": "DONE", "checked_at": "2026-12-10T07:56:00+08:00"}]
        ringkas = [{"day": "2026-12-10", "account_label": "XLS-DTD-7351",
                    "total": 8, "done": 8, "failed": 0}]
        isi = server._csv_laporan(att, ringkas).decode()
        self.assertIn("jenis,tanggal,akun,status,detail", isi)
        self.assertIn("absensi,2026-12-10,XLS-DTD-7351,DONE", isi)
        self.assertIn("lead,2026-12-10,XLS-DTD-7351", isi)
        self.assertIn("done=8", isi)

    def test_halaman_laporan_menampilkan_tombol_csv(self):
        html = views.report_page([], [], "2026-12-04", "2026-12-10",
                                 csrf="tok")
        self.assertIn("/laporan.csv", html)
        self.assertIn("Unduh CSV", html)

    def test_halaman_manual_punya_skip_dan_retry_semua(self):
        row = {"id": 9, "day": "2026-12-10", "account_label": "A",
               "lead_id": "LEAD-X", "status": "FAILED", "error": "BUG_FORM",
               "account_id": 1}
        html = views.manual_page([row], csrf="tok")
        self.assertIn("/manual/skip", html)
        self.assertIn("/manual/retry-all", html)


if __name__ == "__main__":
    unittest.main()

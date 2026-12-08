#!/usr/bin/env python3
"""Unit tests for gps.py trigger, KML parsing, OPEN-only guard, and scrape fallback."""
import os
import sys
import tempfile
import unittest
from unittest import mock

import gps

AUTOMATION_TOOLS = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "automation", "tools")
)
if AUTOMATION_TOOLS not in sys.path:
    sys.path.insert(0, AUTOMATION_TOOLS)
import ambil_koordinat  # noqa: E402


def write_kml(folder, lead_id, lon, lat):
    path = os.path.join(folder, f"{lead_id}.kml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<kml xmlns="http://www.opengis.net/kml/2.2">\n'
            "  <Document>\n"
            f"    <Placemark><name>{lead_id}</name>"
            f"<Point><coordinates>{lon},{lat},0</coordinates></Point></Placemark>\n"
            "  </Document>\n"
            "</kml>\n"
        )
    return path


class TestGpsTrigger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.auto_dir = os.path.join(self.tmp.name, "automation")
        self.peta_dir = os.path.join(self.auto_dir, "data", "peta")
        self.state_dir = os.path.join(self.tmp.name, "state")
        os.makedirs(self.peta_dir, exist_ok=True)
        os.makedirs(self.state_dir, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_baca_kml_single_and_multi(self):
        p1 = write_kml(self.peta_dir, "LEAD-20261202-101466", 115.188752, -8.693291597)
        self.assertEqual(gps.baca_kml(p1), (115.188752, -8.693291597))

        multi = os.path.join(self.peta_dir, "SEMUA-LEAD.kml")
        with open(multi, "w", encoding="utf-8") as f:
            f.write(
                "<kml><Document>"
                "<Placemark><Point><coordinates>115.1,-8.6,0</coordinates></Point></Placemark>"
                "<Placemark><Point><coordinates>115.2,-8.7,0</coordinates></Point></Placemark>"
                "</Document></kml>"
            )
        self.assertIsNone(gps.baca_kml(multi))

    def test_trigger_skips_non_open_status(self):
        write_kml(self.peta_dir, "LEAD-20261202-101466", 115.188752, -8.693291597)
        with mock.patch.object(gps, "kirim_fix") as m_fix, \
             mock.patch.object(gps, "jalankan_ambil_koordinat") as m_scrape:
            rc = gps.proses_trigger(
                "LEAD-20261202-101466",
                dev="emulator-5554",
                automation_dir=self.auto_dir,
                peta_dir=self.peta_dir,
                status="VISITED",
                tunggu=0,
                tahan=0,
                state_dir=self.state_dir,
            )
        self.assertEqual(rc, gps.EXIT_NOT_OPEN)
        m_fix.assert_not_called()
        m_scrape.assert_not_called()

    def test_trigger_existing_kml_sets_gps_without_scraping(self):
        write_kml(self.peta_dir, "LEAD-20261202-101466", 115.188752, -8.693291597)
        with mock.patch.object(gps, "kirim_fix", return_value="OK") as m_fix, \
             mock.patch.object(gps, "jalankan_ambil_koordinat") as m_scrape:
            rc = gps.proses_trigger(
                "LEAD-20261202-101466",
                dev="emulator-5554",
                automation_dir=self.auto_dir,
                peta_dir=self.peta_dir,
                status="OPEN",
                tunggu=0,
                tahan=0,
                state_dir=self.state_dir,
            )
        self.assertEqual(rc, gps.EXIT_OK)
        m_scrape.assert_not_called()
        m_fix.assert_called_once_with("emulator-5554", 115.188752, -8.693291597, ulang=1)

    def test_trigger_missing_kml_runs_run_sh_and_returns_reopen(self):
        lead = "LEAD-20261202-999999"

        def fake_scrape(lead_id, dev, automation_dir):
            self.assertEqual(lead_id, lead)
            self.assertEqual(dev, "emulator-5554")
            write_kml(self.peta_dir, lead, 115.2001, -8.7002)
            return 0

        with mock.patch.object(gps, "jalankan_ambil_koordinat", side_effect=fake_scrape) as m_scrape, \
             mock.patch.object(gps, "kirim_fix", return_value="OK") as m_fix, \
             mock.patch.object(gps, "start_tahan_background", return_value=43210) as m_tahan:
            rc = gps.proses_trigger(
                lead,
                dev="emulator-5554",
                automation_dir=self.auto_dir,
                peta_dir=self.peta_dir,
                status="OPEN",
                tunggu=0,
                tahan=120,
                state_dir=self.state_dir,
            )
        self.assertEqual(rc, gps.EXIT_REOPEN_REQUIRED)
        m_scrape.assert_called_once_with(lead, "emulator-5554", self.auto_dir)
        m_fix.assert_called_once_with("emulator-5554", 115.2001, -8.7002, ulang=1)
        m_tahan.assert_called_once_with("emulator-5554", 115.2001, -8.7002, 120, state_dir=self.state_dir)

    def test_trigger_missing_kml_scrape_failure_returns_err(self):
        lead = "LEAD-20261202-888888"
        with mock.patch.object(gps, "jalankan_ambil_koordinat", return_value=1), \
             mock.patch.object(gps, "kirim_fix") as m_fix:
            rc = gps.proses_trigger(
                lead,
                dev="emulator-5554",
                automation_dir=self.auto_dir,
                peta_dir=self.peta_dir,
                status="OPEN",
                tunggu=0,
                tahan=0,
                state_dir=self.state_dir,
            )
        self.assertEqual(rc, gps.EXIT_ERR)
        m_fix.assert_not_called()

    def test_stop_tahan_cleans_pid_file(self):
        pid_path = gps._pid_file("emulator-5554", self.state_dir)
        with open(pid_path, "w", encoding="utf-8") as f:
            f.write("99999999")
        stopped = gps.stop_tahan("emulator-5554", state_dir=self.state_dir)
        self.assertEqual(stopped, 0)
        self.assertFalse(os.path.exists(pid_path))

    def test_cli_trigger_visited_returns_exit_not_open(self):
        rc = gps.main([
            "gps.py",
            "trigger",
            "LEAD-20261202-101466",
            "--device",
            "emulator-5554",
            "--status",
            "VISITED",
            "--automation-dir",
            self.auto_dir,
        ])
        self.assertEqual(rc, gps.EXIT_NOT_OPEN)

    def test_ambil_koordinat_buka_lead_hanya_open(self):
        card_visited = [
            {"text": "LEAD-20261202-101466", "x": 40, "y": 400, "w": 360, "h": 40},
            {"text": "VISITED", "x": 850, "y": 402, "w": 120, "h": 36},
        ]
        with mock.patch.object(ambil_koordinat, "ocr_screen", return_value=card_visited), \
             mock.patch.object(ambil_koordinat, "adb") as m_adb:
            with self.assertRaises(SystemExit) as ctx:
                ambil_koordinat.buka_lead("emulator-5554", "LEAD-20261202-101466", hanya_open=True)
        self.assertEqual(ctx.exception.code, 2)
        m_adb.assert_not_called()

        card_open = [
            {"text": "LEAD-20261202-101466", "x": 40, "y": 400, "w": 360, "h": 40},
            {"text": "OPEN", "x": 850, "y": 402, "w": 100, "h": 36},
        ]
        detail_open = [
            {"text": "Visit To Customer", "x": 40, "y": 100, "w": 300, "h": 40},
            {"text": "LEAD-20261202-101466", "x": 40, "y": 200, "w": 360, "h": 40},
        ]
        with mock.patch.object(ambil_koordinat, "ocr_screen", side_effect=[card_open, detail_open]), \
             mock.patch.object(ambil_koordinat, "adb"), \
             mock.patch.object(ambil_koordinat.subprocess, "run"):
            status = ambil_koordinat.buka_lead("emulator-5554", "LEAD-20261202-101466", hanya_open=True)
        self.assertEqual(status, "OPEN")


if __name__ == "__main__":
    unittest.main()

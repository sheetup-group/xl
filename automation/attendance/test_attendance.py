#!/usr/bin/env python3
"""Unit tests untuk attendance/attendance.py (koordinat, fallback set lokasi, dan stage barcode)."""
import datetime
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

FLOW_DIR = Path(__file__).resolve().parent
if str(FLOW_DIR) not in sys.path:
    sys.path.insert(0, str(FLOW_DIR))

import attendance  # noqa: E402


class TestAttendance(unittest.TestCase):
    def test_koordinat_sesuai(self):
        self.assertTrue(attendance.koordinat_sesuai(attendance.TARGET_LAT, attendance.TARGET_LON))
        self.assertTrue(attendance.koordinat_sesuai(attendance.TARGET_LAT - 0.00002, attendance.TARGET_LON + 0.00002))
        self.assertFalse(attendance.koordinat_sesuai(-8.693291, 115.188752))
        self.assertFalse(attendance.koordinat_sesuai(None, attendance.TARGET_LON))

    def test_ensure_location_already_matched_skips_fix(self):
        with mock.patch.object(attendance.gps, "baca_sekarang", return_value=("gps", attendance.TARGET_LAT, attendance.TARGET_LON)), \
             mock.patch.object(attendance.gps, "kirim_fix") as m_fix, \
             mock.patch.object(attendance.gps, "hentikan_mock") as m_mock, \
             mock.patch.object(attendance.gps, "start_tahan_background", return_value=12345) as m_tahan:
            res = attendance.ensure_location("emulator-5554")

        self.assertEqual(res["status"], "matched")
        self.assertEqual(res["tahan_pid"], 12345)
        m_fix.assert_not_called()
        m_mock.assert_not_called()
        m_tahan.assert_called_once_with("emulator-5554", attendance.TARGET_LON, attendance.TARGET_LAT, 150.0)

    def test_ensure_location_mismatch_sets_target_coordinates(self):
        with mock.patch.object(attendance.gps, "baca_sekarang", return_value=("fused", -8.693291, 115.188752)), \
             mock.patch.object(attendance.gps, "stop_tahan") as m_stop, \
             mock.patch.object(attendance.gps, "hentikan_mock") as m_mock, \
             mock.patch.object(attendance.gps, "kirim_fix", return_value="OK") as m_fix, \
             mock.patch.object(attendance.gps, "tunggu_lokasi", return_value=1.2) as m_wait, \
             mock.patch.object(attendance.gps, "start_tahan_background", return_value=67890) as m_tahan:
            res = attendance.ensure_location("emulator-5554")

        self.assertEqual(res["status"], "updated")
        self.assertEqual(res["lat"], attendance.TARGET_LAT)
        self.assertEqual(res["lon"], attendance.TARGET_LON)
        m_stop.assert_called_once_with("emulator-5554")
        m_mock.assert_called_once_with("emulator-5554")
        m_fix.assert_called_once_with("emulator-5554", attendance.TARGET_LON, attendance.TARGET_LAT, ulang=1)
        m_wait.assert_called_once_with("emulator-5554", attendance.TARGET_LON, attendance.TARGET_LAT, 8.0)
        m_tahan.assert_called_once_with("emulator-5554", attendance.TARGET_LON, attendance.TARGET_LAT, 150.0)

    def test_stage_barcode_bandung_png_to_jpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage_file = Path(tmp) / "mateline-foto.jpg"
            res = attendance.stage_barcode(attendance.DEFAULT_BARCODE, stage_file)
            self.assertTrue(stage_file.is_file())
            self.assertEqual(res["lead_id"], "ATTENDANCE")
            self.assertEqual(res["sumber"], str(attendance.DEFAULT_BARCODE.resolve()))
            self.assertTrue(stage_file.read_bytes().startswith(b"\xff\xd8\xff"))

    def test_schedule_guard_window_and_once_per_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "attendance-last-success.json"
            t_in = datetime.datetime(2026, 12, 4, 8, 30, tzinfo=attendance.TZ_ABSEN)
            t_start = datetime.datetime(2026, 12, 4, 9, 0, tzinfo=attendance.TZ_ABSEN)
            t_end = datetime.datetime(2026, 12, 4, 9, 0, tzinfo=attendance.TZ_ABSEN)
            t_before = datetime.datetime(2026, 12, 4, 7, 59, tzinfo=attendance.TZ_ABSEN)
            t_after = datetime.datetime(2026, 12, 4, 9, 1, tzinfo=attendance.TZ_ABSEN)
            t_next_day = datetime.datetime(2026, 12, 5, 8, 15, tzinfo=attendance.TZ_ABSEN)

            self.assertTrue(attendance.check_schedule_guard(now=t_start, state_file=state_file)[0])
            self.assertTrue(attendance.check_schedule_guard(now=t_in, state_file=state_file)[0])
            self.assertTrue(attendance.check_schedule_guard(now=t_end, state_file=state_file)[0])

            ok_before, info_before = attendance.check_schedule_guard(now=t_before, state_file=state_file)
            self.assertFalse(ok_before)
            self.assertEqual(info_before["reason"], "outside_window")

            ok_after, info_after = attendance.check_schedule_guard(now=t_after, state_file=state_file)
            self.assertFalse(ok_after)
            self.assertEqual(info_after["reason"], "outside_window")

            # Setelah sukses hari ini, pemanggilan kedua di hari yang sama dilewati.
            attendance.record_success(state_file, now=t_in)
            ok_dup, info_dup = attendance.check_schedule_guard(now=t_end, state_file=state_file)
            self.assertFalse(ok_dup)
            self.assertEqual(info_dup["reason"], "already_checked_in_today")

            # Hari berikutnya diizinkan lagi.
            self.assertTrue(attendance.check_schedule_guard(now=t_next_day, state_file=state_file)[0])

            # force=True tetap mengizinkan di luar jam / di hari yang sama.
            self.assertTrue(attendance.check_schedule_guard(now=t_after, state_file=state_file, force=True)[0])

    def test_absensi_terkonfirmasi_baca_bukti(self):
        with mock.patch.object(attendance, "_teks_layar",
                               return_value="success absensi telah berhasil tercatat ok"):
            self.assertEqual(attendance.absensi_terkonfirmasi("emulator-5554", batas=0), (True, "berhasil"))

    def test_absensi_terkonfirmasi_gagal_kalau_masih_belum_absen(self):
        with mock.patch.object(attendance, "_teks_layar", return_value="nama basecamp belum absen check-in"):
            self.assertEqual(attendance.absensi_terkonfirmasi("emulator-5554", batas=0), (False, ""))

    def test_dialog_sukses_tidak_diketuk_sebagai_izin(self):
        xml = ('<hierarchy><node text="Success"/>'
               '<node text="Absensi telah berhasil tercatat"/>'
               '<node text="OK"/></hierarchy>')
        with mock.patch.object(attendance.kamera, "dump_ui", return_value=ET.fromstring(xml)), \
             mock.patch.object(attendance.kamera, "tap_node") as m_tap:
            self.assertFalse(attendance._handle_permission_dialog("emulator-5554"))
        m_tap.assert_not_called()

    def test_dialog_izin_tetap_diketuk(self):
        xml = '<hierarchy><node text="Allow"/></hierarchy>'
        with mock.patch.object(attendance.kamera, "dump_ui", return_value=ET.fromstring(xml)), \
             mock.patch.object(attendance.kamera, "tap_node") as m_tap, \
             mock.patch.object(attendance.time, "sleep"):
            self.assertTrue(attendance._handle_permission_dialog("emulator-5554"))
        m_tap.assert_called_once()

    def _run_dengan_mock(self, konfirmasi, state_file):
        with mock.patch.object(attendance, "check_schedule_guard", return_value=(True, {})), \
             mock.patch.object(attendance, "stage_barcode", return_value={"lead_id": "ATTENDANCE"}), \
             mock.patch.object(attendance, "ensure_location", return_value={"status": "matched"}), \
             mock.patch.object(attendance, "_scroll_and_tap",
                               side_effect=[{"text": "Attendance"}, {"text": "CHECK-IN"}]), \
             mock.patch.object(attendance, "_handle_permission_dialog", return_value=False), \
             mock.patch.object(attendance, "_handle_camera_or_scanner", return_value="camera_scanner"), \
             mock.patch.object(attendance, "absensi_terkonfirmasi", return_value=konfirmasi), \
             mock.patch.object(attendance, "_tutup_dialog_sukses"), \
             mock.patch.object(attendance, "record_success") as m_record, \
             mock.patch.object(attendance.time, "sleep"):
            hasil = attendance.run_attendance("emulator-5554", state_file=state_file)
        return hasil, m_record

    def test_run_tidak_menulis_state_kalau_belum_terkonfirmasi(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "attendance-last-success.json"
            with self.assertRaises(SystemExit) as ctx:
                self._run_dengan_mock((False, ""), state_file)
            self.assertIn("belum terkonfirmasi", str(ctx.exception))
            self.assertFalse(state_file.exists())

    def test_run_menulis_state_kalau_terkonfirmasi(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "attendance-last-success.json"
            hasil, m_record = self._run_dengan_mock((True, "berhasil"), state_file)
            self.assertEqual(hasil["status"], "checked_in")
            self.assertEqual(hasil["bukti"], "berhasil")
            m_record.assert_called_once()


if __name__ == "__main__":
    unittest.main()

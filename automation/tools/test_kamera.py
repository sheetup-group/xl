#!/usr/bin/env python3
"""Unit tests untuk verifikasi koordinat GPS di tools/kamera.py."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import kamera  # noqa: E402


def write_kml(folder: Path, lead: str, lon: float, lat: float) -> Path:
    path = folder / f"{lead}.kml"
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2">\n'
        "  <Document>\n"
        f"    <Placemark><name>{lead}</name>"
        f"<Point><coordinates>{lon},{lat},0</coordinates></Point></Placemark>\n"
        "  </Document>\n"
        "</kml>\n",
        encoding="utf-8",
    )
    return path


class TestKameraVerifikasiKoordinat(unittest.TestCase):
    def test_matched_coordinates_no_refix(self):
        lead = "LEAD-20261202-101466"
        with tempfile.TemporaryDirectory() as tmp:
            peta_dir = Path(tmp)
            write_kml(peta_dir, lead, 115.188752, -8.6932916)
            with mock.patch.object(kamera.gps, "baca_sekarang", return_value=("gps", -8.6932916, 115.188752)), \
                 mock.patch.object(kamera.gps, "kirim_fix") as m_fix:
                res = kamera.verifikasi_koordinat_lead("emulator-5554", lead, peta_dir=peta_dir)

        self.assertIsNotNone(res)
        self.assertFalse(res["recovered"])
        self.assertAlmostEqual(res["lat"], -8.6932916)
        m_fix.assert_not_called()

    def test_drifted_coordinates_recovers_with_refix(self):
        lead = "LEAD-20261202-101466"
        with tempfile.TemporaryDirectory() as tmp:
            peta_dir = Path(tmp)
            write_kml(peta_dir, lead, 115.188752, -8.6932916)
            with mock.patch.object(
                kamera.gps,
                "baca_sekarang",
                side_effect=[("fused", -8.700000, 115.200000), ("gps", -8.6932916, 115.188752)],
            ), \
                 mock.patch.object(kamera.gps, "kirim_fix") as m_fix, \
                 mock.patch.object(kamera.gps, "tunggu_lokasi", return_value=0.5) as m_wait:
                res = kamera.verifikasi_koordinat_lead("emulator-5554", lead, peta_dir=peta_dir)

        self.assertIsNotNone(res)
        self.assertTrue(res["recovered"])
        m_fix.assert_called_once_with("emulator-5554", 115.188752, -8.6932916, ulang=1)
        m_wait.assert_called_once()

    def test_persistent_mismatch_raises_system_exit(self):
        lead = "LEAD-20261202-101466"
        with tempfile.TemporaryDirectory() as tmp:
            peta_dir = Path(tmp)
            write_kml(peta_dir, lead, 115.188752, -8.6932916)
            with mock.patch.object(kamera.gps, "baca_sekarang", return_value=("fused", -8.700000, 115.200000)), \
                 mock.patch.object(kamera.gps, "kirim_fix"), \
                 mock.patch.object(kamera.gps, "tunggu_lokasi", return_value=None):
                with self.assertRaises(SystemExit) as ctx:
                    kamera.verifikasi_koordinat_lead("emulator-5554", lead, peta_dir=peta_dir)

        self.assertIn("tidak sesuai target", str(ctx.exception))


class TestCariKolomFoto(unittest.TestCase):
    LABEL = {"text": "Foto Lokasi (kamera) *", "x": 80, "y": 1400,
             "w": 400, "h": 50}

    def test_label_di_bawah_digeser_dulu_ke_atas(self):
        bawah = dict(self.LABEL, y=1820)
        with mock.patch.object(kamera, "ocr_items",
                               side_effect=[[bawah], [self.LABEL]]), \
             mock.patch.object(kamera, "adb") as adb, \
             mock.patch.object(kamera, "hitung_foto",
                               return_value=(0, self.LABEL)), \
             mock.patch.object(kamera.time, "sleep"):
            lab, count = kamera.cari_kolom_foto("emulator-5554")

        self.assertEqual(lab["y"], 1400)
        self.assertEqual(count, 0)
        swipes = [c.args for c in adb.call_args_list if "swipe" in c.args]
        self.assertTrue(swipes)

    def test_mentok_gulir_turun_lalu_cari_ke_atas(self):
        kosong = [{"text": "Nama Depan *", "x": 40, "y": 500,
                   "w": 300, "h": 40}]
        with mock.patch.object(kamera, "ocr_items",
                               side_effect=[kosong, kosong, kosong, kosong,
                                            [self.LABEL]]), \
             mock.patch.object(kamera, "adb") as adb, \
             mock.patch.object(kamera, "hitung_foto",
                               return_value=(1, self.LABEL)), \
             mock.patch.object(kamera.time, "sleep"):
            lab, count = kamera.cari_kolom_foto("emulator-5554")

        self.assertEqual(lab["y"], 1400)
        self.assertEqual(count, 1)
        swipes = [c.args for c in adb.call_args_list if "swipe" in c.args]
        # minimal ada swipe ke bawah (1800 -> 1000) dan ke atas (1000 -> 1800)
        self.assertTrue(any(a[5] == "1800" and a[7] == "1000" for a in swipes))
        self.assertTrue(any(a[5] == "1000" and a[7] == "1800" for a in swipes))


if __name__ == "__main__":
    unittest.main()

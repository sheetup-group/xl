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


if __name__ == "__main__":
    unittest.main()

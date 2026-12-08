#!/usr/bin/env python3
"""Unit tests untuk tools/titik_absensi.py (validasi air, radius, riwayat, cadangan)."""
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import titik_absensi as t  # noqa: E402

PUSAT = t.PUSAT


class TestTitikAbsensi(unittest.TestCase):
    def test_dalam_poligon(self):
        kotak = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertTrue(t.dalam_poligon(5, 5, kotak))
        self.assertFalse(t.dalam_poligon(15, 5, kotak))

    def test_jarak_meter_skala_lokal(self):
        # 0,001 derajat lintang ~ 110,6-111,2 m di lintang ini (haversine, bola R=6371 km)
        self.assertAlmostEqual(t.jarak_meter(-8.7145, 115.1859, -8.7135, 115.1859), 111.2, delta=1.0)
        self.assertGreater(t.jarak_meter(-8.7145, 115.1859, -8.7145, 115.1869), 109.0)
        self.assertLess(t.jarak_meter(-8.7145, 115.1859, -8.7145, 115.1869), 111.0)

    def test_titik_di_saluran_ditolak(self):
        # garis air (drain) tepat melewati pusat
        lat, lon = PUSAT
        data = {
            "air_poligon": [],
            "air_garis": [{"jenis": "drain", "buffer_m": 3.0,
                           "titik": [(lon - 0.001, lat), (lon + 0.001, lat)]}],
            "jalan": [[(lon - 0.001, lat + 0.0003), (lon + 0.001, lat + 0.0003)]],
            "bangunan": [],
        }
        self.assertIsNotNone(t.alasan_tolak(lat, lon, data, PUSAT))
        self.assertIsNone(t.alasan_tolak(lat + 0.0003, lon, data, PUSAT))

    def test_titik_di_poligon_air_ditolak(self):
        lat, lon = PUSAT
        m_lat, m_lon = t.meter_per_derajat(lat)
        d = 20 / m_lat
        kolam = [(lon - 0.0002, lat - d), (lon + 0.0002, lat - d),
                 (lon + 0.0002, lat + d), (lon - 0.0002, lat + d), (lon - 0.0002, lat - d)]
        data = {"air_poligon": [kolam], "air_garis": [], "jalan": [], "bangunan": []}
        self.assertEqual(t.alasan_tolak(lat, lon, data, PUSAT), "di dalam area air")

    def test_tanpa_jalan_ditolak(self):
        lat, lon = PUSAT
        m_lat, m_lon = t.meter_per_derajat(lat)
        jauh = 300 / m_lat  # jalan 300 m di utara
        data = {"air_poligon": [], "air_garis": [],
                "jalan": [[(lon - 0.002, lat + jauh), (lon + 0.002, lat + jauh)]],
                "bangunan": []}
        self.assertIn("jauh dari jalan", t.alasan_tolak(lat, lon, data, PUSAT, maks_jarak_jalan=40))

    def test_cadangan_dipakai_kalau_data_osm_tidak_ada(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(t, "RIWAYAT_FILE", Path(tmp) / "riwayat.json"), \
                 mock.patch.object(t, "muat_data", side_effect=RuntimeError("tanpa jaringan")):
                hasil = t.pilih_titik(mode="radius")
        self.assertEqual(hasil["sumber"], "cadangan")
        self.assertIn((hasil["lat"], hasil["lon"]), [(round(a, 6), round(b, 6)) for a, b in t.TITIK_CADANGAN])

    def test_default_hanya_memakai_titik_daftar(self):
        self.assertEqual(len(t.TITIK_DAFTAR), 12)
        data = {"air_poligon": [], "air_garis": [], "jalan": [], "bangunan": []}
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(t, "RIWAYAT_FILE", Path(tmp) / "riwayat.json"), \
                 mock.patch.object(t, "muat_data", return_value=(data, "cache")):
                for _ in range(24):
                    hasil = t.pilih_titik(min_jarak=0)
                    self.assertEqual(hasil["sumber"], "daftar")
                    self.assertIn((hasil["lat"], hasil["lon"]),
                                  [(round(a, 7), round(b, 7)) for a, b in t.TITIK_DAFTAR])

    def test_daftar_tetap_dipakai_kalau_osm_tidak_tersedia(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(t, "RIWAYAT_FILE", Path(tmp) / "riwayat.json"), \
                 mock.patch.object(t, "muat_data", side_effect=RuntimeError("tanpa jaringan")):
                hasil = t.pilih_titik()
        self.assertEqual(hasil["sumber"], "daftar")
        self.assertEqual(hasil["validasi_osm"], "tanpa-osm")
        self.assertIn((hasil["lat"], hasil["lon"]),
                      [(round(a, 7), round(b, 7)) for a, b in t.TITIK_DAFTAR])

    def test_titik_daftar_tidak_jatuh_di_air(self):
        data, _ = t.muat_data()
        for lat, lon in t.TITIK_DAFTAR:
            self.assertIsNone(t.alasan_tolak(lat, lon, data, PUSAT),
                              f"TITIK_DAFTAR {(lat, lon)} ditolak validasi OSM")

    def test_cadangan_semua_di_dalam_radius(self):
        for lat, lon in t.TITIK_CADANGAN:
            self.assertLessEqual(t.jarak_meter(PUSAT[0], PUSAT[1], lat, lon), 50.0)

    def test_titik_selalu_di_dalam_radius_dan_bervariasi(self):
        data = {"air_poligon": [], "air_garis": [], "jalan": [], "bangunan": []}
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(t, "RIWAYAT_FILE", Path(tmp) / "riwayat.json"), \
                 mock.patch.object(t, "muat_data", return_value=(data, "cache")):
                a = t.pilih_titik(mode="radius", min_jarak=10.0)
                b = t.pilih_titik(mode="radius", min_jarak=10.0)
        for h in (a, b):
            self.assertLessEqual(h["jarak_pusat_m"], 50.0)
            self.assertAlmostEqual(
                t.jarak_meter(PUSAT[0], PUSAT[1], h["lat"], h["lon"]), h["jarak_pusat_m"], delta=0.2)
        self.assertGreaterEqual(t.jarak_meter(a["lat"], a["lon"], b["lat"], b["lon"]), 10.0)

    def test_semua_hasil_masuk_akal_terhadap_data_osm(self):
        """Titik yang dipilih tidak boleh pernah jatuh di air/saluran."""
        data, _ = t.muat_data()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(t, "RIWAYAT_FILE", Path(tmp) / "riwayat.json"):
                for _ in range(60):
                    h = t.pilih_titik(mode="radius", min_jarak=0)
                    alasan = t.alasan_tolak(h["lat"], h["lon"], data, PUSAT)
                    self.assertIsNone(alasan, f"{h} ditolak: {alasan}")


if __name__ == "__main__":
    unittest.main()

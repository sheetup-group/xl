#!/usr/bin/env python3
"""Tes rotasi foto: boleh dipakai ulang, tetapi lead berurutan beda foto."""
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import foto  # noqa: E402


class TestRotasiFoto(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.folder = self.base / "Siang Start 10.00"
        self.folder.mkdir()
        for i in range(3):
            (self.folder / f"{i}.jpg").write_bytes(b"foto")
        self.state = self.base / "last.txt"
        self.rot = self.base / ".rotasi_foto.json"

    def pilih(self):
        path, ulang = foto.pick_random_photo(
            self.folder, self.state, rotation_file=self.rot)
        return path.name, ulang

    def test_tiga_lead_pertama_dapat_foto_berbeda(self):
        nama = [self.pilih()[0] for _ in range(3)]
        self.assertEqual(len(set(nama)), 3, nama)

    def test_tidak_mengulang_foto_lead_sebelumnya(self):
        sebelumnya = self.pilih()[0]
        for _ in range(6):
            sekarang = self.pilih()[0]
            self.assertNotEqual(sebelumnya, sekarang)
            sebelumnya = sekarang

    def test_jadwal_siang_sampai_1759_dan_malam_mulai_1800(self):
        self.assertEqual(
            foto.resolve_schedule_folder(time_override="16:01")[0], "siang")
        self.assertEqual(
            foto.resolve_schedule_folder(time_override="17:59")[0], "siang")
        self.assertEqual(
            foto.resolve_schedule_folder(time_override="18:00")[0], "malam")
        self.assertEqual(
            foto.resolve_schedule_folder(time_override="19:00")[0], "malam")
        with self.assertRaises(SystemExit):
            foto.resolve_schedule_folder(time_override="09:59")

    def test_tidak_membuat_folder_sudah_dipakai(self):
        self.pilih()
        self.assertFalse((self.folder / foto.USED_DIRNAME).exists())
        self.assertTrue((self.folder / "0.jpg").exists())


if __name__ == "__main__":
    unittest.main()

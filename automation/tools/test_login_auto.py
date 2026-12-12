#!/usr/bin/env python3
"""Unit tests untuk tools/login_auto.py (import database akun)."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

AUTOMATION_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = Path(__file__).resolve().parent
for p in (str(AUTOMATION_DIR), str(TOOLS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from web import db as webdb, secrets  # noqa: E402
import login_auto  # noqa: E402


class TestImporAkun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.conn = webdb.init_db(webdb.connect(self.dir / "rmp.db"))
        self.store = secrets.MemoryStore()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def _csv(self, teks: str) -> Path:
        path = self.dir / "users.csv"
        path.write_text(teks, encoding="utf-8")
        return path

    def test_import_csv_menyimpan_akun_dan_password(self):
        path = self._csv(
            "email,password,label,branch\n"
            "Andi@Example.com,rahasia123,Andi,Bali\n"
        )
        baris = login_auto.baca_sumber(path, "users")
        hasil = login_auto.impor(self.conn, self.store, baris)

        self.assertEqual(hasil["ditambah"], 1)
        akun = webdb.get_account_by_email(self.conn, "andi@example.com")
        self.assertIsNotNone(akun)
        self.assertEqual(akun["label"], "Andi")
        self.assertEqual(akun["branch"], "Bali")
        self.assertEqual(self.store.get("andi@example.com"), "rahasia123")

    def test_import_ulang_tidak_duplikat_dan_perbarui_label(self):
        baris = [{"email": "a@b.c", "password": "satu", "label": "A"}]
        login_auto.impor(self.conn, self.store, baris)
        baris = [{"email": "a@b.c", "password": "dua", "label": "A baru"}]
        hasil = login_auto.impor(self.conn, self.store, baris)

        self.assertEqual(hasil["diperbarui"], 1)
        self.assertEqual(len(webdb.list_accounts(self.conn)), 1)
        akun = webdb.get_account_by_email(self.conn, "a@b.c")
        self.assertEqual(akun["label"], "A baru")
        self.assertEqual(self.store.get("a@b.c"), "dua")

    def test_alias_kolom_nama_no_hp_sandi(self):
        path = self._csv("Nama,No HP,Sandi\nBudi,0812345,pass123\n")
        hasil = login_auto.impor(
            self.conn, self.store, login_auto.baca_sumber(path, "users"))
        self.assertEqual(hasil["ditambah"], 1)
        akun = webdb.get_account_by_email(self.conn, "0812345")
        self.assertEqual(akun["label"], "Budi")
        self.assertEqual(self.store.get("0812345"), "pass123")

    def test_baris_tanpa_password_dilewati(self):
        hasil = login_auto.impor(
            self.conn, self.store,
            [{"email": "x@y.z", "password": ""}, {"password": "abc"}])
        self.assertEqual(hasil["ditambah"], 0)
        self.assertEqual(len(hasil["dilewati"]), 2)

    def test_json_dan_dry_run(self):
        path = self.dir / "users.json"
        path.write_text(
            '[{"email": "c@d.e", "password": "pw"}]', encoding="utf-8")
        baris = login_auto.baca_sumber(path, "users")
        hasil = login_auto.impor(self.conn, self.store, baris, dry_run=True)

        self.assertEqual(hasil["ditambah"], 1)
        self.assertEqual(len(webdb.list_accounts(self.conn)), 0)
        self.assertIsNone(self.store.get("c@d.e"))

    def test_sumber_sqlite(self):
        src = self.dir / "users.db"
        conn = sqlite3.connect(src)
        conn.execute("CREATE TABLE users(email TEXT, password TEXT)")
        conn.execute("INSERT INTO users VALUES('e@f.g','pwd')")
        conn.commit()
        conn.close()

        hasil = login_auto.impor(
            self.conn, self.store,
            login_auto.baca_sumber(src, "users"))
        self.assertEqual(hasil["ditambah"], 1)
        self.assertEqual(self.store.get("e@f.g"), "pwd")

    def test_import_membuat_job_verifikasi_login(self):
        login_auto.impor(self.conn, self.store,
                         [{"email": "baru@b.c", "password": "pw"}])
        akun = webdb.get_account_by_email(self.conn, "baru@b.c")
        jobs = [j for j in webdb.list_jobs(self.conn)
                if int(j["account_id"]) == int(akun["id"])]
        self.assertTrue(any(j["type"] == "VERIFY_LOGIN" for j in jobs))

    def test_import_akun_ready_tidak_menambah_job_verifikasi(self):
        login_auto.impor(self.conn, self.store,
                         [{"email": "siap@b.c", "password": "pw"}])
        akun = webdb.get_account_by_email(self.conn, "siap@b.c")
        webdb.mark_login_ok(self.conn, int(akun["id"]))
        # selesaikan job verifikasi hari ini
        self.conn.execute(
            "UPDATE jobs SET status='DONE' WHERE account_id=? AND type='VERIFY_LOGIN'",
            (int(akun["id"]),))
        login_auto.impor(self.conn, self.store,
                         [{"email": "siap@b.c", "password": "pw2"}])
        jobs = [j for j in webdb.list_jobs(self.conn)
                if int(j["account_id"]) == int(akun["id"])
                and j["type"] == "VERIFY_LOGIN" and j["status"] == "PENDING"]
        self.assertEqual(jobs, [])

    def test_daftar_menandai_password_tersedia(self):
        login_auto.impor(self.conn, self.store,
                         [{"email": "a@b.c", "password": "pw"},
                          {"email": "lain@b.c", "password": "pw2"}])
        self.store.delete("lain@b.c")
        hasil = login_auto.daftar(self.conn, self.store)
        peta = {a["email"]: a for a in hasil}
        self.assertTrue(peta["a@b.c"]["punya_password"])
        self.assertFalse(peta["lain@b.c"]["punya_password"])


if __name__ == "__main__":
    unittest.main()

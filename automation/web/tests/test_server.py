from __future__ import annotations

import http.cookiejar
import os
import re
import threading
import unittest
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from web import config, db, security
from web.server import Handler
from web.tests.base import TmpEnv

CSRF_RE = re.compile(r'name="csrf" value="([^"]+)"')


class ServerTest(TmpEnv):
    def setUp(self):
        super().setUp()
        with mock.patch.dict(os.environ, {"RMP_ADMIN_PASSWORD": "secret123",
                                          "RMP_ADMIN_USER": "admin"}):
            security.ensure_admin(self.conn, logger=lambda *_: None)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.rate_limit = {}
        self.httpd.rate_lock = threading.Lock()
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))

    def get(self, path: str) -> str:
        with self.opener.open(self.base + path, timeout=10) as resp:
            return resp.read().decode("utf-8")

    def post(self, path: str, data: dict) -> str:
        body = urllib.parse.urlencode(data).encode()
        req = urllib.request.Request(self.base + path, data=body, method="POST")
        with self.opener.open(req, timeout=10) as resp:
            return resp.read().decode("utf-8")

    def csrf(self, html: str) -> str:
        m = CSRF_RE.search(html)
        self.assertIsNotNone(m, "csrf tidak ditemukan")
        return m.group(1)

    def login(self, password: str = "secret123") -> str:
        html = self.get("/login")
        return self.post("/login", {"csrf": self.csrf(html),
                                    "username": "admin",
                                    "password": password})

    def test_redirect_to_login(self):
        html = self.get("/")
        self.assertIn("Masuk", html)

    def test_login_success_and_failure(self):
        try:
            self.login("salah")
            self.fail("login salah seharusnya 401")
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 401)
            self.assertIn("Username atau password salah",
                          exc.read().decode("utf-8"))
        self.assertIn("Ringkasan", self.login())

    def test_add_account_and_password_store(self):
        html = self.login()
        token = self.csrf(html)
        html = self.post("/accounts", {
            "csrf": token, "label": "Sales A", "email": "a@example.com",
            "password": "pw-akun", "branch": "Bandung",
            "quota_min": "17", "quota_max": "20",
        })
        self.assertIn("Sales A", html)
        accounts = db.list_accounts(self.conn)
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0]["email"], "a@example.com")
        self.assertEqual(self.store.get("a@example.com"), "pw-akun")
        jobs = db.list_jobs(self.conn)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["type"], "VERIFY_LOGIN")

    def test_csrf_required(self):
        html = self.login()
        html = self.post("/accounts", {
            "label": "X", "email": "x@example.com", "password": "p",
        })
        self.assertIn("kedaluwarsa", html)
        self.assertEqual(len(db.list_accounts(self.conn)), 0)

    def test_settings_update(self):
        html = self.login()
        token = self.csrf(html)
        html = self.post("/settings", {
            "csrf": token, "window_start": "12:00", "window_end": "21:00",
            "last_batch_time": "20:30", "quota_min": "18", "quota_max": "19",
            "lead_retry": "2", "logout_after_batch": "1",
        })
        self.assertIn("Pengaturan disimpan", html)
        self.assertEqual(db.get_setting(self.conn, "window_start"), "12:00")
        self.assertEqual(db.get_setting(self.conn, "quota_min"), "18")


if __name__ == "__main__":
    unittest.main()

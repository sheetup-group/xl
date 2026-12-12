from __future__ import annotations

import unittest

from web import security
from web.tests.base import TmpEnv


class SecurityTest(TmpEnv):
    def test_password_hash(self):
        stored = security.hash_password("rahasia", iterations=1000)
        self.assertTrue(security.verify_password("rahasia", stored))
        self.assertFalse(security.verify_password("salah", stored))
        self.assertFalse(security.verify_password("rahasia", "rusak"))

    def test_session_roundtrip_and_expiry(self):
        token = security.make_session(7, "csrf-abc", ttl=60)
        info = security.read_session(token)
        self.assertEqual(info["user_id"], 7)
        self.assertEqual(info["csrf"], "csrf-abc")
        expired = security.make_session(7, "x", ttl=-1)
        self.assertIsNone(security.read_session(expired))
        self.assertIsNone(security.read_session("bukan.token"))

    def test_tampered_session_rejected(self):
        token = security.make_session(7, "csrf", ttl=60)
        payload, mac = token.rsplit(".", 1)
        self.assertIsNone(security.read_session(payload + "." + "A" * len(mac)))

    def test_ensure_admin(self):
        password = security.ensure_admin(self.conn, logger=lambda *_: None)
        self.assertTrue(password)
        row = self.conn.execute("SELECT * FROM dashboard_users").fetchone()
        self.assertEqual(row["username"], "admin")
        self.assertTrue(security.verify_password(password, row["password_hash"]))
        self.assertTrue(security.ensure_admin(self.conn, logger=lambda *_: None) is None)


if __name__ == "__main__":
    unittest.main()

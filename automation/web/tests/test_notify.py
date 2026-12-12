from __future__ import annotations

import os
import unittest
from unittest import mock

from web import notify


class NotifyTest(unittest.TestCase):
    def test_tanpa_env_tidak_mengirim(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(notify.aktif())
            self.assertFalse(notify.kirim("halo"))
            self.assertFalse(notify.kirim("halo", level="error"))

    def test_aktif_kalau_env_lengkap(self):
        env = {"RMP_TELEGRAM_TOKEN": "t", "RMP_TELEGRAM_CHAT": "c"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(notify.aktif())


if __name__ == "__main__":
    unittest.main()

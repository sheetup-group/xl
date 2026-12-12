"""Helper test: arahkan semua path RMP ke direktori sementara."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from web import config, db, secrets


class TmpEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.data = base / "data"
        self.patches = [
            mock.patch.object(config, "DATA_DIR", self.data),
            mock.patch.object(config, "LOG_DIR", self.data / "log"),
            mock.patch.object(config, "DEVICES_DIR", self.data / "devices"),
            mock.patch.object(config, "DB_PATH", self.data / "rmp.db"),
            mock.patch.object(config, "SECRET_KEY_PATH", self.data / "secret.key"),
            mock.patch.object(config, "SESSION_KEY_PATH", self.data / "session.key"),
            mock.patch.object(config, "ADMIN_PASSWORD_PATH",
                              self.data / "admin-password.txt"),
            mock.patch.object(config, "DEVICES_CONF", base / "devices.conf"),
        ]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)
        config.ensure_dirs()
        self.store = secrets.MemoryStore()
        secrets.set_store(self.store)
        self.addCleanup(secrets.set_store, None)
        self.conn = db.connect()
        db.init_db(self.conn)
        self.addCleanup(self.conn.close)

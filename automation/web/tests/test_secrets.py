from __future__ import annotations

import unittest
from pathlib import Path

from web import secrets
from web.tests.base import TmpEnv


class SecretsTest(TmpEnv):
    def test_memory_store(self):
        store = secrets.MemoryStore()
        self.assertIsNone(store.get("a"))
        store.set("a", "x")
        self.assertEqual(store.get("a"), "x")
        store.delete("a")
        self.assertIsNone(store.get("a"))

    def test_file_crypto_store_roundtrip(self):
        store = secrets.FileCryptoStore(self.data / "sec", self.data / "key.bin")
        store.set("a@example.com", "p@ssw0rd!#$")
        self.assertEqual(store.get("a@example.com"), "p@ssw0rd!#$")
        self.assertIsNone(store.get("lain@example.com"))
        store.delete("a@example.com")
        self.assertIsNone(store.get("a@example.com"))

    def test_file_crypto_wrong_key_fails(self):
        store = secrets.FileCryptoStore(self.data / "sec2", self.data / "key2.bin")
        store.set("a", "rahasia")
        key2 = self.data / "key2-lain.bin"
        store2 = secrets.FileCryptoStore(self.data / "sec2", key2)
        with self.assertRaises(RuntimeError):
            store2.get("a")


if __name__ == "__main__":
    unittest.main()

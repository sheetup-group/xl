"""Penyimpanan password akun MateLine.

Default: file terenkripsi AES-256-CBC (openssl) dengan kunci terpisah di
`data/secret.key` (0600). Di macOS bisa memakai Keychain dengan
`RMP_SECRET_STORE=keychain`. Test memakai MemoryStore.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from . import config


class MemoryStore:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def set(self, name: str, value: str) -> None:
        self._data[name] = value

    def get(self, name: str) -> Optional[str]:
        return self._data.get(name)

    def delete(self, name: str) -> None:
        self._data.pop(name, None)


class FileCryptoStore:
    """Simpan secret terenkripsi di file 0600, kunci di file 0600 terpisah."""

    def __init__(self, directory: Path, key_path: Path) -> None:
        self.directory = Path(directory)
        self.key_path = Path(key_path)
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass
        self._openssl = shutil.which("openssl") or "/usr/bin/openssl"

    # -- kunci ------------------------------------------------------------
    def _key_file(self) -> Path:
        if not self.key_path.is_file():
            self.key_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(str(self.key_path),
                             os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                return self.key_path
            with os.fdopen(fd, "wb") as fh:
                fh.write(os.urandom(48).hex().encode("ascii"))
        return self.key_path

    def _path(self, name: str) -> Path:
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()
        return self.directory / f"{digest}.enc"

    def _run(self, args: list, data: bytes) -> bytes:
        proc = subprocess.run(
            [self._openssl, "enc", *args, "-aes-256-cbc", "-pbkdf2",
             "-iter", "100000", "-salt", "-a", "-A",
             "-pass", f"file:{self._key_file()}"],
            input=data, capture_output=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                "openssl gagal: " + proc.stderr.decode("utf-8", "replace").strip()
            )
        return proc.stdout.strip()

    # -- API --------------------------------------------------------------
    def set(self, name: str, value: str) -> None:
        path = self._path(name)
        cipher = self._run([], value.encode("utf-8"))
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(cipher)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    def get(self, name: str) -> Optional[str]:
        path = self._path(name)
        if not path.is_file():
            return None
        plain = self._run(["-d"], path.read_bytes())
        return plain.decode("utf-8")

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)


class KeychainStore:
    """Simpan secret di macOS Keychain (tidak pernah menyentuh disk project)."""

    SERVICE = "rmp-mate-account"

    def set(self, name: str, value: str) -> None:
        subprocess.run(
            ["security", "add-generic-password", "-U", "-a", name,
             "-s", self.SERVICE, "-w", value],
            check=True, capture_output=True,
        )

    def get(self, name: str) -> Optional[str]:
        proc = subprocess.run(
            ["security", "find-generic-password", "-a", name,
             "-s", self.SERVICE, "-w"],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            return None
        return proc.stdout.strip()

    def delete(self, name: str) -> None:
        subprocess.run(
            ["security", "delete-generic-password", "-a", name,
             "-s", self.SERVICE],
            capture_output=True,
        )


_STORE = None


def get_store():
    global _STORE
    if _STORE is not None:
        return _STORE
    mode = os.environ.get("RMP_SECRET_STORE", "file").strip().lower()
    if mode == "memory":
        _STORE = MemoryStore()
    elif mode == "keychain":
        _STORE = KeychainStore()
    else:
        _STORE = FileCryptoStore(config.DATA_DIR / "secrets", config.SECRET_KEY_PATH)
    return _STORE


def set_store(store) -> None:
    """Dipakai test."""
    global _STORE
    _STORE = store

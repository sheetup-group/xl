"""Password hash, cookie sesi, CSRF, dan bootstrap admin."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path
from typing import Optional

from . import config

PBKDF2_ITER = 200_000


# --------------------------------------------------------------------------
# password dashboard
# --------------------------------------------------------------------------
def hash_password(password: str, iterations: int = PBKDF2_ITER) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(
        iterations, salt.hex(), digest.hex()
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_hex, digest_hex = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex),
            int(iterations),
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------------
# kunci & cookie
# --------------------------------------------------------------------------
def _load_or_create_key(path: Path) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        return path.read_bytes()
    key = secrets.token_bytes(48)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_bytes()
    with os.fdopen(fd, "wb") as fh:
        fh.write(key)
    return key


def session_key() -> bytes:
    return _load_or_create_key(config.SESSION_KEY_PATH)


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(payload: str, key: Optional[bytes] = None) -> str:
    key = key or session_key()
    mac = hmac.new(key, payload.encode("ascii"), hashlib.sha256).digest()
    return f"{payload}.{_b64e(mac)}"


def unsign(token: str, key: Optional[bytes] = None) -> Optional[str]:
    if not token or "." not in token:
        return None
    payload, mac_b64 = token.rsplit(".", 1)
    key = key or session_key()
    expected = hmac.new(key, payload.encode("ascii"), hashlib.sha256).digest()
    try:
        if not hmac.compare_digest(expected, _b64d(mac_b64)):
            return None
    except (ValueError, TypeError):
        return None
    return payload


def make_session(user_id: int, csrf: str, ttl: int = 12 * 3600,
                 key: Optional[bytes] = None) -> str:
    exp = int(time.time()) + ttl
    payload = f"{int(user_id)}:{exp}:{csrf}"
    return sign(_b64e(payload.encode("utf-8")), key)


def read_session(token: str, key: Optional[bytes] = None) -> Optional[dict]:
    payload = unsign(token, key)
    if not payload:
        return None
    try:
        raw = _b64d(payload).decode("utf-8")
        user_id, exp, csrf = raw.split(":", 2)
        if int(exp) < int(time.time()):
            return None
        return {"user_id": int(user_id), "csrf": csrf, "exp": int(exp)}
    except (ValueError, UnicodeDecodeError):
        return None


def new_csrf() -> str:
    return secrets.token_urlsafe(24)


# --------------------------------------------------------------------------
# bootstrap admin
# --------------------------------------------------------------------------
def ensure_admin(conn, logger=print) -> Optional[str]:
    """Buat admin pertama bila belum ada. Return password baru (sekali)."""
    row = conn.execute("SELECT COUNT(*) AS n FROM dashboard_users").fetchone()
    if int(row["n"]) > 0:
        return None
    password = os.environ.get("RMP_ADMIN_PASSWORD") or secrets.token_urlsafe(12)
    generated = "RMP_ADMIN_PASSWORD" not in os.environ
    username = os.environ.get("RMP_ADMIN_USER", "admin")
    conn.execute(
        "INSERT INTO dashboard_users(username, password_hash, role, created_at) "
        "VALUES(?,?,?,?)",
        (username, hash_password(password), "admin", config.now_iso()),
    )
    config.ADMIN_PASSWORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.ADMIN_PASSWORD_PATH.write_text(
        f"username: {username}\npassword: {password}\n", encoding="utf-8"
    )
    os.chmod(config.ADMIN_PASSWORD_PATH, 0o600)
    if generated:
        logger(f"[RMP] Admin dashboard dibuat: {username} / {password}")
        logger(f"[RMP] Password disimpan sekali di {config.ADMIN_PASSWORD_PATH}")
    else:
        logger(f"[RMP] Admin dashboard dibuat: {username} "
               "(password dari RMP_ADMIN_PASSWORD)")
    return password

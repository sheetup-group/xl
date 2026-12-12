"""Notifikasi sederhana (Telegram) untuk hasil job.

Aktif hanya kalau environment diisi:
    RMP_TELEGRAM_TOKEN=123:abc
    RMP_TELEGRAM_CHAT=123456789

Tanpa itu, semua panggilan jadi no-op (aman untuk test/CI).
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request


def aktif() -> bool:
    return bool(os.environ.get("RMP_TELEGRAM_TOKEN")
                and os.environ.get("RMP_TELEGRAM_CHAT"))


def kirim(pesan: str, level: str = "info") -> bool:
    """Kirim pesan ke Telegram. Return True kalau terkirim."""
    token = os.environ.get("RMP_TELEGRAM_TOKEN")
    chat = os.environ.get("RMP_TELEGRAM_CHAT")
    if not token or not chat:
        return False
    teks = f"[{level.upper()}] {pesan}"[:3500]
    data = urllib.parse.urlencode({"chat_id": chat, "text": teks}).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        with urllib.request.urlopen(url, data=data, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def ringkas_job(serial: str, job, status: str) -> str:
    return (f"{serial} · job #{job['id']} {job['type']} → {status}\n"
            f"{json.dumps({'day': job['day'], 'account': job['account_id']})}")

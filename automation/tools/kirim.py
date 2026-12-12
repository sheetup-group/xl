#!/usr/bin/env python3
"""Tekan tombol "Kirim" pada halaman Visit To Customer (opsional, opt-in).

Skrip ini SENGAJA tidak dipanggil oleh alur default. Aktifkan hanya kalau
memang mau submit otomatis:

    KIRIM=1 ./visit-foto.sh LEAD-...
    KIRIM=1 ./foto-semua.sh --open --satu

Yang dilakukan:
  1. Pastikan layar masih di "Visit To Customer".
  2. Cari tombol "Kirim" (gulir ke bawah bila perlu), lalu ketuk.
  3. Jawab dialog izin lokasi ("Allow access to your geolocation" -> OK).
  4. Tunggu sampai muncul "Berhasil di submit", lalu tutup dialognya.

Tanpa KIRIM=1, semua alur tetap berhenti sebelum menekan Kirim.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

import ambil_koordinat as ak


def norm(text: str) -> str:
    return " ".join((text or "").split()).strip("* ").strip().lower()


def cari(items: list[dict], teks: str, tepat: bool = False) -> dict | None:
    for it in items:
        t = norm(it["text"])
        if (t == teks) if tepat else (teks in t):
            return it
    return None


def ketuk(device: str, item: dict) -> None:
    x = item["x"] + item["w"] // 2
    y = item["y"] + item["h"] // 2
    ak.adb(device, "shell", "input", "tap", str(int(x)), str(int(y)))


def di_halaman_visit(items: list[dict]) -> bool:
    """Header baru terbungkus dua baris ("Visit To" / "Customer")."""
    teks = " ".join(norm(it["text"]) for it in items)
    return "visit to customer" in teks or ("visit to" in teks and "customer" in teks)


def periksa(device: str, lead: str | None = None) -> dict:
    """Gerbang sebelum Kirim: pastikan field wajib terisi dan Result benar."""
    items = ak.ocr_screen(device)
    if not di_halaman_visit(items):
        return {"lead_id": lead, "status": "gagal",
                "alasan": "bukan halaman Visit To Customer"}
    import isi_form as form
    wajib = form.cek_wajib(device)
    hasil = {"lead_id": lead, "status": "siap" if not wajib["masalah"] else "gagal",
             **wajib}
    if wajib["masalah"]:
        hasil["alasan"] = "; ".join(wajib["masalah"])
    return hasil


def kirim(device: str, lead: str | None = None, timeout: int = 90) -> dict:
    wajib = periksa(device, lead)
    if wajib["status"] != "siap":
        ak.simpan_bukti(device, f"kirim-{lead or 'lead'}-wajib",
                        ak.ocr_screen(device))
        return wajib
    return _kirim(device, lead, timeout)


def _kirim(device: str, lead: str | None = None, timeout: int = 90) -> dict:
    items = ak.ocr_screen(device)
    if not di_halaman_visit(items):
        return {"lead_id": lead, "status": "gagal",
                "alasan": "bukan halaman Visit To Customer"}

    # Tombol Kirim ada di dasar form; gulir kalau belum terlihat.
    tombol = None
    for _ in range(10):
        items = ak.ocr_screen(device)
        tombol = cari(items, "kirim", tepat=True)
        if tombol:
            break
        ak.adb(device, "shell", "input", "swipe", "540", "1900", "540", "1100", "450")
        time.sleep(0.5)
    if not tombol:
        ak.simpan_bukti(device, f"kirim-{lead or 'lead'}", items)
        return {"lead_id": lead, "status": "gagal",
                "alasan": "tombol Kirim tidak ditemukan"}

    ketuk(device, tombol)
    mulai = time.time()
    percobaan = 1

    # Polling cepat: konfirmasi "Berhasil di submit" biasanya muncul < 15 detik.
    # Timeout tetap 90 detik supaya submit lambat tidak dianggap gagal.
    batas = time.time() + timeout
    items = []
    while time.time() < batas:
        items = ak.ocr_screen(device)

        if cari(items, "berhasil di submit"):
            close = cari(items, "close")
            if close:
                ketuk(device, close)
            return {"lead_id": lead, "status": "terkirim",
                    "konfirmasi": "Berhasil di submit"}

        # App menolak submit: masih ada field mandatory yang kosong.
        if cari(items, "field mandatory") or cari(items, "lengkapi field"):
            ak.simpan_bukti(device, f"kirim-{lead or 'lead'}-mandatory", items)
            return {"lead_id": lead, "status": "gagal",
                    "alasan": "app minta field mandatory dilengkapi; "
                              "isian automation belum lengkap"}

        # Submit ditolak karena koordinat lokasi kosong.
        if cari(items, "tidak ditemukan") and cari(items, "lokasi"):
            ok = cari(items, "ok", tepat=True)
            if ok:
                ketuk(device, ok)
            return {"lead_id": lead, "status": "gagal",
                    "alasan": "koordinat lokasi kosong; buka ulang form dengan "
                              "izin lokasi (cold start) lalu kirim lagi"}

        # Dialog izin lokasi WebView: CANCEL / OK.
        if cari(items, "allow access to your geolocation"):
            ok = cari(items, "ok", tepat=True)
            if ok:
                ketuk(device, ok)
                time.sleep(1.5)
                continue

        # Variasi dialog izin lain yang mungkin muncul.
        for label in ("while using the app", "only this time", "allow"):
            izin = cari(items, label, tepat=True)
            if izin:
                ketuk(device, izin)
                time.sleep(1.5)
                break
        else:
            if cari(items, "processing"):
                time.sleep(2)
                continue
            # Sudah kembali ke daftar setelah dialog ditutup.
            if cari(items, "pending saya") and not cari(items, "kirim", tepat=True):
                return {"lead_id": lead, "status": "terkirim",
                        "konfirmasi": "kembali ke daftar"}

        # Tombol Kirim tidak merespons (tap meleset / halaman bergeser):
        # tekan ulang maksimal 2x, hanya kalau masih di form dan tidak sedang
        # "processing" — supaya tidak dobel submit.
        if (percobaan < 3 and time.time() - mulai > 20 * percobaan
                and cari(items, "processing") is None):
            ulang = cari(items, "kirim", tepat=True)
            if ulang:
                ketuk(device, ulang)
                percobaan += 1
                continue

        time.sleep(0.8)

    ak.simpan_bukti(device, f"kirim-{lead or 'lead'}-timeout", items)
    return {"lead_id": lead, "status": "tidak terkonfirmasi",
            "alasan": f"tidak ada konfirmasi dalam {timeout} detik"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("device")
    ap.add_argument("--lead", help="LEAD-ID yang sedang dibuka (untuk log)")
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--cek", action="store_true",
                    help="hanya periksa field wajib, jangan tekan Kirim")
    args = ap.parse_args()

    if args.cek:
        hasil = periksa(args.device, args.lead)
    else:
        hasil = kirim(args.device, args.lead, args.timeout)
    print(json.dumps(hasil, ensure_ascii=False))
    sys.exit(0 if hasil["status"] in ("terkirim", "siap") else 1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Isi bagian "Form Customer" pada halaman Visit To Customer milik lead OPEN.

Yang diisi:
  - Nama Depan                         -> "No Cst"
  - Apakah anda memiliki layanan ...?  -> hanya diisi "No" bila masih kosong.
    Kalau sudah dijawab "Yes" sebelum automation berjalan, jawaban itu
    dipertahankan dan cabang Yes diisi. Automation TIDAK pernah memilih "Yes".
  - Aspirasi Biaya Berlangganan ...    -> "201,000-210,000"   (cabang No)
  - Result                             -> "Belum Bersedia"

Kalau jawabannya sudah "Yes", field tambahan diisi:
  - Apakah Pernah Berlangganan XL HOME -> "No"
  - Mengapa Berhenti Berlangganan ...  -> "Issue Layanan/Qualitas"
  - Berlangganan layanan internet FTTH -> "Indihome"
  - Kecepatan layanan internet FTTH    -> "< 5 Mbps"
  - Biaya Berlangganan ... incl. Tax   -> "< 50,000"

Catatan penting:
  * Skrip ini TIDAK pernah menekan tombol "Kirim".
  * Isian yang sudah berisi nilai lain tidak ditimpa, supaya data pelanggan
    yang sudah diisi manual tidak hilang.
  * Setelah selesai, layar dikembalikan ke dekat "Foto Lokasi" agar alur kamera
    (tools/kamera.py) bisa lanjut tanpa perlu menggulir dari bawah.

Pemakaian:
  isi_form.py <device> --lead LEAD-20261204-54029
  NAMA_DEPAN="No Cst" ASPIRASI_BIAYA="201,000-210,000" \
      RESULT_TARGET="Belum Bersedia" \
      isi_form.py emulator-5554 --lead LEAD-...
"""
from __future__ import annotations

import argparse
import csv
import datetime
import json
import os
import re
import sys
import time
from pathlib import Path

import ambil_koordinat as ak

BUG_LOG = Path(__file__).resolve().parent.parent / "data" / "log" / "bug-result-info.csv"
# Kejadian opsi dropdown yang hilang/berubah (bug app). Dipakai untuk memutuskan
# nilai cadangan dan bahan laporan ke tim aplikasi.
BUG_OPSI_LOG = Path(__file__).resolve().parent.parent / "data" / "log" / "bug-opsi-dropdown.csv"
LEAD_ID: str | None = None

NAMA_DEPAN = os.environ.get("NAMA_DEPAN", "No Cst")
# Hanya dipakai kalau field layanan masih kosong. Automation tidak pernah
# memilih "Yes" sendiri; cabang Yes hanya diikuti bila sudah dijawab manual.
LAYANAN_KOSONG = "No"
ASPIRASI = os.environ.get("ASPIRASI_BIAYA", "201,000-210,000")
# App memakai pemisah ribuan koma ("201,000-210,000"); terima juga versi titik
# supaya nilai dari catatan manual tetap dikenali.
ASPIRASI_ALIASES = [
    x for x in os.environ.get("ASPIRASI_ALIAS", "201.000-210.000").split("|") if x
]
# Kalau app tidak lagi menawarkan target (mis. daftar opsi berubah jadi
# "…-150,000" lalu "51,000-100,000"), pakai opsi cadangan ini. Isi beberapa
# opsi dipisah "|", mis. ASPIRASI_CADANGAN="< 50,000|51,000-100,000".
# Default "< 50,000": opsi yang dipakai lead yang sudah terkirim, dan Aspirasi
# ternyata WAJIB diisi saat Kirim (kalau kosong app menolak: "lengkapi field
# mandatory"). Override lewat env kalau butuh nilai lain.
ASPIRASI_CADANGAN = [
    x for x in os.environ.get("ASPIRASI_CADANGAN", "< 50,000").split("|")
    if x.strip()
]
RESULT_TARGET = os.environ.get("RESULT_TARGET", "Belum Bersedia")
# Kalau suatu saat app punya opsi "Belum tersedia", itu tetap dikenali.
RESULT_ALIASES = [x for x in os.environ.get("RESULT_ALIAS", "Belum tersedia").split("|") if x]

# Bug app (Des 2026): memilih Result "Belum Bersedia" otomatis menulis
# "Unproper building" ke kolom Result Info. Kolom itu tidak wajib, jadi nilai
# auto-fill itu dikosongkan lagi. Isian manual dengan nilai lain tidak
# disentuh; nilai bug bisa diubah lewat RESULT_INFO_BUG.
RESULT_INFO_BUG = os.environ.get("RESULT_INFO_BUG", "Unproper building")
RESULT_INFO_BUG_ALIASES = [
    x for x in os.environ.get(
        "RESULT_INFO_BUG_ALIAS", "Unproper building|Unproper Building"
    ).split("|") if x
]
RESULT_INFO_KOSONG = os.environ.get("RESULT_INFO_KOSONG", "1") == "1"

# Field tambahan saat "Apakah anda memiliki layanan internet dirumah?" = Yes.
# Nilai default memakai teks opsi persis dari app.
PERNAH_XL = os.environ.get("PERNAH_XL_HOME", "No")
MENGAPA_BERHENTI = os.environ.get("MENGAPA_BERHENTI", "Issue Layanan/Qualitas")
PROVIDER_FTTH = os.environ.get("PROVIDER_FTTH", "Indihome")
KECEPATAN_FTTH = os.environ.get("KECEPATAN_FTTH", "< 5 Mbps")
BIAYA_FTTH = os.environ.get("BIAYA_FTTH", "< 50,000")
MENGAPA_ALIASES = [
    x for x in os.environ.get(
        "MENGAPA_ALIAS",
        "Issues Layanan/Qualitas|Issue Layanan/Kualitas|Issues Layanan/Kualitas",
    ).split("|") if x
]
KECEPATAN_ALIASES = [
    x for x in os.environ.get("KECEPATAN_ALIAS", "<5 Mbps").split("|") if x
]
BIAYA_ALIASES = [
    x for x in os.environ.get("BIAYA_ALIAS", "<50.000|< 50.000|<50,000").split("|") if x
]

# Teks bantuan kecil di bawah field; bukan nilai isian.
BUKAN_NILAI = {"mandatory", "clear", "change", "kirim", "wajib diisi"}


# Padanan jawaban ya/tidak. App kadang memakai "Tidak"/"Belum Pernah"
# walaupun data kita "No" (atau sebaliknya).
ALIAS_NO = [x for x in os.environ.get(
    "NO_ALIAS", "No|Tidak|Tidak Pernah|Belum|Belum Pernah|Bukan"
).split("|") if x]
ALIAS_YES = [x for x in os.environ.get(
    "YES_ALIAS", "Yes|Ya|Sudah|Pernah|Sudah Pernah"
).split("|") if x]


def dengan_alias(targets: list[str]) -> list[str]:
    """Tambahkan padanan ya/tidak supaya dropdown tetap bisa diisi.

    Contoh: target "No" juga mencari "Tidak"/"Belum Pernah"; target "Yes"
    juga mencari "Ya"/"Sudah".
    """
    hasil = list(targets)
    for t in targets:
        n = norm(t)
        if n in ("no", "tidak", "tidak pernah", "belum", "belum pernah"):
            hasil += ALIAS_NO
        elif n in ("yes", "ya", "sudah", "pernah"):
            hasil += ALIAS_YES
    keluar, terlihat = [], set()
    for t in hasil:
        k = norm(t)
        if k and k not in terlihat:
            terlihat.add(k)
            keluar.append(t)
    return keluar


def norm(text: str) -> str:
    """Rapikan teks OCR: spasi, bintang wajib, dan huruf besar/kecil."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    return t.strip("* ").strip().lower()


def find_label(items: list[dict], prefixes: tuple[str, ...],
               ymin: int = 200, ymax: int = 2250) -> dict | None:
    for it in items:
        if not (ymin <= it["y"] <= ymax):
            continue
        t = norm(it["text"])
        for p in prefixes:
            if t.startswith(p):
                return it
    return None


def find_result_label(items: list[dict], ymin: int = 200, ymax: int = 2250) -> dict | None:
    for it in items:
        if not (ymin <= it["y"] <= ymax):
            continue
        if norm(it["text"]) == "result":
            return it
    return None


def find_kirim(items: list[dict]) -> list[dict]:
    return [it for it in items if norm(it["text"]) == "kirim"]


def guard_tap(items: list[dict], x: float, y: float) -> None:
    """Batalkan tap yang terlalu dekat dengan tombol Kirim."""
    for k in find_kirim(items):
        if (k["x"] - 80 <= x <= k["x"] + k["w"] + 80
                and k["y"] - 120 <= y <= k["y"] + k["h"] + 120):
            raise SystemExit(
                f"BATAL: tap ({x:.0f},{y:.0f}) terlalu dekat tombol Kirim "
                f"({k['x']},{k['y']},{k['w']}x{k['h']})"
            )
    if not (0 < x < 1080 and 150 < y < 2300):
        raise SystemExit(f"BATAL: tap ({x:.0f},{y:.0f}) di luar area aman layar")


def tap(device: str, x: float, y: float) -> None:
    ak.adb(device, "shell", "input", "tap", str(int(x)), str(int(y)))


def swipe(device: str, x1: int, y1: int, x2: int, y2: int, ms: int = 500) -> None:
    ak.adb(device, "shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))


def screen(device: str) -> list[dict]:
    return ak.ocr_screen(device)


def keyboard_shown(device: str) -> bool:
    out = ak.adb(device, "shell", "dumpsys", "input_method").decode("utf-8", "ignore")
    return "mInputShown=true" in out


def hide_keyboard(device: str) -> None:
    for _ in range(2):
        if not keyboard_shown(device):
            return
        ak.adb(device, "shell", "input", "keyevent", "4")
        time.sleep(0.5)


def at_top(items: list[dict]) -> bool:
    return bool(find_label(items, ("assignment id",), 150, 1200)
                and find_label(items, ("homepass id",), 150, 1600))


def scroll_to_top(device: str, max_steps: int = 15) -> list[dict]:
    """Naik ke awal form. Berhenti sebelum menggulir di posisi paling atas
    supaya WebView tidak memicu pull-to-refresh."""
    items = screen(device)
    for _ in range(max_steps):
        if at_top(items):
            return items
        swipe(device, 540, 1250, 540, 1600, 500)  # 350 px, konservatif
        time.sleep(0.7)
        items = screen(device)
    return items


def ensure_form_open(device: str, items: list[dict]) -> list[dict]:
    """Buka bagian "Form Customer" kalau masih tertutup.

    Kalau bagian ini terbuka, "Nama Depan" ada tepat di bawah header. Kalau
    tertutup, yang terlihat di bawah header adalah tombol Change/Kirim, jadi
    header aman diketuk untuk membuka (bukan menutup).
    """
    for _ in range(25):
        if find_label(items, ("nama depan",)):
            return items
        hdr = find_label(items, ("form customer",))
        if hdr:
            kirim = [k for k in find_kirim(items) if 0 < k["y"] - hdr["y"] < 600]
            change = find_label(items, ("change",), hdr["y"], hdr["y"] + 600)
            if kirim or change:
                x = hdr["x"] + hdr["w"] // 2
                y = hdr["y"] + hdr["h"] // 2
                guard_tap(items, x, y)
                tap(device, x, y)
                time.sleep(2.0)
                items = screen(device)
                continue
        swipe(device, 540, 2000, 540, 1500, 450)
        time.sleep(0.8)
        items = screen(device)
    return items


def scroll_down_to(device: str, prefixes: tuple[str, ...], max_steps: int = 30,
                   result: bool = False) -> tuple[list[dict], dict]:
    """Gulir ke bawah sampai label terlihat di area yang aman untuk di-tap."""
    for _ in range(max_steps):
        items = screen(device)
        lab = find_result_label(items) if result else find_label(items, prefixes)
        if lab:
            if lab["y"] < 350:
                swipe(device, 540, 1250, 540, 1550, 450)  # naik sedikit
                time.sleep(0.6)
                continue
            if lab["y"] > 1750:
                swipe(device, 540, 2000, 540, 1650, 450)  # turun sedikit
                time.sleep(0.6)
                continue
            return items, lab
        swipe(device, 540, 2000, 540, 1350, 500)
        time.sleep(0.8)
    raise SystemExit(f"GAGAL: label {prefixes[0]!r} tidak ditemukan di form")


def field_value(items: list[dict], label: dict) -> str:
    """Nilai yang terlihat di kotak isian tepat di bawah label."""
    kandidat = [
        it for it in items
        if label["y"] + 15 <= it["y"] <= label["y"] + 165
        and norm(it["text"]) not in BUKAN_NILAI
        and norm(it["text"]) != norm(label["text"])
    ]
    kandidat.sort(key=lambda it: it["y"])
    return kandidat[0]["text"].strip() if kandidat else ""


def tap_box(device: str, items: list[dict], label: dict) -> None:
    x = 540
    y = label["y"] + label["h"] + 60
    guard_tap(items, x, y)
    tap(device, x, y)


def refresh_label(device: str, prefixes: tuple[str, ...],
                  result: bool = False) -> tuple[list[dict], dict]:
    """Cari label field; kalau tidak terbaca, tutup keyboard lalu coba sekali lagi.

    Keyboard Gboard yang melayang (floating) menutupi sisi kiri layar, sehingga
    label seperti "Nama Depan" hanya terbaca "epan". BACK menutup panel itu
    tanpa meninggalkan halaman, jadi layak dicoba sebelum menyerah.
    """
    for coba in range(2):
        items = screen(device)
        lab = find_result_label(items) if result else find_label(items, prefixes)
        if lab:
            return items, lab
        if coba == 0 and keyboard_shown(device):
            ak.adb(device, "shell", "input", "keyevent", "4")
            time.sleep(0.6)
            continue
        break
    raise SystemExit(f"GAGAL: label {prefixes[0]!r} hilang dari layar")


def baca_nilai(device: str, prefixes: tuple[str, ...], result: bool = False) -> str:
    """Gulir ke label lalu kembalikan nilai field yang sedang tersimpan."""
    items, lab = scroll_down_to(device, prefixes, result=result)
    if keyboard_shown(device):
        hide_keyboard(device)
        items, lab = refresh_label(device, prefixes, result=result)
    return field_value(items, lab)


def kosongkan_kolom(device: str, prefixes: tuple[str, ...]) -> None:
    """Pilih semua isi kolom yang sedang fokus, lalu hapus."""
    items, lab = refresh_label(device, prefixes)
    tap_box(device, items, lab)
    time.sleep(0.8)
    ak.adb(device, "shell", "input", "keycombination", "113", "29")  # CTRL+A
    time.sleep(0.3)
    ak.adb(device, "shell", "input", "keyevent", "67")  # DEL
    time.sleep(0.4)


def ketik_ke_kolom(device: str, prefixes: tuple[str, ...], value: str) -> None:
    """Fokuskan kolom lalu ketik nilainya."""
    for attempt in range(2):
        items, lab = refresh_label(device, prefixes)
        tap_box(device, items, lab)
        time.sleep(0.9)
        if keyboard_shown(device):
            break
        # Ketukan kadang meleset sedikit; coba 30 px lebih ke bawah.
        y = lab["y"] + lab["h"] + 90
        guard_tap(items, 540, y)
        tap(device, 540, y)
        time.sleep(0.9)
        if keyboard_shown(device):
            break
    else:
        raise SystemExit(f"GAGAL: kolom {prefixes[0]!r} tidak bisa difokuskan")

    ak.adb(device, "shell", "input", "text", value.replace(" ", "%s"))
    time.sleep(0.6)
    hide_keyboard(device)
    time.sleep(0.5)


def fill_text(device: str, prefixes: tuple[str, ...], value: str) -> str:
    items, lab = scroll_down_to(device, prefixes)
    if keyboard_shown(device):
        # Keyboard yang masih terbuka menutupi kolom; huruf pada keyboard
        # (mis. "Y") bisa ikut terbaca sebagai isi kolom.
        hide_keyboard(device)
        items, lab = refresh_label(device, prefixes)
    lama = field_value(items, lab)
    if lama:
        if norm(lama) == norm(value):
            return "sudah"
        print(f"  {prefixes[0]!r} sudah berisi {lama!r}; tidak ditimpa.", file=sys.stderr)
        return "dilewati"

    ketik_ke_kolom(device, prefixes, value)
    items, lab = refresh_label(device, prefixes)
    baru = field_value(items, lab)
    if norm(baru) != norm(value):
        # Autofill atau ketukan meleset bisa menyisipkan teks lain. Bersihkan
        # sekali lalu ketik ulang sebelum menyerah.
        print(f"  {prefixes[0]!r} terbaca {baru!r}; bersihkan dan ulangi.",
              file=sys.stderr)
        kosongkan_kolom(device, prefixes)
        ketik_ke_kolom(device, prefixes, value)
        items, lab = refresh_label(device, prefixes)
        baru = field_value(items, lab)
        if norm(baru) != norm(value):
            raise SystemExit(
                f"GAGAL: {prefixes[0]!r} terbaca {baru!r}, seharusnya {value!r}"
            )
    return "diisi"


def _teks(items: list[dict]) -> set[str]:
    return {norm(i["text"]) for i in items if (i.get("text") or "").strip()}


def cari_kandidat(items: list[dict], lab: dict, targets: list[str]) -> list[tuple[dict, str]]:
    kandidat = []
    for target in targets:
        for it in items:
            if norm(it["text"]) != norm(target):
                continue
            # Jangan memilih label field itu sendiri.
            if it["y"] == lab["y"] and it["x"] == lab["x"]:
                continue
            kandidat.append((it, target))
    return kandidat


def _jumlah_window(device: str) -> int:
    out = ak.adb(device, "shell", "dumpsys", "window", "windows")
    if isinstance(out, bytes):
        out = out.decode("utf-8", "ignore")
    return (out or "").count("Window #")


def _cari_opsi(device: str, lab: dict, targets: list[str]):
    items = screen(device)
    kandidat = cari_kandidat(items, lab, targets)
    return items, kandidat


def buka_dropdown(device: str, items: list[dict], lab: dict,
                  targets: list[str], agresif: bool = False
                  ) -> tuple[list[dict], list[tuple[dict, str]], bool]:
    """Buka dropdown dengan tangga pemulihan (bug app WebView).

    Langkah dicoba berurutan; berhenti di langkah pertama yang memunculkan
    opsi. `agresif` (fase BUG) menambah long-press dan percobaan ulang.
    """
    awal_window = _jumlah_window(device)
    tinggi = int(lab.get("h") or 40)
    x_tengah = 540
    y_kotak = lab["y"] + tinggi + 60
    y_panah = lab["y"] + tinggi + 45

    def cek(sabar: float = 2.5):
        batas = time.time() + sabar
        while time.time() < batas:
            time.sleep(0.5)
            baru, kandidat = _cari_opsi(device, lab, targets)
            if kandidat:
                return baru, kandidat, True
        return None, [], False

    def coba(aksi, sabar: float = 2.5):
        aksi()
        return cek(sabar)

    # 1. satu tap di kotak
    hasil = coba(lambda: (guard_tap(items, x_tengah, y_kotak),
                          tap(device, x_tengah, y_kotak)))
    if hasil[1]:
        return hasil
    # 2. tap panah kanan
    hasil = coba(lambda: tap(device, 980, y_panah))
    if hasil[1]:
        return hasil
    # 3. tap label lalu kotak
    hasil = coba(lambda: (tap(device, x_tengah, lab["y"] + tinggi // 2),
                          time.sleep(0.3),
                          tap(device, x_tengah, y_kotak)))
    if hasil[1]:
        return hasil
    # 4. keyboard: fokus + DPAD_CENTER
    hasil = coba(lambda: (tap(device, x_tengah, y_kotak),
                          time.sleep(0.4),
                          ak.adb(device, "shell", "input", "keyevent", "23")))
    if hasil[1]:
        return hasil

    if agresif:
        # 5. long-press kotak
        hasil = coba(lambda: ak.adb(
            device, "shell", "input", "swipe", str(x_tengah), str(y_kotak),
            str(x_tengah), str(y_kotak), "700"), sabar=3.0)
        if hasil[1]:
            return hasil
        # 6. tap kotak dua kali dengan jeda (select butuh fokus dulu)
        hasil = coba(lambda: (tap(device, x_tengah, y_kotak),
                              time.sleep(0.8),
                              tap(device, x_tengah, y_kotak)), sabar=3.0)
        if hasil[1]:
            return hasil

    # popup terdeteksi lewat window baru walau teks belum terbaca?
    items_baru = screen(device)
    popup = _jumlah_window(device) > awal_window or _teks(items_baru) != _teks(items)
    return items_baru, [], popup


def fill_dropdown(device: str, prefixes: tuple[str, ...], targets: list[str],
                  result: bool = False, wajib: bool = True) -> str:
    items, lab = scroll_down_to(device, prefixes, result=result)
    if keyboard_shown(device):
        hide_keyboard(device)
        items, lab = refresh_label(device, prefixes, result=result)
    lama = field_value(items, lab)
    if lama:
        if any(norm(lama) == norm(t) for t in targets):
            return "sudah"
        print(f"  {prefixes[0]!r} sudah berisi {lama!r}; tidak diubah.", file=sys.stderr)
        return "dilewati"

    items, lab = refresh_label(device, prefixes, result=result)
    # Cari target asli dulu, lalu padanannya (No -> Tidak/Belum Pernah, dst.).
    items, kandidat, popup = buka_dropdown(
        device, items, lab, dengan_alias(targets),
        agresif=os.environ.get("RMP_BUG_LADDER") == "1")

    if not kandidat:
        terlihat = ", ".join(sorted({it["text"].strip() for it in items
                                     if 400 < it["y"] < 1200 and it["text"].strip()}))
        if not wajib:
            # Bug app: opsi berubah/hilang. Simpan bukti (dropdown masih
            # terbuka), catat, tutup popup, lalu lanjut tanpa menggagalkan lead.
            tag = f"opsi-{prefixes[0].replace(' ', '-')}-{LEAD_ID or 'lead'}"
            ak.simpan_bukti(device, tag, items)
            catat_bug_opsi(prefixes[0], targets, terlihat, "kosong", device)
            # BACK hanya kalau popup benar-benar terbuka; kalau tidak, BACK
            # akan keluar dari form.
            if popup:
                ak.adb(device, "shell", "input", "keyevent", "4")
            print(f"  PERINGATAN: opsi {targets} tidak ada pada "
                  f"{prefixes[0]!r}; field dibiarkan kosong. "
                  f"Yang terlihat: {terlihat or '-'}", file=sys.stderr)
            if "*" in (lab.get("text") or ""):
                # Field wajib app yang tidak bisa dibuka/diisi: jangan lanjut
                # memotret/menekan Kirim (pasti ditolak) — tandai perlu manual.
                print(f"BUG_FORM: field wajib {prefixes[0]!r} tidak bisa "
                      f"dibuka/dipilih (app bug); lead perlu manual",
                      file=sys.stderr)
                raise SystemExit(20)
            return "tidak ada"
        # Tutup popup dengan back supaya tidak ada tap liar, lalu laporkan.
        if popup:
            ak.adb(device, "shell", "input", "keyevent", "4")
        raise SystemExit(
            f"GAGAL: opsi {targets} tidak ditemukan pada {prefixes[0]!r}. "
            f"Yang terlihat: {terlihat or '-'}"
        )

    # Teks opsi popup menjorok ke kanan (x >= 120), sedangkan nilai field rata
    # kiri (x ~ 66-83). Ini penting untuk nilai pendek seperti "No", supaya
    # tidak menekan tulisan "No" milik field lain yang sudah ada.
    kandidat.sort(key=lambda p: (p[0]["x"] < 120, p[0]["y"]))
    opsi, dipilih = kandidat[0]

    x = opsi["x"] + opsi["w"] // 2
    y = opsi["y"] + opsi["h"] // 2
    guard_tap(items, x, y)
    tap(device, x, y)
    time.sleep(1.2)

    items, lab = refresh_label(device, prefixes, result=result)
    baru = field_value(items, lab)
    if norm(baru) != norm(dipilih):
        raise SystemExit(
            f"GAGAL: {prefixes[0]!r} terbaca {baru!r}, seharusnya {dipilih!r}"
        )
    if norm(dipilih) != norm(targets[0]):
        print(f"  PERINGATAN: {prefixes[0]!r} memakai opsi cadangan "
              f"{dipilih!r} (target {targets[0]!r} tidak ada).", file=sys.stderr)
        catat_bug_opsi(prefixes[0], targets, baru, f"cadangan:{dipilih}", device)
    return "diisi"


def nilai_field(device: str, label: str) -> str | None:
    """Nilai field dari hierarki UI: teks non-kosong pertama setelah label.

    Jalan untuk EditText (Nama Depan) maupun dropdown (Result). Tidak
    bergantung posisi gulir karena uiautomator memuat semua node form.
    """
    root = ak.dump_ui(device)
    if root is None:
        return None
    nodes = list(root.iter("node"))
    target = norm(label)
    for i, n in enumerate(nodes):
        teks = norm(n.get("text") or "")
        if not teks:
            continue
        cocok = teks == target or (label.endswith("...") and teks.startswith(target))
        if not cocok:
            continue
        for nxt in nodes[i + 1:i + 6]:
            t = (nxt.get("text") or "").strip()
            if t:
                return t
        return ""
    return None


def nilai_field_awalan(device: str, awalan: str) -> str | None:
    """Nilai field yang labelnya berawalan `awalan` (label OCR sering dipotong).

    None = field tidak ada di form; "" = ada tapi kosong.
    """
    root = ak.dump_ui(device)
    if root is None:
        return None
    nodes = list(root.iter("node"))
    target = norm(awalan)
    for i, n in enumerate(nodes):
        teks = norm(n.get("text") or "")
        if not teks or not teks.startswith(target):
            continue
        for nxt in nodes[i + 1:i + 6]:
            nilai = (nxt.get("text") or "").strip()
            if nilai:
                return nilai
        return ""
    return None


def hitung_foto_ui(device: str, label: str = "Foto Lokasi") -> int | None:
    """Jumlah foto N/5 setelah label Foto Lokasi (dari hierarki UI)."""
    root = ak.dump_ui(device)
    if root is None:
        return None
    nodes = list(root.iter("node"))
    target = norm(label)
    for i, n in enumerate(nodes):
        teks = norm(n.get("text") or "")
        if not (teks == target or teks.startswith(target)):
            continue
        for nxt in nodes[i + 1:i + 12]:
            m = re.fullmatch(r"\s*([0-5])/5\s*", nxt.get("text") or "")
            if m:
                return int(m.group(1))
        return None
    return None


def baca_result_info(device: str) -> str | None:
    """Baca isi Result Info dari hierarki UI (bukan hint/placeholder)."""
    root = ak.dump_ui(device)
    if root is None:
        return None
    nodes = list(root.iter("node"))
    for i, n in enumerate(nodes):
        if norm(n.get("text") or "") != "result info":
            continue
        for nxt in nodes[i + 1:i + 5]:
            if (nxt.get("class") or "").endswith("EditText"):
                return (nxt.get("text") or "").strip()
        return ""
    return None


def cek_wajib(device: str) -> dict:
    """Validasi field wajib sebelum Kirim (form Des 2026).

    Assignment ID & Homepass ID diisi app. Yang harus dipastikan automation:
    Nama Depan, Aspirasi Biaya (app menolak dengan "lengkapi field mandatory"
    bila kosong), minimal 1 Foto Lokasi, dan Result. Result Info hanya dicatat
    karena read-only.
    """
    masalah = []
    nama = nilai_field(device, "Nama Depan")
    if not nama:
        masalah.append("Nama Depan kosong")
    # Aspirasi Biaya ternyata wajib diisi app ("lengkapi field mandatory").
    # Hanya diperiksa kalau field-nya memang ada (form lama).
    aspirasi = nilai_field_awalan(device, "aspirasi biaya")
    if aspirasi == "":
        masalah.append("Aspirasi Biaya kosong")
    foto = hitung_foto_ui(device)
    if not foto:
        masalah.append(f"Foto Lokasi {foto or 0}/5")
    result = nilai_field(device, "Result")
    target = {norm(x) for x in [RESULT_TARGET] + RESULT_ALIASES}
    if not result:
        masalah.append("Result kosong")
    elif norm(result) not in target:
        masalah.append(f"Result {result!r} bukan {RESULT_TARGET!r}")
    return {
        "nama_depan": nama,
        "foto_lokasi": f"{foto or 0}/5",
        "result": result,
        "result_info": status_result_info(device),
        "masalah": masalah,
    }


def catat_bug_result_info(lead: str | None, device: str, nilai: str) -> None:
    """Flow penanganan bug: simpan setiap kejadian Result Info auto-fill."""
    try:
        BUG_LOG.parent.mkdir(parents=True, exist_ok=True)
        baru = not BUG_LOG.exists()
        with BUG_LOG.open("a", encoding="utf-8") as f:
            if baru:
                f.write("waktu,lead_id,nilai,perangkat\n")
            stamp = datetime.datetime.now().isoformat(timespec="seconds")
            f.write(f"{stamp},{lead or '?'},{nilai},{device}\n")
    except OSError as e:
        print(f"  gagal mencatat bug result info: {e}", file=sys.stderr)


def catat_bug_opsi(field: str, target: list[str], terlihat: str,
                   hasil: str, device: str) -> None:
    """Catat opsi dropdown yang tidak ada/berubah ke CSV (bug app)."""
    try:
        BUG_OPSI_LOG.parent.mkdir(parents=True, exist_ok=True)
        baru = not BUG_OPSI_LOG.exists()
        with BUG_OPSI_LOG.open("a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if baru:
                w.writerow(["waktu", "lead_id", "field", "target",
                            "opsi_terlihat", "hasil", "perangkat"])
            w.writerow([
                datetime.datetime.now().isoformat(timespec="seconds"),
                LEAD_ID or "?", field, "|".join(target), terlihat, hasil, device,
            ])
    except OSError as e:
        print(f"  gagal mencatat bug opsi: {e}", file=sys.stderr)


def status_result_info(device: str) -> str:
    """Baca Result Info; tandai kalau masih berisi nilai auto-fill bug app.

    Field ini read-only (tidak bisa diketik/dikosongkan dari automation),
    jadi nilai hanya dicatat untuk laporan/gate.
    """
    nilai = baca_result_info(device)
    if not nilai:
        return "kosong"
    if any(norm(nilai) == norm(b) for b in RESULT_INFO_BUG_ALIASES):
        print(f"  'result info' diisi app: {nilai!r} (read-only, tidak bisa "
              "diubah automation).", file=sys.stderr)
        return f"auto: {nilai}"
    return nilai


def scroll_to_foto(device: str, max_steps: int = 20) -> None:
    """Kembalikan layar ke dekat "Foto Lokasi" untuk alur kamera.

    Cari ke bawah dulu (aman, tidak memicu pull-to-refresh), lalu ke atas
    kalau ternyata posisi layar sudah melewati bagian foto.
    """
    for arah in ("bawah", "atas"):
        for _ in range(max_steps):
            items = screen(device)
            lab = find_label(items, ("foto lokasi",))
            if lab and 300 <= lab["y"] <= 1800:
                return
            if arah == "bawah":
                if find_kirim(items):  # sudah di dasar form
                    break
                swipe(device, 540, 2000, 540, 1450, 500)  # turun halaman
            else:
                swipe(device, 540, 1300, 540, 1800, 500)  # naik halaman
            time.sleep(0.8)
    # Fallback: ke atas, biar kamera.py menggulir sendiri ke bawah.
    scroll_to_top(device)


def ada_teks(device: str, potongan: tuple[str, ...]) -> bool:
    """Cek teks di seluruh form (termasuk bagian yang sedang di luar layar).

    Dipakai untuk mengenali bentuk form lama/baru tanpa bergantung posisi
    gulir. OCR hanya membaca yang terlihat; uiautomator memuat semua label.
    """
    root = ak.dump_ui(device)
    if root is None:
        return False
    for n in root.iter("node"):
        t = norm(n.get("text") or n.get("content-desc") or "")
        if t and any(p in t for p in potongan):
            return True
    return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("device")
    ap.add_argument("--lead", help="LEAD-ID yang sedang dibuka (untuk verifikasi)")
    ap.add_argument("--nama-depan", default=NAMA_DEPAN)
    ap.add_argument("--aspirasi", default=ASPIRASI)
    ap.add_argument("--pernah-xl", default=PERNAH_XL)
    ap.add_argument("--mengapa-berhenti", default=MENGAPA_BERHENTI)
    ap.add_argument("--provider-ftth", default=PROVIDER_FTTH)
    ap.add_argument("--kecepatan-ftth", default=KECEPATAN_FTTH)
    ap.add_argument("--biaya-ftth", default=BIAYA_FTTH)
    ap.add_argument("--result", default=RESULT_TARGET)
    args = ap.parse_args()

    global LEAD_ID
    LEAD_ID = args.lead

    device = args.device
    items = scroll_to_top(device)

    # Jangan isi form yang salah: halaman Edit Homepass punya field "Leads ID"
    # dan bagian Form Customer lama. Kalau ini terjadi, batalkan dengan jelas.
    teks_halaman = " ".join(i["text"].lower() for i in ak.ocr_screen(device))
    if ("edit homepass" in teks_halaman or "leads id" in teks_halaman) \
            and "visit to" not in teks_halaman:
        ak.simpan_bukti(device, f"isi-form-{args.lead or 'lead'}-halaman-salah",
                        ak.ocr_screen(device))
        raise SystemExit("GAGAL: halaman Edit Homepass, bukan Visit To Customer; "
                         "isi form dibatalkan")

    # Pastikan form yang terbuka memang milik lead yang diminta.
    if args.lead:
        terlihat = ak.lead_on_screen(device)
        if terlihat and terlihat != args.lead:
            raise SystemExit(f"GAGAL: form milik {terlihat}, bukan {args.lead}")
        if not terlihat:
            print(f"PERINGATAN: LEAD ID tidak terbaca; lanjut untuk {args.lead}", file=sys.stderr)

    items = ensure_form_open(device, items)
    if not find_label(items, ("nama depan",)):
        raise SystemExit("GAGAL: bagian Form Customer tidak bisa dibuka")

    hasil = {
        "lead_id": args.lead or ak.lead_on_screen(device),
    }
    hasil["nama_depan"] = fill_text(device, ("nama depan",), args.nama_depan)

    # Bentuk form berubah (Des 2026): pertanyaan lama "Apakah anda memiliki
    # layanan internet dirumah?" diganti dropdown "Status Berlangganan
    # Internet" (Yes/No). Dukung keduanya agar perangkat lama tetap jalan.
    layanan_baru = ada_teks(device, ("status berlangganan internet",))
    prefix_layanan = ("status berlangganan internet",) if layanan_baru \
        else ("apakah anda memiliki layanan",)

    # Baca jawaban layanan SEBELUM diisi. Automation hanya mengisi "No" kalau
    # field masih kosong; jawaban "Yes" yang sudah ada tidak pernah diubah.
    layanan_awal = baca_nilai(device, prefix_layanan)
    if layanan_awal:
        hasil["layanan"] = "sudah"
        layanan_aktual = layanan_awal
    else:
        hasil["layanan"] = fill_dropdown(device, prefix_layanan, [LAYANAN_KOSONG])
        layanan_aktual = LAYANAN_KOSONG
    hasil["layanan_field"] = prefix_layanan[0]

    if norm(layanan_aktual) == "yes":
        # Field cabang Yes bersifat opsional saat Kirim (lihat cek_wajib);
        # jangan gagalkan lead kalau app mengubah daftar opsinya.
        if os.environ.get("RMP_PAUSE_DROPDOWN") == "1":
            print("  [debug] berhenti 90 dtk sebelum dropdown 'pernah berlangganan'",
                  file=sys.stderr)
            time.sleep(90)
        hasil["pernah_xl"] = fill_dropdown(
            device, ("apakah pernah berlangganan",), [args.pernah_xl],
            wajib=False,
        )
        hasil["mengapa_berhenti"] = fill_dropdown(
            device, ("mengapa berhenti berlangganan",),
            [args.mengapa_berhenti] + MENGAPA_ALIASES, wajib=False,
        )
        hasil["provider_ftth"] = fill_dropdown(
            device, ("berlangganan layanan internet ftth",), [args.provider_ftth],
            wajib=False,
        )
        hasil["kecepatan_ftth"] = fill_dropdown(
            device, ("kecepatan layanan internet ftth",),
            [args.kecepatan_ftth] + KECEPATAN_ALIASES, wajib=False,
        )
        hasil["biaya_ftth"] = fill_dropdown(
            device, ("biaya berlangganan internet ftth",),
            [args.biaya_ftth] + BIAYA_ALIASES, wajib=False,
        )
    elif prefix_layanan[0] == "apakah anda memiliki layanan":
        # "Aspirasi Biaya" hanya ada di form lama. Tidak wajib saat Kirim,
        # jadi jangan gagalkan lead kalau daftar opsi app berubah.
        hasil["aspirasi"] = fill_dropdown(
            device, ("aspirasi biaya",),
            [args.aspirasi] + ASPIRASI_ALIASES + ASPIRASI_CADANGAN,
            wajib=False,
        )

    hasil["result"] = fill_dropdown(
        device, ("result",), [args.result] + RESULT_ALIASES, result=True
    )

    # Bug app: memilih Result "Belum Bersedia" mengisi Result Info dengan
    # "Unproper building". Kolom read-only, jadi nilainya hanya dicatat.
    if RESULT_INFO_KOSONG:
        info = status_result_info(device)
        hasil["result_info"] = info
        if info.startswith("auto:"):
            catat_bug_result_info(hasil.get("lead_id"), device, info[5:].strip())

    scroll_to_foto(device)
    print(json.dumps(hasil, ensure_ascii=False))


if __name__ == "__main__":
    main()

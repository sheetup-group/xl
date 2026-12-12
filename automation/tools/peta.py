#!/usr/bin/env python3
"""Peta layar + lompat cepat ke kartu lead di daftar "Pending Saya" MateLine.

Kenapa modul ini ada
--------------------
Daftar Pending Saya bisa berisi 20+ kartu, dan dulu setiap lead dicari dengan
memindai layar demi layar memakai OCR (±3,5 detik per layar, total ±57 detik).

Yang terukur di emulator Pixel 8 (1080x2400):
  * `uiautomator dump` (±2,4 dtk) memuat SELURUH daftar sekaligus: nomor lead,
    status (OPEN/VISITED), dan urutannya — tapi **koordinat y-nya basi** setelah
    digulir (bisa meleset 2-5 kartu dari yang terlihat). Jadi dump dipakai untuk
    urutan + status, BUKAN untuk posisi.
  * OCR layar (±1,2 dtk) akurat untuk posisi: nomor lead yang terlihat beserta
    y-nya. Ini yang dipakai sebagai penentu posisi.
  * Satu swipe panjang 2300->400 (1,2 dtk) menggulir ±2.150 px (≈2,4 kartu),
    konsisten karena tanpa lemparan — asalkan ada jeda 0,2 dtk antar swipe.
  * Swipe pendek mengikuti jari hampir 1:1, dipakai untuk koreksi halus.

Alur lompat:
  1. OCR layar → kartu mana yang terlihat, di y berapa
  2. dari urutan daftar, hitung jarak ke kartu tujuan, lalu swipe sekali
  3. OCR lagi, koreksi bila perlu (maksimal beberapa putaran)
  4. kartu tujuan terlihat → verifikasi status langsung dari chip di kartu itu,
     baru ketuk badan kartunya (lewat buka_lead yang sudah teruji)
  5. kalau peta meleset terus → jatuh ke pemindaian penuh OCR (cara lama)

Hasil peta disimpan di data/peta-daftar.json supaya lead berikutnya tidak
memindai ulang: urutan lead, status, dan kalibrasi "px per swipe".

Pemakaian:
  peta.py navigasi <device>                      → Homepage → daftar Pending Saya
  peta.py buka <device> <LEAD> [--hanya-open]    → lompat + ketuk kartu lead
  peta.py buka-open <device>                     → lead OPEN pertama
  peta.py daftar <device> [--status OPEN] [--batas N]
  peta.py pindai <device>                        → pindai penuh (OCR) lalu tulis peta
  peta.py info                                   → ringkas data/peta-daftar.json
  peta.py peta-ui                                → ringkas data/peta-ui.json

Kode keluar `buka`:
  0  kartu diketuk dan halaman lead terverifikasi
  2  lead ada tapi statusnya bukan OPEN (tidak diketuk)
  3  layar bukan daftar Pending Saya (pemanggil perlu navigasi / Maestro)
  1  gagal (tidak ditemukan, layar tidak terbaca, dst.)
"""
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import ambil_koordinat as ak

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(os.path.join(HERE, "..", "data"))
PETA = os.path.join(DATA, "peta-daftar.json")
PETA_UI = os.path.join(DATA, "peta-ui.json")

# Angka di bawah ini terukur, bukan tebakan:
#   ATAS  = y judul kartu pertama saat daftar berada di puncak
#   KARTU = jarak antar judul kartu (tinggi layout semua kartu sama)
#   GESER = perkiraan awal jarak gulir per swipe; dikalibrasi ulang setiap kali
#           lompatan berhasil (geser_px di peta-daftar.json)
ATAS = 699
KARTU = 882
GESER_AWAL = 2200.0
SWIPE_A, SWIPE_B, SWIPE_MS = 2300, 400, 1200
Y_TARGET = 900

# Chip status yang dikenal. Hanya teks ini yang dianggap status kartu, supaya
# teks lain di dalam kartu (mis. "BALI", "HOME") tidak tertukar jadi status.
STATUS_DIKENAL = {
    "OPEN", "VISITED", "ONGOING", "PENDING", "CLOSED", "DONE",
    "CANCELLED", "CANCELED", "REJECTED", "ASSIGNED", "PROCESSING",
    "EXPIRED", "HOLD", "SUBMITTED", "APPROVED",
}


# ---------------------------------------------------------------- baca layar

def dump(device):
    """Hierarki UI lengkap dalam satu panggilan adb (±2,4 dtk). None bila gagal.

    `exec-out uiautomator dump /dev/tty` mengirim XML langsung ke stdout; lebih
    hemat satu perjalanan adb daripada dump ke /sdcard lalu `cat`.
    """
    for _ in range(3):
        p = subprocess.run(
            ["adb", "-s", device, "exec-out", "uiautomator", "dump", "/dev/tty"],
            capture_output=True, timeout=25,
        )
        teks = p.stdout.decode("utf-8", "replace")
        awal = teks.find("<?xml")
        akhir = teks.rfind("</hierarchy>")
        if awal >= 0 and akhir > awal:
            try:
                return ET.fromstring(teks[awal:akhir + len("</hierarchy>")])
            except ET.ParseError:
                pass  # pohon UI berubah saat dibaca; ulangi
        time.sleep(0.3)
    return None


def teks_dump(root):
    return [(n.get("text") or "").strip() for n in root.iter("node")
            if (n.get("text") or "").strip()]


def node_teks(root, teks, tepat=True):
    """Cari node berteks (default sama persis) dan kembalikan bounds-nya."""
    for n in root.iter("node"):
        t = (n.get("text") or "").strip()
        cocok = (t == teks) if tepat else (teks.lower() in t.lower())
        if cocok:
            b = ak.bounds_of(n)
            if b:
                return b
    return None


def ketuk_bounds(device, b, catatan=""):
    x, y = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
    ak.adb(device, "shell", "input", "tap", str(x), str(y))
    if catatan:
        print(f"Ketuk {catatan} di ({x},{y})", file=sys.stderr)


def tangani_dialog(device, root):
    """Jawab dialog izin lokasi kalau sedang menutupi layar. True bila mengetuk."""
    teks = " ".join(teks_dump(root)).lower()
    if "geolocation" not in teks and "allow access" not in teks:
        return False
    titik = ak.tombol_izin(root)
    if not titik:
        return False
    ak.adb(device, "shell", "input", "tap", str(titik[0]), str(titik[1]))
    print("Popup izin lokasi: OK", file=sys.stderr)
    return True


def tangani_dialog_ocr(device, items):
    """Sama seperti tangani_dialog, tapi memakai hasil OCR (lebih cepat)."""
    teks = " ".join(i["text"] for i in items).lower()
    if "allow access to your geolocation" not in teks:
        return False
    return ak.jawab_izin_lokasi(device)


# ------------------------------------------------------------- daftar kartu

def baca_daftar(root):
    """Kartu lead di halaman "Pending Saya", urut seperti di DOM (atas→bawah).

    Nomor lead dan chip statusnya dipasangkan **berdasarkan urutan dokumen**
    (judul lalu status), bukan berdasarkan y: kartu di luar layar di-clamp ke
    y=132/2337 sehingga banyak kartu berbagi y yang sama dan pemasangan lewat y
    bisa menempelkan status kartu lain (mis. VISITED dianggap OPEN).

    Kembalikan None kalau layar ini bukan daftar (mis. halaman detail lead).
    """
    hasil = []
    menunggu_status = False
    for n in root.iter("node"):
        t = (n.get("text") or "").strip()
        if not t:
            continue
        bersih = t.replace(" ", "")
        if ak.LEAD_RE.fullmatch(bersih):
            hasil.append({"id": bersih, "status": "", "y": None})
            menunggu_status = True
            b = ak.bounds_of(n)
            if b:
                hasil[-1]["y"] = b[1]
            continue
        if menunggu_status and t in STATUS_DIKENAL:
            hasil[-1]["status"] = t
            menunggu_status = False

    if not hasil:
        return None
    if len(hasil) < 2 and "Pending Saya" not in " ".join(teks_dump(root)):
        return None  # halaman detail lead, bukan daftar
    return hasil


def layar(device):
    """Teks + posisi di layar lewat OCR (±1,2 dtk). Satu-satunya sumber posisi."""
    return ak.ocr_screen(device)


def cocok_id(teks, urutan):
    """Cocokkan teks OCR dengan nomor lead yang dikenal.

    OCR kadang salah baca satu digit; kalau nomor persis tidak dikenal, cocokkan
    lewat 5 digit terakhir asal hanya ada satu kandidat. Selain itu None.
    """
    m = ak.LEAD_RE.search(teks.replace(" ", ""))
    if not m:
        return None
    lead = m.group(0)
    if not urutan or lead in urutan:
        return lead
    ekor = lead[-5:]
    kandidat = [l for l in urutan if l[-5:] == ekor]
    return kandidat[0] if len(kandidat) == 1 else None


def posisi(items, urutan):
    """(offset gulir, {lead: item}) dari kartu-kartu yang benar-benar terlihat.

    offset = seberapa jauh daftar sudah digulir dari puncak (px).
    """
    terlihat = {}
    for i in items:
        lead = cocok_id(i["text"], urutan)
        if lead and lead not in terlihat:
            terlihat[lead] = i
    if not terlihat or not urutan:
        return None, terlihat
    atas = min(terlihat, key=lambda l: terlihat[l]["y"])
    try:
        k = urutan.index(atas)
    except ValueError:
        return None, terlihat
    return ATAS + KARTU * k - terlihat[atas]["y"], terlihat


# ------------------------------------------------------------------- swipe

def geser(device, kali, arah):
    """Gulir `kali` swipe panjang, satu perintah adb per swipe.

    Sengaja TIDAK digabung dalam satu `adb shell "a; b; c"`: swipe beruntun
    tanpa jeda saling menimpa animasi gulir WebView dan jaraknya kacau.
    Jarak 1900 px dengan durasi 1200 ms terukur 1.950-2.400 px per swipe
    (tanpa lemparan), cukup untuk lompatan jauh.
    """
    if kali <= 0:
        return
    a, b = (SWIPE_A, SWIPE_B) if arah == "turun" else (SWIPE_B, SWIPE_A)
    for _ in range(kali):
        ak.adb(device, "shell", "input", "swipe", "540", str(a), "540", str(b),
               str(SWIPE_MS))
        # Jeda 0,2 dtk wajib: swipe yang dijalankan beruntun tanpa jeda hanya
        # menggeser ±580 px (WebView belum selesai memproses gesture sebelumnya),
        # dengan jeda ini ±2.150 px per swipe.
        time.sleep(0.2)


def geser_halus(device, px):
    """Geser daftar sejauh kira-kira `px` (positif = ke bawah) dengan satu swipe pendek.

    Swipe pendek mengikuti jari hampir 1:1 (terukur: jari 400 px -> ±385 px,
    600 px -> 620-800 px), jadi koreksi kecil tidak perlu satu swipe penuh
    yang bisa melewati target.
    """
    if abs(px) < 80:
        return
    travel = max(180, min(1700, round(abs(px) / 1.15)))
    if px > 0:
        a, b = 2200, 2200 - travel
    else:
        a, b = 600, 600 + travel
    ak.adb(device, "shell", "input", "swipe", "540", str(a), "540", str(b), "900")


def ke_puncak(device, urutan, kali_maks=8):
    """Gulir ke puncak daftar tanpa overscroll (overscroll memicu pull-to-refresh)."""
    for _ in range(kali_maks):
        pos, _ = posisi(layar(device), urutan)
        if pos is None:
            return False
        if pos <= 60:
            return True
        if pos < 1900:
            geser_halus(device, -pos)   # sisa sedikit: koreksi halus, jangan lewat
            continue
        n = min(4, max(1, int(pos // GESER_AWAL)))
        geser(device, n, "naik")
    pos, _ = posisi(layar(device), urutan)
    return pos is not None and pos <= 150


# ------------------------------------------------------------------- indeks

def muat_indeks():
    try:
        with open(PETA, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def simpan_indeks(idx):
    os.makedirs(os.path.dirname(PETA), exist_ok=True)
    tmp = f"{PETA}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, PETA)


def ukuran_layar(device):
    out = ak.adb(device, "shell", "wm", "size").decode(errors="ignore")
    m = re.search(r"(\d+)x(\d+)", out)
    return [int(m.group(1)), int(m.group(2))] if m else None


_LAYAR = {}


def idx_layar(device):
    """(lebar, tinggi) perangkat, dibaca sekali saja per proses."""
    if device not in _LAYAR:
        _LAYAR[device] = ukuran_layar(device) or [1080, 2400]
    return _LAYAR[device]


def gabung_urutan(lama, baru):
    """Gabungkan urutan baru ke urutan lama tanpa membuang lead yang tak terlihat."""
    if not lama:
        return list(baru)
    if len(baru) >= len(lama):
        return list(baru)  # dump memuat seluruh daftar
    hasil = list(lama)
    for i, lead in enumerate(baru):
        if lead in hasil:
            continue
        pos = next((hasil.index(b) for b in baru[i + 1:] if b in hasil), len(hasil))
        hasil.insert(pos, lead)
    return hasil


def perbarui_peta(idx, device, daftar, lead_id=None, swipe_terukur=None,
                  geser_terukur=None):
    """Gabungkan hasil bacaan terbaru ke peta-daftar.json."""
    urutan = gabung_urutan(list(idx.get("urutan") or []), [j["id"] for j in daftar])
    status = dict(idx.get("status") or {})
    for j in daftar:
        if j["status"]:
            status[j["id"]] = j["status"]
    idx.update({
        "versi": 1,
        "dibuat": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "perangkat": device,
        "layar": idx.get("layar") or ukuran_layar(device),
        "kartu_px": KARTU,
        "atas_px": ATAS,
        "urutan": urutan,
        "status": status,
    })
    if geser_terukur and 1200 <= geser_terukur <= 3000:
        lama = float(idx.get("geser_px") or GESER_AWAL)
        idx["geser_px"] = round(0.5 * lama + 0.5 * geser_terukur)
    else:
        idx["geser_px"] = round(float(idx.get("geser_px") or GESER_AWAL))
    if lead_id and swipe_terukur is not None:
        idx.setdefault("swipe_terukur", {})[lead_id] = swipe_terukur
    simpan_indeks(idx)
    return idx


def catat_peta_ui(device, langkah):
    """Simpan peta alur navigasi (apa yang diketuk di layar mana)."""
    try:
        with open(PETA_UI, encoding="utf-8") as f:
            lama = json.load(f)
    except (OSError, ValueError):
        lama = {}
    data = {
        "dibuat": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "perangkat": device,
        "layar": lama.get("layar") or ukuran_layar(device),
        "alur": langkah,
    }
    os.makedirs(os.path.dirname(PETA_UI), exist_ok=True)
    tmp = f"{PETA_UI}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PETA_UI)


# ---------------------------------------------------------------- navigasi

def navigasi(device, batas=60.0):
    """Bawa aplikasi ke daftar "Pending Saya" memakai tap native (tanpa Maestro).

    Alur: Homepage (XL Home) → dashboard (LEAD) → menu LEAD (Pending Saya).
    Setiap langkah diputuskan dari teks yang benar-benar ada di layar; kalau
    layar tidak dikenali, kembalikan False supaya pemanggil memakai Maestro.
    Halaman dashboard memuat bertahap, jadi setelah mengetuk kita menunggu
    layar tujuan muncul dulu sebelum memutuskan lagi (tidak mengetuk berulang).
    """
    akhir = time.monotonic() + batas
    langkah = []
    harap, batas_harap = None, 0.0
    tidak_dikenal = 0
    tunggu_tile = 0
    while time.monotonic() < akhir:
        root = dump(device)
        if root is None:
            time.sleep(1)
            continue
        if tangani_dialog(device, root):
            time.sleep(0.5)
            continue
        daftar = baca_daftar(root)
        if daftar:
            catat_peta_ui(device, langkah + [{
                "layar": "Daftar Pending Saya",
                "teks": "LEAD-…",
                "jumlah_kartu": len(daftar),
            }])
            idx = muat_indeks()
            perbarui_peta(idx, device, daftar)
            time.sleep(0.6)  # beri WebView waktu menggambar sebelum OCR pertama
            return True

        teks = " ".join(teks_dump(root))
        rendah = teks.lower()
        if "pending saya" in rendah:
            kini = "menu"
        elif "xl home" in rendah:
            kini = "homepage"
        elif "leads" in rendah or "my leads" in rendah or "processing" in rendah:
            kini = "dashboard"
        else:
            kini = None

        if kini is None:
            # WebView kosong/sedang transisi: wajar, tunggu sebentar.
            tidak_dikenal += 1
            if tidak_dikenal >= 10:
                return False
            time.sleep(0.8)
            continue
        tidak_dikenal = 0

        if harap and kini != harap and time.monotonic() < batas_harap:
            time.sleep(0.8)  # layar tujuan belum selesai dimuat
            continue
        harap = None

        if kini == "menu":
            b = node_teks(root, "Pending Saya")
            if b:
                ketuk_bounds(device, b, "Pending Saya")
                langkah.append({"layar": "Menu LEAD", "teks": "Pending Saya",
                                "titik": [(b[0] + b[2]) // 2, (b[1] + b[3]) // 2]})
                harap, batas_harap = "daftar", time.monotonic() + 7
                time.sleep(2.8)
                continue
        elif kini == "homepage":
            b = node_teks(root, "XL Home")
            if b:
                ketuk_bounds(device, b, "XL Home")
                langkah.append({"layar": "Homepage MateLine", "teks": "XL Home",
                                "titik": [(b[0] + b[2]) // 2, (b[1] + b[3]) // 2]})
                harap, batas_harap = "dashboard", time.monotonic() + 8
                time.sleep(2.8)
                continue
        elif kini == "dashboard":
            # Tile "LEAD" (bukan "LEADS"/"My Leads") muncul setelah dashboard siap.
            b = node_teks(root, "LEAD")
            if b:
                ketuk_bounds(device, b, "LEAD")
                langkah.append({"layar": "Dashboard XL Home", "teks": "LEAD",
                                "titik": [(b[0] + b[2]) // 2, (b[1] + b[3]) // 2]})
                harap, batas_harap = "menu", time.monotonic() + 6
                tunggu_tile = 0
                time.sleep(2.8)
                continue
            tunggu_tile += 1
            # Dashboard memuat statistik dulu, tile grid (POS/APARTMENT/…/LEAD)
            # baru muncul setelah ±10-18 detik di WebView.
            if tunggu_tile >= 22:
                # Ketuk posisi tile LEAD di grid (kolom kanan baris tile).
                lebar, tinggi = idx_layar(device)
                x, y = int(lebar * 0.84), int(tinggi * 0.516)
                print(f"Peta: tile LEAD tidak terbaca, ketuk titik ({x},{y})",
                      file=sys.stderr)
                ak.adb(device, "shell", "input", "tap", str(x), str(y))
                langkah.append({"layar": "Dashboard XL Home", "teks": "LEAD (titik)",
                                "titik": [x, y]})
                harap, batas_harap = "menu", time.monotonic() + 6
                tunggu_tile = 0
                time.sleep(2.8)
                continue
            time.sleep(0.8)  # dashboard masih memuat; tunggu tile LEAD
            continue
        return False
    return False


# --------------------------------------------------------------- buka lead

def buka(device, lead_id, hanya_open=False):
    """Lompat ke kartu lead di daftar, verifikasi status, lalu ketuk.

    Posisi selalu dari OCR (akurat); urutan daftar dari dump/indeks. Peta hanya
    mempercepat, tidak pernah menggantikan verifikasi: status di kartu dibaca
    ulang tepat sebelum mengetuk, dan halaman hasil ketukan dicek nomor lead-nya.
    """
    idx = muat_indeks()
    urutan = list(idx.get("urutan") or [])
    geser_px = float(idx.get("geser_px") or GESER_AWAL)
    sebelum = None   # (offset, swipe bertanda) untuk kalibrasi
    total = 0        # swipe bertanda dari posisi awal (positif = ke bawah)
    diam = 0         # putaran berturut-turut tanpa gerak

    for ronde in range(8):
        items = layar(device)
        if tangani_dialog_ocr(device, items):
            continue

        teks_layar = " ".join(i["text"] for i in items).lower()
        if "assignment id" in teks_layar or "visit to customer" in teks_layar:
            # Halaman detail lead sedang terbuka; jangan mengetuk apa pun.
            print("Peta: halaman lead sedang terbuka, perlu navigasi.",
                  file=sys.stderr)
            sys.exit(3)

        pos, terlihat = posisi(items, urutan)
        # Kartu bisa diketuk bila judulnya masih di area daftar. Titik ketuk
        # dijepit di buka_lead, jadi judul di dekat tepi atas/bawah tetap aman.
        if lead_id in terlihat and terlihat[lead_id]["y"] <= 2100:
            status = ak.buka_lead(device, lead_id, hanya_open=hanya_open)
            idx.setdefault("status", {})[lead_id] = status
            perbarui_peta(idx, device, [], lead_id=lead_id, swipe_terukur=total)
            return status

        if not terlihat or lead_id not in urutan:
            # Layar tidak dikenali, daftar berubah, atau lead baru: baca dump.
            root = dump(device)
            if root is None:
                sys.exit("GAGAL: layar tidak terbaca (uiautomator dump gagal)")
            if tangani_dialog(device, root):
                continue
            daftar = baca_daftar(root)
            if daftar is None:
                print("Peta: bukan daftar Pending Saya, perlu navigasi.",
                      file=sys.stderr)
                sys.exit(3)
            idx = perbarui_peta(idx, device, daftar)
            urutan = list(idx.get("urutan") or [])
            if lead_id not in urutan:
                # Dump/indeks bisa parsial (daftar virtual atau baru di-refresh
                # setelah submit) — jangan langsung menyerah. Keluar dari loop
                # dan pindai OCR penuh (fallback di bawah).
                print(f"Peta: {lead_id} belum ada di indeks; pindai penuh.",
                      file=sys.stderr)
                break
            continue

        if pos is None:
            sys.exit("GAGAL: posisi daftar tidak terbaca")

        # Kalibrasi jarak gulir nyata dari putaran sebelumnya.
        if sebelum:
            offset_lama, swipe_lama = sebelum
            if swipe_lama:
                terukur = (pos - offset_lama) / swipe_lama
                if 1500 <= terukur <= 3000:
                    geser_px = 0.5 * geser_px + 0.5 * terukur
                    idx["geser_px"] = round(geser_px)
                    simpan_indeks(idx)
            sebelum = None

        target = urutan.index(lead_id)
        selisih = (ATAS + KARTU * target - Y_TARGET) - pos
        if selisih < 0:
            # Jangan melewati puncak daftar: overscroll memicu pull-to-refresh.
            selisih = max(selisih, -pos)

        if abs(selisih) < 80:
            # Sudah di posisi teoretis tapi kartu belum terlihat: peta/urutan
            # mungkin meleset. Dua kali diam -> pindai penuh.
            diam += 1
            if diam >= 2:
                break
            time.sleep(0.5)
            continue
        diam = 0

        if abs(selisih) < 1900:
            print(f"Peta: {lead_id} koreksi halus {selisih}px", file=sys.stderr)
            geser_halus(device, selisih)
            sebelum = None
        else:
            arah = "turun" if selisih > 0 else "naik"
            kali = max(1, min(8, round(abs(selisih) / geser_px)))
            print(f"Peta: {lead_id} belum terlihat; geser {kali}x {arah} "
                  f"(selisih {selisih}px, {geser_px:.0f}px/swipe)", file=sys.stderr)
            geser(device, kali, arah)
            sebelum = (pos, kali if arah == "turun" else -kali)
            total += kali if arah == "turun" else -kali

    # Peta tidak cukup: kembali ke cara lama (pindai OCR layar demi layar).
    print("Peta: lompatan tidak berhasil, pindai penuh (OCR).", file=sys.stderr)
    ke_puncak(device, urutan)
    status = ak.buka_lead(device, lead_id, hanya_open=hanya_open)
    root = dump(device)
    if root is not None:
        daftar = baca_daftar(root) or []
        if daftar:
            perbarui_peta(idx, device, daftar, lead_id=lead_id)
    return status


def buka_open(device):
    """Buka lead OPEN pertama di daftar; cetak nomornya."""
    idx = muat_indeks()
    urutan = list(idx.get("urutan") or [])
    status_peta = dict(idx.get("status") or {})

    if not urutan:
        root = dump(device)
        if root is None:
            sys.exit("GAGAL: layar tidak terbaca")
        daftar = baca_daftar(root)
        if daftar is None:
            sys.exit(3)
        idx = perbarui_peta(idx, device, daftar)
        urutan = list(idx.get("urutan") or [])
        status_peta = dict(idx.get("status") or {})

    for lead in urutan:
        if status_peta.get(lead, "OPEN") != "OPEN":
            continue
        try:
            status = buka(device, lead, hanya_open=True)
        except SystemExit as e:
            if e.code == 2:
                continue  # ternyata bukan OPEN; coba kandidat berikutnya
            raise
        print(lead)
        return lead
    sys.exit("GAGAL: tidak ada lead berstatus OPEN di Pending Saya")


def daftar_lead(device, status=None, batas=None):
    """Baca seluruh daftar dari satu dump (±3 dtk); cetak lead, satu per baris."""
    root = dump(device)
    if root is None:
        sys.exit("GAGAL: layar tidak terbaca")
    daftar = baca_daftar(root)
    if daftar is None:
        sys.exit(3)
    idx = muat_indeks()
    perbarui_peta(idx, device, daftar)
    hasil = []
    for j in daftar:
        if status and j["status"] != status:
            continue
        hasil.append(j["id"])
        if batas and len(hasil) >= batas:
            break
    print(f"{len(daftar)} lead terbaca, {len(hasil)} dipilih", file=sys.stderr)
    return hasil


def pindai_penuh(device):
    """Pindai penuh dengan OCR (cara lama) lalu tulis ulang peta dari hasilnya."""
    idx = muat_indeks()
    urutan = list(idx.get("urutan") or [])
    ke_puncak(device, urutan)
    hasil = ak.pindai_daftar(device, status=None)  # [(lead, status)] sekali gulir
    urutan = [lead for lead, _ in hasil]
    idx.update({
        "versi": 1,
        "dibuat": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "perangkat": device,
        "layar": idx.get("layar") or ukuran_layar(device),
        "kartu_px": KARTU,
        "atas_px": ATAS,
        "urutan": urutan,
        "status": {lead: st for lead, st in hasil},
    })
    idx["geser_px"] = round(float(idx.get("geser_px") or GESER_AWAL))
    simpan_indeks(idx)
    print(f"Pindai penuh: {len(urutan)} lead", file=sys.stderr)
    print("\n".join(lead for lead, st in hasil if st == "OPEN"))


# ---------------------------------------------------------------------- CLI

def perintah_info():
    idx = muat_indeks()
    if not idx:
        print("Belum ada peta. Jalankan: peta.py daftar <device>")
        return
    terukur = idx.get("swipe_terukur") or {}
    status = idx.get("status") or {}
    print(f"perangkat : {idx.get('perangkat')}  layar {idx.get('layar')}")
    print(f"dibuat    : {idx.get('dibuat')}   {len(idx.get('urutan') or [])} lead")
    print(f"kalibrasi : {idx.get('geser_px')} px/swipe  (kartu {idx.get('kartu_px')} px)")
    print(f"{'lead':24s} {'status':8s} {'swipe':>5s}")
    geser_px = float(idx.get("geser_px") or GESER_AWAL)
    for k, lead in enumerate(idx.get("urutan") or []):
        swipe = max(0, round((ATAS + KARTU * k - Y_TARGET) / geser_px))
        print(f"{lead:24s} {status.get(lead, '?'):8s} {swipe:>5} "
              f"{terukur.get(lead, '')}")


def perintah_peta_ui():
    try:
        with open(PETA_UI, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        print("Belum ada peta UI. Jalankan: peta.py navigasi <device>")
        return
    print(f"perangkat : {data.get('perangkat')}  layar {data.get('layar')}")
    print(f"dibuat    : {data.get('dibuat')}")
    for n, l in enumerate(data.get("alur") or [], 1):
        titik = l.get("titik") or "-"
        print(f"{n}. {l.get('layar'):20s} tap {l.get('teks'):14s} di {titik}")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "info":
        perintah_info()
        return
    if cmd == "peta-ui":
        perintah_peta_ui()
        return
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    device = sys.argv[2]

    if cmd == "navigasi":
        sys.exit(0 if navigasi(device) else 1)
    if cmd == "buka":
        if len(sys.argv) < 4:
            sys.exit(__doc__)
        status = buka(device, sys.argv[3], hanya_open="--hanya-open" in sys.argv[4:])
        print(status)
        return
    if cmd == "buka-open":
        buka_open(device)
        return
    if cmd == "daftar":
        status = None
        batas = None
        sisa = sys.argv[3:]
        if "--status" in sisa:
            status = sisa[sisa.index("--status") + 1]
        if "--batas" in sisa:
            batas = int(sisa[sisa.index("--batas") + 1])
        print("\n".join(daftar_lead(device, status=status, batas=batas)))
        return
    if cmd == "pindai":
        pindai_penuh(device)
        return
    sys.exit(__doc__)


if __name__ == "__main__":
    main()

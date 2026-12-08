#!/usr/bin/env python3
"""Baca Building Longitude & Building Latitude dari form Edit Homepass yang sedang terbuka.

Form ini WebView yang tidak terbaca lewat aksesibilitas, jadi nilainya diambil dari
screenshot + OCR lokal (tools/ocr, macOS Vision). Hanya membaca: tidak mengetik,
tidak menyimpan, tidak menekan tombol apa pun selain menggulir.

Pemakaian:
  ambil_koordinat.py lead <device>                         → cetak nomor LEAD di layar
  ambil_koordinat.py daftar-open <device>                  → baca seluruh "Pending Saya" sekali (dump), cetak lead OPEN
  ambil_koordinat.py buka-lead <device> <lead_id>          → lompat cepat ke kartu lead itu, verifikasi status, ketuk, cek Assignment ID
  ambil_koordinat.py buka-kamera <device>                  → di Visit To Customer: buka kamera "Foto Lokasi"
  ambil_koordinat.py tap-edit <device>                     → ketuk tombol "Edit Homepass" (cari lewat OCR)
  ambil_koordinat.py jawab-izin <device>                   → tekan OK pada dialog izin lokasi (native)
  ambil_koordinat.py koordinat <device> <lead_id> <csv>    → baca koordinat, tambah ke CSV
"""
import csv
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
OCR = os.path.join(HERE, "ocr")
NUM = re.compile(r"^-?\d{1,3}\.\d+$")
LABELS = {"building_longitude": "building longitude", "building_latitude": "building latitude"}


def adb(device, *args):
    return subprocess.run(["adb", "-s", device, *args], capture_output=True, check=True).stdout


def ocr_screen(device):
    png = adb(device, "exec-out", "screencap", "-p")
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(png)
        path = f.name
    try:
        out = subprocess.run([OCR, path], capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(path)
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def dump_ui(device):
    """Baca hierarki UI native (dialog izin, tombol sistem) lewat uiautomator."""
    for _ in range(5):
        p = subprocess.run(
            ["adb", "-s", device, "shell", "uiautomator", "dump", "/sdcard/window_dump.xml"],
            capture_output=True,
        )
        if p.returncode == 0:
            xml = adb(device, "exec-out", "cat", "/sdcard/window_dump.xml")
            try:
                return ET.fromstring(xml)
            except ET.ParseError:
                pass  # UI berubah saat dump; coba lagi
        time.sleep(0.4)
    return None


def bounds_of(node):
    m = re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", node.get("bounds", ""))
    return tuple(map(int, m.groups())) if m else None


def tombol_izin(root):
    """Titik tengah tombol positif dialog izin (native android:id/button1 = OK)."""
    nodes = list(root.iter("node"))
    # Android AlertDialog: button1 = tombol positif, button2 = CANCEL.
    for n in nodes:
        if (n.get("resource-id") or "").rsplit("/", 1)[-1] == "button1":
            b = bounds_of(n)
            if b:
                return ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2)
    # Cadangan: tombol berteks OK / ALLOW.
    for n in nodes:
        if (n.get("text") or "").strip().lower() in ("ok", "allow"):
            b = bounds_of(n)
            if b:
                return ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2)
    return None


def jawab_izin_lokasi(device, batas=5.0):
    """Tekan OK pada dialog "Allow access to your geolocation information?".

    Dialog ini native, tapi teksnya terbaca OCR (0,4-0,6 detik) jauh lebih
    cepat daripada `uiautomator dump` (2,4 detik). uiautomator hanya dipakai
    sebagai cadangan kalau tombolnya tidak terbaca OCR.
    Setelah mengetuk, dialog dipastikan hilang; kalau masih ada, diketuk ulang.
    Tidak melakukan apa pun (return False) bila dialog tidak muncul.
    """
    akhir = time.monotonic() + batas
    diketuk = False
    while True:
        terakhir = ocr_screen(device)
        pesan = next((i for i in terakhir
                      if "allow access to your geolocation" in i["text"].lower()), None)
        if pesan:
            tengah_pesan = pesan["y"] + pesan["h"] // 2
            kandidat = [
                i for i in terakhir
                if i["text"].strip().strip("*").lower() in ("ok", "allow")
            ]
            tombol = min(
                kandidat,
                key=lambda i: abs((i["y"] + i["h"] // 2) - tengah_pesan),
                default=None,
            )
            # Jangan menebak kalau teks "OK" yang terbaca jauh dari dialog.
            if tombol and abs((tombol["y"] + tombol["h"] // 2) - tengah_pesan) > 800:
                tombol = None
            titik = None
            if tombol:
                titik = (tombol["x"] + tombol["w"] // 2, tombol["y"] + tombol["h"] // 2)
            else:
                root = dump_ui(device)
                if root is not None:
                    titik = tombol_izin(root)
            if titik:
                adb(device, "shell", "input", "tap", str(titik[0]), str(titik[1]))
                diketuk = True
        elif diketuk:
            return True
        if time.monotonic() >= akhir:
            # Dialog tidak muncul (atau tidak mau hilang): jangan menebak.
            return diketuk
        time.sleep(0.5)


def tunggu_sampai(device, cek, batas=2.4, jeda=0.4):
    """Baca layar berulang sampai `cek(layar)` true atau batas waktu habis.

    Menggantikan pola `sleep 2` + satu OCR: kalau halaman sudah terbuka lebih
    cepat, hasilnya langsung dikembalikan tanpa menunggu 2 detik penuh.
    """
    akhir = time.monotonic() + batas
    layar = ocr_screen(device)
    while True:
        hasil = cek(layar)
        if hasil:
            return layar, hasil
        if time.monotonic() >= akhir:
            return layar, None
        time.sleep(jeda)
        layar = ocr_screen(device)


def simpan_bukti(device, tag, items):
    """Simpan screenshot + hasil OCR saat gagal, supaya penyebabnya bisa dicek."""
    folder = os.path.abspath(os.path.join(HERE, "..", "data", "log"))
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = os.path.join(folder, f"gagal-{tag}-{stamp}")
    try:
        with open(base + ".png", "wb") as f:
            f.write(adb(device, "exec-out", "screencap", "-p"))
        with open(base + ".json", "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        print(f"Bukti kegagalan disimpan: {base}.png / .json", file=sys.stderr)
    except Exception as e:  # jangan menutupi error asli
        print(f"Gagal menyimpan bukti: {e}", file=sys.stderr)


def value_below(items, label):
    """Nilai angka tepat di bawah label (dalam kotak isian di bawahnya)."""
    lab = next((i for i in items if i["text"].strip().lower() == label), None)
    if not lab:
        return None
    below = [i for i in items
             if 0 < i["y"] - lab["y"] < 160 and abs(i["x"] - lab["x"]) < 200
             and NUM.match(i["text"].replace(" ", ""))]
    below.sort(key=lambda i: i["y"])
    return below[0]["text"].replace(" ", "") if below else None


LEAD_RE = re.compile(r"LEAD-\d{8}-\d+")


def lead_on_screen(device):
    for i in ocr_screen(device):
        m = LEAD_RE.search(i["text"].replace(" ", ""))
        if m:
            return m.group(0)
    return ""


def tunggu_form_edit(device, batas=8.0):
    """Tunggu halaman Edit Homepass termuat. Lebih toleran daripada sleep 4 detik
    tetap, dan langsung lanjut begitu form terbaca."""
    akhir = time.monotonic() + batas
    while True:
        items = ocr_screen(device)
        teks = " ".join(i["text"] for i in items).lower()
        if "leads id" in teks or "building latitude" in teks or "building longitude" in teks:
            return items
        if time.monotonic() >= akhir:
            return items
        time.sleep(0.5)


def tap_edit_homepass(device):
    """Ketuk tombol "Edit Homepass" sesuai posisi hasil OCR. Tidak pernah mengetuk "Kirim"."""
    for _ in range(4):
        items = ocr_screen(device)
        btn = next((i for i in items if i["text"].strip().lower() == "edit homepass"), None)
        if btn:
            kirim = next((i for i in items if i["text"].strip().lower() == "kirim"), None)
            x, y = btn["x"] + btn["w"] // 2, btn["y"] + btn["h"] // 2
            if kirim and abs((kirim["y"] + kirim["h"] // 2) - y) < 40:
                sys.exit("GAGAL: posisi Edit Homepass terlalu dekat dengan Kirim, dibatalkan")
            adb(device, "shell", "input", "tap", str(x), str(y))
            return
        adb(device, "shell", "input", "swipe", "540", "1700", "540", "1000", "400")
        subprocess.run(["sleep", "1"])
    simpan_bukti(device, "tap-edit", items)
    sys.exit("GAGAL: tombol Edit Homepass tidak ditemukan")


def status_chip_near(items, item):
    """Cari chip status (mis. OPEN, VISITED) di sebelah kanan judul kartu lead."""
    cy = item["y"] + item["h"] // 2
    return next(
        (j for j in items
         if abs((j["y"] + j["h"] // 2) - cy) < 45
         and j["x"] > item["x"] + item["w"]
         and j["text"].strip().isupper()
         and j["text"].strip().isalpha()),
        None,
    )


def pindai_daftar(device, max_screens=60, batas=None, status=None):
    """Gulir daftar "Pending Saya" sampai habis; catat setiap lead + chip statusnya.

    Satu kali gulir dipakai untuk dua kebutuhan sekaligus (daftar OPEN dan peta
    urutan lead), jadi daftar tidak perlu dipindai dua kali.
    `status=None` berarti semua lead dikumpulkan apa pun statusnya.
    """
    hasil, terlihat, diam = [], [], 0
    for _ in range(max_screens):
        items = ocr_screen(device)
        baru = False
        for i in items:
            m = LEAD_RE.search(i["text"].replace(" ", ""))
            if not m:
                continue
            lead = m.group(0)
            if lead in terlihat:
                continue
            chip = status_chip_near(items, i)
            if not chip:
                continue
            terlihat.append(lead)
            baru = True
            st = chip["text"].strip()
            if status is None or st == status:
                hasil.append((lead, st))
                if batas and len(hasil) >= batas:
                    print(f"{len(terlihat)} lead terlihat, {len(hasil)} dipilih",
                          file=sys.stderr)
                    return hasil
        diam = 0 if baru else diam + 1
        if diam >= 3:  # 3 layar berturut-turut tanpa lead baru = sudah di bawah
            break
        adb(device, "shell", "input", "swipe", "540", "1900", "540", "700", "500")
        subprocess.run(["sleep", "1.2"])
    print(f"{len(terlihat)} lead terlihat, {len(hasil)} dipilih", file=sys.stderr)
    return hasil


def daftar_open(device, status="OPEN", max_screens=60, batas=None):
    """Nomor LEAD yang chip statusnya cocok (default OPEN), urut seperti di layar."""
    return [lead for lead, _ in
            pindai_daftar(device, max_screens=max_screens, batas=batas, status=status)]


def buka_lead(device, lead_id, max_screens=40, hanya_open=False):
    """Gulir daftar sampai judul kartu lead_id terlihat (OCR), ketuk badan kartunya,
    lalu pastikan halaman yang terbuka memang lead itu.

    Jika hanya_open=True, cek chip status pada kartu: tolak (exit 2) bila bukan OPEN.
    """
    # Jangan pernah percaya layar yang masih di "Edit Homepass": field "Leads ID"
    # di form itu bisa terbaca sebagai judul kartu lead dan membuat automation
    # mengisi form yang salah. Keluar dulu; kalau ternyata sudah mendarat di
    # halaman Visit To Customer lead yang diminta, langsung lanjut.
    for _ in range(3):
        items = ocr_screen(device)
        teks = " ".join(i["text"].lower() for i in items)
        if "edit homepass" not in teks and "leads id" not in teks:
            break
        print("Halaman Edit Homepass terdeteksi; kembali ke halaman lead.",
              file=sys.stderr)
        adb(device, "shell", "input", "keyevent", "4")
        time.sleep(1.2)
        items = ocr_screen(device)
        teks = " ".join(i["text"].lower() for i in items)
        ids = {m.group(0) for i in items
               for m in [LEAD_RE.search(i["text"].replace(" ", ""))] if m}
        if lead_id in ids and ("visit to" in teks or "assignment id" in teks):
            print(f"Sudah di halaman Visit To Customer {lead_id}.", file=sys.stderr)
            return "OPEN"
    diam, terakhir = 0, None
    for _ in range(max_screens):
        items = ocr_screen(device)
        judul = next((i for i in items if i["text"].replace(" ", "") == lead_id), None)
        if judul and judul["y"] < 2000:
            chip = status_chip_near(items, judul)
            status = chip["text"].strip() if chip else "UNKNOWN"
            if hanya_open and status != "OPEN":
                # Status di kartu dibaca langsung dari layar. Kalau tidak terbaca
                # sebagai OPEN, jangan diketuk: lebih baik dilewati daripada
                # membuka lead yang sudah pernah dikunjungi.
                print(f"DILEWATI: {lead_id} status di kartu: {status} (bukan OPEN)",
                      file=sys.stderr)
                sys.exit(2)
            # Badan kartu ("Region") ada tepat di bawah judul. Daftar yang baru dimuat kadang
            # belum merespons ketukan, jadi ketuk ulang sampai 3 kali. Cek layar langsung
            # (polling) supaya tidak menunggu 2 detik penuh bila halaman sudah terbuka.
            def sudah_di_lead(layar):
                teks = " ".join(i["text"] for i in layar)
                if not ("Visit To" in teks or "geolocation" in teks or "Assignment ID" in teks):
                    return False
                ids = {m.group(0) for i in layar for m in [LEAD_RE.search(i["text"].replace(" ", ""))] if m}
                if ids and lead_id not in ids:
                    sys.exit(f"GAGAL: yang terbuka {', '.join(sorted(ids))}, bukan {lead_id}")
                # Halaman bisa tampil sebelum Assignment ID ter-render: tunggu.
                return bool(ids)

            for coba in range(9):
                if coba % 3 == 0:
                    # Badan kartu ada di bawah judul. Kalau kartu tergulir ke
                    # atas/bawah, titik ketuk dijepit ke area daftar supaya
                    # tidak mengenai header aplikasi atau menu bawah.
                    tx = judul["x"] + judul["w"] // 2
                    ty = judul["y"] + judul["h"] + 70
                    ty = max(460, min(2280, ty))
                    adb(device, "shell", "input", "tap", str(tx), str(ty))
                layar, siap = tunggu_sampai(device, sudah_di_lead)
                if siap:
                    return status
            teks = " ".join(i["text"] for i in layar)
            simpan_bukti(device, f"buka-{lead_id}", layar)
            if "Visit To" in teks or "Assignment ID" in teks:
                sys.exit(f"GAGAL: Assignment ID tidak terbaca, tidak bisa memastikan {lead_id}")
            sys.exit(f"GAGAL: kartu {lead_id} diketuk tapi halaman lead tidak terbuka")
        tampak = tuple(sorted(m.group(0) for i in items for m in [LEAD_RE.search(i["text"].replace(" ", ""))] if m))
        diam = diam + 1 if tampak == terakhir else 0
        terakhir = tampak
        if diam >= 2:
            break
        adb(device, "shell", "input", "swipe", "540", "1700", "540", "900", "500")
        subprocess.run(["sleep", "1.2"])
    simpan_bukti(device, f"cari-{lead_id}", items)
    sys.exit(f"GAGAL: {lead_id} tidak ditemukan di Pending Saya")


def fokus(device):
    out = adb(device, "shell", "dumpsys", "window").decode(errors="ignore")
    m = re.search(r"mCurrentFocus=.*? ([\w.]+/[\w.$]+)", out)
    return m.group(1) if m else ""


def buka_kamera(device, max_screens=20):
    """Gulir form Visit To Customer, buka bagian "Form Customer" kalau tertutup,
    lalu ketuk kotak kamera di bawah "Foto Lokasi (kamera)". Tidak memotret, tidak mengirim."""
    sebelum = fokus(device)
    for _ in range(max_screens):
        items = ocr_screen(device)
        teks = {i["text"].strip() for i in items}
        lab = next((i for i in items if i["text"].strip().startswith("Foto Lokasi") and 250 < i["y"] < 1900), None)
        if lab:
            # Kotak kamera "0/5" ada di bawah label, agak ke kanan dari awal label.
            adb(device, "shell", "input", "tap", str(lab["x"] + 118), str(lab["y"] + lab["h"] + 130))
            for _ in range(5):
                subprocess.run(["sleep", "2"])
                f = fokus(device)
                if f and f != sebelum:
                    print(f"Kamera/izin terbuka: {f}")
                    return
            sys.exit("GAGAL: kotak kamera diketuk tapi tidak ada yang terbuka")
        header = next((i for i in items if i["text"].strip() == "Form Customer"), None)
        if header and "Nama Depan *" not in teks and not any(t.startswith("Nama Depan") for t in teks):
            # Bagian Form Customer masih tertutup: buka.
            adb(device, "shell", "input", "tap", str(header["x"] + header["w"] // 2), str(header["y"] + header["h"] // 2))
            subprocess.run(["sleep", "2"])
            continue
        adb(device, "shell", "input", "swipe", "540", "1800", "540", "1000", "400")
        subprocess.run(["sleep", "1.2"])
    sys.exit("GAGAL: kolom Foto Lokasi tidak ditemukan")


def pindai_koordinat(device, found, awal=None, langkah_maks=15):
    """Gulir form Edit Homepass sampai Building Longitude/Latitude terbaca OCR."""
    items = awal or []
    for langkah in range(langkah_maks):
        items = awal if (langkah == 0 and awal) else ocr_screen(device)
        awal = None
        for key, label in LABELS.items():
            if key not in found:
                v = value_below(items, label)
                if v:
                    found[key] = v
        if len(found) == len(LABELS):
            break
        adb(device, "shell", "input", "swipe", "540", "1700", "540", "1000", "400")
        subprocess.run(["sleep", "1"])
    return found, items


def main():
    if sys.argv[1] == "buka-kamera":
        buka_kamera(sys.argv[2])
        return
    if sys.argv[1] == "jawab-izin":
        ok = jawab_izin_lokasi(sys.argv[2])
        print("Popup izin lokasi: OK" if ok else "Popup izin lokasi: tidak muncul")
        return
    if sys.argv[1] == "buka-lead":
        # Lompat cepat + verifikasi (lihat tools/peta.py). Pindai penuh OCR
        # otomatis dipakai kalau peta meleset.
        import peta
        status = peta.buka(sys.argv[2], sys.argv[3],
                           hanya_open="--hanya-open" in sys.argv[4:])
        print(status)
        return
    if sys.argv[1] == "daftar-open":
        import peta
        sisa = sys.argv[3:]
        batas = None
        if "--satu" in sisa:
            batas = 1
        elif "--batas" in sisa:
            batas = int(sisa[sisa.index("--batas") + 1])
        print("\n".join(peta.daftar_lead(sys.argv[2], status="OPEN", batas=batas)))
        return
    if sys.argv[1] == "tap-edit":
        tap_edit_homepass(sys.argv[2])
        return
    if sys.argv[1] == "lead":
        print(lead_on_screen(sys.argv[2]))
        return
    device, lead_id, csv_path = sys.argv[2], sys.argv[3], sys.argv[4]
    found = {}
    # Form dibuka dari atas dan menampilkan "Leads ID": pastikan form ini milik lead yang diminta.
    awal = tunggu_form_edit(device)
    ids = {m.group(0) for i in awal for m in [LEAD_RE.search(i["text"].replace(" ", ""))] if m}
    if lead_id.startswith("LEAD-"):
        if ids and lead_id not in ids:
            sys.exit(f"GAGAL: form Edit Homepass milik {', '.join(sorted(ids))}, bukan {lead_id}")
        if not ids:
            print(f"PERINGATAN: Leads ID di form tidak terbaca, {lead_id} tidak bisa dicek", file=sys.stderr)
    elif len(ids) == 1:
        lead_id = ids.pop()
    found, items = pindai_koordinat(device, {}, awal)
    missing = [k for k in LABELS if k not in found]
    if missing:
        # OCR kadang melewatkan satu field (penyebab gagal LEAD-20261206-92154).
        # Naik ke atas form lalu pindai sekali lagi sebelum menyerah.
        for _ in range(6):
            adb(device, "shell", "input", "swipe", "540", "1200", "540", "1700", "450")
            subprocess.run(["sleep", "0.6"])
        found, items = pindai_koordinat(device, found)
        missing = [k for k in LABELS if k not in found]
    if missing:
        print(f"GAGAL: tidak menemukan {', '.join(missing)} di form Edit Homepass", file=sys.stderr)
        simpan_bukti(device, f"koordinat-{lead_id}", items)
        sys.exit(1)

    row = {"waktu": datetime.datetime.now().isoformat(timespec="seconds"), "lead_id": lead_id, **found}
    new = not os.path.exists(csv_path)
    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
    with open(csv_path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)
    print(json.dumps(row))


if __name__ == "__main__":
    main()

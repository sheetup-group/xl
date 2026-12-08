#!/usr/bin/env python3
"""Atur GPS emulator Android sesuai koordinat lead di automation/data/peta/<LEAD>.kml.

Mekanismenya sama dengan panel Location di Extended Controls emulator:
perintah konsol `geo fix <lon> <lat>` — jadi yang berubah lokasi perangkat,
bukan lokasi di dalam aplikasi.

Pemakaian:
  gps.py trigger <LEAD>          # dipanggil saat lead pending dibuka (cek OPEN, scrape jika belum ada, set & tahan GPS)
  gps.py --stop-tahan            # hentikan proses tahan GPS di latar belakang
  gps.py 101466                  # set GPS ke lead (nomor saja atau ID penuh)
  gps.py auto                    # baca lead dari layar, lalu set GPS-nya
  gps.py --daftar                # daftar lead + koordinat yang tersedia
  gps.py --sekarang              # baca GPS emulator saat ini
  gps.py --semua                 # set GPS berurutan untuk semua lead
  gps.py --semua --jeda 10       # ... dengan jeda 10 detik per lead
  gps.py --lat -8.693291597 --lon 115.188752   # koordinat langsung
  gps.py --kml lain.kml          # dari file KML mana pun
  gps.py --gabung                # satu KML berisi semua titik (untuk import)

Opsi umum:
  --automation-dir DIR  folder project automation (default ../automation)
  --peta DIR            folder KML (default <automation>/data/peta)
  --csv FILE            cadangan kalau KML tidak ada (default <automation>/data/koordinat.csv)
  --device ID           pilih perangkat (default: env DEVICE atau yang tersambung)
  --status STATUS       status lead saat trigger (hanya proses jika OPEN)
  --ulang N             kirim fix N kali (default 1)
  --tunggu N            tunggu sampai lokasi benar-benar berubah (detik, default 0)
  --tahan N             kirim ulang fix tiap detik selama N detik (background di mode trigger)
  --no-scrape           jangan jalankan run.sh bila KML belum ada

Kode keluar khusus mode `trigger`:
  0   GPS terpasang (dan ditahan bila --tahan > 0); layar lead siap dilanjutkan.
  2   Lead bukan berstatus OPEN; trigger dilewati.
  10  GPS terpasang, tetapi run.sh baru dijalankan sehingga layar perlu buka ulang lead.
"""
import csv
import glob
import os
import re
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_AUTOMATION_DIR = os.environ.get(
    "AUTOMATION_DIR",
    os.path.abspath(os.path.join(ROOT, "..", "automation")),
)
STATE_DIR = os.path.join(ROOT, "state")

SDK = os.environ.get("ANDROID_HOME") or os.path.expanduser("~/Library/Android/sdk")
ADB = os.path.join(SDK, "platform-tools", "adb")
if not os.path.exists(ADB):
    ADB = "adb"

EXIT_OK = 0
EXIT_ERR = 1
EXIT_NOT_OPEN = 2
EXIT_REOPEN_REQUIRED = 10


def default_paths(automation_dir):
    return (
        os.path.join(automation_dir, "data", "peta"),
        os.path.join(automation_dir, "data", "koordinat.csv"),
    )


def adb(*args, check=True, capture=True):
    cmd = [ADB] + list(args)
    return subprocess.run(
        cmd,
        check=check,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )


def pilih_device(arg=None):
    dev = arg or os.environ.get("DEVICE", "")
    if dev:
        return dev
    out = adb("devices").stdout.splitlines()[1:]
    for line in out:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            return parts[0]
    sys.exit("HP/emulator belum tersambung (adb devices kosong)")


def pastikan_emulator(dev):
    if not dev.startswith("emulator-"):
        sys.exit(f"{dev} bukan emulator. Perintah `geo fix` hanya ada di emulator.")
    return dev


# ---------- baca koordinat ----------

def baca_kml(path):
    """Ambil (lon, lat) pertama dari file KML satu titik."""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        isi = f.read()
    if isi.count("<coordinates>") != 1:
        return None          # file gabungan (banyak titik) → bukan satu lead
    m = re.search(r"<coordinates>\s*([-0-9.]+)\s*,\s*([-0-9.]+)", isi)
    if not m:
        return None
    lon, lat = float(m.group(1)), float(m.group(2))
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        return None
    return lon, lat


def muat_peta(folder):
    """{LEAD-ID: (lon, lat, sumber)} dari semua *.kml di folder."""
    data = {}
    for path in sorted(glob.glob(os.path.join(folder, "*.kml"))):
        lead = os.path.splitext(os.path.basename(path))[0]
        koord = baca_kml(path)
        if koord:
            data[lead] = (koord[0], koord[1], os.path.basename(path))
    return data


def muat_csv(path):
    """{LEAD-ID: (lon, lat, waktu)} — baris terakhir menang (data terbaru)."""
    data = {}
    if not os.path.exists(path):
        return data
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            try:
                lon = float(row["building_longitude"])
                lat = float(row["building_latitude"])
            except (KeyError, ValueError):
                continue
            if -180 <= lon <= 180 and -90 <= lat <= 90:
                data[row["lead_id"]] = (lon, lat, row.get("waktu", ""))
    return data


def cari_lead(kunci, peta, csv_data=None):
    """Cocokkan '101466' / 'LEAD-20261202-101466' / sebagian ID."""
    csv_data = csv_data or {}
    kunci = kunci.strip()
    if kunci in peta:
        lon, lat, _ = peta[kunci]
        return kunci, lon, lat
    if kunci in csv_data:
        lon, lat, _ = csv_data[kunci]
        return kunci, lon, lat
    semua_lead = set(peta) | set(csv_data)
    calon = [k for k in semua_lead if k.endswith("-" + kunci) or k == kunci]
    if len(calon) == 1:
        lead = calon[0]
        lon, lat = (peta[lead][:2] if lead in peta else csv_data[lead][:2])
        return lead, lon, lat
    if len(calon) > 1:
        sys.exit(f"Nomor {kunci} cocok dengan beberapa lead: {', '.join(sorted(calon))}")
    calon = sorted(k for k in semua_lead if kunci in k)
    if len(calon) == 1:
        lead = calon[0]
        lon, lat = (peta[lead][:2] if lead in peta else csv_data[lead][:2])
        return lead, lon, lat
    if len(calon) > 1:
        sys.exit(f"'{kunci}' cocok dengan beberapa lead: {', '.join(calon)}")
    return None


# ---------- kirim ke emulator ----------

def kirim_fix(dev, lon, lat, ulang=1):
    hasil = []
    for i in range(max(1, ulang)):
        r = adb("-s", dev, "emu", "geo", "fix", f"{lon:.7f}", f"{lat:.7f}", check=False)
        hasil.append((r.stdout or "").strip())
        if i + 1 < ulang:
            time.sleep(1)
    return hasil[-1] if hasil else ""


def baca_sekarang(dev):
    out = adb("-s", dev, "shell", "dumpsys", "location", check=False).stdout or ""
    for line in out.splitlines():
        m = re.search(r"last location=Location\[(gps|fused) ([-0-9.]+),([-0-9.]+)", line)
        if m:
            return m.group(1), float(m.group(2)), float(m.group(3))
    return None


def tampilkan(lead, lon, lat, sumber=""):
    print(
        f"{lead}: lat {lat}, lon {lon}"
        + (f"  ({sumber})" if sumber else "")
        + f"  https://www.google.com/maps?q={lat},{lon}"
    )


def lead_di_layar(dev, automation_dir):
    """Baca nomor LEAD yang sedang terbuka di layar lewat tools/ambil_koordinat.py."""
    skrip = os.path.join(automation_dir, "tools", "ambil_koordinat.py")
    r = subprocess.run([sys.executable, skrip, "lead", dev], text=True, capture_output=True, check=False)
    for baris in (r.stdout or "").splitlines():
        baris = baris.strip()
        if baris.startswith("LEAD-"):
            return baris
    return ""


def tunggu_lokasi(dev, lon, lat, batas):
    """Kirim ulang fix sampai dumpsys menunjukkan koordinat tujuan (atau batas habis)."""
    if batas <= 0:
        return None
    t0 = time.time()
    while time.time() - t0 < batas:
        pos = baca_sekarang(dev)
        if pos and abs(pos[1] - lat) < 1e-4 and abs(pos[2] - lon) < 1e-4:
            return time.time() - t0
        kirim_fix(dev, lon, lat)
        time.sleep(1.2)
    return None


def tahan_fix(dev, lon, lat, detik, interval=1.0):
    """Kirim fix berulang selama `detik` detik agar emulator tidak membuang lokasi."""
    akhir = time.time() + max(0.0, detik)
    while time.time() < akhir:
        kirim_fix(dev, lon, lat)
        time.sleep(interval)


# ---------- manajemen background tahan_fix ----------

def _pid_file(dev, state_dir=STATE_DIR):
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", dev)
    return os.path.join(state_dir, f"tahan-{safe}.pid")


def stop_tahan(dev=None, state_dir=STATE_DIR):
    """Hentikan proses tahan_fix di latar belakang untuk device (atau semua device)."""
    os.makedirs(state_dir, exist_ok=True)
    files = [_pid_file(dev, state_dir)] if dev else sorted(glob.glob(os.path.join(state_dir, "tahan-*.pid")))
    stopped = 0
    for path in files:
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            pid = None
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
                stopped += 1
            except ProcessLookupError:
                pass
            except PermissionError:
                pass
        try:
            os.unlink(path)
        except OSError:
            pass
    return stopped


def start_tahan_background(dev, lon, lat, detik, state_dir=STATE_DIR):
    """Jalankan daemon tahan_fix terpisah dan simpan PID-nya ke state_dir."""
    stop_tahan(dev, state_dir=state_dir)
    if detik <= 0:
        return None
    os.makedirs(state_dir, exist_ok=True)
    proc = subprocess.Popen(
        [
            sys.executable,
            os.path.abspath(__file__),
            "--tahan-daemon",
            dev,
            f"{lon:.7f}",
            f"{lat:.7f}",
            f"{detik:g}",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    with open(_pid_file(dev, state_dir), "w", encoding="utf-8") as f:
        f.write(str(proc.pid))
    return proc.pid


# ---------- trigger & ambil koordinat ----------

def mock_aktif(dev):
    """Paket pihak ketiga yang sedang mem-mock GPS (mis. com.locationchanger), atau None."""
    out = adb("-s", dev, "shell", "dumpsys", "location", check=False).stdout or ""
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if "provider [mock]:" in line:
            for nxt in lines[i + 1:i + 9]:
                m = re.search(r"identity=\d+/([\w.]+)", nxt)
                if m:
                    paket = m.group(1)
                    if paket not in ("android", "com.android.shell", "com.google.android.gms"):
                        return paket
    return None


def hentikan_mock(dev):
    """Hentikan aplikasi mock location yang menimpa `geo fix` (default aktif).

    Kalau ada aplikasi lain yang memasang provider mock (mis. Location Changer),
    lokasi emulator akan selalu ditimpa aplikasi itu dan geo fix kita diabaikan.
    Matikan perilaku ini dengan GPS_STOP_MOCK=0.
    """
    if os.environ.get("GPS_STOP_MOCK", "1") == "0":
        return None
    paket = mock_aktif(dev)
    if not paket:
        return None
    print(f"  Mock location dari {paket} menimpa GPS; menghentikannya...")
    adb("-s", dev, "shell", "am", "force-stop", paket, check=False)
    # Shell butuh izin mock untuk mencabut provider mock milik aplikasi lain.
    adb("-s", dev, "shell", "appops", "set", "--uid", "com.android.shell",
        "android:mock_location", "allow", check=False)
    for p in ("gps", "network", "passive"):
        adb("-s", dev, "shell", "cmd", "location", "providers",
            "remove-test-provider", p, check=False)
    time.sleep(1)
    return paket


def jalankan_ambil_koordinat(lead_id, dev, automation_dir):
    """Jalankan automation/rmp/run.sh <LEAD> untuk mengambil koordinat & membuat KML."""
    run_sh = os.path.join(automation_dir, "rmp", "run.sh")
    if not os.path.exists(run_sh):
        run_sh = os.path.join(automation_dir, "run.sh")
    if not os.path.exists(run_sh):
        raise FileNotFoundError(f"Skrip ambil koordinat tidak ditemukan: {run_sh}")
    env = dict(os.environ)
    env["DEVICE"] = dev
    r = subprocess.run(["bash", run_sh, lead_id], cwd=automation_dir, env=env, check=False)
    return r.returncode


def proses_trigger(
    lead_kunci,
    *,
    dev,
    automation_dir,
    peta_dir,
    status="OPEN",
    tunggu=8.0,
    tahan=150.0,
    ulang=1,
    no_scrape=False,
    state_dir=STATE_DIR,
):
    """Tangani trigger dari automation setelah lead pending dibuka.

    1. Pastikan status lead adalah OPEN (selain OPEN dilewati dengan exit 2).
    2. Cek data peta <peta_dir>/<LEAD>.kml; jika belum ada, jalankan run.sh <LEAD>.
    3. Set GPS emulator (geo fix), verifikasi dengan --tunggu, dan tahan di background.
    """
    status_norm = (status or "OPEN").strip().upper()
    if status_norm not in ("OPEN", "UNKNOWN"):
        print(f"GPS dilewati: {lead_kunci} berstatus {status_norm} (bukan OPEN).")
        return EXIT_NOT_OPEN

    peta = muat_peta(peta_dir)
    cocok = cari_lead(lead_kunci, peta, None)
    scraped = False

    if cocok is None:
        if no_scrape:
            print(f"Koordinat {lead_kunci} belum ada di {peta_dir} (--no-scrape aktif).", file=sys.stderr)
            return EXIT_ERR
        if not lead_kunci.startswith("LEAD-"):
            print(f"Format ID lead harus lengkap (LEAD-...) agar bisa diambil otomatis: {lead_kunci}", file=sys.stderr)
            return EXIT_ERR
        print(f"Data peta {lead_kunci} belum ada (status {status_norm}). Menjalankan automation ambil koordinat (run.sh)...")
        rc = jalankan_ambil_koordinat(lead_kunci, dev, automation_dir)
        if rc != 0:
            print(f"GAGAL: run.sh {lead_kunci} keluar dengan kode {rc}.", file=sys.stderr)
            return EXIT_ERR
        peta = muat_peta(peta_dir)
        cocok = cari_lead(lead_kunci, peta, None)
        if cocok is None:
            print(f"GAGAL: run.sh selesai tapi file peta {lead_kunci}.kml belum tersedia di {peta_dir}.", file=sys.stderr)
            return EXIT_ERR
        scraped = True

    lead_id, lon, lat = cocok
    stop_tahan(dev, state_dir=state_dir)
    hentikan_mock(dev)
    fix_status = kirim_fix(dev, lon, lat, ulang=ulang)
    sumber = "KML baru dari run.sh" if scraped else "KML"
    tampilkan(lead_id, lon, lat, f"{sumber}, emulator {dev} {fix_status}".strip())

    if tunggu > 0:
        dt = tunggu_lokasi(dev, lon, lat, tunggu)
        if dt is None:
            print(
                f"  GPS dikirim, belum terlihat di dumpsys setelah {tunggu:g}s "
                "(aplikasi belum meminta lokasi — lanjut)"
            )
        else:
            print(f"  GPS terpasang dalam {dt:.1f}s")

    if tahan > 0:
        pid = start_tahan_background(dev, lon, lat, tahan, state_dir=state_dir)
        print(f"  Penahan GPS aktif di latar belakang (PID {pid}, durasi {tahan:g}s)")

    return EXIT_REOPEN_REQUIRED if scraped else EXIT_OK


# ---------- perintah CLI ----------

def main(argv):
    args = list(argv[1:])

    # Mode daemon internal untuk menahan geo fix di latar belakang
    if len(args) >= 5 and args[0] == "--tahan-daemon":
        dev, lon, lat, detik = args[1], float(args[2]), float(args[3]), float(args[4])
        tahan_fix(dev, lon, lat, detik)
        return EXIT_OK

    automation_dir = DEFAULT_AUTOMATION_DIR
    peta_dir = None
    csv_path = None
    device = None
    status_lead = "OPEN"
    ulang = 1
    jeda = 8.0
    tunggu = 0.0
    tahan = 0.0
    no_scrape = False
    lat = lon = None
    kunci = None
    subcmd = None
    subtarget = None

    i = 0
    while i < len(args):
        a = args[i]
        if a == "--automation-dir":
            automation_dir = os.path.abspath(args[i + 1]); i += 2
        elif a == "--peta":
            peta_dir = args[i + 1]; i += 2
        elif a == "--csv":
            csv_path = args[i + 1]; i += 2
        elif a in ("--device", "-d"):
            device = args[i + 1]; i += 2
        elif a == "--status":
            status_lead = args[i + 1]; i += 2
        elif a == "--ulang":
            ulang = int(args[i + 1]); i += 2
        elif a == "--jeda":
            jeda = float(args[i + 1]); i += 2
        elif a == "--tunggu":
            tunggu = float(args[i + 1]); i += 2
        elif a == "--tahan":
            tahan = float(args[i + 1]); i += 2
        elif a == "--lat":
            lat = float(args[i + 1]); i += 2
        elif a == "--lon":
            lon = float(args[i + 1]); i += 2
        elif a == "--no-scrape":
            no_scrape = True; i += 1
        elif a in ("trigger", "--trigger"):
            subcmd = "trigger"
            if i + 1 < len(args) and not args[i + 1].startswith("-"):
                subtarget = args[i + 1]; i += 2
            else:
                i += 1
        elif a == "--kml":
            subcmd = "--kml"
            if i + 1 < len(args) and not args[i + 1].startswith("-"):
                subtarget = args[i + 1]; i += 2
            else:
                i += 1
        elif a.startswith("--") or a == "-l":
            kunci = a; i += 1
        else:
            if subcmd == "trigger" and subtarget is None:
                subtarget = a
            elif kunci is None:
                kunci = a
            i += 1

    def_peta, def_csv = default_paths(automation_dir)
    peta_dir = peta_dir or def_peta
    csv_path = csv_path or def_csv

    if kunci == "--stop-tahan":
        n = stop_tahan(device)
        print(f"Penahan GPS dihentikan ({n} proses).")
        return EXIT_OK

    if subcmd == "trigger":
        dev = pastikan_emulator(pilih_device(device))
        target = subtarget or lead_di_layar(dev, automation_dir)
        if not target:
            print("GAGAL: target LEAD tidak diberikan dan tidak terbaca di layar.", file=sys.stderr)
            return EXIT_ERR
        return proses_trigger(
            target,
            dev=dev,
            automation_dir=automation_dir,
            peta_dir=peta_dir,
            status=status_lead,
            tunggu=tunggu if "--tunggu" in args else 8.0,
            tahan=tahan if "--tahan" in args else 150.0,
            ulang=ulang,
            no_scrape=no_scrape,
        )

    peta = muat_peta(peta_dir)
    csv_data = muat_csv(csv_path)

    if kunci in ("--daftar", "-l"):
        semua = {}
        for lead, (k_lon, k_lat, _) in peta.items():
            semua[lead] = (k_lon, k_lat)
        for lead, (k_lon, k_lat, _) in csv_data.items():
            semua.setdefault(lead, (k_lon, k_lat))
        if not semua:
            print(f"Belum ada koordinat di {peta_dir} / {csv_path}")
            return EXIT_ERR
        for lead in sorted(semua):
            k_lon, k_lat = semua[lead]
            asal = "kml" if lead in peta else "csv"
            print(f"{lead}  lat {k_lat}  lon {k_lon}  [{asal}]")
        print(f"\n{len(semua)} lead")
        return EXIT_OK

    if kunci in ("--sekarang", "--now"):
        dev = pastikan_emulator(pilih_device(device))
        pos = baca_sekarang(dev)
        if not pos:
            print("Lokasi belum terbaca (belum ada aplikasi yang meminta GPS).")
            return EXIT_ERR
        jenis, pos_lat, pos_lon = pos
        print(f"GPS {dev} sekarang ({jenis}): lat {pos_lat}, lon {pos_lon}")
        print(f"https://www.google.com/maps?q={pos_lat},{pos_lon}")
        return EXIT_OK

    if kunci in ("--gabung", "--merge"):
        keluar = os.path.join(peta_dir, "SEMUA-LEAD.kml")
        semua = dict((k, v[:2]) for k, v in peta.items())
        for lead, v in csv_data.items():
            semua.setdefault(lead, v[:2])
        if not semua:
            print("Tidak ada koordinat untuk digabung.")
            return EXIT_ERR
        os.makedirs(peta_dir, exist_ok=True)
        baris = []
        for lead in sorted(semua):
            k_lon, k_lat = semua[lead]
            baris.append(
                "    <Placemark>\n"
                f"      <name>{lead}</name>\n"
                f"      <Point><coordinates>{k_lon},{k_lat},0</coordinates></Point>\n"
                "    </Placemark>"
            )
        kml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<kml xmlns="http://www.opengis.net/kml/2.2">\n'
            "  <Document>\n    <name>Semua Lead</name>\n"
            + "\n".join(baris) + "\n  </Document>\n</kml>\n"
        )
        with open(keluar, "w", encoding="utf-8") as f:
            f.write(kml)
        print(f"{len(semua)} titik → {keluar} (import lewat Extended Controls → Location)")
        return EXIT_OK

    if kunci == "--semua":
        dev = pastikan_emulator(pilih_device(device))
        semua = dict((k, v[:2]) for k, v in peta.items())
        for lead, v in csv_data.items():
            semua.setdefault(lead, v[:2])
        if not semua:
            print("Tidak ada koordinat.")
            return EXIT_ERR
        urut = sorted(semua)
        for n, lead in enumerate(urut, 1):
            k_lon, k_lat = semua[lead]
            status = kirim_fix(dev, k_lon, k_lat, ulang)
            print(f"[{n}/{len(urut)}] {lead}  lat {k_lat}  lon {k_lon}  → {status}")
            if n < len(urut):
                time.sleep(jeda)
        return EXIT_OK

    if lat is not None and lon is not None:
        dev = pastikan_emulator(pilih_device(device))
        status = kirim_fix(dev, lon, lat, ulang)
        tampilkan("(manual)", lon, lat, status)
        return EXIT_OK

    if kunci in ("auto", "--auto"):
        dev = pastikan_emulator(pilih_device(device))
        lead = lead_di_layar(dev, automation_dir)
        if not lead:
            print("Tidak ada nomor LEAD di layar. Buka lead-nya dulu, lalu jalankan lagi.")
            return EXIT_ERR
        cocok = cari_lead(lead, peta, csv_data)
        if cocok is None:
            sys.exit(f"Lead '{lead}' tidak ada di {peta_dir} maupun {csv_path}")
        lead, k_lon, k_lat = cocok
        hentikan_mock(dev)
        status = kirim_fix(dev, k_lon, k_lat, ulang)
        tampilkan(lead, k_lon, k_lat, f"layar, emulator {dev} {status}".strip())
        if tunggu > 0:
            dt = tunggu_lokasi(dev, k_lon, k_lat, tunggu)
            if dt is None:
                print(
                    f"  GPS dikirim, belum terlihat di dumpsys setelah {tunggu:g}s "
                    "(aplikasi belum meminta lokasi — lanjut)"
                )
            else:
                print(f"  GPS terpasang dalam {dt:.1f}s")
        if tahan > 0:
            tahan_fix(dev, k_lon, k_lat, tahan)
        return EXIT_OK

    if subcmd == "--kml":
        if not subtarget:
            sys.exit("Pakai: gps.py --kml <file.kml>")
        koord = baca_kml(subtarget)
        if not koord:
            sys.exit(f"Tidak ada <coordinates> di {subtarget}")
        dev = pastikan_emulator(pilih_device(device))
        k_lon, k_lat = koord
        status = kirim_fix(dev, k_lon, k_lat, ulang)
        nama = os.path.splitext(os.path.basename(subtarget))[0]
        tampilkan(nama, k_lon, k_lat, f"KML, {status}")
        return EXIT_OK

    if kunci is None or kunci.startswith("--"):
        print(__doc__)
        return EXIT_OK

    # default: satu lead
    cocok = cari_lead(kunci, peta, csv_data)
    if cocok is None:
        sys.exit(f"Lead '{kunci}' tidak ada di {peta_dir} maupun {csv_path}")
    lead, k_lon, k_lat = cocok
    dev = pastikan_emulator(pilih_device(device))
    hentikan_mock(dev)
    status = kirim_fix(dev, k_lon, k_lat, ulang)
    sumber = "KML" if lead in peta else "CSV"
    tampilkan(lead, k_lon, k_lat, f"{sumber}, emulator {dev} {status}".strip())
    if tunggu > 0:
        dt = tunggu_lokasi(dev, k_lon, k_lat, tunggu)
        if dt is None:
            print(
                f"  GPS dikirim, belum terlihat di dumpsys setelah {tunggu:g}s "
                "(aplikasi belum meminta lokasi — lanjut)"
            )
        else:
            print(f"  GPS terpasang dalam {dt:.1f}s")
    if tahan > 0:
        tahan_fix(dev, k_lon, k_lat, tahan)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv))

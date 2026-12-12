#!/usr/bin/env python3
"""Siapkan foto lokasi untuk kamera emulator.

Sumber foto = daftar di data/foto.csv (bisa hasil export Google Sheet) atau
file lokal yang diberikan langsung. Foto diproses menjadi JPEG dan ditulis
secara atomik ke data/foto/_stage/mateline-foto.jpg. File staging itulah yang
dibaca emulator saat kamera dibuka (emulator dijalankan dengan
-camera-back imagefile:<file staging>).

Pemakaian:
  foto.py stage <lead_id> [--file FOTO] [--csv FILE] [--stage FILE]
  foto.py list [--csv FILE]
  foto.py sync-sheet <url> [--csv FILE]

Contoh:
  python3 tools/foto.py stage LEAD-20261202-101485
  python3 tools/foto.py stage LEAD-20261202-101485 --file ~/Downloads/rumah.jpg
  python3 tools/foto.py sync-sheet 'https://docs.google.com/spreadsheets/d/.../edit#gid=0'
  python3 tools/foto.py list

Kolom yang dikenali (huruf besar/kecil & spasi/underscore bebas):
  lead_id | lead | assignment_id
  foto    | photo | file | url | link | gambar | foto_url
Kolom lain diabaikan.

Nilai kolom foto boleh:
  - path lokal, mis. data/foto/LEAD-xxx.jpg (relatif ke root project atau ke
    folder CSV; keduanya dicoba)
  - link Google Drive publik: https://drive.google.com/file/d/<id>/view
  - URL gambar langsung (https://...jpg)
  - link Google Sheet publik (hanya untuk sync-sheet)

Catatan Google Drive: file/folder harus di-share "Anyone with the link" agar
bisa diunduh tanpa login. Sheet privat perlu di-export CSV secara manual.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import fcntl
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_CSV = ROOT / "data" / "foto.csv"
DEFAULT_STAGE = ROOT / "data" / "foto" / "_stage" / "mateline-foto.jpg"
DEFAULT_PINTEREST = ROOT / "picture" / "Pinterest"
SIANG_DIR = DEFAULT_PINTEREST / "Siang Start 10.00"
MALAM_DIR = DEFAULT_PINTEREST / "Malam Start 19.00"
BARCODE_PATH = ROOT / "picture" / "barcode.jpeg"
LAST_PICK_PATH = DEFAULT_STAGE.parent / ".last_foto_pick"
USED_DIRNAME = "sudah dipakai"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_BYTES = 60 * 1024 * 1024
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " \
     "(KHTML, like Gecko) Chrome/127.0 Safari/537.36"

LEAD_KEYS = ("lead_id", "lead", "assignment_id", "assignment")
FOTO_KEYS = ("foto", "photo", "file", "url", "link", "gambar", "foto_url", "image")


def norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (s or "").strip().lower()).strip("_")


def detect_live_stage(device: str | None = None) -> Path | None:
    """File yang sedang dibaca emulator sebagai kamera belakang (-camera-back imagefile:...).

    Kalau device/DEVICE diisi (mis. emulator-5556), cocokkan proses qemu dengan
    -port yang sama, supaya beberapa emulator tidak saling tertukar.
    """
    try:
        out = subprocess.run(["ps", "-Ao", "command="], capture_output=True,
                             text=True).stdout
    except OSError:
        return None
    device = device or os.environ.get("DEVICE")
    port = device.rsplit("-", 1)[-1] if device and device.startswith("emulator-") else None
    lines = [l for l in out.splitlines() if "imagefile:" in l]
    if port:
        cocok = [l for l in lines if f"-port {port}" in l]
        if cocok:
            lines = cocok
        elif len(lines) != 1:
            return None
    for line in lines:
        m = re.search(r"-camera-back\s+imagefile:(.+?)(?=\s+-[a-z]|$)", line)
        if not m:
            continue
        p = Path(m.group(1).strip().strip('"\''))
        if p.is_absolute():
            return p
    return None


def resolve_stage(explicit: Path | None) -> Path:
    """--stage > FOTO_STAGE > file kamera emulator yang sedang jalan > staging default.

    Dengan begitu hot-swap bekerja pada emulator mana pun yang dijalankan dengan
    -camera-back imagefile:<file>, tanpa perlu restart dan tanpa menyentuh
    barcode.jpeg kalau emulator memang diarahkan ke file lain.
    """
    if explicit:
        return explicit.expanduser()
    env = os.environ.get("FOTO_STAGE")
    if env:
        return Path(env).expanduser()
    return detect_live_stage() or DEFAULT_STAGE

def read_rows(csv_path: Path) -> list[dict]:
    raw = csv_path.read_text(encoding="utf-8-sig")
    sample = raw[:4096]
    delim = ","
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        pass
    rows = []
    for row in csv.DictReader(io.StringIO(raw), delimiter=delim):
        rows.append({norm_key(k): (v or "").strip() for k, v in row.items() if k})
    return rows


def pick(rows: list[dict], lead_id: str) -> dict:
    lead_key = None
    foto_key = None
    for r in rows:
        lead_key = lead_key or next((k for k in r if k in LEAD_KEYS), None)
        foto_key = foto_key or next((k for k in r if k in FOTO_KEYS), None)
    if not lead_key or not foto_key:
        raise SystemExit(
            f"GAGAL: CSV harus punya kolom lead_id dan foto. Kolom terbaca: "
            f"{', '.join(rows[0].keys()) if rows else '(kosong)'}"
        )
    found = [r for r in rows if r.get(lead_key, "").strip() == lead_id]
    if not found:
        contoh = ", ".join(r.get(lead_key, "") for r in rows[:5] if r.get(lead_key))
        raise SystemExit(
            f"GAGAL: {lead_id} tidak ada di {DEFAULT_CSV.name}. "
            f"Contoh lead yang ada: {contoh or '(tidak ada)'}"
        )
    return {"lead_id": lead_id, "foto": found[0].get(foto_key, ""), "row": found[0]}


def drive_id(url: str) -> str | None:
    for pat in (r"/file/d/([A-Za-z0-9_-]{10,})", r"[?&]id=([A-Za-z0-9_-]{10,})"):
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None


def looks_like_image(data: bytes) -> bool:
    if len(data) < 12:
        return False
    return (
        data.startswith(b"\xff\xd8\xff")          # JPEG
        or data.startswith(b"\x89PNG\r\n\x1a\n")   # PNG
        or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")
        or data.startswith(b"GIF87a")
        or data.startswith(b"GIF89a")
        or data.startswith(b"BM")
        or data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1")
    )


def http_get(url: str, opener: urllib.request.OpenerDirector) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with opener.open(req, timeout=45) as resp:
        data = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise SystemExit("GAGAL: file terlalu besar (>60 MB)")
    return data


def fetch_photo(url: str, dest_tmp: Path) -> None:
    """Unduh foto dari URL (Drive/publik) atau salin file lokal ke dest_tmp."""
    if url.startswith("file://"):
        url = urllib.parse.urlparse(url).path

    if not re.match(r"^https?://", url, re.I):
        # path lokal
        p = Path(os.path.expanduser(url))
        candidates = [p] if p.is_absolute() else [ROOT / p, DEFAULT_CSV.parent / p]
        src = next((c for c in candidates if c.is_file()), None)
        if not src:
            raise SystemExit(f"GAGAL: file foto tidak ditemukan: {url}")
        shutil.copyfile(src, dest_tmp)
        return

    jar = CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar),
        urllib.request.HTTPRedirectHandler(),
    )

    did = drive_id(url)
    urls: list[str] = []
    if did:
        urls = [
            f"https://drive.google.com/uc?export=download&id={did}",
            f"https://drive.google.com/thumbnail?id={did}&sz=w2400",
        ]
    else:
        urls = [url]

    last_err = None
    for u in urls:
        try:
            data = http_get(u, opener)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as e:
            last_err = e
            continue

        if looks_like_image(data):
            dest_tmp.write_bytes(data)
            return

        # Google Drive kadang mengembalikan halaman konfirmasi virus-scan.
        text = data.decode("utf-8", "ignore")
        m = re.search(r"confirm=([0-9A-Za-z_\-]+)", text)
        if m:
            try:
                data2 = http_get(u + f"&confirm={m.group(1)}", opener)
                if looks_like_image(data2):
                    dest_tmp.write_bytes(data2)
                    return
            except Exception as e:  # noqa: BLE001
                last_err = e

    if did:
        raise SystemExit(
            "GAGAL: foto Drive tidak bisa diunduh. Pastikan file di-share "
            "'Anyone with the link'. Alternatif: unduh manual lalu isi kolom "
            "foto dengan path lokal."
        )
    raise SystemExit(f"GAGAL: URL bukan gambar / tidak bisa diunduh: {url} ({last_err})")


def normalize(src: Path, dest: Path, max_px: int) -> tuple[int, int] | None:
    """EXIF-rotate + konversi ke JPEG RGB. Return (w,h) atau None jika PIL tidak ada."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None

    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        w, h = im.size
        if max_px and max(w, h) > max_px:
            scale = max_px / float(max(w, h))
            im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
            w, h = im.size
        im.save(dest, "JPEG", quality=92, optimize=True)
        return w, h


def file_head(path: Path, n: int = 64) -> bytes:
    with path.open("rb") as f:
        return f.read(n)


def parse_clock(time_override: str | None = None, now: datetime.datetime | None = None) -> datetime.datetime:
    """Kembalikan waktu referensi dari override 'HH:MM' atau jam lokal saat ini."""
    if not time_override:
        return now or datetime.datetime.now()
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", time_override)
    if not m:
        raise SystemExit(f"GAGAL: format jam tidak valid '{time_override}' (pakai HH:MM, mis. 10:30)")
    h, mn = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mn <= 59):
        raise SystemExit(f"GAGAL: jam di luar batas '{time_override}'")
    base = now or datetime.datetime.now()
    return base.replace(hour=h, minute=mn, second=0, microsecond=0)


def resolve_schedule_folder(
    *,
    force_mode: str | None = None,
    time_override: str | None = None,
    now: datetime.datetime | None = None,
    siang_dir: Path = SIANG_DIR,
    malam_dir: Path = MALAM_DIR,
) -> tuple[str, Path]:
    """Tentukan folder foto Siang (10:00-17:59) atau Malam (18:00-22:00)."""
    if force_mode:
        mode = force_mode.strip().lower()
        if mode == "siang":
            return "siang", siang_dir
        if mode == "malam":
            return "malam", malam_dir
        raise SystemExit(f"GAGAL: mode waktu tidak dikenal '{force_mode}' (pakai siang/malam)")

    t = parse_clock(time_override, now)
    minutes = t.hour * 60 + t.minute
    if 10 * 60 <= minutes <= 17 * 60 + 59:
        return "siang", siang_dir
    if 18 * 60 <= minutes <= 22 * 60:
        return "malam", malam_dir
    raise SystemExit(
        f"GAGAL: jam {t.strftime('%H:%M')} di luar jadwal foto visit "
        "(Siang 10:00-17:59, Malam 18:00-22:00). "
        "Pakai FOTO_MODE=siang|malam (atau --waktu) untuk memaksa."
    )


def used_dir(folder: Path) -> Path:
    """Folder lama untuk foto terpakai (tidak dipakai lagi; hanya kompatibilitas)."""
    return folder / USED_DIRNAME


def image_files(folder: Path) -> list[Path]:
    return sorted(
        p for p in folder.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMAGE_EXTS
    )


def read_rotation(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_rotation(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def pick_random_photo(folder: Path, state_file: Path = LAST_PICK_PATH, *,
                      pakai_ulang: bool = False,
                      rotation_file: Path | None = None) -> tuple[Path, bool]:
    """Pilih foto berikutnya dengan rotasi; foto boleh dipakai ulang.

    Semua foto di folder (Siang/Malam) ikut diputar: yang paling jarang dipakai
    dipilih lebih dulu, dan foto yang dipakai lead sebelumnya tidak dipilih lagi
    selama masih ada pilihan lain. Foto tidak dipindahkan ke mana-mana.

    `pakai_ulang` dipertahankan agar pemanggil lama tetap jalan (tidak berpengaruh).
    Return (path, dipakai_ulang=False).
    """
    if not folder.is_dir():
        raise SystemExit(f"GAGAL: folder foto tidak ditemukan: {folder}")
    files = image_files(folder)
    if not files:
        raise SystemExit(
            f"GAGAL: tidak ada foto di {folder}. Tambahkan foto baru."
        )

    last = None
    if state_file.is_file():
        last = state_file.read_text(encoding="utf-8", errors="ignore").strip()

    rot_path = rotation_file or folder.parent / ".rotasi_foto.json"
    rotation = read_rotation(rot_path)
    hitung = rotation.get(folder.name, {})
    min_hit = min(hitung.get(p.name, 0) for p in files)
    pool = [p for p in files if hitung.get(p.name, 0) == min_hit]
    if len(pool) > 1 and last:
        pool = [p for p in pool if str(p) != last] or pool
    chosen = random.choice(pool)
    hitung[chosen.name] = hitung.get(chosen.name, 0) + 1
    rotation[folder.name] = hitung
    write_rotation(rot_path, rotation)

    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(str(chosen), encoding="utf-8")
    return chosen, False


def _stage(lead_id: str, csv_path: Path, stage_path: Path, explicit: str | None,
           no_normalize: bool, max_px: int, *, auto_waktu: bool = False,
           waktu: str | None = None, jam: str | None = None,
           pakai_ulang: bool = False) -> dict:
    mode = "csv"
    dipakai_ulang = False
    if explicit:
        source = explicit
        mode = "manual"
        row = {}
    elif auto_waktu or waktu:
        # Jangan pernah men-stage foto untuk alur visit kalau emulator tidak
        # dijalankan dengan metode kita: kamera akan menampilkan pemandangan
        # virtual, bukan foto yang disiapkan.
        if stage_path is None and not os.environ.get("FOTO_STAGE"):
            if detect_live_stage() is None:
                raise SystemExit(
                    "GAGAL: emulator tidak berjalan dengan -camera-back imagefile. "
                    "Jalankan ./emulator-imagefile.sh dulu, lalu ulangi."
                )
        mode, folder = resolve_schedule_folder(force_mode=waktu, time_override=jam)
        chosen, dipakai_ulang = pick_random_photo(folder, pakai_ulang=pakai_ulang)
        source = str(chosen)
        row = {}
    else:
        rows = read_rows(csv_path)
        rec = pick(rows, lead_id)
        source = rec["foto"]
        row = rec["row"]
    if not source:
        raise SystemExit(f"GAGAL: kolom foto untuk {lead_id} kosong")

    stage_path = resolve_stage(stage_path)
    stage_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = stage_path.with_name(stage_path.name + ".tmp")

    fetch_photo(source, tmp)

    dims = None
    if looks_like_image(file_head(tmp)) and not no_normalize:
        dims = normalize(tmp, tmp, max_px)

    if not looks_like_image(file_head(tmp)):
        tmp.unlink(missing_ok=True)
        raise SystemExit("GAGAL: hasil unduhan bukan gambar yang didukung")

    os.chmod(tmp, 0o644)
    os.replace(tmp, stage_path)

    # Foto tidak dipindahkan lagi: semua foto tetap di folder Siang/Malam dan
    # diputar ulang (lead berikutnya memakai foto berbeda).
    dipindah = None

    return {
        "lead_id": lead_id,
        "mode": mode,
        "sumber": source,
        "dipakai_ulang": dipakai_ulang,
        "dipindah": str(dipindah) if dipindah else None,
        "stage": str(stage_path),
        "ukuran": stage_path.stat().st_size,
        "dimensi": f"{dims[0]}x{dims[1]}" if dims else None,
        "baris": row or None,
    }


def stage(*args, **kwargs):
    """Pilih + stage foto di bawah lock stok bersama.

    Banyak emulator memakai folder stok yang sama (picture/Pinterest). Tanpa
    lock, dua device bisa memilih foto yang sama pada saat yang sama karena
    hitungan rotasi (".rotasi_foto.json") dibaca lalu ditulis bersamaan.
    """
    lock_path = ROOT / "data" / "foto" / ".stock.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            return _stage(*args, **kwargs)
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def sheet_csv_url(url: str) -> str:
    u = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(u.query)
    gid = (u.fragment or "").replace("gid=", "") or (q.get("gid", [""])[0])
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", url)
    if m:
        out = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv"
        if gid:
            out += f"&gid={gid}"
        return out
    m = re.search(r"/spreadsheets/d/e/([A-Za-z0-9_-]+)/", url)
    if m:
        out = f"https://docs.google.com/spreadsheets/d/e/{m.group(1)}/pub?output=csv"
        if gid:
            out += f"&gid={gid}&single=true"
        return out
    return url


def sync_sheet(url: str, csv_path: Path) -> None:
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    export = sheet_csv_url(url)
    try:
        data = http_get(export, opener)
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"GAGAL mengambil Sheet: {e}")
    if data.lstrip()[:1] == b"<":
        raise SystemExit(
            "GAGAL: Sheet tidak publik. Share 'Anyone with the link' atau "
            "File > Download > CSV lalu simpan sebagai data/foto.csv."
        )
    csv_path.write_bytes(data)
    print(json.dumps({"csv": str(csv_path), "url": export, "bytes": len(data)}))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("stage", "list", "sync-sheet"):
        p = sub.add_parser(name)
        p.add_argument("arg", nargs="?" if name == "list" else None,
                       help="lead_id / url" if name != "list" else "tidak dipakai")
        p.add_argument("--csv", type=Path, default=DEFAULT_CSV)
        p.add_argument("--stage", type=Path, default=None,
                       help="file staging kamera emulator (default: ikuti -camera-back emulator)")
        p.add_argument("--file", help="pakai file lokal ini, abaikan CSV")
        p.add_argument("--auto-waktu", action="store_true",
                       help="pilih acak dari Siang Start 10.00 (10:00-17:59) / Malam Start 19.00 (18:00-22:00)")
        p.add_argument("--waktu", choices=("siang", "malam"),
                       help="paksa pilih folder siang atau malam")
        p.add_argument("--jam", help="override jam (HH:MM) untuk pengujian jadwal")
        p.add_argument("--no-normalize", action="store_true",
                       help="jangan EXIF-rotate/re-encode; salin apa adanya")
        p.add_argument("--max-px", type=int, default=2400,
                       help="sisi terpanjang maksimum (default 2400)")
        p.add_argument("--pakai-ulang", action="store_true",
                       default=os.environ.get("FOTO_PAKAI_ULANG", "") == "1",
                       help="diabaikan; semua foto di folder kini diputar otomatis")
    args = ap.parse_args()

    if args.cmd == "sync-sheet":
        sync_sheet(args.arg, args.csv)
        return
    if args.cmd == "list":
        rows = read_rows(args.csv)
        lead_key = next((k for k in (rows[0] if rows else {}) if k in LEAD_KEYS), None)
        foto_key = next((k for k in (rows[0] if rows else {}) if k in FOTO_KEYS), None)
        for r in rows:
            print(json.dumps({"lead_id": r.get(lead_key or ""), "foto": r.get(foto_key or "")}))
        return

    if args.cmd == "stage":
        if not args.csv.is_file() and not args.file and not args.auto_waktu and not args.waktu:
            raise SystemExit(f"GAGAL: {args.csv} tidak ada. Buat CSV atau pakai --file / --auto-waktu")
        print(json.dumps(stage(
            args.arg, args.csv, args.stage, args.file,
            args.no_normalize, args.max_px,
            auto_waktu=args.auto_waktu, waktu=args.waktu, jam=args.jam,
            pakai_ulang=args.pakai_ulang,
        ), ensure_ascii=False))


if __name__ == "__main__":
    main()

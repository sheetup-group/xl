#!/usr/bin/env python3
"""Kontrol kamera MateLine di emulator: potret foto lokasi dan cek jumlahnya.

Tidak pernah menekan centang/konfirmasi atau tombol "Kirim". Setelah shutter,
kamera ditutup lewat tombol back sehingga foto kembali ke form kunjungan.

Pemakaian:
  kamera.py potret <device> [--lead LEAD_ID] [--simpan]
  kamera.py cek <device>
  kamera.py tunggu <device>
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OCR = HERE / "ocr"
APP = "com.huawei.matelinex.mobile"
GPS_DIR = Path(os.environ.get("GPS_DIR", str(ROOT.parent / "gps"))).resolve()
if str(GPS_DIR) not in sys.path:
    sys.path.insert(0, str(GPS_DIR))

import gps  # noqa: E402


def adb(device: str, *args: str, check: bool = True) -> bytes:
    p = subprocess.run(["adb", "-s", device, *args], capture_output=True)
    if check and p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "ignore").strip() or "adb gagal")
    return p.stdout


def fokus(device: str) -> str:
    out = adb(device, "shell", "dumpsys", "window").decode("utf-8", "ignore")
    m = re.search(r"mCurrentFocus=.*? ([\w.]+/[\w.$]+)", out)
    return m.group(1) if m else ""


def dump_ui(device: str) -> ET.Element:
    # Hapus file dump lama: kalau `uiautomator dump` gagal, file lama masih ada
    # dan isinya bisa terbaca sebagai layar saat ini (keputusan jadi salah).
    adb(device, "shell", "rm", "-f", "/sdcard/window_dump.xml", check=False)
    last = None
    for _ in range(5):
        p = subprocess.run(
            ["adb", "-s", device, "shell", "uiautomator", "dump", "/sdcard/window_dump.xml"],
            capture_output=True,
        )
        if p.returncode == 0:
            xml = adb(device, "exec-out", "cat", "/sdcard/window_dump.xml")
            try:
                return ET.fromstring(xml)
            except ET.ParseError as e:  # UI sedang berubah
                last = e
        time.sleep(0.6)
    raise RuntimeError(f"gagal membaca UI: {last}")


def bounds(node: ET.Element) -> tuple[int, int, int, int] | None:
    m = re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", node.get("bounds", ""))
    return tuple(map(int, m.groups())) if m else None  # type: ignore[return-value]


def find(root: ET.Element, *, rid: str | None = None, desc: str | None = None,
         text: str | None = None) -> ET.Element | None:
    rid_name = rid.rsplit("/", 1)[-1] if rid else None
    for n in root.iter("node"):
        if rid_name and (n.get("resource-id") or "").rsplit("/", 1)[-1] != rid_name:
            continue
        if desc and (n.get("content-desc") or "") != desc:
            continue
        if text and (n.get("text") or "") != text:
            continue
        if bounds(n):
            return n
    return None


def tap_node(device: str, node: ET.Element) -> None:
    b = bounds(node)
    if not b:
        raise RuntimeError("node tanpa bounds")
    x = (b[0] + b[2]) // 2
    y = (b[1] + b[3]) // 2
    adb(device, "shell", "input", "tap", str(x), str(y))


def tunggu_kamera(device: str, timeout: float = 30) -> None:
    akhir = time.time() + timeout
    while time.time() < akhir:
        f = fokus(device)
        if "CameraActivity" in f:
            try:
                root = dump_ui(device)
                sh = find(root, rid="/shutter_button")
                if sh is None:
                    sh = find(root, desc="Shutter button")
                if sh is not None:
                    return
            except RuntimeError:
                pass
        time.sleep(0.5)
    raise SystemExit("GAGAL: layar kamera tidak terbuka")


def tunggu_form(device: str, timeout: float = 30) -> None:
    akhir = time.time() + timeout
    while time.time() < akhir:
        if "ExternalAppDisplayActivity" in fokus(device):
            return
        time.sleep(0.5)
    raise SystemExit("GAGAL: tidak kembali ke form kunjungan")


def ocr_items(device: str) -> list[dict]:
    png = adb(device, "exec-out", "screencap", "-p")
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(png)
        path = f.name
    try:
        out = subprocess.run([str(OCR), path], capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(path)
    return [json.loads(x) for x in out.splitlines() if x.strip()]


def pastikan_jauh_dari_kirim(items: list[dict], x: int, y: int) -> None:
    """Jangan pernah menekan di dekat tombol Kirim, walau posisi OCR bergeser."""
    for it in items:
        if (it["text"] or "").strip().lower() != "kirim":
            continue
        if (it["x"] - 80 <= x <= it["x"] + it["w"] + 80
                and it["y"] - 120 <= y <= it["y"] + it["h"] + 120):
            raise SystemExit(
                f"BATAL: tap ({x},{y}) terlalu dekat tombol Kirim "
                f"({it['x']},{it['y']},{it['w']}x{it['h']})"
            )


def hitung_foto(items: list[dict]) -> tuple[int | None, dict | None]:
    """Cari angka N/5 yang berada tepat di bawah label Foto Lokasi."""
    lab = next((i for i in items
                if i["text"].strip().lower().startswith("foto lokasi")), None)
    if not lab:
        return None, None
    kandidat = []
    for i in items:
        m = re.fullmatch(r"([0-5])/5", i["text"].strip())
        if not m:
            continue
        dy = i["y"] - lab["y"]
        if 0 < dy < 420:
            kandidat.append((dy, int(m.group(1)), i))
    if not kandidat:
        return None, lab
    kandidat.sort(key=lambda x: x[0])
    return kandidat[0][1], lab


def simpan_png(device: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(adb(device, "exec-out", "screencap", "-p"))


def cari_kolom_foto(device: str, max_screens: int = 20) -> tuple[dict, int | None]:
    """Gulir form "Visit To Customer" sampai kolom "Foto Lokasi" terlihat.

    Menggulir ke bawah dulu; kalau tidak ketemu / layar mentok, menggulir ke
    atas. Ini menangani form yang posisinya sudah melewati kolom foto (mis.
    setelah kembali dari kamera atau setelah form panjang).
    Return (label OCR, jumlah foto) — jumlah None kalau angka N/5 tidak terbaca.
    """
    def label_foto(items):
        return next((i for i in items
                     if i["text"].strip().lower().startswith("foto lokasi")), None)

    for arah in ("turun", "naik"):
        terakhir = None
        diam = 0
        for _ in range(max_screens):
            items = ocr_items(device)
            lab = label_foto(items)
            if lab:
                if lab["y"] > 1750:
                    # Terlalu dekat dasar layar: geser konten sedikit ke atas
                    # supaya kotak kamera di bawah label ikut terlihat.
                    adb(device, "shell", "input", "swipe",
                        "540", "1700", "540", "1300", "400")
                    time.sleep(0.6)
                    items = ocr_items(device)
                    lab = label_foto(items) or lab
                count, _ = hitung_foto(items)
                return lab, count

            teks = {i["text"].strip() for i in items}
            header = next((i for i in items
                           if i["text"].strip() == "Form Customer"), None)
            if header and not any(t.startswith("Nama Depan") for t in teks):
                # Bagian "Form Customer" masih tertutup: buka dulu.
                hx = header["x"] + header["w"] // 2
                hy = header["y"] + header["h"] // 2
                pastikan_jauh_dari_kirim(items, hx, hy)
                adb(device, "shell", "input", "tap", str(hx), str(hy))
                time.sleep(2)
                continue

            # Layar tidak berubah dua kali: sudah mentok, pindah arah.
            if teks == terakhir:
                diam += 1
                if diam >= 2:
                    break
            else:
                diam = 0
            terakhir = teks

            if arah == "turun":
                adb(device, "shell", "input", "swipe",
                    "540", "1800", "540", "1000", "400")
            else:
                adb(device, "shell", "input", "swipe",
                    "540", "1000", "540", "1800", "400")
            time.sleep(1.0)
    raise SystemExit("GAGAL: kolom Foto Lokasi tidak ditemukan")


def siapkan(device: str) -> dict:
    """Pastikan kamera "Foto Lokasi" terbuka, kecuali lead sudah punya foto.

    Kalau kolom sudah berisi foto, kotak kamera membuka pratinjau foto lama —
    bukan kamera — jadi lead seperti itu dilewati. Menambah foto ke-2 dst.
    dilakukan manual.
    """
    lab, count = cari_kolom_foto(device)
    if count is not None and count >= 1:
        if count >= 5:
            return {"foto_lokasi": "5/5", "dilewati": True, "sebelum": count,
                    "kamera": "dilewati (sudah penuh)"}
        return {"foto_lokasi": f"{count}/5", "dilewati": True, "sebelum": count,
                "kamera": "dilewati (sudah ada foto)"}

    # Kotak kamera ada di bawah label, agak ke kanan dari awal label.
    x = lab["x"] + 118
    y = lab["y"] + lab["h"] + 130
    pastikan_jauh_dari_kirim(ocr_items(device), x, y)
    adb(device, "shell", "input", "tap", str(x), str(y))

    akhir = time.time() + 25
    while time.time() < akhir:
        f = fokus(device)
        if "CameraActivity" in f:
            tunggu_kamera(device)
            return {"foto_lokasi": f"{count or 0}/5", "dilewati": False,
                    "sebelum": count or 0, "kamera": f}
        if "PreviewPhotoActivity" in f:
            adb(device, "shell", "input", "keyevent", "4")
            time.sleep(2)
            raise SystemExit(
                "GAGAL: yang terbuka pratinjau foto lama, bukan kamera. "
                "Lead ini sudah punya foto; tambah foto ke-2 dst. manual."
            )
        time.sleep(0.5)
    raise SystemExit("GAGAL: kotak kamera diketuk tapi kamera tidak terbuka")


DIALOG_TOMBOL = ("cancel", "batal", "tutup", "close")


def dialog_terbuka(device: str) -> bool:
    """True kalau fokus jendela saat ini sebuah dialog (mis. MockLocationWarningDialog)."""
    kelas = fokus(device).rsplit("/", 1)[-1]
    return "dialog" in kelas.lower()


def tutup_dialog(device: str, tag: str) -> str | None:
    """Tutup dialog peringatan lewat tombol Cancel/Batal. XML-nya disimpan untuk bukti."""
    root = dump_ui(device)
    log = ROOT / "data" / "log" / f"{tag}.xml"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")
    for n in root.iter("node"):
        teks = (n.get("text") or "").strip()
        desc = (n.get("content-desc") or "").strip()
        if teks.lower() in DIALOG_TOMBOL or desc.lower() in DIALOG_TOMBOL:
            tap_node(device, n)
            return teks or desc
    adb(device, "shell", "input", "keyevent", "4")
    return None


def verifikasi_koordinat_lead(
    device: str,
    lead: str | None,
    *,
    peta_dir: Path | None = None,
    tolerance: float = 1e-4,
    tunggu: float = 5.0,
) -> dict | None:
    """Pastikan GPS emulator sesuai koordinat <LEAD>.kml saat memotret.

    Jika melenceng atau belum terbaca, kirim ulang `geo fix` dan tunggu verifikasi.
    """
    if os.environ.get("GPS", "1") == "0" or not lead or not device.startswith("emulator-"):
        return None
    peta_folder = peta_dir or (ROOT / "data" / "peta")
    peta = gps.muat_peta(str(peta_folder))
    cocok = gps.cari_lead(lead, peta, None)
    if cocok is None:
        return None
    lead_id, target_lon, target_lat = cocok

    pos = gps.baca_sekarang(device)
    sesuai = (
        pos is not None
        and abs(pos[1] - target_lat) <= tolerance
        and abs(pos[2] - target_lon) <= tolerance
    )
    recovered = False
    if not sesuai:
        gps.kirim_fix(device, target_lon, target_lat, ulang=1)
        gps.tunggu_lokasi(device, target_lon, target_lat, tunggu)
        pos = gps.baca_sekarang(device)
        sesuai = (
            pos is not None
            and abs(pos[1] - target_lat) <= tolerance
            and abs(pos[2] - target_lon) <= tolerance
        )
        recovered = sesuai

    if not sesuai:
        aktual = f"({pos[1]}, {pos[2]})" if pos else "(belum terbaca)"
        raise SystemExit(
            f"GAGAL: koordinat GPS emulator {aktual} tidak sesuai target {lead_id} "
            f"({target_lat}, {target_lon})"
        )

    return {
        "lead_id": lead_id,
        "provider": pos[0],
        "lat": pos[1],
        "lon": pos[2],
        "target_lat": target_lat,
        "target_lon": target_lon,
        "recovered": recovered,
    }


def potret(device: str, lead: str | None, simpan: bool, sebelum: int | None = None) -> dict:
    tunggu_kamera(device)
    koord_sebelum = verifikasi_koordinat_lead(device, lead)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = ROOT / "data" / "log" / f"foto-{lead or 'kamera'}-{stamp}"
    if simpan:
        simpan_png(device, base.with_name(base.name + "-sebelum.png"))

    # Tekan shutter. Kalau muncul dialog peringatan "virtual location" (geo fix selalu
    # ditandai mock), tutup dengan Cancel lalu tekan shutter lagi.
    dicoba = 0
    while True:
        root = dump_ui(device)
        shutter = find(root, rid="/shutter_button")
        if shutter is None:
            shutter = find(root, desc="Shutter button")
        if shutter is None:
            raise SystemExit("GAGAL: tombol shutter tidak ditemukan")
        tap_node(device, shutter)
        dicoba += 1

        akhir, keadaan = time.time() + 8, "kamera"
        while time.time() < akhir:
            kelas = fokus(device).rsplit("/", 1)[-1]
            if "ExternalAppDisplayActivity" in kelas:
                keadaan = "form"
                break
            if "dialog" in kelas.lower():
                keadaan = "dialog"
                break
            time.sleep(0.5)

        if keadaan != "dialog":
            break
        tombol = tutup_dialog(device, f"dialog-mock-{stamp}-{dicoba}")
        print(f"Dialog peringatan lokasi muncul; ditutup lewat {tombol or 'tombol back'} "
              f"(percobaan {dicoba})", file=sys.stderr)
        if dicoba >= 3:
            raise SystemExit("GAGAL: dialog peringatan lokasi muncul terus; potret dibatalkan")
        time.sleep(1.5)

    time.sleep(1.0)

    if simpan:
        simpan_png(device, base.with_name(base.name + "-sesudah.png"))

    root = dump_ui(device)
    back = find(root, rid="/set_back")
    if back is not None:
        tap_node(device, back)
    else:
        adb(device, "shell", "input", "keyevent", "4")
    tunggu_form(device)
    time.sleep(2.0)

    items = ocr_items(device)
    count, lab = hitung_foto(items)
    if lab is None:
        # Sepulang dari kamera, bagian "Form Customer" kadang tertutup lagi
        # sehingga kolom foto tidak terlihat. cari_kolom_foto membuka bagian
        # itu / menggulir ke kolom foto.
        lab, count = cari_kolom_foto(device)
    if lab is None:
        raise SystemExit("GAGAL: label 'Foto Lokasi' tidak terlihat di form")
    if count is None:
        raise SystemExit("GAGAL: jumlah foto lokasi tidak terbaca")
    if count < 1:
        raise SystemExit("GAGAL: setelah shutter, form masih 0/5 (foto tidak terpasang)")
    if sebelum is not None and count != sebelum + 1:
        raise SystemExit(
            f"GAGAL: jumlah foto jadi {count}/5, seharusnya {sebelum + 1}/5 "
            "(shutter tidak menambah foto)"
        )
    koord_sesudah = verifikasi_koordinat_lead(device, lead)
    return {
        "lead_id": lead,
        "foto_lokasi": f"{count}/5",
        "koordinat": koord_sesudah or koord_sebelum,
        "screenshot": str(base) if simpan else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("potret", "cek", "tunggu", "siapkan"):
        p = sub.add_parser(name)
        p.add_argument("device")
        p.add_argument("--lead")
        p.add_argument("--simpan", action="store_true")
        p.add_argument("--sebelum", type=int,
                       help="jumlah foto di form sebelum shutter (untuk cek +1)")
    args = ap.parse_args()

    if args.cmd == "tunggu":
        tunggu_kamera(args.device)
        print(json.dumps({"kamera": fokus(args.device)}))
        return
    if args.cmd == "siapkan":
        print(json.dumps(siapkan(args.device), ensure_ascii=False))
        return
    if args.cmd == "cek":
        count, lab = hitung_foto(ocr_items(args.device))
        if count is None:
            sys.exit("GAGAL: jumlah foto lokasi tidak terbaca")
        print(json.dumps({"foto_lokasi": f"{count}/5"}))
        return
    print(json.dumps(potret(args.device, args.lead, args.simpan, args.sebelum), ensure_ascii=False))


if __name__ == "__main__":
    main()

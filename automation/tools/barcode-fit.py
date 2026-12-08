#!/usr/bin/env python3
"""Buat versi "fit" gambar barcode absensi untuk kamera emulator.

Kenapa perlu: kamera imagefile emulator TIDAK menampilkan seluruh gambar.
Hasil kalibrasi (grid 200 px) pada AVD pixel8_api35, layar 1080x2400:

  kanvas staging        1800x2400 (3:4)
  skala gambar→layar    ~1,64x
  jendela yang terlihat  x 49..708, y 444..1902  (≈660x1460 px)
  kotak pandu scanner   x 114..640, y 933..1459  (≈526x526 px)

Kartu barcode asli berukuran 1063x1240 px, jauh lebih besar dari jendela,
sehingga QR-nya terpotong dan tidak pernah terbaca. Skrip ini mengecilkan
kartu (~500x583) dan menaruhnya tepat di kotak pandu, jadi QR utuh ~453 px
(tampil ~745 px di layar).

Pemakaian:
  python3 tools/barcode-fit.py                       # picture/barcode-bandung.png
  python3 tools/barcode-fit.py --file lain.png --out picture/lain-fit.png
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_SRC = ROOT / "picture" / "barcode-bandung.png"
DEFAULT_OUT = ROOT / "picture" / "barcode-bandung-fit.png"

CANVAS = (1800, 2400)      # ukuran kanvas staging (disamakan dengan foto lead)
CARD_SIZE = (500, 583)     # ukuran kartu setelah diskalakan
CARD_CENTER = (377, 1155)  # pusat kotak pandu scanner pada kanvas
DARK = 80


def bbox_kartu(im: Image.Image, dark: int = DARK) -> tuple[int, int, int, int]:
    """Bbox area gelap (kartu) pada gambar sumber."""
    g = im.convert("L")
    w, h = g.size
    px = g.load()
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            if px[x, y] < dark:
                if x < minx:
                    minx = x
                if x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                if y > maxy:
                    maxy = y
    if maxx < 0:
        raise SystemExit("GAGAL: kartu barcode tidak terdeteksi (gambar kosong?)")
    return minx, miny, maxx + 1, maxy + 1


def buat_fit(src: Path = DEFAULT_SRC, out: Path = DEFAULT_OUT) -> Path:
    im = Image.open(src).convert("RGB")
    kartu = im.crop(bbox_kartu(im))
    kartu = kartu.resize(CARD_SIZE, Image.LANCZOS)
    kanvas = Image.new("RGB", CANVAS, (255, 255, 255))
    cx, cy = CARD_CENTER
    kanvas.paste(kartu, (cx - CARD_SIZE[0] // 2, cy - CARD_SIZE[1] // 2))
    out.parent.mkdir(parents=True, exist_ok=True)
    kanvas.save(out)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--file", type=Path, default=DEFAULT_SRC, help="gambar barcode sumber")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="hasil gambar fit")
    args = ap.parse_args(argv)
    hasil = buat_fit(args.file, args.out)
    print(f"Barcode fit: {hasil} ({CANVAS[0]}x{CANVAS[1]}, kartu {CARD_SIZE[0]}x{CARD_SIZE[1]} "
          f"di pusat {CARD_CENTER})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

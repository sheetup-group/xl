#!/usr/bin/env python3
"""Pilih titik absensi dari daftar titik tetap (default), tetap masuk akal (bukan air).

Mode default "daftar": HANYA memilih dari TITIK_DAFTAR, yaitu 12 koordinat yang
diberikan untuk absensi. Tidak ada lagi titik acak di sekitar pusat.

Mode "radius" (opsional, `--mode radius`): perilaku lama — pilih titik acak di
sekitar pusat, divalidasi terhadap data OpenStreetMap untuk bbox kecil:
  - titik tidak boleh berada di dalam poligon air (danau, kolam, embung, dsb.)
  - titik tidak boleh terlalu dekat garis air (sungai, saluran, parit) —
    buffer mengikuti jenisnya (sungai lebih lebar dari parit)
  - titik harus dekat jalan/bangunan (default <= 40 m) supaya tidak jatuh di
    tengah lahan kosong
Jika jaringan mati dan cache belum ada, mode radius memakai TITIK_CADANGAN
yang sudah diverifikasi terhadap data OSM saat skrip ini dibuat.

Pemakaian:
  python3 tools/titik_absensi.py                     # JSON (dari TITIK_DAFTAR)
  python3 tools/titik_absensi.py --format shell      # "lat lon" untuk `read`
  python3 tools/titik_absensi.py --mode radius --radius 50 --min-jarak 10
  python3 tools/titik_absensi.py --tanpa-jaringan    # pakai cache/cadangan saja
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import random
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OSM_DIR = ROOT / "data" / "osm"
LOG_DIR = ROOT / "data" / "log"
RIWAYAT_FILE = LOG_DIR / "titik-absensi.json"

# Pusat: XL Center Sunset Road (XL Satu | AXIS), sesuai Google Maps.
PUSAT = (-8.714533, 115.185941)
RADIUS_M = 50.0
UA = "mateline-attendance/1.0 (automation pribadi)"
OSM_API = "https://api.openstreetmap.org/api/0.6/map"

# Titik absensi yang dipakai (diberikan pengguna): 12 koordinat di jalan depan
# XL Center. Mode default "daftar" hanya memilih dari titik-titik ini.
TITIK_DAFTAR = [
    (-8.7143859, 115.1861683),
    (-8.7143792, 115.1861121),
    (-8.7143735, 115.1860387),
    (-8.7143743, 115.1860171),
    (-8.7143942, 115.1859799),
    (-8.7144098, 115.1859661),
    (-8.7144675, 115.1859520),
    (-8.7145330, 115.1859359),
    (-8.7146500, 115.1859072),
    (-8.7146612, 115.1859640),
    (-8.7146724, 115.1860208),
    (-8.7146794, 115.1860806),
]

# Dipakai hanya di mode "radius", kalau jaringan mati DAN cache belum ada.
# Semua titik ini diverifikasi terhadap data OSM: di darat, >= 10 m dari
# saluran air, <= 45 m dari pusat, dan berdekatan dengan jalan/bangunan.
TITIK_CADANGAN = [
    (-8.714411, 115.185995),
    (-8.714655, 115.186129),
    (-8.714737, 115.185812),
    (-8.714352, 115.185760),
    (-8.714580, 115.185653),
    (-8.714846, 115.186006),
]

# Tag poligon air yang ditolak.
AIR_POLIGON_TAGS = (
    ("natural", {"water", "wetland", "bay", "strait"}),
    ("landuse", {"reservoir", "basin", "salt_pond", "aquaculture"}),
    ("waterway", {"riverbank", "dock", "boatyard"}),
    ("leisure", {"swimming_pool"}),
    ("man_made", {"basin", "reservoir_covered"}),
)
# Buffer garis air per jenis (meter).
BUFFER_GARIS = {
    "river": 18.0,
    "canal": 8.0,
    "stream": 5.0,
    "drain": 3.0,
    "ditch": 2.5,
}


def meter_per_derajat(lat: float) -> tuple[float, float]:
    """Panjang 1 derajat lintang/bujur (meter) pada lintang tertentu."""
    phi = math.radians(lat)
    m_lat = 111132.92 - 559.82 * math.cos(2 * phi) + 1.175 * math.cos(4 * phi) - 0.0023 * math.cos(6 * phi)
    m_lon = 111412.84 * math.cos(phi) - 93.5 * math.cos(3 * phi) + 0.118 * math.cos(5 * phi)
    return m_lat, m_lon


def geser(lat: float, lon: float, utara_m: float, timur_m: float) -> tuple[float, float]:
    """Geser titik sejauh utara/timur meter."""
    m_lat, m_lon = meter_per_derajat(lat)
    return lat + utara_m / m_lat, lon + timur_m / m_lon


def ke_xy(lat: float, lon: float, lat0: float, lon0: float, m_lat: float, m_lon: float) -> tuple[float, float]:
    return (lon - lon0) * m_lon, (lat - lat0) * m_lat


def jarak_meter(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Jarak haversine (meter)."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def dalam_poligon(x: float, y: float, poligon: list[tuple[float, float]]) -> bool:
    """Ray casting: True kalau (x,y) di dalam poligon."""
    if len(poligon) < 3:
        return False
    dalam = False
    j = len(poligon) - 1
    for i in range(len(poligon)):
        xi, yi = poligon[i]
        xj, yj = poligon[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            dalam = not dalam
        j = i
    return dalam


def jarak_ke_polyline(x: float, y: float, garis: list[tuple[float, float]]) -> float:
    """Jarak terdekat (meter) dari titik ke polyline."""
    terbaik = float("inf")
    for (x1, y1), (x2, y2) in zip(garis, garis[1:]):
        dx, dy = x2 - x1, y2 - y1
        panjang2 = dx * dx + dy * dy
        if panjang2 == 0:
            t = 0.0
        else:
            t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / panjang2))
        px, py = x1 + t * dx, y1 + t * dy
        terbaik = min(terbaik, math.hypot(x - px, y - py))
    return terbaik


def _tag(way: ET.Element) -> dict[str, str]:
    return {t.get("k"): t.get("v") for t in way.iter("tag")}


def _polyline(way: ET.Element, nodes: dict[str, tuple[float, float]]) -> list[tuple[float, float]]:
    return [nodes[n.get("ref")] for n in way.iter("nd") if n.get("ref") in nodes]


def _buffer_garis(tags: dict[str, str]) -> float:
    jenis = (tags.get("waterway") or "").lower()
    buffer = BUFFER_GARIS.get(jenis, 4.0)
    try:
        lebar = float(str(tags.get("width", "")).replace("m", "").strip())
        buffer = max(buffer, lebar / 2 + 2.0)
    except ValueError:
        pass
    return buffer


def urai_osm(xml_bytes: bytes) -> dict:
    """Urai XML OSM jadi poligon air, garis air, jalan, dan bangunan (lon,lat)."""
    root = ET.fromstring(xml_bytes)
    nodes = {
        n.get("id"): (float(n.get("lon")), float(n.get("lat")))
        for n in root.iter("node")
    }
    air_poligon: list[list[tuple[float, float]]] = []
    air_garis: list[dict] = []
    jalan: list[list[tuple[float, float]]] = []
    bangunan: list[list[tuple[float, float]]] = []
    anggota_air_relasi: set[str] = set()

    for rel in root.iter("relation"):
        tags = _tag(rel)
        if any(k in tags and tags[k] in vals for k, vals in AIR_POLIGON_TAGS):
            anggota_air_relasi.update(m.get("ref") for m in rel.iter("member") if m.get("type") == "way")

    for way in root.iter("way"):
        tags = _tag(way)
        garis = _polyline(way, nodes)
        if len(garis) < 2:
            continue
        tertutup = len(garis) >= 3 and garis[0] == garis[-1]
        is_air_poligon = any(tags.get(k) in vals for k, vals in AIR_POLIGON_TAGS) or way.get("id") in anggota_air_relasi
        if is_air_poligon and tertutup:
            air_poligon.append(garis)
        elif (tags.get("waterway") or "").lower() in BUFFER_GARIS or tags.get("waterway") == "riverbank":
            if not tertutup:
                air_garis.append({"jenis": tags.get("waterway"), "buffer_m": _buffer_garis(tags), "titik": garis})
        if "highway" in tags or "amenity" in tags:
            jalan.append(garis)
        if "building" in tags:
            bangunan.append(garis)
    return {"air_poligon": air_poligon, "air_garis": air_garis, "jalan": jalan, "bangunan": bangunan}


def _bbox(pusat: tuple[float, float], radius: float, margin: float) -> str:
    m_lat, m_lon = meter_per_derajat(pusat[0])
    d = radius + margin
    lat1 = pusat[0] - d / m_lat
    lat2 = pusat[0] + d / m_lat
    lon1 = pusat[1] - d / m_lon
    lon2 = pusat[1] + d / m_lon
    return f"{lon1:.6f},{lat1:.6f},{lon2:.6f},{lat2:.6f}"


def _cache_path(pusat: tuple[float, float], radius: float) -> Path:
    return OSM_DIR / f"titik-{pusat[0]:.5f}_{pusat[1]:.5f}_r{radius:.0f}.json"


def muat_data(
    pusat: tuple[float, float] = PUSAT,
    radius: float = RADIUS_M,
    *,
    margin: float = 80.0,
    cache_hari: float = 90.0,
    pakai_jaringan: bool = True,
) -> tuple[dict, str]:
    """Ambil data OSM (cache -> jaringan). Return (data, sumber)."""
    path = _cache_path(pusat, radius)
    if path.is_file():
        try:
            isi = json.loads(path.read_text(encoding="utf-8"))
            diambil = datetime.datetime.fromisoformat(isi["diambil"])
            umur_hari = (datetime.datetime.now(datetime.timezone.utc) - diambil).total_seconds() / 86400
            if umur_hari <= cache_hari:
                return isi, "cache"
        except (OSError, ValueError, KeyError):
            pass

    if not pakai_jaringan:
        raise RuntimeError("tanpa jaringan dan cache belum tersedia")

    url = f"{OSM_API}?bbox={_bbox(pusat, radius, margin)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=45) as resp:
        xml_bytes = resp.read()
    data = urai_osm(xml_bytes)
    data.update({
        "pusat": list(pusat),
        "radius": radius,
        "diambil": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    })
    OSM_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data, "jaringan"


def _riwayat(batas: int) -> list[dict]:
    try:
        isi = json.loads(RIWAYAT_FILE.read_text(encoding="utf-8"))
        return list(isi.get("riwayat", []))[-batas:]
    except (OSError, ValueError):
        return []


def _simpan_riwayat(titik: dict, maks: int = 30) -> None:
    riwayat = _riwayat(maks) + [titik]
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    RIWAYAT_FILE.write_text(
        json.dumps({"riwayat": riwayat[-maks:]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def alasan_tolak(
    lat: float,
    lon: float,
    data: dict,
    pusat: tuple[float, float],
    *,
    maks_jarak_jalan: float = 40.0,
) -> str | None:
    """Return alasan titik ditolak, atau None kalau titik dianggap masuk akal."""
    m_lat, m_lon = meter_per_derajat(pusat[0])
    x, y = ke_xy(lat, lon, pusat[0], pusat[1], m_lat, m_lon)

    for poligon in data.get("air_poligon", []):
        if dalam_poligon(x, y, [ke_xy(la, lo, pusat[0], pusat[1], m_lat, m_lon) for lo, la in poligon]):
            return "di dalam area air"
    for garis in data.get("air_garis", []):
        titik = [ke_xy(la, lo, pusat[0], pusat[1], m_lat, m_lon) for lo, la in garis["titik"]]
        if jarak_ke_polyline(x, y, titik) <= garis.get("buffer_m", 4.0):
            return f"terlalu dekat {garis.get('jenis') or 'saluran air'}"

    if maks_jarak_jalan > 0:
        fitur = data.get("jalan", []) + data.get("bangunan", [])
        if fitur:
            terdekat = min(
                jarak_ke_polyline(x, y, [ke_xy(la, lo, pusat[0], pusat[1], m_lat, m_lon) for lo, la in garis])
                for garis in fitur
            )
            if terdekat > maks_jarak_jalan:
                return f"jauh dari jalan/bangunan ({terdekat:.0f} m)"
    return None


def _hasil(lat: float, lon: float, pusat: tuple[float, float], sumber: str) -> dict:
    return {
        "lat": round(lat, 7),
        "lon": round(lon, 7),
        "jarak_pusat_m": round(jarak_meter(pusat[0], pusat[1], lat, lon), 1),
        "sumber": sumber,
    }


def pilih_dari_daftar(
    daftar: list[tuple[float, float]] = TITIK_DAFTAR,
    pusat: tuple[float, float] = PUSAT,
    *,
    min_jarak: float = 10.0,
    riwayat: int = 5,
    maks_jarak_jalan: float = 40.0,
    pakai_jaringan: bool = True,
    cache_hari: float = 90.0,
) -> dict:
    """Pilih satu titik dari daftar tetap (tidak pernah keluar dari daftar).

    Prioritaskan titik yang lolos validasi OSM dan cukup jauh dari riwayat.
    Kalau semua titik sudah dipakai baru-baru ini atau ditolak validasi, tetap
    dipakai titik dari daftar (yang paling jauh dari riwayat) sesuai instruksi.
    """
    if not daftar:
        raise RuntimeError("daftar titik absensi kosong")

    catatan = ""
    try:
        data, sumber_data = muat_data(
            pusat, RADIUS_M, cache_hari=cache_hari, pakai_jaringan=pakai_jaringan
        )
    except (RuntimeError, urllib.error.URLError, TimeoutError, ET.ParseError) as e:
        data = {"air_poligon": [], "air_garis": [], "jalan": [], "bangunan": []}
        sumber_data = "tanpa-osm"
        catatan = f"validasi OSM tidak tersedia ({e}); memakai daftar apa adanya"

    sebelumnya = _riwayat(riwayat)
    urutan = list(daftar)
    random.shuffle(urutan)
    tolakan: dict[str, int] = {}

    for lat0, lon0 in urutan:
        if any(jarak_meter(lat0, lon0, p["lat"], p["lon"]) < min_jarak for p in sebelumnya):
            continue
        if sumber_data != "tanpa-osm":
            alasan = alasan_tolak(lat0, lon0, data, pusat, maks_jarak_jalan=maks_jarak_jalan)
            if alasan:
                kunci = alasan.split(" (")[0]
                tolakan[kunci] = tolakan.get(kunci, 0) + 1
                continue
        hasil = _hasil(lat0, lon0, pusat, "daftar")
        hasil["validasi_osm"] = sumber_data
        _simpan_riwayat({"lat": hasil["lat"], "lon": hasil["lon"],
                         "waktu": datetime.datetime.now().isoformat(timespec="seconds")})
        return hasil

    # Semua titik terpakai baru-baru ini / tertolak: tetap pakai daftar.
    lat0, lon0 = max(
        daftar,
        key=lambda c: min(
            (jarak_meter(c[0], c[1], p["lat"], p["lon"]) for p in sebelumnya),
            default=1e9,
        ),
    )
    hasil = _hasil(lat0, lon0, pusat, "daftar")
    hasil["validasi_osm"] = sumber_data
    hasil["catatan"] = catatan or "semua titik daftar baru dipakai/ditolak validasi; memakai titik terjauh dari riwayat"
    if tolakan:
        hasil["ditolak"] = dict(sorted(tolakan.items(), key=lambda kv: -kv[1])[:5])
    _simpan_riwayat({"lat": hasil["lat"], "lon": hasil["lon"],
                     "waktu": datetime.datetime.now().isoformat(timespec="seconds")})
    return hasil


def pilih_titik(
    pusat: tuple[float, float] = PUSAT,
    radius: float = RADIUS_M,
    *,
    mode: str = "daftar",
    daftar: list[tuple[float, float]] = TITIK_DAFTAR,
    min_jarak: float = 10.0,
    riwayat: int = 5,
    maks_percobaan: int = 4000,
    maks_jarak_jalan: float = 40.0,
    pakai_jaringan: bool = True,
    cache_hari: float = 90.0,
) -> dict:
    """Pilih satu titik absensi: dari daftar tetap (default) atau acak radius."""
    if mode == "daftar":
        return pilih_dari_daftar(
            daftar,
            pusat,
            min_jarak=min_jarak,
            riwayat=riwayat,
            maks_jarak_jalan=maks_jarak_jalan,
            pakai_jaringan=pakai_jaringan,
            cache_hari=cache_hari,
        )
    if mode != "radius":
        raise ValueError(f"mode tidak dikenal: {mode}")

    sumber = "cadangan"
    data: dict = {}
    try:
        data, sumber = muat_data(pusat, radius, cache_hari=cache_hari, pakai_jaringan=pakai_jaringan)
    except (RuntimeError, urllib.error.URLError, TimeoutError, ET.ParseError) as e:
        data = {"air_poligon": [], "air_garis": [], "jalan": [], "bangunan": []}
        catatan_cadangan = f"data OSM tidak tersedia ({e}); memakai titik cadangan"
    else:
        catatan_cadangan = ""

    sebelumnya = _riwayat(riwayat)
    tolakan: dict[str, int] = {}

    if sumber != "cadangan":
        for _ in range(maks_percobaan):
            r = radius * math.sqrt(random.random())
            t = random.uniform(0, 2 * math.pi)
            lat, lon = geser(pusat[0], pusat[1], r * math.cos(t), r * math.sin(t))
            alasan = alasan_tolak(lat, lon, data, pusat, maks_jarak_jalan=maks_jarak_jalan)
            if alasan:
                tolakan[alasan.split(" (")[0]] = tolakan.get(alasan.split(" (")[0], 0) + 1
                continue
            if any(jarak_meter(lat, lon, p["lat"], p["lon"]) < min_jarak for p in sebelumnya):
                tolakan["terlalu dekat riwayat"] = tolakan.get("terlalu dekat riwayat", 0) + 1
                continue
            hasil = {
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "jarak_pusat_m": round(jarak_meter(pusat[0], pusat[1], lat, lon), 1),
                "sumber": sumber,
            }
            _simpan_riwayat({"lat": hasil["lat"], "lon": hasil["lon"],
                             "waktu": datetime.datetime.now().isoformat(timespec="seconds")})
            return hasil

    # Jaringan/cache tidak memberi titik yang lolos (atau tidak ada data):
    # pakai titik cadangan yang sudah divalidasi, pilih yang paling jauh dari riwayat.
    kandidat = sorted(
        TITIK_CADANGAN,
        key=lambda c: min((jarak_meter(c[0], c[1], p["lat"], p["lon"]) for p in sebelumnya), default=1e9),
        reverse=True,
    )
    lat, lon = kandidat[0]
    hasil = {
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "jarak_pusat_m": round(jarak_meter(pusat[0], pusat[1], lat, lon), 1),
        "sumber": "cadangan",
        "catatan": catatan_cadangan or "tidak ada titik acak yang lolos validasi; memakai titik cadangan",
    }
    if tolakan:
        hasil["ditolak"] = dict(sorted(tolakan.items(), key=lambda kv: -kv[1])[:5])
    _simpan_riwayat({"lat": hasil["lat"], "lon": hasil["lon"],
                     "waktu": datetime.datetime.now().isoformat(timespec="seconds")})
    return hasil


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=("daftar", "radius"), default="daftar",
                    help="daftar = hanya TITIK_DAFTAR (default), radius = acak di sekitar pusat")
    ap.add_argument("--pusat", default=f"{PUSAT[0]},{PUSAT[1]}", help="lat,lon pusat (default XL Center)")
    ap.add_argument("--radius", type=float, default=RADIUS_M, help="radius meter (default 50)")
    ap.add_argument("--min-jarak", type=float, default=10.0, help="jarak minimum dari titik terakhir (m)")
    ap.add_argument("--riwayat", type=int, default=5, help="jumlah titik terakhir yang dihindari")
    ap.add_argument("--maks-jarak-jalan", type=float, default=40.0, help="maks jarak ke jalan/bangunan (m)")
    ap.add_argument("--cache-hari", type=float, default=90.0, help="umur cache OSM (hari)")
    ap.add_argument("--tanpa-jaringan", action="store_true", help="jangan ambil data OSM baru")
    ap.add_argument("--format", choices=("json", "shell"), default="json")
    args = ap.parse_args(argv)

    try:
        lat, lon = (float(v) for v in args.pusat.split(","))
    except ValueError:
        raise SystemExit("--pusat harus format lat,lon, mis. -8.714533,115.185941")

    hasil = pilih_titik(
        (lat, lon),
        args.radius,
        mode=args.mode,
        min_jarak=args.min_jarak,
        riwayat=args.riwayat,
        maks_jarak_jalan=args.maks_jarak_jalan,
        pakai_jaringan=not args.tanpa_jaringan,
        cache_hari=args.cache_hari,
    )
    if args.format == "shell":
        print(f"{hasil['lat']} {hasil['lon']}")
    else:
        print(json.dumps(hasil, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Ubah data/koordinat.csv menjadi satu file peta KML per lead (Google My Maps / Google Earth).

Tiap lead → <folder>/<LEAD-ID>.kml berisi satu titik (data terbaru dipakai kalau lead
yang sama diambil berkali-kali).
Pemakaian: buat_peta.py [csv_input] [folder_output]
"""
import csv
import os
import sys
from xml.sax.saxutils import escape

src = sys.argv[1] if len(sys.argv) > 1 else "data/koordinat.csv"
dst = sys.argv[2] if len(sys.argv) > 2 else "data/peta"

leads = {}
with open(src, newline="") as f:
    for row in csv.DictReader(f):
        try:
            lon, lat = float(row["building_longitude"]), float(row["building_latitude"])
        except (KeyError, ValueError):
            continue
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            continue
        leads[row["lead_id"]] = (lon, lat, row.get("waktu", ""))

os.makedirs(dst, exist_ok=True)
for lead, (lon, lat, waktu) in sorted(leads.items()):
    gmaps = f"https://www.google.com/maps?q={lat},{lon}"
    desc = (f"Building Latitude: {lat}<br/>Building Longitude: {lon}<br/>"
            f"Diambil: {escape(waktu)}<br/><a href=\"{gmaps}\">Buka di Google Maps</a>")
    kml = f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>{escape(lead)}</name>
    <Style id="lead"><IconStyle><Icon><href>http://maps.google.com/mapfiles/kml/paddle/red-circle.png</href></Icon></IconStyle></Style>
    <Placemark>
      <name>{escape(lead)}</name>
      <description><![CDATA[{desc}]]></description>
      <styleUrl>#lead</styleUrl>
      <Point><coordinates>{lon},{lat},0</coordinates></Point>
    </Placemark>
  </Document>
</kml>
"""
    with open(os.path.join(dst, f"{lead}.kml"), "w") as f:
        f.write(kml)
print(f"{len(leads)} file lead → {dst}/")

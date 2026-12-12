# Foto Lokasi dari Database (contoh: Google Sheet + Drive)

Automasi ini membuat kamera emulator menampilkan **foto dari database** (contoh:
Google Sheet + folder Drive), lalu memotretnya di form "Foto Lokasi (kamera)".
Setelah foto masuk ke form, automation **berhenti** — tombol **Kirim tetap
ditekan manual**.

## Cara kerjanya

1. `data/foto.csv` berisi pemetaan `lead_id` → foto.
2. `tools/foto.py stage <lead_id>` mengunduh/menyalin foto, mengoreksi orientasi
   EXIF, lalu menulisnya secara atomik ke:
   `data/foto/_stage/mateline-foto.jpg`
3. Emulator dijalankan **sekali** dengan:
   `-camera-back imagefile:data/foto/_stage/mateline-foto.jpg`
4. Saat kamera dibuka, emulator membaca file staging itu. Untuk lead berikutnya,
   cukup **timpa file staging** lalu buka ulang kamera — emulator membaca ulang
   gambar saat kamera dibuka, jadi tidak perlu restart emulator lagi.

> Catatan: emulator tidak menyediakan API untuk mengganti sumber kamera saat
> sedang berjalan. Karena itu, perpindahan ke mode `imagefile` butuh satu kali
> restart. Login dan data aplikasi tetap tersimpan.

## Rotasi foto (boleh dipakai ulang)

Semua foto tetap di folder `Siang Start 10.00/` atau `Malam Start 19.00/`.
Tidak ada lagi pemindahan ke subfolder `sudah dipakai/`.

- Pemilihan memutar: foto yang paling jarang dipakai dipilih lebih dulu.
- Foto yang dipakai lead sebelumnya tidak dipilih lagi selama ada pilihan lain.
- Setelah semua foto terpakai sekali, rotasi kembali ke awal (boleh dipakai ulang).
- Hitungan disimpan di `picture/Pinterest/.rotasi_foto.json`.

## 1. Siapkan data

`data/foto.csv` (bisa hasil **File → Download → CSV** dari Google Sheet):

```csv
lead_id,foto
LEAD-20261202-101485,data/foto/contoh-1.jpg
LEAD-20261202-101484,data/foto/contoh-2.jpg
```

Kolom `foto` boleh berisi:

- path lokal, mis. `data/foto/LEAD-20261202-101485.jpg`
  (relatif ke root project atau ke folder CSV)
- link Google Drive publik:
  `https://drive.google.com/file/d/<FILE_ID>/view`
- URL gambar langsung: `https://.../foto.jpg`

Agar Drive bisa diunduh tanpa login, file/folder harus di-share
**"Anyone with the link"**. Sheet privat tidak bisa dibaca otomatis; export CSV
secara manual lalu simpan sebagai `data/foto.csv`.

Jika Sheet-nya publik, bisa juga:

```bash
python3 tools/foto.py sync-sheet 'https://docs.google.com/spreadsheets/d/<ID>/edit#gid=0'
```

## 2. Sekali: restart emulator ke mode imagefile

```bash
./emulator-imagefile.sh
```

- Mematikan emulator yang sedang jalan (data disimpan).
- Menjalankan ulang dengan kamera belakang = file staging.
- Setelah boot, skrip **memverifikasi** bahwa proses emulator benar-benar
  memakai `-camera-back imagefile:<staging>`. Kalau tidak, skrip berhenti
  dengan `GAGAL: emulator tidak memakai -camera-back imagefile:...` supaya
  automation tidak memotret pemandangan virtual.
- Cold boot, jadi tunggu sampai `Emulator siap: emulator-5554` dan
  `Kamera terverifikasi: -camera-back imagefile:...`.
- Jika muncul `MateLine minta login ulang`, login manual dulu.

Setelah ini `emulator-imagefile.sh` aman dijalankan kapan saja: kalau emulator
sudah jalan dengan AVD + kamera `imagefile` + file staging yang sama, skrip
hanya memverifikasi dan **tidak me-restart** (login & state aplikasi utuh).
Restart hanya terjadi kalau emulator belum jalan atau kameranya bukan metode kita.

## 3. Ambil foto untuk satu lead

```bash
./visit-foto.sh LEAD-20261202-101485
```

Alurnya:

1. Stage foto lead tersebut ke file staging.
2. Buka MateLine → Pending Saya → lead → Visit To Customer.
3. Buka kamera "Foto Lokasi".
4. Tekan shutter, lalu kembali ke form.
5. Cek jumlah foto di form **bertambah tepat satu** (mis. `0/5` → `1/5`).
6. Berhenti. **Tidak menekan Kirim.**

Opsi:

```bash
./visit-foto.sh LEAD-... ~/Downloads/foto-lead.jpg   # pakai file tertentu
PREVIEW=1 ./visit-foto.sh LEAD-...                   # hanya buka kamera, tidak potret
SIMPAN=1 ./visit-foto.sh LEAD-...                    # simpan screenshot sebelum/sesudah
```

### Isi otomatis Form Customer (khusus lead OPEN)

Setelah halaman **Visit To Customer** terbuka, `visit-foto.sh` juga menjalankan
`tools/isi_form.py` untuk mengisi bagian **Form Customer**.

Cabang **No** (default):

| Field | Nilai |
| --- | --- |
| Nama Depan | `No Cst` |
| Apakah anda memiliki layanan internet dirumah? | `No` |
| Aspirasi Biaya Berlangganan Internet FTTH | `201,000-210,000` |
| Result | `Belum Bersedia` |

Cabang **Yes** (field tambahan):

| Field | Nilai |
| --- | --- |
| Apakah Pernah Berlangganan XL HOME | `No` |
| Mengapa Berhenti Berlangganan XL HOME | `Issue Layanan/Qualitas` |
| Berlangganan layanan internet FTTH | `Indihome` |
| Kecepatan layanan internet FTTH | `< 5 Mbps` |
| Biaya Berlangganan Internet FTTH incl. Tax | `< 50,000` |

Aturannya: field **Apakah anda memiliki layanan internet dirumah?** hanya
diisi `No` bila masih **kosong**. Kalau sebelum automation berjalan field itu
sudah dijawab `Yes`, jawabannya dipertahankan dan cabang **Yes** yang diisi.
Automation **tidak pernah memilih `Yes` sendiri**.

Catatan:

- Di app ini dropdown **Result** hanya punya `Setuju Berlangganan` dan
  `Belum Bersedia`; opsi `Belum tersedia` tidak ada.
- Isian yang **sudah berisi nilai lain tidak ditimpa**, supaya nama/ jawaban
  pelanggan yang sudah diisi manual tidak hilang.
- `Aspirasi Biaya` hanya ada di cabang **No**; saat pindah ke **Yes** field itu
  hilang dan digantikan `Biaya Berlangganan Internet FTTH incl. Tax`. Saat
  kembali ke **No**, `Aspirasi Biaya` perlu diisi ulang (helper melakukannya).
- Helper **tidak pernah menekan Kirim** secara default. Setelah mengisi, layar
  dikembalikan ke dekat "Foto Lokasi" agar alur kamera lanjut.
- Hanya berjalan untuk lead **OPEN**; `buka-kamera.sh` sudah menolak lead
  non-OPEN sebelum tahap ini.
- Nonaktifkan dengan `ISI_FORM=0 ./visit-foto.sh LEAD-...`.
- Kirim otomatis bersifat opt-in: `KIRIM=1 ./visit-foto.sh LEAD-...` akan
  menekan **Kirim**, menjawab dialog izin lokasi, lalu menunggu konfirmasi
  "Berhasil di submit". Tanpa `KIRIM=1`, submit tetap manual.

Kalau lead itu **sudah punya foto**, kotak "Foto Lokasi" membuka pratinjau foto
lama (bukan kamera). Skrip mendeteksi ini dan **melewati** lead tersebut supaya
foto tidak tertukar/tertumpuk. Menambah foto ke-2 dst. masih manual.

Kalau hanya ingin navigasi (tanpa memotret), pakai:

```bash
./buka-kamera.sh LEAD-...          # sampai kamera terbuka
OPEN=0 ./buka-kamera.sh LEAD-...   # berhenti di form Visit To Customer
```

## 4. Untuk banyak lead

```bash
./foto-semua.sh                    # semua lead di data/foto.csv, berurutan
./foto-semua.sh --open --satu      # 1 lead OPEN pertama di "Pending Saya"
KIRIM=1 ./foto-semua.sh --open --satu   # 1 lead, isi + foto + tekan Kirim
./foto-semua.sh LEAD-a LEAD-b      # hanya lead tertentu
```

`--open` mengambil daftar dari "Pending Saya" (default aplikasi: lead hari ini,
jadi tidak perlu filter tanggal). `--satu` berhenti pada lead OPEN pertama dan
tidak lagi memindai seluruh daftar, cocok untuk menjalankan automation satu
lead.

Log per lead: `data/log/foto-<lead>.log`. Lead yang gagal dicoba sekali lagi,
lalu dilewati; ringkasan berhasil/gagal dicetak di akhir.

## 4b. Command ringkas `run rmp`

`run` dipasang di `~/.local/bin` (symlink ke project ini), jadi bisa diketik
dari direktori mana pun:

```bash
run rmp -1                 # 1 lead OPEN hari ini: isi + foto + Kirim
run rmp -1 --no-kirim      # 1 lead, berhenti sebelum Kirim
run rmp -3                 # 3 lead OPEN hari ini
run rmp --lead LEAD-...    # lead tertentu
run rmp --all              # semua lead OPEN (Kirim manual)
run rmp --all --kirim      # semua lead OPEN + Kirim otomatis
```

`-N` membatasi jumlah lead yang dieksekusi. Untuk `-N` dan `--lead`, Kirim
otomatis aktif secara default; tambahkan `--no-kirim` bila ingin submit manual.

Jenis foto dipilih otomatis dari jam: 06:00-17:59 memakai foto **Siang**,
sisanya **Malam**. Ini menghindari error "di luar jadwal foto visit" saat
menjalankan di luar 10:00-17:59 / 18:00-22:00. Paksa dengan `--foto siang`
atau `--foto malam`. Lihat rencana tanpa menjalankan apa pun:

```bash
run rmp -1 --dry-run
```

Jika submit ditolak dengan pesan **"Lokasi : , (tidak ditemukan)"**, berarti
field `Koordinat Lokasi` kosong karena izin lokasi WebView belum diberikan.
`tools/buka-aplikasi.sh` sekarang melakukan **force-stop** dulu supaya prompt
izin lokasi muncul dan bisa dijawab `OK`; field koordinat akan terisi otomatis.
`tools/kirim.py` juga mengenali dialog ini dan melaporkannya dengan jelas.

Jika `Nama Depan` tiba-tiba berisi nama akun (mis. `maaullnit`), itu ulah
**Google Autofill** emulator. Automation sekarang mematikan autofill di
emulator (`settings put secure autofill_service null`) dan, kalau isian tetap
salah, membersihkan kolom lalu mengetik ulang sekali sebelum menyerah.

## 5. GPS emulator mengikuti lead

Koordinat tiap lead sudah ada di `data/peta/<LEAD>.kml` (hasil `run.sh`). GPS
emulator bisa diubah ke koordinat itu tanpa menyentuh aplikasi — sama seperti
mengisi panel **Location** di Extended Controls (`geo fix`), jadi lokasi
perangkat yang berubah:

```bash
./gps.sh 101466                 # nomor lead saja atau ID penuh
./gps.sh --daftar               # daftar lead + koordinat
./gps.sh --sekarang             # GPS emulator saat ini
./gps.sh --semua --jeda 10      # berurutan semua lead
./gps.sh --lat -8.693291597 --lon 115.188752
./gps.sh --gabung               # data/peta/SEMUA-LEAD.kml (untuk import manual)
```

`buka-kamera.sh` (dipakai `visit-foto.sh`) otomatis memicu program GPS terpusat di
`../gps/trigger.sh <lead>` setelah lead pending dibuka:
- Hanya memproses lead berstatus `OPEN`.
- Jika `data/peta/<LEAD>.kml` belum ada, otomatis menjalankan `./run.sh <lead>` dulu untuk mengambil koordinatnya.
- Menyesuaikan & menahan GPS emulator, baru melanjutkan flow form & kamera.
Matikan dengan `GPS=0 ./visit-foto.sh LEAD-...`.

Catatan: `adb emu geo fix` hanya untuk emulator (bukan HP fisik). Kalau nilai
GPS belum berubah di aplikasi, pastikan izin lokasi aplikasi sudah diberikan —
tanpa permintaan lokasi, Android tidak memperbarui `last location`.

## 6. Kalau macet

| Gejala | Penyebab & solusi |
| --- | --- |
| `maestro` diam saja / menggantung, bahkan `maestro --version` | `flutter` di mesin ini macet saat dipanggil dan maestro ikut menunggunya. Semua skrip sudah menambahkan `tools/shim` (flutter palsu yang langsung keluar) ke `PATH`. Kalau memanggil maestro manual, pakai `PATH="$PWD/tools/shim:$PATH" maestro ...`. |
| `MateLine tidak mau terbuka` | Activity gagal tampil sesudah cold boot. `tools/buka-aplikasi.sh` mencoba 3×; kalau tetap gagal, buka app manual lalu jalankan lagi. |
| Kamera menampilkan pemandangan virtual, bukan foto | Emulator tidak dijalankan dengan `-camera-back imagefile:`. `./emulator-imagefile.sh` sekarang memverifikasi ini setelah boot dan berhenti dengan `GAGAL` kalau tidak sesuai; `tools/foto.py` juga menolak stage foto bila emulator bukan mode imagefile. |
| Foto tidak berubah untuk lead berikutnya | File staging diganti setelah kamera dibuka. Jalankan `visit-foto.sh` (yang stage dulu, baru membuka kamera), jangan membalik urutannya. |
| `GAGAL: yang terbuka pratinjau foto lama` | Lead sudah punya foto; lihat bagian 3. |

## 7. Hasil uji (2 Des 2026)

Bukti bahwa jalur ini bekerja di emulator `pixel8_api35`:

| Uji | Hasil |
| --- | --- |
| Emulator mode `imagefile` | `-camera-back imagefile:.../data/foto/_stage/mateline-foto.jpg` aktif |
| Hot-swap tanpa restart | Kamera menampilkan `FOTO LOKASI 1` untuk lead 101485, lalu `FOTO LOKASI 2` untuk lead 101484 — emulator tidak di-restart |
| Capture menyatu ke form | `visit-foto.sh LEAD-20261202-101466` → `0/5` menjadi `1/5`, thumbnail di form memperlihatkan gambar yang di-stage |
| Lead yang sudah berfoto | `1/5` → dilewati, tidak menambah/menimpa |

Screenshot: `data/log/kamera-preview-lead-101485.png`,
`data/log/kamera-preview-lead-101484.png`,
`data/log/foto-LEAD-20261202-101466-*-sesudah.png`,
`data/log/form-LEAD-20261202-101466.png`.

> Catatan: uji di atas meninggalkan draft berisi foto pada lead
> `LEAD-20261202-101466`, `101484`, dan `101485`. Hapus/abaikan manual di app;
> skrip ini tidak pernah menekan Kirim.

## Kalau app berubah (bug opsi dropdown)

Kadang app mengganti/menghilangkan opsi dropdown — mis. `Aspirasi Biaya` tidak
lagi punya `201,000-210,000`, hanya sampai `141,000-150,000`, lalu
`51,000-100,000`, `< 50,000`. Dulu ini menggagalkan seluruh lead.

Flow sekarang:

1. Opsi target dicari; bila tidak ada, otomatis pakai opsi cadangan
   `ASPIRASI_CADANGAN` (default `< 50,000`). `Aspirasi Biaya` ternyata **wajib**
   diisi: kalau kosong, app menolak Kirim dengan "lengkapi field mandatory".
2. Bukti disimpan otomatis: `data/log/gagal-opsi-<field>-<LEAD>-<waktu>.png`
   (dropdown masih terbuka) dan `.json` (hasil OCR).
3. Rekap semua kejadian (lead, field, target, opsi yang terlihat, nilai yang
   dipakai) masuk ke `data/log/bug-opsi-dropdown.csv` — lampirkan ini kalau
   lapor bug ke tim app.
4. `kirim.py` mengenali pesan "lengkapi field mandatory" dan langsung
   menggagalkan lead (tanpa menunggu timeout 90 detik), plus menyimpan bukti.
5. Ringkasan `foto-semua.sh` menampilkan `Bug opsi app: N lead`.
6. Ganti nilai cadangan bila perlu (dipisah `|`, urut prioritas):

   ```bash
   ASPIRASI_CADANGAN="51,000-100,000|< 50,000" run rmp -17
   ```

Mau nilai utama lain? `ASPIRASI_BIAYA="141,000-150,000"`.

## Batasan

- Kamera emulator hanya menampilkan satu gambar statis; tidak ada preview real-time.
- Foto portrait bisa tampil Landscape/ter-crop tergantung orientasi sensor.
  `tools/foto.py` sudah mengoreksi EXIF dan membatasi sisi terpanjang 2400 px.
- Jika foto Drive gagal diunduh, cek sharing "Anyone with the link".
- Automation ini tidak mengisi field lain dan tidak menekan Kirim.
- Kamera emulator tetap bukan kamera asli; jangan dipakai untuk klaim kunjungan
  nyata tanpa verifikasi.

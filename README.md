# RMP — Automasi RMP / MateLine XL Home di macOS

Kumpulan skrip otomasi untuk aplikasi **MateLine (XL Home)** yang berjalan di
emulator Android pada macOS. Semua interaksi memakai **adb** (bukan aksesibilitas
macOS), jadi aplikasi tidak perlu diotomasi lewat klik layar Mac.

Fitur utama:

- **Ambil koordinat lead** dari form *Edit Homepass* → `data/koordinat.csv` +
  peta per lead di `data/peta/<LEAD>.kml`.
- **Isi form + foto lokasi** untuk lead berstatus `OPEN` (kamera emulator
  menampilkan foto dari stok/CSV, bukan kamera asli).
- **GPS emulator mengikuti lead** (`adb emu geo fix`), otomatis dipicu saat lead
  dibuka.
- **Absensi harian** (Check In) dengan barcode dan titik GPS acak di sekitar
  XL Center, bisa dijadwalkan lewat `launchd`.

> ⚠️ **Penting:** emulator hanya menampilkan foto statis dan GPS buatan. Jangan
> pakai hasilnya untuk mengklaim kunjungan/absensi nyata tanpa verifikasi.
> Project ini menyimpan ID lead, koordinat pelanggan, foto, dan log — jangan
> dipublikasikan atau di-commit ke repo publik.

---

## Setup cepat (satu perintah)

Dari root project:

```bash
./setup-mac.sh
```

Script akan memeriksa dan memasang sendiri:

- Xcode Command Line Tools, Homebrew, Python + Pillow, Java + Maestro,
- Android SDK (platform-tools, emulator, API 35) dan AVD `pixel8_api35`,
- OCR macOS Vision, folder data, dan gambar staging kamera,
- emulator dengan kamera `imagefile`, APK MateLine, command `run`,
- tes unit dan smoke test `run rmp`.

Yang **tetap manual** (memang tidak bisa diotomasi):

1. Password admin saat Homebrew/Xcode CLT dipasang.
2. Login akun MateLine di jendela emulator saat script memintanya.

Opsi:

```bash
./setup-mac.sh --yes           # tanpa konfirmasi (login MateLine tetap manual)
./setup-mac.sh --no-emulator   # lewati boot emulator, hanya siapkan tools/SDK
./setup-mac.sh --sdk DIR       # pakai Android SDK tertentu
./setup-mac.sh --avd NAMA      # nama AVD lain (default: pixel8_api35)
./setup-mac.sh --apk FILE      # pakai APK MateLine tertentu
```

Script aman dijalankan berulang — komponen yang sudah ada dilewati. Setelah
selesai, buka terminal baru (agar `ANDROID_HOME` dan `PATH` dari `~/.zshrc`
aktif) lalu coba `run rmp -1 --dry-run`.

Penjelasan tiap langkah secara manual ada di bagian **Setup dari nol** di
bawah, kalau ingin memasang atau memeriksa komponen satu per satu.

---

## Multi-user / multi-device (dashboard + antrian)

Untuk banyak akun MateLine yang diproses bergantian di beberapa emulator:

- **1 batch = 1 akun untuk 1 hari**, berisi **17–20 lead acak**.
- Satu batch memakan **±60–70 menit** (17–20 lead × ±3,5 menit).
- **1 device ≈ 8–9 akun/hari** (140–185 lead/hari); pakai **8** untuk
  perencanaan aman. Kebutuhan device = `ceil(jumlah_akun / 8)`.
- 1 Mac 16 GB realistis **2 emulator**; Mac mini 24–32 GB bisa 3–4.

Mulai cepat:

```bash
cd automation
cp devices.conf.example devices.conf          # sunting AVD + port
./avd-clone.sh pixel8_api35 pixel8_api35_b    # sekali, untuk device kedua
./device-launcher.sh                          # nyalakan semua emulator
./web/start.sh all                            # dashboard + scheduler + worker
open http://127.0.0.1:8787
```

Password admin pertama ada di `data/admin-password.txt` (0600). Tambah akun di
halaman **Akun**; sistem otomatis menjalankan verifikasi login di device yang
kosong. Panduan lengkap: **`automation/web/README.md`**.

> Login memakai email + password. Kalau tampilan login MateLine berbeda dari
> default, kalibrasi sekali dengan `python3 tools/login.py probe --device
> emulator-5554` lalu sesuaikan `data/login-ui.json`.

---

## Isi project

```
RMP/
├── setup-mac.sh                # setup satu perintah untuk macOS
├── automation/                 # otomasi RMP (single + multi-user)
│   ├── run                     # CLI ringkas: run rmp -1 (dipasang di ~/.local/bin)
│   ├── emulator-imagefile.sh   # jalankan emulator dengan kamera = file gambar
│   ├── device-launcher.sh      # jalankan BANYAK emulator (stage kamera per device)
│   ├── avd-clone.sh            # clone AVD untuk device kedua
│   ├── devices.conf.example    # daftar AVD/port untuk multi-device
│   ├── stage-foto.sh           # ganti foto kamera emulator tanpa restart
│   ├── gps.sh                  # wrapper ke ../gps
│   ├── web/                    # dashboard + antrian multi-user (baru)
│   │   ├── server.py           # web dashboard (stdlib)
│   │   ├── scheduler.py        # pembuat batch 17-20 lead/akun/hari
│   │   ├── worker.py           # 1 worker per emulator
│   │   ├── db.py               # SQLite: akun/device/job/lead
│   │   └── README.md           # panduan multi-user
│   ├── rmp/
│   │   ├── run.sh              # ambil koordinat 1 lead
│   │   ├── run-semua.sh        # ambil koordinat semua lead OPEN
│   │   ├── buka-kamera.sh      # navigasi ke kamera "Foto Lokasi"
│   │   ├── visit-foto.sh       # isi form + foto + (opsional) Kirim, 1 lead
│   │   ├── foto-semua.sh       # alur yang sama untuk banyak lead
│   │   └── flows/*.yaml        # cadangan flow Maestro
│   ├── tools/                  # Python helper, OCR (macOS Vision), shim flutter
│   │   ├── login.py            # logout/login MateLine (email + password)
│   │   └── login_auto.py       # import akun dari CSV/JSON/SQLite + login otomatis
│   ├── attendance/
│   │   ├── attendance.sh       # Check In harian
│   │   ├── attendance.py       # helper OCR/GPS/barcode
│   │   └── schedule.sh         # pasang jadwal launchd 08:05 WITA
│   ├── data/                   # foto, peta, koordinat, log (hasil runtime)
│   ├── picture/                # stok foto Siang/Malam + barcode absensi
│   ├── PETUNJUK-FOTO.md        # penjelasan detail alur foto
│   └── sec_matelinex-*.apk     # APK MateLine yang dipakai
└── gps/                        # program GPS emulator (trigger, tahan, daftar KML)
    ├── gps.sh
    ├── trigger.sh
    ├── gps.py
    └── test_gps.py
```

Root `RMP/` adalah git repo; data runtime (`automation/data/`, kredensial,
`automation/devices.conf`) diabaikan lewat `.gitignore`.

---

## Prasyarat

| Kebutuhan | Versi / catatan | Cek |
| --- | --- | --- |
| macOS | Apple Silicon (Disarankan) | `uname -m` |
| Xcode Command Line Tools | untuk `swiftc` (OCR) & alat build | `xcode-select -p` |
| Python | 3.9+ (bawaan macOS cukup) | `python3 --version` |
| Pillow | untuk resize/EXIF foto | `python3 -c "import PIL; print(PIL.__version__)"` |
| Android SDK | `platform-tools` + `emulator` + system image API 35 | `adb version` |
| AVD | `pixel8_api35` (atau set `AVD`) | `emulator -list-avds` |
| Maestro | CLI UI automation (butuh Java) | `maestro --version` |
| MateLine APK | sudah ada di `automation/sec_matelinex-*.apk` | — |
| Akun MateLine | login manual sekali di emulator | — |

Jika Xcode CLT belum ada:

```bash
xcode-select --install
```

Pasang Pillow:

```bash
python3 -m pip install --user Pillow
```

Pasang Maestro (Homebrew sudah menarik Java sebagai dependensi):

```bash
brew install maestro
```

---

## Setup dari nol

### 1. Android SDK dan emulator

Pilih salah satu opsi.

**Opsi A — Android Studio (paling mudah).** Install Android Studio, buka
**SDK Manager**, lalu pastikan terpasang:

- Android SDK Platform 35
- Android SDK Platform-Tools
- Android Emulator
- System Image `Android 15 (API 35) → Google APIs Play Store → arm64-v8a`
  (setup yang dipakai di mesin ini; `google_apis` biasa juga bisa)

SDK akan berada di `~/Library/Android/sdk`.

**Opsi B — Homebrew command-line tools.**

```bash
brew install --cask android-commandlinetools
```

SDK berada di `/opt/homebrew/share/android-commandlinetools`. Tambahkan ke
`~/.zshrc`:

```bash
export ANDROID_HOME="$HOME/Library/Android/sdk"     # Opsi A
# export ANDROID_HOME="/opt/homebrew/share/android-commandlinetools"  # Opsi B
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
```

> Skrip memakai `$ANDROID_HOME` lebih dulu, lalu jatuh ke
> `~/Library/Android/sdk`. Pastikan `ANDROID_HOME` menunjuk ke SDK yang **punya
> binary `emulator`** — bukan hanya `cmdline-tools` dari Homebrew.

Pasang komponen (jika belum):

```bash
sdkmanager --install "platform-tools" "emulator" \
  "platforms;android-35" "system-images;android-35;google_apis_playstore;arm64-v8a"
yes | sdkmanager --licenses
```

Buat AVD:

```bash
avdmanager create avd \
  -n pixel8_api35 \
  -k "system-images;android-35;google_apis_playstore;arm64-v8a" \
  -d pixel_8
```

Jika `pixel_8` tidak dikenali, lihat `avdmanager list device` dan ganti dengan
`pixel` atau perangkat lain yang tersedia.

> Jangan mencampur `adb` dari Homebrew dengan `adb` dari Android SDK — keduanya
> bisa saling me-restart server. Skrip sudah mengutamakan `adb` dari SDK.

### 2. Build OCR (macOS Vision)

OCR dipakai untuk membaca layar lewat screenshot (`tools/ocr`). Binary `arm64`
sudah disertakan; build ulang bila hilang atau arsitektur berbeda:

```bash
cd automation
swiftc -O tools/ocr.swift -o tools/ocr
./tools/ocr /path/ke/gambar.png   # uji: cetak JSON per baris teks
```

### 3. Install aplikasi MateLine

Jalankan emulator lebih dulu (lewat Android Studio), lalu:

```bash
adb devices                     # pastikan emulator-5554 muncul
adb install -r automation/sec_matelinex-26.3.22.3.signed.apk
```

Buka aplikasi dan **login manual**. Package: `com.huawei.matelinex.mobile`.

### 4. Jalankan emulator dengan kamera = file gambar

Ini wajib sekali sebelum alur foto; tanpa ini kamera menampilkan pemandangan
virtual, bukan foto yang disiapkan.

Pada run pertama, skrip butuh file staging yang sudah ada (kalau kosong, skrip
mencoba menyalin `data/foto/contoh-1.jpg` yang tidak disertakan di repo). Buat
manual dengan foto apa pun:

```bash
cd automation
mkdir -p data/foto/_stage
cp "/path/ke/foto-awal.jpg" data/foto/_stage/mateline-foto.jpg
./emulator-imagefile.sh
```

Yang dilakukan skrip:

- memakai AVD `pixel8_api35` (override: `AVD=nama_avd ./emulator-imagefile.sh`),
- cold boot dengan `-camera-back imagefile:data/foto/_stage/mateline-foto.jpg`,
- memverifikasi proses emulator benar-benar memakai `imagefile`,
- mengecek sesi login.

Tunggu sampai muncul:

```
Emulator siap: emulator-5554
Kamera terverifikasi: -camera-back imagefile:.../data/foto/_stage/mateline-foto.jpg
```

Jika muncul `MateLine minta login ulang`, login manual lalu jalankan ulang
skrip. Skrip aman dijalankan berkali-kali: kalau emulator sudah memakai metode
yang sama, skrip hanya memverifikasi dan tidak me-restart.

### 5. Siapkan data

**Foto lead.** Dua pilihan:

1. **Stok folder** (default): taruh foto di
   `automation/picture/Pinterest/Siang Start 10.00/` dan
   `automation/picture/Pinterest/Malam Start 19.00/`. Foto **boleh dipakai
   ulang**: pemilihan memutar semua foto, dan lead berikutnya tidak memakai
   foto yang sama dengan lead sebelumnya.
2. **CSV eksplisit** `automation/data/foto.csv` (hasil export Google Sheet):

   ```csv
   lead_id,foto
   LEAD-20261202-101485,data/foto/LEAD-20261202-101485.jpg
   LEAD-20261202-101484,https://drive.google.com/file/d/<FILE_ID>/view
   ```

   Link Google Drive harus di-share **"Anyone with the link"**.

**Peta/koordinat lead.** GPS membutuhkan
`automation/data/peta/<LEAD>.kml`. Hasilkan otomatis dari aplikasi:

```bash
cd automation
rmp/run-semua.sh        # semua lead OPEN yang belum punya koordinat
rmp/run.sh LEAD-...     # satu lead saja
```

**Barcode absensi.** Default memakai
`automation/picture/barcode-bandung-fit.png`. Buat ulang dari kartu asli:

```bash
cd automation
python3 tools/barcode-fit.py     # picture/barcode-bandung.png → *-fit.png
```

### 6. Pasang command `run`

Dari root project (`RMP/`):

```bash
mkdir -p ~/.local/bin
ln -sf "$PWD/automation/run" ~/.local/bin/run
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
```

`ln -sf` akan mengganti symlink lama. Pastikan hasilnya menunjuk ke project ini
(bukan path lama):

```bash
ls -l ~/.local/bin/run
```

### 7. Verifikasi

```bash
cd automation
python3 -m unittest discover -s tools -p 'test_*.py'        # 12 tes
python3 -m unittest discover -s attendance -p 'test_*.py'   # 11 tes

run rmp -1 --dry-run        # tampilkan rencana, tidak menjalankan apa pun
```

Uji satu lead tanpa menekan Kirim:

```bash
cd automation
./rmp/visit-foto.sh LEAD-20261202-101485
```

---

## Pemakaian harian

### Alur utama: `run rmp`

```bash
run rmp -1                    # 1 lead OPEN hari ini: isi form + foto + Kirim
run rmp -1 --no-kirim         # 1 lead, berhenti sebelum Kirim
run rmp -3                    # 3 lead OPEN hari ini
run rmp --lead LEAD-...       # lead tertentu
run rmp --all                 # semua lead OPEN (Kirim manual)
run rmp --all --kirim         # semua lead OPEN + Kirim otomatis
run rmp -1 --dry-run          # hanya menampilkan rencana
```

Default: `-N` dan `--lead` menekan **Kirim** otomatis; `--all` tidak, kecuali
`--kirim`. Jenis foto dipilih dari jam (06:00–17:59 = Siang, sisanya Malam);
paksa dengan `--foto siang` atau `--foto malam`.

### Perintah per bagian

| Perintah | Fungsi |
| --- | --- |
| `./rmp/run.sh [LEAD]` | Buka form *Edit Homepass*, ambil koordinat, tulis CSV/KML |
| `./rmp/run-semua.sh [--ulang]` | Ambil koordinat semua lead OPEN |
| `./rmp/buka-kamera.sh LEAD` | Navigasi sampai kamera "Foto Lokasi" terbuka |
| `./rmp/visit-foto.sh LEAD` | Isi form + foto untuk satu lead (tanpa Kirim) |
| `KIRIM=1 ./rmp/visit-foto.sh LEAD` | Sama, lalu tekan Kirim |
| `./rmp/foto-semua.sh --open --satu` | 1 lead OPEN pertama |
| `./rmp/foto-semua.sh --open --batas 3` | 3 lead OPEN pertama |
| `./stage-foto.sh siang\|malam\|barcode\|file.jpg` | Ganti isi kamera emulator tanpa restart |
| `./gps.sh 101466` | Set GPS emulator ke koordinat lead |
| `./gps.sh --daftar` | Daftar lead + koordinat yang tersedia |
| `./gps.sh --sekarang` | Baca GPS emulator saat ini |
| `../gps/trigger.sh LEAD` | Alur penuh: cek OPEN, scrape bila perlu, set & tahan GPS |
| `./run-rmp` | **Satu perintah RMP**: 1 lead OPEN, isi form + foto + Kirim (XL Home ditambahkan otomatis kalau hilang) |
| `./run-rmp 3` | 3 lead OPEN pertama |
| `./run-rmp --no-kirim` | 1 lead, berhenti sebelum Kirim |
| `./run-rmp --retry-gagal 1` | lead gagal sementara diulang sekali (fase 2) |
| `./web/install-agents.sh install` | launchd KeepAlive: dashboard, scheduler, worker otomatis restart |
| `./web/install-agents.sh status` | cek agent RMP yang jalan |
| Dashboard `/accounts` | tombol **Absen**, **RMP** (kuota/full), Absen/RMP semua, Stop semua |
| Dashboard `/laporan` | laporan absensi + lead per akun, export CSV |
| Dashboard `/manual` | jalankan BUG, tandai selesai, retry semua |
| `./rmp/bug-flow.sh LEAD-...` | jalankan flow bug untuk satu lead (fase BUG / manual) |
| `./run-rmp 17 --pakai-ulang` | sama saja; semua foto kini diputar otomatis |
| `./run-rmp LEAD-20261209-80263` | Lead tertentu |
| `./run-rmp --cek` | Cek sesi login + XL Home saja |
| `./attendance/attendance.sh` | Check In harian (08:00–09:00 WITA, 1×/hari) |
| `FORCE=1 ./attendance/attendance.sh` | Paksa Check In di luar jadwal |
| `./attendance/schedule.sh install` | Jadwalkan Check In tiap hari 08:05 WITA |

Contoh GPS manual:

```bash
./gps.sh --lat -8.693291597 --lon 115.188752
./gps.sh --semua --jeda 10
./gps.sh --gabung             # data/peta/SEMUA-LEAD.kml untuk Google Earth
```

### Variabel lingkungan yang berguna

| Variabel | Default | Fungsi |
| --- | --- | --- |
| `DEVICE` | perangkat pertama di `adb devices` | pilih emulator/HP |
| `KIRIM` | `0` | `1` = tekan Kirim otomatis |
| `FOTO_MODE` | otomatis dari jam | `siang` / `malam` |
| `FOTO_JAM` | — | paksa jam untuk pemilihan foto |
| `FOTO_SUMBER` | `auto` | `csv` = baca `data/foto.csv` |
| `FOTO_PAKAI_ULANG` | `0` | diabaikan (semua foto diputar otomatis) |
| `NO_ALIAS` | `No\|Tidak\|Tidak Pernah\|Belum\|Belum Pernah\|Bukan` | padanan jawaban bila opsi `No` tidak ada |
| `YES_ALIAS` | `Yes\|Ya\|Sudah\|Pernah\|Sudah Pernah` | padanan jawaban bila opsi `Yes` tidak ada |
| `ISI_FORM` | `1` | `0` = lewati pengisian Form Customer |
| `ASPIRASI_BIAYA` | `201,000-210,000` | target opsi Aspirasi Biaya |
| `ASPIRASI_CADANGAN` | `< 50,000` | opsi cadangan bila target tidak ada, mis. `51,000-100,000\|< 50,000` |
| `GPS` | `1` | `0` = jangan sentuh GPS |
| `AVD` | `pixel8_api35` | nama AVD emulator |
| `GPU` | `host` | mode GPU emulator |
| `FOTO_STAGE` | `data/foto/_stage/mateline-foto.jpg` | file kamera emulator |
| `ANDROID_HOME` | `~/Library/Android/sdk` | lokasi Android SDK |
| `LAT` / `LON` | acak di sekitar XL Center | titik absensi tetap |
| `PUSAT` | `-8.714533,115.185941` | pusat pemilihan titik absensi |
| `RADIUS` | `50` | radius (meter) pemilihan titik absensi |

Daftar lengkap opsi ada di komentar tiap skrip (`./rmp/visit-foto.sh`,
`./gps.sh --help`, `python3 gps/gps.py --help`).

---

## Data dan log

| Path | Isi |
| --- | --- |
| `automation/data/foto.csv` | Pemetaan `lead_id` → foto |
| `automation/data/foto/_stage/` | File staging kamera emulator |
| `automation/data/koordinat.csv` | Hasil ambil Building Longitude/Latitude |
| `automation/data/peta/<LEAD>.kml` | Peta per lead (dipakai GPS) |
| `automation/data/log/` | Log per lead, screenshot, laporan gagal |
| `automation/data/osm/` | Cache data OpenStreetMap untuk titik absensi |
| `automation/data/log/attendance-last-success.json` | Kuota absensi 1×/hari |
| `gps/state/` | PID penahan GPS di latar belakang |

Log kegagalan penting:

- `gagal-kirim-*.json` / `.png` — submit ditolak atau timeout,
- `gagal-cari-*.json` / `.png` — lead tidak ditemukan di daftar,
- `foto-<LEAD>.log` — detail alur foto per lead.

Data ini berisi informasi pelanggan. Untuk repo `automation/` yang belum punya
`.gitignore`, pertimbangkan mengabaikan `data/log/`, `data/peta/`,
`data/koordinat.csv`, `data/foto/`, dan `picture/Pinterest/`.

---

## Absensi otomatis harian (opsional)

```bash
cd automation/attendance
./schedule.sh install     # launchd: tiap hari 08:05 WITA, guard 08:00–09:00 WITA
./schedule.sh status
./schedule.sh uninstall
```

Plist dibuat di `~/Library/LaunchAgents/com.automation.mateline.attendance.plist`;
log di `automation/data/log/attendance-schedule*.log`. Emulator harus sudah
menyala dan dalam keadaan login pada jam tersebut.

`launchd` memakai jam lokal Mac, sedangkan guard di `attendance.py` memakai
**WITA (Asia/Makassar, UTC+8)**. `schedule.sh` otomatis menghitung jam lokal
Mac yang setara dengan 08:05 WITA, jadi tidak perlu menyamakan zona waktu Mac.
Zona bisa diganti lewat `ABSEN_TZ` (mis. `ABSEN_TZ=Asia/Jakarta ./schedule.sh install`).

Uji tanpa Check In:

```bash
PREVIEW=1 ./attendance.sh
```

---

## Orkestrasi harian (dashboard + worker)

Satu kali pasang, lalu jalankan `./web/start.sh all`. Jadwal WITA (dashboard
memakai zona yang sama dengan absensi):

| Jam (WITA) | Yang terjadi |
| --- | --- |
| 08:00–09:00 | Scheduler membuat job `ABSEN` untuk setiap akun berstatus `READY`. Worker mengerjakan satu akun, logout, lalu otomatis login akun berikutnya. |
| 11:00 | Scheduler membuat job `PROSES` (RMP) untuk setiap akun `READY`; kuota per akun diacak antara `quota_min`–`quota_max` (default 17–20). |
| 11:00–21:00 | Worker memproses lead akun 1, logout, lanjut akun 2, dst. (satu job = satu akun per hari). |
| 22:00 | Jendela operasi tutup; job yang belum jalan dibatalkan dan dibuat ulang besok. |

Setelan yang dipakai (halaman **Pengaturan** atau tabel `settings`):
`attendance_enabled`, `attendance_start`/`attendance_end`, `window_start`,
`last_batch_time`, `window_end`, `quota_min`/`quota_max`, `login_env`
(environment MateLine, default `Production (HC Singapore)`).

Menyiapkan akun (password disimpan terenkripsi, bukan plaintext):

```bash
cd automation
python3 tools/login_auto.py import --sumber users.csv   # email,password,label,branch
python3 tools/login_auto.py daftar
```

Akun baru otomatis mendapat job `VERIFY_LOGIN`; setelah login pertama berhasil
statusnya jadi `READY` dan scheduler mulai membuat batch harian untuknya.
Device didaftarkan di `automation/devices.conf` (lihat contoh
`devices.conf.example`), lalu `./web/start.sh restart`.

> **Halaman `/laporan`** merangkum absensi (status, jam, bukti) dan lead
> (total/sukses/gagal) per akun, dengan filter tanggal dan unduhan CSV.
>
> **Migrasi Linux** direncanakan di `docs/migration-linux.md` (systemd,
> KVM headless, path data). Kode `web/` tidak bergantung pada macOS.
>
> **Halaman `/manual`** menampilkan lead yang perlu manual dan tombol
> **Jalankan BUG** (job `BUG` → worker menjalankan flow bug + Kirim).
>
> **Notifikasi Telegram (opsional):** set `RMP_TELEGRAM_TOKEN` dan
> `RMP_TELEGRAM_CHAT`; worker mengirim ringkasan tiap job DONE/FAILED.
>
> **`run-rmp` melakukan preflight:** menyalakan emulator bila mati, memastikan
> kamera `imagefile`, mengecek DNS, sesi login, XL Home, dan stok foto.
> Urutan run: pass utama → retry gagal sementara → **fase BUG** (lead yang kena
> bug form dicoba lagi setelah lead lain selesai, dengan tangga pemulihan).
> Jika masih gagal, lead masuk daftar **perlu manual**
> (`data/log/perlu-manual-<tanggal>.txt`). Katalog bug ada di
> `tools/bugflow.py` (dropdown, webview macet, XL Home hilang, tile LEAD
> belum muat, MFA, foto di luar jadwal).
>
> Lead yang gagal dicoba ulang sekali (pass kedua) kecuali gagal permanen
> (bug field wajib / foto habis) yang ditandai **perlu manual**.

> **XL Home hilang setiap login ulang.** Tool itu wajib ada karena menu
> **Pending Saya** ada di dalamnya. `login.py` dan alur RMP
> (`tools/ke-pending-saya.sh`) otomatis masuk menu **Add → XL Home → Save**
> kalau tool tersebut belum ada.

> Emulator kini dijalankan dengan `-dns-server` (lihat `emulator-imagefile.sh`
> dan `device-launcher.sh`) karena resolver bawaan emulator kadang gagal
> ("Unable to resolve host"), yang membuat login MateLine gagal.

---

## Troubleshooting

| Gejala | Penyebab & solusi |
| --- | --- |
| `HP/emulator belum tersambung (adb devices kosong)` | Emulator belum boot atau `adb` beda versi. Jalankan `adb devices`, gunakan `adb` dari `$ANDROID_HOME/platform-tools`. |
| `maestro` menggantung, bahkan `maestro --version` | `flutter` di mesin ini macet dan Maestro ikut menunggu. Skrip sudah menambahkan `automation/tools/shim` ke `PATH`; saat memanggil manual pakai `PATH="$PWD/tools/shim:$PATH" maestro ...`. |
| Kamera menampilkan pemandangan virtual | Emulator tidak dijalankan dengan `-camera-back imagefile:`. Jalankan `./emulator-imagefile.sh`; skrip dan `tools/foto.py` akan menolak bila mode salah. |
| Foto tidak berubah untuk lead berikutnya | File staging diganti setelah kamera dibuka. Jalankan `visit-foto.sh` (stage dulu, baru buka kamera). |
| `GAGAL: yang terbuka pratinjau foto lama` | Lead sudah punya foto; skrip melewati lead agar foto tidak tertumpuk. |
| `MateLine minta login ulang` | Sesi login habis setelah cold boot. Login manual di emulator, lalu jalankan ulang. |
| Submit ditolak: `Lokasi : , (tidak ditemukan)` | Izin lokasi WebView belum diberikan / `Koordinat Lokasi` kosong. `tools/buka-aplikasi.sh` melakukan force-stop agar prompt izin muncul; jawab OK lalu ulangi. |
| `Nama Depan` berisi nama akun Mac | Google Autofill emulator. Skrip mematikan autofill; jika masih terjadi, kolom dibersihkan dan diketik ulang. |
| GPS tidak berubah di aplikasi | `adb emu geo fix` hanya untuk emulator; pastikan izin lokasi aplikasi sudah diberikan. |
| `GAGAL: tidak ada foto tersisa ... Tambahkan foto baru` | Stok foto di folder Siang/Malam habis. Tambahkan foto atau pakai `--file`/`data/foto.csv`. |
| Absensi jalan 2× di hari yang sama | Hapus/ubah `data/log/attendance-last-success.json` atau pakai `FORCE=1` dengan sadar. |
| Emulator tidak mau mati saat restart | Skrip mengirim `adb emu kill` lalu `TERM` ke proses QEMU; cek `data/log/emulator.log`. |

Catatan tambahan:

- Skrip ditulis agar kompatibel dengan **bash 3.2** bawaan macOS.
- `tools/ocr` bergantung pada macOS Vision; tidak jalan di Linux.
- Gambar barcode harus tetap tajam — `stage-foto.sh barcode` sengaja tidak
  me-resize.
- Semua perintah mengasumsikan dijalankan dari folder `automation/` kecuali
  `run rmp`, yang bisa dipanggil dari mana saja.
# xl

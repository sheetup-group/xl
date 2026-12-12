# RMP multi-user / multi-device

Dashboard web + antrian job untuk menjalankan otomasi MateLine di beberapa
emulator, dengan banyak akun yang diproses bergantian secara seri per device.

## Kapasitas

Dengan 17–20 lead per akun dan ±3,5 menit per lead:

- satu batch akun = **±60–70 menit**
- satu device = **±8–9 akun/hari** (140–185 lead/hari); pakai **8** untuk
  perencanaan aman
- kebutuhan device = `ceil(jumlah_akun / 8)`

**Stok foto:** 9 akun × ±18 lead = **±160 foto/hari per device**. Siapkan stok
sebanyak itu, atau aktifkan **"Boleh pakai ulang foto"** di Pengaturan supaya
foto dari folder `sudah dipakai` diputar ulang saat stok menipis.

## Arsitektur

```
Browser ──> web.server (stdlib http.server) ──> SQLite
                                   │
                    web.scheduler  │  web.worker (1 per device)
                                   ├─ emulator-5554
                                   └─ emulator-5556
```

- `web.db` — skema + antrian (lease atomik, idempotensi `(akun, lead, hari)`).
- `web.scheduler` — membuat batch harian 17–20 lead per akun.
- `web.worker` — satu proses per emulator; login → proses lead → logout.
- `tools/login.py` — logout/login email+password lewat adb.
- `device-launcher.sh` — menyalakan beberapa emulator dengan kamera imagefile
  dan file staging masing-masing.
- `avd-clone.sh` — clone AVD supaya tiap device punya data/login sendiri.

## Mulai cepat

```bash
cd automation

# 1. daftar emulator
cp devices.conf.example devices.conf
$EDITOR devices.conf

# 2. device kedua perlu AVD sendiri (sekali saja)
./avd-clone.sh pixel8_api35 pixel8_api35_b

# 3. nyalakan emulator
./device-launcher.sh

# 4. siapkan DB + dashboard + scheduler + worker
./web/start.sh all

# 5. buka dashboard
open http://127.0.0.1:8787
```

Password admin pertama ada di `data/admin-password.txt` (0600). Ganti dengan
`RMP_ADMIN_PASSWORD` sebelum start pertama bila ingin menentukan sendiri.

## Menambah akun

1. Buka **Akun → Tambah akun**, isi label, email, password, kuota.
2. Sistem otomatis membuat job **VERIFY_LOGIN**; worker di device kosong
   menjalankannya.
3. Kalau login berhasil, status akun menjadi **READY** dan batch hari itu
   otomatis dibuat scheduler pada jendela 11:00–21:00.
4. Tombol **Antrikan** membuat batch sekarang (di luar jadwal pun bisa,
   tetapi worker tetap memprosesnya).
5. Nonaktifkan akun yang tidak dipakai hari itu agar tidak mengambil slot
   antrian.

Password akun disimpan terenkripsi:

- default `RMP_SECRET_STORE=file` → `data/secrets/*.enc` dengan kunci
  `data/secret.key` (0600).
- `RMP_SECRET_STORE=keychain` → macOS Keychain.
- kunci harus di-backup terpisah dari database.

## Login/logout

Login memakai email + password. Kalau UI MateLine berubah, kalibrasi sekali:

```bash
# kalau ingin melihat layar login saat kalibrasi (menghapus sesi):
python3 tools/login.py logout --device emulator-5554 --mode clear
python3 tools/login.py probe --device emulator-5554 --pretty
# buka data/log/login-probe-*.png/.xml, lalu salin
# automation/login-ui.example.json → data/login-ui.json dan sesuaikan label.
```

Contoh `data/login-ui.json` bila tampilan login bukan default:

```json
{
  "login_steps": [
    {"tap": "Email", "type": "{email}"},
    {"tap": "Password", "type": "{password}"},
    {"tap": "Login", "sleep": 2}
  ],
  "logout_steps": [{"tap": "Profil"}, {"tap": "Keluar"}],
  "logout_mode": "ui"
}
```

`tap` mencari teks di UI dump lalu OCR; `type` mengisi field yang sedang
fokus; `sleep` memberi jeda detik.

Logout:

- `logout_mode=auto` (default): cari tombol keluar; kalau tidak ada,
  `pm clear` lalu grant izin ulang.
- `logout_mode=ui`: hanya UI (aman, tidak reset izin).
- `logout_mode=clear`: selalu `pm clear`.

Kalau aplikasi punya menu keluar yang stabil, set `logout_mode=ui` di
`data/login-ui.json` agar izin tidak perlu diberikan ulang.

## Menjalankan

```bash
./web/start.sh all        # dashboard + scheduler + semua worker
./web/start.sh status
./web/start.sh stop
```

Atau manual:

```bash
python3 -m web.server --host 127.0.0.1 --port 8787
python3 -m web.scheduler
python3 -m web.worker --device emulator-5554
python3 -m web.worker --device emulator-5556
```

Akses dari komputer lain (Tailscale):

```bash
RMP_HOST=0.0.0.0 ./web/start.sh dashboard
```

Jangan buka port ini ke internet publik.

## CLI admin

```bash
python3 -m web.admin init
python3 -m web.admin sync-devices
RMP_ACCOUNT_PASSWORD='...' python3 -m web.admin add-account \
  "Sales Bandung" sales@example.com --branch Bandung
python3 -m web.admin list
python3 -m web.admin enqueue 3
python3 -m web.admin set-password 3   # kalau password akun berubah
```

## Setting penting

Di halaman **Pengaturan**:

| Setting | Default | Arti |
|---|---|---|
| `window_start` | 11:00 | mulai membuat batch |
| `window_end` | 22:00 | akhir jendela operasi |
| `last_batch_time` | 21:00 | stop membuat batch baru |
| `quota_min/max` | 17/20 | jumlah lead acak per akun |
| `lead_retry` | 1 | retry per lead gagal |
| `logout_after_batch` | on | logout setelah batch |
| `attendance_enabled` | off | job absensi 08:00–09:00 WITA |
| `foto_pakai_ulang` | off | putar ulang foto di `sudah dipakai` |
| `login_env` | Production (HC Singapore) | environment MateLine saat login / ganti akun |

Absensi per akun hanya bisa untuk akun yang sedang login, jadi kalau
diaktifkan kapasitasnya terbatas dan bisa menjadi bottleneck.

> Kalau memakai absensi multi-akun, matikan jadwal absensi lama agar tidak
> bertabrakan: `cd attendance && ./schedule.sh uninstall`.

## Database & backup

- DB: `data/rmp.db` (SQLite WAL), aman dibaca dashboard/worker bersamaan.
- Backup: hentikan dulu `./web/start.sh stop` (atau jalankan
  `sqlite3 data/rmp.db 'PRAGMA wal_checkpoint(TRUNCATE);'`), lalu salin
  `data/rmp.db`, `data/secret.key`, `data/secrets/`, `data/session.key`, dan
  `data/devices/*/stage.jpg`.
- `data/log/worker-*.log` berisi jejak per device.
- Bukti per lead disimpan di `data/log/` oleh skrip lama.

## Tes

```bash
cd automation
python3 -m unittest discover -s web/tests -t .
```

## Troubleshooting singkat

| Gejala | Cek |
|---|---|
| Device OFFLINE | Jalankan `./device-launcher.sh`; worker mendeteksi online lagi. |
| Akun NEEDS_LOGIN | Cek `data/log/worker-*.log`, kalibrasi `data/login-ui.json`, `set-password`, lalu **Verifikasi login**. |
| Job menunggu terus | Pastikan worker untuk device itu jalan (`./web/start.sh status`) dan akun READY. |
| Foto tidak berubah | Emulator harus memakai `-camera-back imagefile:<stage device>`; jalankan lewat `device-launcher.sh`. |
| Dashboard tidak bisa dibuka | Cek `data/log/dashboard.out.log`; pastikan port tidak dipakai proses lain. |

## Batasan / hal yang perlu dicek di device nyata
1. **Selector login** — label field/tombol bisa berbeda. Jalankan `probe` dan
   sesuaikan `data/login-ui.json`.
2. **Logout** — kalau tidak ada tombol keluar, `pm clear` mereset izin
   (lokasi/kamera). Login helper sudah grant izin ulang otomatis, tetapi
   dialog izin WebView tetap harus dijawab alur lama.
3. **Kamera imagefile** — setiap emulator harus dijalankan dengan
   `-camera-back imagefile:<stage milik device>`. `device-launcher.sh` sudah
   mengatur ini.
4. **Captcha/verifikasi perangkat** — kalau muncul setelah beberapa login,
   job gagal dengan screenshot; perlu penanganan manual.
5. **AVD kedua** — jangan memakai AVD yang sama untuk dua device tanpa clone;
   launcher otomatis memakai `-read-only` (data tidak persisten).

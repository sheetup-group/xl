# rmp-xl

Otomasi **MateLine (XL Home)** di emulator Android macOS: ambil koordinat lead,
isi form + foto lokasi, GPS emulator, dan absensi.

- Panduan lengkap (single-user): `../README.md`
- **Multi-user / multi-device (dashboard + antrian): `web/README.md`**

Mulai cepat multi-device:

```bash
cd automation
cp devices.conf.example devices.conf
./device-launcher.sh
./web/start.sh all
open http://127.0.0.1:8787
```

## Otomasi login dari database akun

`tools/login_auto.py` memasukkan akun + password dari file ke database RMP
(`data/rmp.db`) dan menyimpan password **terenkripsi** lewat `web/secrets`
(OpenSSL AES-256 + kunci `0600`, atau macOS Keychain dengan
`RMP_SECRET_STORE=keychain`). Akun yang diimpor langsung terbaca oleh dashboard
dan bisa dipakai login otomatis di satu device.

Format sumber (nama kolom fleksibel):

| Kolom | Alias yang diterima | Wajib |
| --- | --- | --- |
| email | `email`, `surel`, `alamat email`, `username`, `no hp`, `nomor hp` | ya |
| password | `password`, `pass`, `sandi`, `kata sandi`, `pin` | ya |
| label | `label`, `nama`, `name` | tidak (default: email) |
| branch | `branch`, `cabang`, `wilayah`, `area` | tidak |

Contoh CSV (hasil export Google Sheet/Excel: **File → Download → CSV**):

```csv
email,password,label,branch
andi@example.com,rahasia123,Andi,Bali
budi@example.com,rahasia456,Budi,Denpasar
```

Perintah:

```bash
cd automation

# 1. Import akun (CSV / JSON / SQLite). Password dienkripsi, tidak plaintext.
python3 tools/login_auto.py import --sumber users.csv
python3 tools/login_auto.py import --sumber users.db --tabel users   # SQLite

# 2. Lihat akun + apakah password tersedia
python3 tools/login_auto.py daftar

# 3. Login otomatis
python3 tools/login_auto.py login --device emulator-5554 --email andi@example.com
python3 tools/login_auto.py login-semua --device emulator-5554 --batas 2 --logout
python3 tools/login_auto.py status --device emulator-5554
python3 tools/login_auto.py logout --device emulator-5554
```

Catatan:

- `login-semua` memproses akun berstatus `NEW,READY` (ubah `--status`) yang
  sudah punya password, urut label. `--logout` memastikan sesi akun sebelumnya
  benar-benar hilang sebelum berganti akun.
- Import ulang tidak menduplikasi email; label/branch diperbarui dan password
  diganti dengan yang terbaru.
- Skrip memperingatkan bila file sumber bisa dibaca pengguna lain. Setelah
  import, hapus file sumber atau `chmod 600`.
- Kalau tampilan login MateLine berubah, kalibrasi sekali dengan
  `python3 tools/login.py probe --device emulator-5554`, lalu salin nilai yang
  benar ke `data/login-ui.json`.
- Tidak ada dependensi tambahan; `openpyxl`/`pandas` tidak diperlukan. Excel
  harus di-export ke CSV dulu.

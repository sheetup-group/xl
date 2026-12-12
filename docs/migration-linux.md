# Rencana migrasi ke Linux server

Status: **rencana**. MVP tetap di MacBook; dokumen ini menjaga agar
pemindahan nanti tidak mengubah arsitektur.

## Prinsip portabilitas (sudah diterapkan)

- `automation/web/*` tidak memanggil perintah macOS. Path selalu lewat
  `config.py` (`RMP_DATA_DIR`, `RMP_DB`, `RMP_LOG_DIR`, `RMP_DEVICES_CONF`).
- Satu-satunya file macOS adalah `web/install-agents.sh` (launchd).
- Data (SQLite + secret + screenshot) berada di `automation/data/`, bisa
  diarahkan ke `/var/lib/rmp/data` lewat environment.
- Emulator dijalankan oleh `emulator-imagefile.sh` / `device-launcher.sh`.

## Target di Linux

| Komponen | macOS sekarang | Linux nanti |
| --- | --- | --- |
| Supervisor | launchd (`install-agents.sh`) | systemd (`rmp-dashboard.service`, `rmp-scheduler.service`, `rmp-worker@.service`) |
| Secret store | file terenkripsi / Keychain | file terenkripsi (mode 0600) |
| Data | `automation/data/` | `/var/lib/rmp/data` (`RMP_DATA_DIR`) |
| Runtime | Python 3.9+ | Python 3.11+ |
| Emulator | Android Emulator (arm64) | Android Emulator x86_64 + **KVM** |
| Kamera | `-camera-back imagefile:` | sama |
| DNS emulator | `-dns-server 1.1.1.1,8.8.8.8` | sama |

## Unit systemd (contoh)

```ini
# /etc/systemd/system/rmp-dashboard.service
[Unit]
Description=RMP dashboard
After=network.target

[Service]
WorkingDirectory=/opt/rmp/automation
Environment=RMP_DATA_DIR=/var/lib/rmp/data
Environment=PATH=/opt/rmp/android/platform-tools:/usr/local/bin:/usr/bin:/bin
ExecStart=/usr/bin/python3 -m web.server --host 0.0.0.0 --port 8787
Restart=always
RestartSec=5
User=rmp

[Install]
WantedBy=multi-user.target

# rmp-scheduler.service  -> ExecStart=python3 -m web.scheduler
# rmp-worker@.service    -> ExecStart=python3 -m web.worker --device emulator-%i
```

Dashboard tiap worker:

```bash
systemctl enable --now rmp-dashboard rmp-scheduler
systemctl enable --now rmp-worker@5554 rmp-worker@5556
```

## Emulator headless di server

```bash
emulator -avd rmp_api35 -no-window -gpu swiftshader_indirect \
  -no-snapshot-load -camera-back imagefile:/var/lib/rmp/data/stage/device.jpg \
  -camera-front none -dns-server 1.1.1.1,8.8.8.8
```

Catatan:
- Wajib `/dev/kvm` dan user masuk grup `kvm`.
- Gunakan system image **x86_64** (bukan arm64) supaya cepat.
- `screencap` tetap bekerja tanpa jendela; OCR memakai file PNG.
- WebView butuh `libnss3`, `libatk`, dan font Android standar (biasanya sudah
  ada di image).

## Langkah migrasi

1. Siapkan server: Python 3.11, Android SDK command-line, emulator + AVD,
   `/dev/kvm`, `adb`.
2. Copy `automation/` + `data/` (DB, secret.key, secrets/, log penting) ke
   `/opt/rmp/automation` dan `/var/lib/rmp/data`.
3. Set permission: `data` 0700, `secret.key` 0600, `secrets/` 0700.
4. Install unit systemd, `systemctl daemon-reload`, enable services.
5. Nyalakan emulator headless, verifikasi:
   `adb devices`, `python3 tools/login.py status`, `./run-rmp --cek`.
6. Matikan launchd di Mac, arahkan DNS/tunnel dashboard ke server.
7. Rollback: hentikan systemd, jalankan lagi launchd di Mac dengan data lama.

## Risiko

| Risiko | Mitigasi |
| --- | --- |
| Emulator x86 tidak bisa boot | uji AVD lebih awal; fallback ke image lain |
| WebView tidak render di headless | uji `screencap` + OCR sebelum cutover |
| MFA/akun tidak bisa login otomatis | sesi manual dulu; TOTP sesudah MVP |
| Path/permission secret | checklist 0600/0700 + backup terenkripsi |
| Dashboard terbuka ke internet | reverse proxy + HTTPS + rate-limit login |

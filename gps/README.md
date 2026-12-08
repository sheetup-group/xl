# Program GPS Emulator (`work/gps`)

Program terpusat untuk mengatur GPS emulator Android (`adb emu geo fix`) mengikuti koordinat lead di `/Users/maaullntech/Projects/work/RMP/automation/data/peta/<LEAD>.kml`, termasuk mekanisme **trigger + pending** saat automation membuka lead pending.

## Alur Trigger & Pending

1. Program `/Users/maaullntech/Projects/work/RMP/automation` (`buka-kamera.sh`, dipanggil juga oleh `visit-foto.sh` dan `foto-semua.sh`) membuka aplikasi sampai masuk ke kartu lead pending berstatus **`OPEN`**.
2. Sebelum menjawab pop-up izin lokasi / membuka kamera, `automation` **berhenti sementara (pending)** dan memanggil `./trigger.sh <LEAD>` secara sinkron:
   - Memastikan status lead adalah **`OPEN`** (selain `OPEN` dilewati dengan exit code `2`).
   - Mengecek `/Users/maaullntech/Projects/work/RMP/automation/data/peta/<LEAD>.kml`.
   - Jika koordinat lead `OPEN` **belum ada** di `data/peta/`, otomatis menjalankan `automation/run.sh <LEAD>` untuk mengambil koordinat terlebih dahulu.
   - Mengirim `adb emu geo fix <lon> <lat>`, memverifikasi lokasi (`--tunggu`), dan menyalakan penahan lokasi di latar belakang (`--tahan-daemon`, PID disimpan di `state/tahan-<device>.pid`).
3. Setelah `trigger.sh` selesai:
   - Exit code `0`: GPS sudah terpasang & ditahan -> `automation` langsung lanjut ke form & kamera.
   - Exit code `10`: `run.sh` baru saja dijalankan untuk ambil koordinat -> GPS baru sudah terpasang & ditahan, lalu `automation` membuka ulang layar lead pending tersebut sebelum lanjut ke form & kamera.
4. Saat alur `automation` selesai, penahan GPS dihentikan lewat `./gps.sh --stop-tahan --device <DEV>`.

## Pemakaian Manual

```bash
./gps.sh --daftar                           # daftar lead + koordinat dari automation/data/peta
./gps.sh --sekarang                         # cek lokasi GPS emulator saat ini
./gps.sh 101466                             # set GPS manual ke satu lead
./gps.sh trigger LEAD-20261202-101466       # jalankan alur trigger penuh (cek peta, scrape jika belum ada, set & tahan)
./gps.sh --stop-tahan                       # hentikan penahan GPS di latar belakang
```

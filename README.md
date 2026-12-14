# HOMEtrics

Dashboard ringan untuk melihat CPU, RAM, disk, suhu, dan kejadian sistem. Recorder berjalan meski browser ditutup. Tampilan **Live** diperbarui setiap 15 detik saat tab terlihat. Metrik dan event disimpan selama 14 hari. Waktu di UI menggunakan WIB (UTC+7).

**Memasang di PC baru?** Gunakan `compose.portable.yaml` di bawah. **Mengelola instalasi lama dengan bind mount?** Lihat [Instalasi bind mount](#instalasi-bind-mount). Keduanya memakai port default yang sama tetapi menyimpan data di tempat berbeda. Jangan menukar file Compose untuk memperbarui instalasi lama.

## Instalasi di PC baru

Persyaratan: Docker Engine dengan Compose v2.20+ atau Docker Desktop dengan **Linux containers**, terminal interaktif, dan internet saat pertama kali mengambil base image. Tidak perlu memasang Python, Node.js, SQLite, Cloudflare, atau Grafana di host. Perintah ini dapat dijalankan dari Bash maupun PowerShell di folder project.

1. Salin folder source, termasuk `Dockerfile`, `.dockerignore`, `compose.portable.yaml`, `record.py`, `web.py`, `password.py`, dan `site/`. Jangan salin kredensial atau database server lain untuk instalasi baru.
2. Periksa Docker lalu bangun image:

   ```sh
   docker version
   docker compose version
   docker compose -f compose.portable.yaml config -q
   docker build -t hometrics:local .
   ```

3. Buat password pertama. Ketik dua kali saat diminta, bukan sebagai argumen. Gunakan 8–128 karakter dan simpan di password manager. Langkah ini hanya sekali untuk setiap volume `auth` baru.

   ```sh
   docker compose -f compose.portable.yaml run --rm password
   ```

4. Jalankan kedua service dan periksa status:

   ```sh
   docker compose -f compose.portable.yaml up -d --wait
   docker compose -f compose.portable.yaml ps
   ```

5. Buka **[http://localhost:18044](http://localhost:18044)** di PC yang menjalankan Docker. Login dengan password tadi, tanpa username. Tunggu 15–30 detik agar grafik memiliki beberapa sampel. Pastikan waktu **Live** bergerak dan kedua service `healthy`.

Jika port 18044 sudah digunakan, ikuti [Konfigurasi](#konfigurasi) sebelum langkah 4. Gunakan `localhost` untuk akses lokal, bukan alamat IP LAN. Cookie sesi memakai `Secure`; untuk akses dari perangkat lain gunakan HTTPS.

## Apa yang diukur?

| Lingkungan | Sumber metrik |
|---|---|
| Docker Engine langsung di Linux | CPU, RAM, swap, uptime, dan I/O yang terlihat di `/proc` kernel Linux host. Tidak terbatas pada penggunaan kedua container. |
| Docker Desktop di Windows, macOS, atau Linux | Kernel **VM Linux Docker**, bukan keseluruhan OS fisik. Hasilnya bisa berbeda dari Task Manager atau Activity Monitor. |
| Docker context jarak jauh | Mesin tempat daemon Docker berjalan, bukan laptop yang menjalankan perintah. `localhost` juga merujuk ke mesin daemon untuk port yang dipublikasikan. |
| Windows containers | Tidak didukung. Beralih ke Linux containers. |

**Disk data** menunjukkan penggunaan seluruh filesystem tempat volume `history` berada, bukan ukuran file SQLite. Mode portabel tidak menganggap volume itu sebagai `/home`. Kapasitas `/` dan log journald host tidak dibaca secara default. Event dari recorder, perubahan boot, jeda sampel dan peringatan ambang tetap tersedia.

Grafik suhu memerlukan sensor `k10temp`, `coretemp` atau `cpu_thermal` di `/sys/class/hwmon`. I/O memerlukan perangkat yang terlihat di `/proc/diskstats`. Grafik opsional disembunyikan jika datanya tidak tersedia. Watchdog hanya **dibaca**, tidak diaktifkan oleh HOMEtrics. Jika host mati atau hang total, recorder lokal ikut berhenti. Jeda sampel bukan bukti penyebab gangguan.

## Alur source → image → container

```text
Dockerfile + Python + site/ ── docker build ──> hometrics:local
                                                  │
                                      docker compose up
                                       ├── recorder → history:/data/stats.db
                                       └── web ← history (read-only) + auth (read-only)
                                            └── 127.0.0.1:18044 → container:8080
```

`docker build` mengemas source dan runtime Python ke image, bukan mengompilasi aplikasi menjadi executable. HTML, CSS, dan JavaScript dipakai langsung oleh browser. Kedua service memakai **satu image** dengan perintah berbeda. `password` hanya berjalan saat diminta dan menyimpan salt serta hash PBKDF2-SHA256 di volume `auth`.

Container berjalan sebagai non-root dengan filesystem aplikasi read-only. Recorder tidak memiliki jaringan. Tidak ada mount Docker socket atau akses privileged. Tidak perlu membuka port di router.

## Konfigurasi

Opsional: buat file `.env` di samping `compose.portable.yaml`. Isi hanya baris yang diperlukan. Jangan menaruh password di sini.

```dotenv
HOMETRICS_PORT=18045
HOMETRICS_DEVICE=sda
# HOMETRICS_HOST=metrics.example.com
# HOMETRICS_IMAGE=hometrics:1.0.0
```

| Variabel | Default | Keterangan |
|---|---|---|
| `HOMETRICS_PORT` | `18044` | Port lokal. Contoh di atas menggunakan `http://localhost:18045`. |
| `HOMETRICS_DEVICE` | `nvme0n1` | Nama perangkat, tanpa `/dev/`. Contoh: `sda`, `vda`, `nvme1n1`. Pilih disk yang benar, bukan berdasarkan urutan. |
| `HOMETRICS_HOST` | kosong | Hostname publik saja, tanpa `https://`, port, atau path. Hanya jika menggunakan reverse proxy HTTPS. |
| `HOMETRICS_IMAGE` | `hometrics:local` | Tag yang sudah tersedia di mesin. Compose tidak otomatis mengambil image dari registry. |

Untuk melihat disk yang dapat dibaca dari container setelah startup:

```sh
docker compose -f compose.portable.yaml exec recorder python -c "print([s.split()[2] for s in open('/proc/diskstats') if not s.split()[2].startswith(('loop','ram'))])"
```

Setelah mengubah `.env`, jalankan kembali `docker compose -f compose.portable.yaml up -d --wait`. Pertahankan nama project Compose yang sama agar volume lama tetap dipakai. Bila memakai `-p`, sertakan nama yang sama di **setiap** perintah termasuk setup password.

### Opsional: filesystem root dan journald di Linux

Hanya untuk Docker Engine native Linux. Lewati langkah ini jika tidak memerlukan log host. Pastikan `/etc/fstab` adalah file yang berada pada filesystem `/`, dan `/var/log/journal` berisi journal persisten. Periksa dengan `df -h / /etc/fstab` dan `getent group systemd-journal`. Jika sesuai, tambahkan `JOURNAL_GID=<angka GID aktual>` ke `.env`. Jangan menyalin GID dari PC lain.

Buat file `compose.linux.yaml` berikut di folder project:

```yaml
services:
  recorder:
    group_add:
      - "${JOURNAL_GID:?Set JOURNAL_GID in .env}"
    volumes:
      - type: bind
        source: /etc/fstab
        target: /rootfs
        read_only: true
        bind: {create_host_path: false}
      - type: bind
        source: /var/log/journal
        target: /journal
        read_only: true
        bind: {create_host_path: false}
```

```sh
docker compose -f compose.portable.yaml -f compose.linux.yaml up -d --wait
```

Untuk mode ini, gunakan **kedua** opsi `-f` pada perintah Compose berikutnya. Mount file `/rootfs` hanya digunakan untuk membaca kapasitas filesystem dengan `statvfs`. Mount journal memberi recorder akses baca ke log host; web hanya mendapat ringkasan terpilih. Jika akses dibatasi SELinux, rootless Docker, atau user namespace, gunakan mode portabel biasa daripada menonaktifkan proteksi host. Event tunnel khusus memerlukan sumber `pc42-tunnel-watch` yang terpisah, bukan syarat menjalankan dashboard.

### Opsional: akses jarak jauh

Jalankan reverse proxy atau Cloudflare Tunnel pada **host Docker** dan arahkan ke `http://127.0.0.1:18044` (atau port pilihan). Gunakan domain sendiri, aktifkan TLS, dan set `HOMETRICS_HOST` ke domain itu. Proxy harus mempertahankan header `Host` dan menimpa `X-Forwarded-Proto` menjadi `https` untuk permintaan HTTPS. `localhost` dari container proxy berbeda dengan localhost host. Jangan membuka endpoint HTTP langsung ke internet. Buat DNS dan akses proxy sendiri; image tidak menyertakan akun, domain aktif, atau kredensial tunnel pemilik project.

## Operasional mode portabel

```sh
# Status, log, dan penggunaan resource
docker compose -f compose.portable.yaml ps
docker compose -f compose.portable.yaml logs --tail 50
docker compose -f compose.portable.yaml stats --no-stream

# Ganti password; restart web untuk memuat hash baru dan menutup sesi lama
docker compose -f compose.portable.yaml run --rm password --reset
docker compose -f compose.portable.yaml restart web

# Hentikan dan jalankan kembali tanpa menghapus histori atau password
docker compose -f compose.portable.yaml down
docker compose -f compose.portable.yaml up -d --wait
```

**Jangan tambahkan `-v` pada `down`** jika data perlu dipertahankan. `history` dan `auth` adalah named volume yang terpisah dari image. `restart: unless-stopped` berlaku setelah Docker kembali berjalan, kecuali container sebelumnya dihentikan manual. Di Docker Desktop pastikan aplikasinya juga dimulai kembali setelah login.

### Update dan rollback

Untuk instalasi dengan tag default, jalankan dari folder source yang sudah diperbarui:

```sh
docker tag hometrics:local hometrics:previous
docker build -t hometrics:local .
docker compose -f compose.portable.yaml up -d --force-recreate --wait
```

Jika build gagal, berhenti sebelum `up`. Untuk rollback image:

```sh
docker tag hometrics:previous hometrics:local
docker compose -f compose.portable.yaml up -d --force-recreate --wait
```

Jika memakai `HOMETRICS_IMAGE`, build dengan tag versi baru lalu ubah `.env` ke tag tersebut. Untuk rollback arahkan kembali ke tag lama. Rollback image **tidak** mengembalikan data atau skema SQLite. Backup volume sebelum update yang mengubah skema. Jangan menjalankan dua recorder untuk satu database.

### Memindahkan image tanpa source

Di PC asal, setelah build dengan tag default:

```sh
docker save -o hometrics.tar hometrics:local
```

Salin `hometrics.tar` dan `compose.portable.yaml` ke PC tujuan dengan arsitektur CPU yang kompatibel. Di PC tujuan:

```sh
docker load -i hometrics.tar
docker compose -f compose.portable.yaml run --rm password
docker compose -f compose.portable.yaml up -d --wait
```

Arsip ini berisi aplikasi, **bukan** histori atau password. Untuk pindah dari x86-64 ke ARM64 atau sebaliknya, paling sederhana salin source dan build di PC tujuan. Dukungan bergantung pada varian Linux base image untuk CPU tersebut.

## Instalasi bind mount

`compose.yaml` adalah konfigurasi lama untuk server Linux yang sudah disiapkan, bukan konfigurasi universal. Perintah `docker compose up` tanpa `-f` memilih file ini. Tidak ada build: image Python resmi menjalankan source yang di-mount read-only. Konfigurasi ini bergantung pada `/etc/rocky-release`, `/var/log/journal`, UID/GID lokal, `~/.local/share/hometrics/stats.db`, dan `~/.config/hometrics/verifier` yang sudah diinisialisasi.

```sh
# Hanya untuk instalasi bind mount yang sudah dikonfigurasi
docker compose ps
docker compose up -d --no-deps --force-recreate web
docker compose up -d --no-deps --force-recreate recorder
./change_password.sh
```

Recreate hanya service yang berubah: `web` untuk `web.py` atau `site/`, `recorder` untuk `record.py`. `change_password.sh` adalah script Python executable untuk instalasi lama dan memerlukan Python di host. **Jangan gunakan script ini untuk mode portabel.** Kedua mode tidak berbagi database atau password secara otomatis.

## Troubleshooting

| Gejala | Yang perlu dicek |
|---|---|
| `No such image` | Build atau `docker load` tag yang dipakai `HOMETRICS_IMAGE` di Docker context yang sama. |
| `port is already allocated` | Pilih `HOMETRICS_PORT` lain, kemudian jalankan `up -d --wait`. |
| Web gagal membaca `/auth/verifier` | Jalankan setup password sekali dengan nama project dan Compose file yang sama. |
| Login kembali ke halaman awal | Gunakan `http://localhost:PORT` atau HTTPS. Periksa izin cookie, hostname, dan header proxy. |
| Log host atau sensor tidak terlihat | Pastikan sumbernya tersedia di Linux yang menjalankan Docker. Docker Desktop tidak menyediakan semua sensor PC fisik. |
| Data kosong atau terlambat | Cek `docker compose -f compose.portable.yaml logs --tail 50 recorder`, ruang disk, dan status Docker. |

**Cakupan uji:** instalasi portabel diuji di Linux x86-64 dengan volume baru, pembuatan password, login, reset, dan persistensi sesudah `down`/`up`. Windows, macOS, dan ARM belum diuji langsung.

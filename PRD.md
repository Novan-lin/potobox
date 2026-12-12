# PRODUCT REQUIREMENTS DOCUMENT (PRD)

**Nama Produk:** PhotoBox Studio Kiosk — Bright Green Edition (Offline & Hardware-Trigger Ready)  
**Versi Dokumen:** 2.1 (Ready-to-Run Production Baseline)  
**Target Platform:** Windows 11 Pro (x64) — Portable Desktop Kiosk (`PyInstaller --onedir`)  
**Tema Visual:** Bright Green Studio (`#22C55E` Emerald / `#4ADE80` Mint / `#ECFDF5` Clean Surface)

---

## 1. Ringkasan Eksekutif & Tujuan Produk

**PhotoBox Studio Kiosk** adalah aplikasi *photobooth* mandiri berbasis Windows yang dirancang untuk bilik foto (*photo box*) komersial maupun acara tanpa ketergantungan internet maupun *payment gateway*. Sistem dirancang dengan arsitektur pemicu sesi (*session trigger*) modular yang mendukung **klik manual layar / tombol fisik** serta **tap kartu/token RFID**, dan dilengkapi mode **Mock Camera** agar aplikasi dapat langsung diuji dan dijalankan di PC mana pun sebelum disambungkan ke kamera DSLR.

### Tujuan Utama
* **Zero Monthly Fee & 100% Offline:** Seluruh aset UI (tanpa CDN eksternal), pemrosesan gambar 300 DPI, audio efek, dan pencetakan berjalan lokal di Mini PC.
* **Modular Trigger System:** Mendukung `MANUAL_CLICK`, `RFID_ONLY`, dan `HYBRID` melalui sakelar di Panel Admin Tersembunyi.
* **Color-Accurate Filter Pipeline:** Filter warna diproses konsisten oleh backend (`Pillow`) baik untuk pratinjau maupun hasil cetak 300 DPI agar tidak ada perbedaan warna (*color mismatch*).
* **Resilient Kiosk Operation:** Dilengkapi *health check* kamera & printer, *debounce* input RFID, arsip otomatis harian, *reprint* sesi terakhir, dan pengemasan `--onedir` agar cepat saat *booting*.

---

## 2. Spesifikasi Perangkat Keras & Lingkungan

| Komponen | Spesifikasi Target | Peran & Jalur Koneksi |
| --- | --- | --- |
| **Komputasi Utama** | Mini PC BMAX B6 Pro (Intel Core i5-1030NG7, RAM 16 GB, SSD NVMe 512 GB, Windows 11 Pro) | Menjalankan server lokal, *camera tethering*, *image compositing*, listener pemicu sesi, dan UI Kiosk. |
| **Kamera** | DSLR / Mirrorless (Canon / Nikon) + *Dummy Battery* (atau Mode `MOCK` untuk uji coba) | Terhubung via **USB 3.0** ke `digiCamControl` untuk *Live View* & foto resolusi penuh. |
| **Layar Tampilan** | Monitor LCD Touchscreen (rekomendasi) atau Non-Touchscreen | Terhubung via **HDMI** menampilkan antarmuka Kiosk layar penuh. |
| **Printer** | Printer Foto Dye-Sublimation (rekomendasi) atau Inkjet | Terhubung via **USB** sebagai *Windows Printer* untuk *silent print*. |
| **Pencahayaan** | Lampu bilik statis (*continuous lighting*) | Pencahayaan konstan; kamera dikunci di mode **Manual (`M`)** & **Manual Focus (`MF`)**. |
| **Modul Pemicu** | USB RFID Reader (125 kHz / 13.56 MHz HID) atau Tombol Arcade USB | Terhubung via **USB** untuk memicu pembukaan sesi otomatis. |

---

## 3. Arsitektur Sistem & Tech Stack

1. **Camera Control Layer (`services/camera_service.py`):**
   * **Mode `MOCK`:** Menghasilkan *Live View* dinamis & foto studio simulasi resolusi tinggi untuk pengujian instan tanpa DSLR.
   * **Mode `DIGICAMCONTROL`:** Berkomunikasi dengan `digiCamControl` (`localhost:5513`) untuk mengambil *liveview.jpg* dan memicu *shutter* DSLR ke `storage/captures/`.
2. **Backend & Print Engine (`app.py`, `services/`):**
   * **Framework:** `Flask` melayani API lokal dan aset frontend offline.
   * **Image Processing:** `Pillow (PIL)` melakukan *center-crop*, menerapkan filter (`original`, `bw`, `warm`, `fresh_green`), dan menempelkan foto ke template PNG 300 DPI.
   * **Silent Print Engine:** `pywin32` / Windows Print Spooler dengan mode simulasi aman (*dry-run*) jika printer fisik tidak terpasang, serta fitur **Reprint Last Session**.
3. **Frontend & Trigger Listener (`frontend/`):**
   * **UI/UX:** HTML5, CSS3 custom (*Bright Green Studio Theme*, 100% offline tanpa CDN), dan Vanilla JavaScript.
   * **RFID HID Listener:** Skrip global yang menangkap input cepat (< 80 ms) dari USB RFID Reader + `Enter` dengan *debounce* dan *state guard*.
4. **Desktop Kiosk Wrapper:**
   * Dapat dijalankan lewat browser (`--browser` / mode dev) atau dibungkus `pywebview` (`--kiosk`) menjadi jendela fullscreen tanpa border.

---

## 4. Alur Pengguna & State Machine

1. **`STANDBY_SCREEN` (Layar Awal):**
   * Menampilkan *attract screen* bertema hijau cerah, indikator status sistem (Kamera & Printer), serta tombol **"MULAI FOTO"** (Mode `MANUAL_CLICK` / `HYBRID`) atau animasi **"TEMPELKAN KARTU RFID"** (Mode `RFID_ONLY`).
2. **`FRAME_SELECTION` (Pilih Bingkai):**
   * Pengunjung memilih desain bingkai dari `config/frames_config.json` (contoh: Strip 1x3 Bright Green, Strip 1x4 Mint, Kolase 4R 2x2).
3. **`CAPTURE_SESSION` (Sesi Pemotretan):**
   * Menampilkan *Live View* cermin (*mirrored*), progres jepretan (`Foto 1 dari 5`), hitung mundur besar, efek *screen flash*, audio *shutter*, dan pratinjau hasil selama 1,5 detik.
4. **`PHOTO_SELECTION_EDIT` (Pilih Foto, Filter & Jumlah Cetak):**
   * **Kiri:** Pratinjau bingkai interaktif (klik foto untuk mengisi slot, klik slot untuk menghapus/menukar).
   * **Kanan:** Galeri hasil jepretan, pilihan filter (`Original`, `B&W`, `Warm Vintage`, `Fresh Mint`), jumlah cetak (`1x` / `2x`), dan *Auto-Proceed Timer* 60 detik.
5. **`PROCESSING_PRINT` (Render & Cetak):**
   * Backend merender gambar 300 DPI ke `storage/outputs/`, mencetak otomatis, menampilkan nomor sesi, lalu kembali ke `STANDBY_SCREEN`.

---

## 5. Panel Admin Tersembunyi (`Ctrl + Shift + A`)

Dilindungi PIN 4 digit (default: `1234`, dapat diubah di `config/settings.json`):
* **Trigger Mode:** `MANUAL_CLICK`, `RFID_ONLY`, atau `HYBRID`, serta validasi RFID (`WHITELIST` vs `OPEN_TOKEN`).
* **Manajemen RFID:** Tambah/hapus UID kartu secara manual atau *Scan & Register* langsung, serta lihat log sesi.
* **Kamera & Timer:** Pilih `MOCK` atau `DIGICAMCONTROL`, atur durasi *countdown* (3/5/7 detik), jumlah ekstra jepretan, dan tombol **Test Capture**.
* **Printer & Reprint:** Pilih printer Windows atau aktifkan *Print Simulation*, atur *copy count*, **Test Print**, dan **Reprint Sesi Terakhir**.
* **Frame Config:** Lihat daftar bingkai aktif dan unggah bingkai `.png` baru.

---

## 6. Kontrak API Lokal (`app.py`)

| Method | Endpoint | Fungsi |
| --- | --- | --- |
| `GET` | `/api/health` | Status kamera, printer, dan kesiapan kiosk. |
| `GET` | `/api/config` | Pengaturan publik aktif & daftar frame. |
| `POST` | `/api/trigger/validate` | Validasi pemicu (`MANUAL` / `RFID`) & catat log sesi. |
| `GET` | `/api/camera/liveview` | Stream frame JPEG *Live View* (`MOCK` atau `digiCamControl`). |
| `POST` | `/api/camera/capture` | Ambil foto baru, simpan ke `storage/captures/`, kembalikan URL. |
| `POST` | `/api/preview/filter` | Hasilkan pratinjau foto berfilter dari backend agar konsisten dengan cetak. |
| `POST` | `/api/print` | Render 300 DPI, simpan ke `storage/outputs/`, dan kirim ke printer. |
| `POST` | `/api/admin/login` | Verifikasi PIN Panel Admin. |
| `GET/POST` | `/api/admin/settings` | Baca atau perbarui `config/settings.json`. |
| `GET/POST/DELETE` | `/api/admin/rfid` | Kelola whitelist & log kartu RFID. |
| `POST` | `/api/admin/reprint` | Cetak ulang file output terakhir. |

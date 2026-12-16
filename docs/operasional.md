# Saat sesi PhotoBox terganggu

## Aplikasi tertutup saat pelanggan berfoto

1. Buka kembali kios di komputer yang sama. Pastikan pelanggan yang sama masih di studio.
2. Tekan **Pulihkan sesi** di layar awal dan masukkan PIN Studio Admin. Tombol hanya muncul bila ada sesi yang dapat dipulihkan.
3. Jika masih ada pose tersisa, minta pelanggan menekan **Mulai Foto** saat siap. Jika sesi sudah masuk tahap edit, periksa pilihan foto, filter, bingkai dan jumlah salinan. Waktu edit dimulai kembali.
4. Bila gangguan terjadi saat mencetak, periksa hasil fisik dan antrean Windows dahulu agar tidak mencetak dua kali. Gunakan **Jejak & Riwayat Foto** untuk cetak ulang bila diperlukan.

Kios menyimpan satu sesi selama 30 menit sejak pembaruan terakhir. Membatalkan layar voucher tetap mempertahankan sesi lama. Voucher baru yang diterima, sesi baru tanpa voucher, keluar dari editor, atau pengiriman cetak yang berhasil akan mengakhiri pemulihan sesi sebelumnya. Foto sumber harus masih ada di komputer.

## Internet terputus

Jika Drive sudah diaktifkan dan login sebelumnya tersimpan, aplikasi menyimpan antrean lokal. Biarkan aplikasi berjalan. Setelah aplikasi dibuka kembali, antrean dilanjutkan otomatis. Jeda percobaan bertambah hingga sekitar lima menit. Jika waktu QR habis, buka kembali tab **Jejak & Riwayat Foto** dan cocokkan nomor sesi serta waktu sebelum membantu pelanggan membuka Drive. QR bisa tersedia saat foto asli masih dalam proses unggah.

Jangan hapus riwayat atau file foto yang masih menunggu unggahan. Antrean mengikuti masa penyimpanan arsip studio. Periksa koneksi akun jika petugas melihat pesan untuk menghubungkan ulang Drive. Hindari mengganti akun Drive selama antrean masih berisi foto pelanggan.

## Pemeriksaan sebelum buka

Di **Studio Admin → Perangkat & Port**, status kios diperiksa sekitar lima detik sekali saat tab aktif. Gunakan **Scan Ulang Perangkat** untuk memperbarui daftar lengkap. Pastikan gambar bergerak di kios dan lakukan satu cetak uji 4R. Status USB tidak memastikan kertas atau tinta tersedia. EOS Webcam Utility dapat mengirim tampilan pengganti meski kamera fisik belum siap.

## Pendapatan dan persediaan

Buka **Studio Admin → Pendapatan & Stok**. Isi harga sesi termasuk satu lembar, harga tiap lembar tambahan, sisa kertas 4R, kapasitas tinta atau ribbon yang masih tersedia dalam satuan lembar 4R, dan batas peringatan. Ketuk angka untuk membuka papan angka lalu tekan **Terapkan** dan **Simpan tarif & stok**. Stok kosong berarti pemantauan belum aktif. Angka nol berarti habis.

- Laporan memakai tanggal lokal komputer. Pilih tanggal untuk melihat rekap satu hari beserta total bulan tersebut. Kartu stok selalu menunjukkan saldo saat ini.
- Pencatatan dimulai setelah pembaruan. Tarif awal Rp0. Mengubah tarif hanya memengaruhi sesi berikutnya. Riwayat lama tidak dihitung mundur. Estimasi belum memperhitungkan pembayaran, diskon atau pengembalian dana.
- Satu cetakan berisi dua strip memakai satu lembar 4R. Cetak ulang dan tes cetak juga memakai stok, tanpa menambah pendapatan. Simulasi tidak dicatat.
- Aplikasi menghitung pekerjaan yang diterima antrean cetak Windows. Kertas macet, pembatalan di printer, pembersihan tinta dan cetak dari aplikasi lain perlu dikoreksi manual. Peringatan stok tidak memblokir sesi.
- Database lokal tersimpan di `storage/runtime/studio.sqlite3`. Cadangkan saat aplikasi ditutup, terutama bila mengganti folder instalasi. Menghapus foto dari riwayat tidak menghapus catatan pendapatan.

## DSLR USB

Pastikan model kamera mendukung pengambilan foto melalui digiCamControl. Tutup EOS Webcam Utility dan aplikasi lain yang menggunakan kamera. Sambungkan USB, pilih JPEG resolusi penuh dan transfer ke PC. Jalankan digiCamControl, aktifkan Webserver, lalu cek URL tersimpan di **Pengaturan & RFID**. Bila pengaturan folder otomatis tidak didukung, arahkan folder sesi digiCamControl ke `storage/captures` milik instalasi PhotoBox ini.

Gunakan **Tes DSLR USB** sebelum mengubah mode kios. Periksa pratinjau, resolusi aktual dan ukuran file. Bila berhasil, pilih **DSLR USB · Foto asli via digiCamControl**, simpan, lalu uji sesi lengkap termasuk live view. Jika perangkat tidak kompatibel, pilih kembali opsi webcam sebelumnya. Resolusi tetap mengikuti pengaturan kamera.

## GIF dan Boomerang

Di **Pengaturan & RFID**, pilih **Animasi dari pose terpilih**, lalu simpan. Fitur ini awalnya nonaktif. Pilih setidaknya dua foto berbeda dalam bingkai. GIF memutar pose secara berurutan. MP4 mengulang pose maju dan mundur. Keduanya dibuat dari foto terpilih dengan filter sesi, tanpa merekam video langsung atau suara.

Hasil dibuat setelah perintah cetak dan tersedia melalui **Jejak & Riwayat Foto**. Segarkan riwayat bila proses belum selesai. Bila Drive aktif dan sudah terhubung, file menyusul di folder QR yang sama. Bila MP4 gagal dibuat, periksa dukungan codec OpenCV di PC dan gunakan GIF sementara.

# Sesi dan browser khusus

Baca saat pengguna ingin masuk, keluar, ganti akun, atau hasil mengembalikan `NEED_LOGIN`.

## Browser khusus

- Semua channel browser berbagi satu konfigurasi browser khusus, terpisah dari Chrome harian pengguna; program tidak menutup atau mengubah browser harian pengguna.
- Kernelnya mengutamakan CloakBrowser; bila unduhan atau pemasangan gagal, pakai Chrome yang sudah terpasang di mesin ini dan ingat cadangan itu, jangan mengunduh ulang tiap kali. Setelah jaringan diperbaiki, boleh coba lagi dengan `agent-reach browser setup --retry-cloak`.
- `agent-reach add <channel>` menyiapkan Node, OpenCLI, kernel, dan ekstensi otomatis. Alat dipasang pada versi yang diuji rilis ini. Di Windows dengan cadangan Chrome, pengguna mungkin perlu mengeklik "Tambahkan ke Chrome" sekali.
- Secara bawaan headless, tanpa jendela muncul. Hanya `agent-reach login <channel>` yang menampilkan jendela; selama jendela terbuka, kueri memakai jendela itu langsung dan tidak menutupnya, dan selama pengguna masuk tunggu sampai mereka bilang sudah masuk baru mencari lagi. Setelah jendela ditutup, kueri berikutnya kembali headless.
- Menganggur 10 menit tertutup otomatis, panggilan berikutnya membuka lagi; operasi halaman nyata dan panggilan Reach mengatur ulang penghitungnya. Selama masuk, sesi disimpan berkala, pengguna tidak perlu menutup jendela.
- Bisa paralel: satu platform paling banyak 2 bersamaan, semua platform total 4, sisanya antre paling lama 2 menit, lewat itu mengembalikan `BUSY`. Dua pencarian di platform yang sama berjarak setidaknya 10 detik. Membuka jendela masuk, keluar, dan memasang ulang browser menunggu kueri yang sedang berjalan selesai dulu.
- `agent-reach browser status` melihat status, `browser setup` menyiapkan kernel dan ekstensi, `browser stop` menutup browser yang dikelola program.

## Memakai ulang login yang ada secara otomatis

1. Pertama kali sebuah situs dipakai, bila Chrome pengguna terhubung ke ekstensi OpenCLI, program menyalin login situs itu (hanya cookie situs itu) sekali ke browser khusus. Tidak menyalin seluruh direktori browser, situs lain, atau brankas kata sandi, dan tidak mengubah browser sumber.
2. Setelah berhasil disalin, sesi tersimpan dipakai terus, tidak disalin ulang berdasarkan waktu. Cookie ada bukan berarti login masih berlaku; hasil aksi nyata yang menentukan.
3. Bila Chrome pengguna tidak terhubung ke ekstensi, jangan janjikan pemakaian ulang otomatis, dan jangan simpulkan pengguna belum masuk dari situ; pakai sesi yang sudah disimpan Reach.
4. Bila beberapa browser di mesin ini masuk ke situs itu: `agent-reach browser profiles` mendaftar sumbernya, `agent-reach browser use <ID>` memilih satu, tidak berganti acak.
5. `agent-reach login <channel> --import-existing` menyalin ulang login situs itu secara aktif sekali, tanpa membuka jendela. Bila tidak ada login yang bisa disalin, atau OpenCLI Bridge tidak berjalan, mengembalikan `NEED_SETUP` dan sesi tersimpan tidak berubah.
6. Bila pengguna pernah masuk sendiri di jendela khusus, atau menjalankan `logout` / `remove`, login tidak lagi disalin otomatis, supaya login yang sudah dikeluarkan tidak hidup lagi.

## Saat pengguna harus masuk sendiri

- Hanya bila benar-benar mengembalikan `NEED_LOGIN`, dan sisa tugas memang membutuhkan jalur itu, minta pengguna masuk. Ada tombol masuk di samping isi utama bukan berarti masuk diwajibkan.
- `agent-reach login <channel>` membuka browser khusus ke halaman masuk situs itu, pengguna menyelesaikan masuk sendiri. Kamu tidak masuk atas nama mereka, tidak meminta kata sandi, tidak mengeluarkan cookie.
- Bila hasil memuat `next` yang menulis langkah berikutnya, ikuti itu; sebagian channel alat asli (misalnya Xueqiu) setelah masuk perlu menjalankan lagi `agent-reach login <channel> --sync`.
- Setelah pengguna selesai, jalankan lagi aksi aslinya untuk memverifikasi.

## Perbedaan platform

- Pencarian di dalam situs Boss Zhipin lewat OpenCLI, berbagi browser khusus. Bila detail lowongan karena laporan keliru hulu mewajibkan masuk, jangan suruh pengguna masuk berulang-ulang.
- Bilibili hanya menyerahkan login yang ada ke alat baris perintah resmi Bilibili saat membaca subtitle; pencarian biasa tidak menyiapkan browser.
- Komunitas Xueqiu membutuhkan masuk; sesi kedaluwarsa dalam beberapa jam, setelah itu ulangi langkah masuk.

## Keluar dan menghapus

- `agent-reach logout <channel>`: menghapus login situs itu di browser khusus dan status channel itu sendiri, situs lain tetap.
- `agent-reach remove <channel>`: menghapus channel, sekaligus membersihkan login dan penyimpanan situs itu, situs lain tetap. Bila pembersihan gagal, catatan channel tetap dan galat dikembalikan, pengguna bisa mencoba lagi.
- Setelah keduanya, login situs itu tidak lagi disalin otomatis.

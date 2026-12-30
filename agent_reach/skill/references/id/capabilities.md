# Cakupan kemampuan

Baca saat pengguna bertanya apa yang bisa diambil atau seberapa lengkap hasilnya. Tabel di bawah adalah kemampuan yang dinyatakan, bukan jaminan hasil di semua jaringan, akun, dan konten.

## Tiga lapisan

- **Publik, bisa dicoba**: alat web bawaan agen, alat asli platform, atau antarmuka publik mungkin sudah memenuhi tugas; tidak perlu memasang browser atau masuk. Jawab berdasarkan bukti yang benar-benar didapat.
- **Tambahan Reach**: aksi yang dinyatakan rilis saat ini, lihat `agent-reach channels`. Bila perlu konfigurasi, pakai dulu sesi yang tersimpan di browser khusus; pengguna masuk sendiri hanya bila jalur yang dipilih benar-benar mewajibkannya.
- **Terverifikasi di mesin ini**: hanya aksi konkret yang terakhir berhasil diterima di mesin ini; terpasang, sesi tersimpan, dan jaringan terjangkau tidak sama dengan diterima secara bisnis.

## Channel rilis ini

| Channel | Jalur publik yang bisa dicoba | Tambahan Reach dan batasnya |
|---|---|---|
| GitHub | Repositori publik, README, Issue/PR | Pencarian repositori, baca repositori/Issue/PR dan komentar yang dikembalikan; izin privat dinilai terpisah |
| YouTube | Pencarian, judul, deskripsi; alat asli mungkin mendapat sebagian komentar dan isi subtitle | search/read/subtitle/transcribe; saat ini tidak ada aksi comments yang seragam; daftar trek bukan isi subtitle, dan tanpa subtitle transkrip bergantung pada alat terkait |
| Bilibili | Pencarian, deskripsi; sebagian antarmuka publik bisa mengembalikan komentar dan ID induk-anak | search/read/hot/subtitle; saat ini tidak ada aksi comments yang seragam; subtitle berbeda menurut video dan jalur akses |
| Reddit | Pencarian, isi utama, sebagian komentar; sebagian JSON publik bisa memuat komentar dan parent_id | Browser search/read/subreddit; masuk bergantung pada jalur yang dipilih, pohon komentar dan semua balasan tidak dijamin lengkap; tidak menyediakan kirim komentar |
| X/Twitter | Unggahan publik tunggal yang kena pencarian; sebagian embed resmi publik bisa mengembalikan teks penuh | search/profile/tweets/thread; unggahan tunggal terbaca bukan berarti aliran balasannya terbaca, pohon komentar tidak dijamin lengkap |
| Xiaohongshu | Daftar atau indeks publik mungkin punya ID catatan, penulis, judul; kolom kosong tidak boleh ditebak | search/read/comments; deskripsi teks, komentar tingkat atas dan balasan yang termuat; tidak menjamin semua komentar, tidak mengaku memahami gambar/video |
| Instagram | Sebagian indeks dan info profil dangkal; kerangka aplikasi HTML bukan unggahan | search mencari pengguna, profile profil, posts deskripsi unggahan pengguna tertentu; tidak ada aksi komentar seragam, tidak mengaku memahami gambar/video |
| Facebook | Sebagian indeks atau cuplikan HTML; cuplikan mungkin terpotong | search/profile; tidak ada aksi detail atau komentar seragam, jangan jadikan cuplikan pencarian sebagai teks penuh |
| LinkedIn | Cari lowongan publik, baca JD publik | jobs/read mencoba web publik dulu; hanya opencli yang dinyatakan yang langsung masuk situs; tidak menjamin semua lowongan terbaca |
| BOSS | Indeks pencarian mungkin punya cuplikan lowongan | search/read daftar lowongan dan JD; jangan menebak angka dari gaji terkode; kemampuan cadangan detail mengikuti pernyataan channel |
| V2EX | Topik, isi utama, dan balasan publik | hot/node/read/user; cakupan yang dikembalikan mengikuti respons kali ini, balasan tersembunyi atau hilang tidak dijamin |
| Xueqiu | Sebagian kutipan publik dan info indeks | quote/search/hot_posts/hot_stocks; jalur kutipan dan komunitas diterima terpisah |
| Web | Pencarian/pembacaan bawaan agen | Reach web search/read adalah cadangan anonim; cuplikan, kerangka halaman, dan halaman verifikasi tidak bisa dijadikan isi utama lengkap |
| Xiaoyuzhou | Judul dan deskripsi halaman episode | transcribe satu episode penuh jadi teks; perlu Groq Key dari pengguna (`agent-reach configure groq-key`) |

Untuk kemampuan setelah masuk, katakan "bisa mengaktifkan/mencoba aksi browser di atas", bukan "setelah masuk mendukung semua komentar". Bila pengguna melewatkan masuk, sampaikan bukti publik yang sudah ada.

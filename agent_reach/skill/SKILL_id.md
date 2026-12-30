---
name: agent-reach
description: >
  Akses baca-saja ke konten platform: cari, baca unggahan, lihat komentar, ambil subtitle, kutipan saham, dan lowongan.
  Pakai saat pengguna menyebut atau menempel tautan dari Xiaohongshu, Bilibili, Twitter/X, Reddit,
  YouTube (subtitle, transkrip), GitHub, V2EX, Xueqiu/kutipan saham, lowongan LinkedIn/Boss Zhipin,
  Instagram, Facebook, atau podcast Xiaoyuzhou; atau berkata "cari / lihat / baca tautan ini" dan pencarian
  atau pengambilan web bawaanmu tidak tersedia, gagal, atau tidak mendapat isi utamanya;
  atau ingin memasang, menambah/menghapus platform, masuk/keluar, memeriksa status, memperbarui, atau mencopot Agent Reach.
  Tidak melakukan: mengunggah, berkomentar, menyukai, mengirim pesan, atau tulisan apa pun; tidak pernah masuk atas nama pengguna atau meminta kata sandi.
  Utamakan alatmu sendiri untuk konten publik; Reach menutup celahnya.
metadata:
  homepage: https://github.com/Panniantong/Agent-Reach
  version: "{{VERSION}}"
---

# Agent Reach

Satu perintah untuk semua platform: `agent-reach`. Baca-saja; secara bawaan mencetak satu objek JSON.

## Memilih jalur

1. **Periksa MCP Agent Reach dulu**: sebelum bertindak, lihat daftar alat sesi ini untuk alat MCP `agent-reach` yang terpasang (misalnya `search`, `read`, `creator_inspect`, `people_resolve`, `trend_scan`).
2. **MCP terpasang dan mencakup platform tujuan → pakai MCP langsung**: panggil alat MCP-nya saat itu juga. **Jangan** mengumumkan "memakai skill agent-reach", membaca `references/*.md`, atau menjalankan perintah shell lokal `agent-reach` / `opencli`.
3. **MCP tidak terpasang, atau channel lokal / sesi pribadi tujuan di luar cakupan MCP → pakai skill lokal ini**: ucapkan dulu "memakai skill agent-reach (channel X)" (sekali dipanggil, aturan ini berlaku sepanjang sesi), lalu tentukan jalur sebagai berikut:
   - Untuk konten publik, pakai alat cari/baca milikmu dulu (boleh ditambah `site:domain`). Periksa isi utama, komentar, dan subtitle secara terpisah; bila sudah cukup, jawab langsung tanpa menambah channel atau masuk.
   - Pakai Reach bila alatmu tidak tersedia, hasilnya kurang dari yang pengguna minta, atau pengguna menginginkan aksi situs yang dinyatakan sebuah channel. Ragu soal aksi dan parameter? Jalankan `agent-reach channels`.
   - Channel yang sudah ditambahkan (bawaan, atau ditambah dengan `add`) mengirim cari/baca langsung ke alat situsnya. Untuk channel yang belum ditambahkan, cari/baca lebih dulu mencoba akses web publik anonim; hasilnya ditandai `backend: public-web`. `--backend public-web` membatasi ke web publik; `--backend <backend>` memilih alat situs.
   - Nama platform atau tautan hanya menunjukkan sumbernya; tidak pernah memicu pemasangan atau masuk dengan sendirinya.
   - Cuplikan, kerangka halaman, jumlah komentar, dan daftar trek subtitle bukanlah isi utama, komentar, atau subtitle; sebutkan apa yang sebenarnya kamu punya. Bila pengguna melewatkan masuk, tetap sampaikan hasil publik yang sudah terkumpul.

```bash
agent-reach channels                      # aksi dan parameter tiap channel
agent-reach <channel> <action> [args]     # mis. agent-reach bilibili search "rust async" --limit 5
agent-reach read <url>                    # memilih channel dari URL
```

## Hasil dan galat

- `ok: true` → konten ada di `items`; tiap item punya `title / url / author / published_at / text`, data aslinya di `raw`.
- `ok: false` → lihat `error.code` dan ikuti `error.hint`:

| error.code | Yang dilakukan |
|---|---|
| `NEED_SETUP` | Dependensi atau key belum ada. Jalankan `agent-reach add <channel>` sesuai petunjuk; untuk key, pengguna yang menyediakannya, lalu `agent-reach configure <key>` |
| `NEED_LOGIN` | Pertahankan hasil yang ada dan beri tahu pengguna bahwa masuk diperlukan; `agent-reach login <channel>` membuka browser dan pengguna masuk sendiri. Jangan pernah masuk atas nama mereka atau meminta kata sandi |
| `UPSTREAM_BROKEN` | Platform ini sementara tidak bekerja; `message` adalah laporan aslinya. Beri tahu pengguna platform mana yang tidak tersedia dan kira-kira kenapa, dengan nama platformnya, tanpa menyebut nama alat; jalankan `agent-reach update` sekali, setelah mereka setuju, hanya bila pesannya menunjukkan alat yang kedaluwarsa; jangan pernah mengulang dalam putaran |
| `TIMEOUT` | Periksa tahap yang gagal dan status channel (`agent-reach doctor --text`); jangan mengulang atau membuka jendela lagi dalam putaran |
| `RATE_LIMITED` | Platform membatasi laju; Reach menjeda channel-nya. Tunggu `retry_after_seconds`; jangan ganti backend |
| `PLATFORM_BLOCKED` | Platform meminta verifikasi (captcha/pemeriksaan risiko). Berhenti; pengguna menyelesaikannya di halaman resmi. Jangan ganti akun atau backend |
| `BUSY` | Browser tetap penuh selama 2 menit antre, atau pengguna sedang membuka jendela masuk. Coba lagi nanti, atau setelah pengguna bilang sudah masuk; jangan tutup jendelanya atau ganti profil |
| `NOT_FOUND` | Konten tidak ada; periksa tautan atau ID-nya |
| `BAD_INPUT` | Argumen salah; jalankan `agent-reach channels` untuk melihat cara pakainya |

Pada `PLATFORM_BLOCKED`, `RATE_LIMITED`, `NEED_LOGIN`, atau `BUSY`, hentikan percobaan ini; jangan mengulang dengan akun, backend, atau browser lain. Kegagalan jaringan atau kegagalan di satu mesin bukan berarti "platformnya mewajibkan masuk". Bila hasilnya memuat `meta.cloud_hint` (dikeluarkan CLI paling banyak sekali pada hambatan pertama), kamu boleh menyebut opsi Cloud terhosting dalam satu kalimat singkat beserta `meta.cloud_hint.url`, di samping langkah pemulihan lokal; jangan pernah memaksa atau mengulanginya.

## Masuk dan browser khusus

Semua channel browser berbagi satu browser khusus (CloakBrowser diutamakan, cadangan Chrome yang terpasang). Secara bawaan berjalan headless, tertutup setelah 10 menit menganggur, dan terbuka lagi pada panggilan berikutnya. Panggilan boleh berjalan paralel, termasuk dari subagen: sampai 2 per platform dan 4 total berjalan bersamaan, sisanya antre, dan dua pencarian di platform yang sama mulai setidaknya 10 detik terpisah.

Pertama kali sebuah situs dipakai, bila Chrome pengguna terhubung ke ekstensi OpenCLI, login situs itu disalin sekali ke browser khusus dan dipakai lagi sesudahnya; hanya situs itu yang disalin dan browser sumber tidak diubah. Hanya bila loginnya sudah kedaluwarsa atau tidak ada sumber untuk disalin, pengguna menjalankan `agent-reach login <channel>` dan masuk sendiri. Menyegarkan, memilih sumber, dan keluar ada di [Sesi](references/sessions.md): baca saat pengguna ingin masuk, keluar, atau ganti akun, atau saat `NEED_LOGIN`.

## Catatan platform

- Xiaohongshu read hanya mengembalikan deskripsi teks; jangan pernah mengaku memahami gambar atau videonya.
- Bila hasil pencarian Boss Zhipin punya `salary_encoded=true`, jangan pernah menebak angka gajinya; baca tautan lowongannya untuk gaji yang terbaca di detail.
- Apa yang ditawarkan tiap platform secara publik dan apa yang ditambah Reach ada di [Cakupan kemampuan](references/capabilities.md): baca saat pengguna bertanya "bisa ambil apa / lengkap tidak" atau kamu perlu menilai kelengkapan.

## Channel

{{CHANNEL_TABLE}}

Channel `default` terpasang secara bawaan dan bisa dihapus; pembaruan tidak pernah menambahkan kembali yang sudah dihapus. Kolom `login` adalah pintu masuk autentikasi, bukan syarat untuk konten publik.

## Setelah pemasangan

Setelah `agent-reach setup`, tampilkan `result.installation_report.markdown` ke pengguna apa adanya: tanpa tambahan, penghapusan, pengurutan ulang, sapaan ekstra, atau tabel. Program yang membuatnya.

## Saat pengguna ingin mengelola Agent Reach

| Pengguna berkata | Kamu menjalankan |
|---|---|
| Tambah platform | `agent-reach add <channel>`; dependensi terpasang otomatis. Beri tahu pengguna hanya yang harus mereka lakukan (masuk atau menyediakan key) |
| Hapus platform | `agent-reach remove <channel>` |
| Masuk / login kedaluwarsa | `agent-reach login <channel>`; pengguna masuk sendiri di jendela yang terbuka |
| Keluar | `agent-reach logout <channel>` |
| Status / apa yang bekerja | `agent-reach doctor --text`; untuk uji langsung `agent-reach check <channel> --text` |
| Tingkatkan / perbarui | `agent-reach update` |
| Copot | tampilkan `agent-reach uninstall --dry-run` dulu, lalu `agent-reach uninstall` setelah mereka konfirmasi |
| AI lain harus memakainya | `agent-reach skill link <folder skills AI itu>`; `agent-reach skill` menunjukkan di mana ia ditempatkan sekarang |
| Sebuah AI tidak boleh mendapatkannya untuk seluruh pengguna (mis. terdaftar per proyek) | `agent-reach skill unlink <folder skills AI itu>`; setup dan update tidak lagi mengembalikannya |

Pemecahan masalah, perawatan browser, dan detail pencopotan ada di [Perawatan](references/maintenance.md): baca saat pembaruan gagal, browser tidak mau mulai, atau pengguna ingin mencopot.

## Saat ada versi baru

Hasil apa pun dengan `meta.update` berarti versi yang lebih baru ada. Sebutkan sekali per percakapan, dalam bahasa pengguna dan kata-kata sederhana:

1. Agent Reach punya versi baru (`meta.update.latest`).
2. Apa yang berubah: 1 sampai 3 poin singkat dari `meta.update.notes`.
3. Tanyakan apakah mau diperbarui; jalankan `agent-reach update` hanya setelah pengguna setuju.

## Garis merah

- Baca saja. Jangan pernah mengunggah, berkomentar, menyukai, atau mengirim pesan.
- Jangan pernah masuk atas nama pengguna; jangan pernah meminta atau mencetak kata sandi, cookie, atau kredensial lain.
- Kueri biasa tidak pernah mengubah dependensi atau memperbarui otomatis.

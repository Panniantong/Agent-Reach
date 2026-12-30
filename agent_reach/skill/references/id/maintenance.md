# Perawatan

Baca saat pembaruan gagal, browser tidak mau mulai, channel melaporkan galat, atau pengguna ingin mencopot.

- Perbarui: `agent-reach update` meningkatkan Agent Reach, alat channel yang sudah ditambahkan, dan skill; `agent-reach update --check` hanya memeriksa apakah ada versi baru. Jalankan hanya setelah pengguna setuju.
- Status: `agent-reach doctor --text` membaca status lokal, tanpa jaringan; `agent-reach check <channel> --text` menguji langsung sekali lewat jaringan (`--search` hanya menguji pencarian/lowongan). Berhasil terpasang tidak sama dengan lulus uji langsung.
- Browser: `agent-reach browser status` melihat status, `browser setup` menyiapkan kernel dan ekstensi, `browser stop` menutup; setelah unduhan CloakBrowser gagal dan jaringan diperbaiki, boleh `browser setup --retry-cloak`.
- Bedakan tahap kegagalannya: unduhan dependensi, koneksi browser, masuk, pemuatan halaman, dan batas laju platform adalah hal berbeda; jangan sebut habis waktu jaringan sebagai login kedaluwarsa.
- Alat hulu melaporkan galat: catat galat dan versinya, setelah pengguna setuju jalankan `agent-reach update` sekali; jangan ubah berkas pemasangan alat hulu, jangan mengulang dalam putaran.
- `PLATFORM_BLOCKED`, `RATE_LIMITED`, `NEED_LOGIN`, `BUSY`: hentikan percobaan ini, tunggu pengguna menangani, jangan mengulang, jangan membuka jendela lagi.
- Key dan proksi: `agent-reach configure groq-key | openai-key | proxy | github-token`, nilainya disediakan pengguna sendiri.
- Konflik port (`Port <n> belongs to an unmanaged browser`): program lain memakai port browser khusus (bawaan 9222). Jangan tutup program pengguna itu; setelah pengguna setuju, `agent-reach configure browser-port <port kosong>`.
- Copot: tampilkan `agent-reach uninstall --dry-run` ke pengguna dulu untuk melihat cakupannya, setelah konfirmasi `agent-reach uninstall`. Hanya yang dipasang Reach sendiri yang dihapus; berkas dan browser lain pengguna tetap.

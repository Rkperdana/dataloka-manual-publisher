# Dataloka Manual Publisher

Repo publik untuk kode **draf BPS** dan **berita harga emas**. Tidak ada jadwal penerbitan. Workflow publik hanya mengeluarkan status umum: log rinci, hasil draf, riwayat kerja, dan aset tetap privat.

- `validate.yml`: pengujian dengan data sintetis. Tidak memakai secrets atau menulis ke WordPress.
- `manual.yml`: hanya dipicu manual dari cabang utama oleh pemilik. Mode bawaan `check` memeriksa akses tanpa menulis.
- Publikasi produksi tetap dikunci sampai akses, state privat, dan penghentian jalur lama selesai diverifikasi.

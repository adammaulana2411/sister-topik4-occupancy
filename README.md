# SISTER Topik 4 — Occupancy Counter (Privacy-Preserving)

Repositori proyek IoT Penghitung Okupansi Ruangan yang Menjaga Privasi (wajib perangkat keras nyata, tanpa kamera).

## Struktur Repositori
- `firmware/` : Kode mikrokontroler (filter median, FSM arah, koreksi PIR, store-and-forward, MQTT/TLS)
- `cloud/` : Konfigurasi/catatan Azure IoT Hub, topik, ACL, dan dashboard
- `data/` : CSV eksperimen E1/E2, log sampel privasi MQTT, dan `security_logs/`
- `scripts/` : Skrip analisis & reproduksi grafik (`analyze_data.py`)
- `paper/` : Draf IEEE, gambar arsitektur, bahan presentasi

## Tata Kelola AI
Lihat `AI_USAGE.md` untuk rekam jejak bantuan AI.

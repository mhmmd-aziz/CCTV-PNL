# AW300 Smart CCTV — Multi-Camera AI & Mi Home Control Dashboard

Dashboard web modern berbasis **FastAPI + PyAV + YOLOv8n + go2rtc + React/Vite** untuk pemantauan CCTV multi-kamera real-time (**Xiaomi Outdoor Camera AW300 / Mi Home**, RTSP/ONVIF merek lain seperti Tapo/EZVIZ/Hikvision/Dahua, dan Webcam USB) lengkap dengan kontrol hardware langsung, audio 2 arah, rekaman MP4, dan riwayat deteksi AI.

---

## Fitur Utama

- **Grid Multi-Kamera Adaptif (`Auto`, `1x1`, `2x2`, `3x2`)**: Layout menyesuaikan jumlah kamera aktif, lengkap dengan sidebar navigasi interaktif.
- **Setup Multi-Kamera Fleksibel**:
  - **1 Akun Mi Home Banyak Kamera**: Login sekali di dashboard, seluruh kamera Xiaomi di akun otomatis terdeteksi via `go2rtc` dan dapat dipilih per `did`.
  - **Kamera Merek Lain**: Preset siap pakai untuk TP-Link Tapo, EZVIZ, Hikvision, Dahua/Imou, Bardi/Tuya, Generic RTSP/ONVIF, dan USB Webcam.
- **Kontrol Kamera Ala Mi Home**:
  - **Suara (Mode Telepon 2-Arah)** & **Dengar Audio** via WebRTC (`/api/go2rtc/ws`).
  - **Sirine Hardware CCTV (MIoT UDP `ACT 4.1`)**: Sirine berbunyi langsung dari speaker fisik kamera (0% suara di laptop) disertai pelepasan kunci speaker `cs2` (`cmdSpeakerStop 0x108`).
  - **Lampu Sorot / Spotlight AW300 (`siid=4, piid=15`)**.
  - **Kualitas Stream (`SD 360p` / `HD 2K 2304x1296` / `Auto`)**: Pemetaan subtype khusus `mxiang.camera.mod13` (`subtype=1` SD, `subtype=0` HD 2K, `subtype=3` Auto).
  - **Orientasi Portrait & Landscape**: Putar `0° / 90° / 180° / 270°`, `Balik 180°`, mirror horizontal, dan flip sensor hardware (`siid=2, piid=2`) dengan aspect-ratio container adaptif tanpa terpotong.
- **Deteksi Objek YOLOv8n Non-Blocking**: Berjalan di thread terpisah (`_yolo_loop`) dengan GPU CUDA otomatis (atau CPU fallback) sehingga preview MJPEG tetap mulus sesuai FPS kamera; mendukung filter target, sensitivitas `Confidence`, **Auto-Snapshot**, **Screenshot Manual**, dan **Video Record H.264 MP4**.
- **Auto-Switch Wi-Fi & Auto-Sync Mi Home**: Membaca profil kamera per SSID Wi-Fi Windows dan menyinkronkan IP kamera secara otomatis saat berpindah jaringan.

---

## Struktur Direktori Utama

```text
├── app.py                   # Server FastAPI, supervisor go2rtc, API & WebSocket proxy
├── detect_cctv.py           # Skrip CLI standalone OpenCV + YOLOv8n
├── backend/
│   ├── config_manager.py    # Manajemen profil Wi-Fi, multi-kamera, dan sinkronisasi go2rtc.yaml
│   ├── go2rtc_manager.py    # Supervisor proses go2rtc.exe, reset stream, dan buffer log
│   ├── history_db.py        # Database SQLite snapshot event & metadata rekaman MP4
│   ├── miio_client.py       # Klien MiIO UDP lokal (sirine, spotlight, rollover hardware)
│   ├── siren_streamer.py    # Eksperimen backchannel MPEG-TS OPUS (opsional / tidak aktif default)
│   ├── stream_worker.py     # Pipeline 3-thread (PyAV capture, render/MJPEG, async YOLOv8n)
│   └── wifi_manager.py      # Utilitas Wi-Fi Windows (netsh), ping, ARP/TCP discovery, Mi Home cloud
├── frontend/                # Aplikasi React + Vite
├── data/
│   └── config.example.json  # Contoh template konfigurasi awal
├── go2rtc.yaml.example      # Contoh template konfigurasi go2rtc
├── download_go2rtc.ps1      # Skrip pengunduh go2rtc
├── start_dashboard.ps1      # Launcher 1-klik (menyiapkan config, build UI, menjalankan server)
└── requirements.txt         # Dependensi Python backend
```

---

## Cara Instalasi & Integrasi di Perangkat Baru

> Panduan teknis lengkap integrasi kamera & penyambungan API ke aplikasi web lain (seperti React/Laravel/APP DESA) tersedia di [INTEGRATION.md](./INTEGRATION.md).

### 1. Clone Repository
```powershell
git clone https://github.com/mhmmd-aziz/CCTV-PNL.git
cd CCTV-PNL
```

### 2. Install Dependensi Python Backend
Disarankan memakai Python 3.10+.
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(Opsional untuk GPU NVIDIA RTX)*: Install PyTorch CUDA agar inferensi YOLOv8n berjalan di GPU:
```powershell
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
```

### 3. Siapkan `go2rtc.exe` dan File Konfigurasi Lokal
Salin template konfigurasi (file asli `go2rtc.yaml` dan `data/config.json` di-ignore oleh Git agar token pribadi Anda aman):
```powershell
Copy-Item .\go2rtc.yaml.example .\go2rtc.yaml
New-Item -ItemType Directory -Force -Path .\data | Out-Null
Copy-Item .\data\config.example.json .\data\config.json
.\download_go2rtc.ps1
```

> **Catatan Penting Xiaomi AW300 (`cs2`) Two-Way Audio (`Suara (Bicara)`):**
> Rilis biner resmi `go2rtc v1.9.15` memiliki bug [`AlexxIT/go2rtc#2679`](https://github.com/AlexxIT/go2rtc/issues/2679) pada `pkg/xiaomi/miss/cs2/conn.go` yang mengirim header ganda alih-alih payload audio saat 2-way talk. Untuk audio bicara 2-arah yang bersih tanpa mengunci speaker AW300, gunakan build `go2rtc` terbaru dari `master` (atau versi >= `v1.9.16` saat tersedia). Detail build tersedia di [INTEGRATION.md](./INTEGRATION.md).

### 4. Build Frontend React
```powershell
cd frontend
npm install
npm run build
cd ..
```

### 5. Jalankan Aplikasi
Cukup jalankan 1 perintah:
```powershell
python .\app.py
```
Atau gunakan launcher otomatis PowerShell (otomatis membuat config dari `.example`, install `npm`, build `dist`, lalu menyalakan server):
```powershell
.\start_dashboard.ps1
```
Dashboard akan otomatis terbuka di `http://127.0.0.1:8000`.

### 6. Hubungkan Akun Mi Home / Kamera di Dashboard
1. Buka tab **Setup Kamera & Grid** pada sidebar kiri.
2. Pilih **Login Akun Mi Home** (atau klik **Refresh Daftar Perangkat** jika token sudah tersimpan di `go2rtc.yaml`).
3. Pilih satu atau beberapa kamera Xiaomi lalu klik **Tambahkan ke Grid**, atau pilih subtab **Merek Lain / RTSP / Webcam** untuk kamera non-Xiaomi.

---

## Keamanan Konfigurasi Git
File berikut sengaja di-exclude di `.gitignore` dan **tidak boleh** di-commit berisi kredensial nyata:
- `go2rtc.yaml` (berisi token akun Mi Home)
- `data/` (berisi `config.json`, `history.db`, `snapshots/`, dan `recordings/`)
- `frontend/node_modules/`, `frontend/dist/`, `__pycache__/`, `*.exe`, `*.pt`

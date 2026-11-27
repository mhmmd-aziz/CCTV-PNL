# AW300 Smart CCTV — Dashboard React + YOLOv8n

Dashboard web modern berbasis **React + FastAPI + YOLOv8n + go2rtc** untuk memantau CCTV **Xiaomi Outdoor Camera AW300** (`mxiang.camera.mod13`) hanya dengan **1 perintah**.

## Fitur Utama
- **Sekali Jalan (`python .\app.py`):** otomatis menyalakan `go2rtc.exe`, backend FastAPI, stream RTSP, dan membuka dashboard di browser (`http://127.0.0.1:8000`).
- **Mode YOLO Toggle (ON/OFF):** nyalakan atau matikan deteksi objek YOLOv8n secara langsung tanpa memutus video, dilengkapi filter objek (`Semua`, `Orang Saja`, `Orang & Kendaraan`), slider `Confidence`, dan **Auto-Snapshot**.
- **Riwayat Deteksi:** semua deteksi & snapshot manual tersimpan di SQLite (`data/history.db`) lengkap dengan gambar, waktu, daftar objek, dan Wi-Fi saat kejadian.
- **Konfigurasi Wi-Fi Otomatis & Menu Mudah:**
  - Selalu menampilkan Wi-Fi yang sedang terhubung di bagian atas dashboard.
  - Otomatis memakai setting kamera bawaan (`Nanaue` / `10.113.19.241`) jika Wi-Fi cocok atau sebagai fallback.
  - Menyediakan menu mudah untuk melihat Wi-Fi tersimpan, pindah Wi-Fi laptop dari dashboard, mencari IP kamera secara otomatis di Wi-Fi baru, serta edit/simpan profil kamera per Wi-Fi.

## Cara Menjalankan (Sekali Jalan)

```powershell
python .\app.py
```

Atau lewat launcher PowerShell:

```powershell
.\start_dashboard.ps1
```

Lalu buka (jika tidak terbuka otomatis): `http://127.0.0.1:8000`.

## Mode Pengembangan Frontend (Opsional)

```powershell
cd frontend
npm run dev
```

*(Jalankan `python .\app.py --no-browser` di terminal lain sebagai backend API port `8000`).*

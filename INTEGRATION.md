# Panduan Integrasi CCTV AI (`CCTV-PNL`)

Dokumen ini menjelaskan tiga skenario integrasi:
1. **Integrasi Kamera Xiaomi Mi Home (`AW300`) & Merek Lain ke Dashboard**
2. **Integrasi Proyek Ini di Laptop / Server Baru (termasuk Build `go2rtc` Patched)**
3. **Integrasi Stream Video, Snapshot, & Kontrol Kamera ke Aplikasi Web Lain** (React, Next.js, Laravel, PHP, HTML biasa, atau sistem internal seperti `APP DESA`)

---

## 1. Integrasi Kamera ke Dashboard

### A. Kamera Xiaomi Mi Home (`mxiang.camera.mod13` / AW300, dll.)
1. Pastikan laptop dan kamera terhubung ke jaringan Wi-Fi yang sama (LAN lokal dibutuhkan agar UDP `54321` MiIO untuk sirine/lampu dan `cs2+tcp` `go2rtc` bisa menjangkau kamera langsung).
2. Login melalui UI **Setup Kamera & Grid → Login Akun Mi Home**, atau via API:
   ```http
   POST http://127.0.0.1:8000/api/xiaomi/login
   Content-Type: application/json

   {
     "username": "email_atau_no_hp_mihome",
     "password": "password_mihome"
   }
   ```
   *(Jika akun meminta captcha/verifikasi 2FA, ikuti instruksi verifikasi pada respon API / UI).*
3. Pastikan di `go2rtc.yaml` tertulis:
   ```yaml
   log:
     xiaomi: trace
   ```
   Pengaturan `trace` dibutuhkan agar `backend/miio_client.py` dapat membaca token lokal 32-karakter perangkat secara otomatis untuk kontrol **Sirine CCTV**, **Lampu Sorot**, dan **Rollover Sensor**.
4. **Mapping Kualitas Stream AW300 (`mxiang.camera.mod13`)**:
   - `quality_sd` → `subtype=1` (`640x360`, ~20 FPS, paling responsif)
   - `quality_hd` → `subtype=0` (`2304x1296` 2K)
   - `quality_auto` → `subtype=3` (`2304x1296` 2K Auto)

### B. Kamera Merek Lain (TP-Link Tapo, EZVIZ, Hikvision, Dahua, Bardi, RTSP, Webcam)
Tambahkan kamera melalui tab **Setup Kamera & Grid → Merek Lain / RTSP / Webcam**, atau melalui REST API:
```http
POST http://127.0.0.1:8000/api/cameras
Content-Type: application/json

{
  "name": "Kamera Gerbang",
  "brand": "tapo",
  "source_mode": "rtsp",
  "ip": "192.168.1.50",
  "rtsp_url": "rtsp://USER:PASSWORD@192.168.1.50:554/stream1",
  "use_go2rtc": true,
  "yolo_enabled": true,
  "rotation": 0
}
```
Untuk **USB Webcam**, gunakan `"source_mode": "webcam"` dan `"webcam_index": "0"` (dengan `"use_go2rtc": false`).

---

## 2. Integrasi & Build `go2rtc` di Perangkat Baru

Jika Anda clone ke Windows/Linux baru:
1. Untuk sekadar melihat video + deteksi YOLO + sirine/spotlight MIoT, skrip `.\download_go2rtc.ps1` mengunduh binary resmi `go2rtc`.
2. Jika ingin **Mode Telepon / Bicara 2-Arah (`Suara (Bicara)`)** di kamera Xiaomi `cs2` bekerja jernih tanpa crash speaker:
   - Pastikan menggunakan `go2rtc` dari branch `master` setelah perbaikan [`AlexxIT/go2rtc#2679`](https://github.com/AlexxIT/go2rtc/issues/2679) (`copy(req[offset+hdrSize:], payload)` di `pkg/xiaomi/miss/cs2/conn.go`) atau rilis `>= v1.9.16`.
   - Untuk pelepasan hardware speaker otomatis saat panggilan berakhir tanpa cabut power, kirim perintah `cmdSpeakerStop` (`0x108`) saat track backchannel/producer ditutup.

---

## 3. Integrasi ke Aplikasi Web / Dashboard Lain

Backend `app.py` (`FastAPI` di port `8000`) sudah mengaktifkan `CORSMiddleware` (`allow_origins=["*"]`), sehingga aplikasi lain di port berbeda atau jaringan lokal dapat langsung mengakses stream dan kontrol.

> **Keamanan Jaringan**: Karena server lokal default tidak memakai autentikasi login, jangan membuka port `8000`/`1984`/`8554` langsung ke internet publik tanpa reverse proxy + autentikasi/VPN (misalnya Nginx + Auth, Tailscale, atau Cloudflare Access).

### Opsi A — Embed Live Video MJPEG (Paling Mudah di HTML / React / Laravel)
Cukup pasang URL MJPEG endpoint di tag `<img>`:
```html
<img
  src="http://127.0.0.1:8000/api/cameras/aw300/video_feed"
  alt="Live CCTV"
  style="width: 100%; border-radius: 12px; object-fit: contain; background: #111827;"
/>
```
Video otomatis sudah memuat rotasi kamera yang tersimpan serta bounding box YOLOv8n (jika aktif).

### Opsi B — Embed Seluruh UI Dashboard via `<iframe>`
```html
<iframe
  src="http://127.0.0.1:8000"
  allow="microphone; autoplay; fullscreen"
  style="width: 100%; height: 820px; border: 0; border-radius: 12px;"
></iframe>
```
*(Atribut `allow="microphone; autoplay; fullscreen"` diperlukan bila Mode Telepon 2-arah dipakai dari dalam iframe di origin yang diizinkan browser).*

### Opsi C — Integrasi Kontrol & Status via REST API (React / JS / Backend Proxy)

#### 1. Membaca Status Stream, Daftar Kamera & Deteksi Terkini
```js
const res = await fetch('http://127.0.0.1:8000/api/status')
const data = await res.json()
// data.cameras -> array tiap kamera lengkap dengan status live, fps, resolution, hardware (siren_on, light_on)
// data.history -> statistik jumlah snapshot & rekaman
```

#### 2. Mengirim Perintah Kontrol ke Kamera
```js
async function cameraAction(camId, action) {
  const res = await fetch(`http://127.0.0.1:8000/api/cameras/${encodeURIComponent(camId)}/action`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action }),
  })
  return res.json()
}
```
Daftar `action` yang didukung:
- **Kualitas Stream (Xiaomi)**: `quality_sd`, `quality_hd`, `quality_auto`
- **Orientasi Video**: `rotate_cw`, `rotate_ccw`, `flip_180`, `flip_h`, `rollover_hw`
- **AI & Capture**: `yolo_on`, `yolo_off`, `snapshot`, `record_start`, `record_stop`
- **Hardware Xiaomi**: `siren_on`, `siren_off`, `light_on`, `light_off`
- **Koneksi Stream**: `pause`, `resume`, `reconnect`, `restart_go2rtc`, `release_audio`

#### 3. Mengambil Daftar Snapshot & Rekaman MP4
- Daftar event snapshot: `GET http://127.0.0.1:8000/api/history?limit=50&camera_id=aw300`
- File gambar snapshot: `http://127.0.0.1:8000/snapshots/<snapshot_filename>`
- Daftar rekaman MP4: `GET http://127.0.0.1:8000/api/recordings?limit=50&camera_id=aw300`
- File video rekaman: `http://127.0.0.1:8000/recordings/<filename>`

#### 4. Integrasi Audio 2-Arah WebRTC
Gunakan signaling WebSocket ke:
```text
ws://127.0.0.1:8000/api/go2rtc/ws?src=<cam_id>
```
Contoh implementasi lengkap sisi klien browser tersedia pada [frontend/src/hooks/useCameraAudio.js](./frontend/src/hooks/useCameraAudio.js).

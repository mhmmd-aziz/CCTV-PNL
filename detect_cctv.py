"""Stream Xiaomi AW300 (via go2rtc RTSP) and run YOLOv8n object detection."""

from __future__ import annotations

import argparse
import os
import threading
import time
from pathlib import Path

# Force TCP for RTSP to avoid UDP packet loss / artifacts on H.265 streams.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
# Keep Ultralytics config/cache self-contained inside the project folder.
os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(__file__).resolve().parent))

import cv2
import torch
from ultralytics import YOLO


def parse_source(raw: str) -> int | str:
    """Convert numeric string to webcam index; keep URLs and file paths as str."""
    if raw.isdigit():
        return int(raw)
    return raw


def is_live_source(source: int | str) -> bool:
    """Return True for webcams and network streams, False for local video files."""
    if isinstance(source, int):
        return True
    lower = source.lower()
    return lower.startswith(("rtsp://", "rtsps://", "http://", "https://", "rtmp://"))


class LatestFrameReader:
    """Continuously grabs frames in a background thread so inference never lags behind."""

    def __init__(self, source: int | str, reconnect_delay: float = 6.0) -> None:
        self.source = source
        self.reconnect_delay = reconnect_delay
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._frame = None
        self._frame_id = 0
        self._cap: cv2.VideoCapture | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "LatestFrameReader":
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()
        return self

    def _open_capture(self) -> cv2.VideoCapture:
        if isinstance(self.source, str) and self.source.lower().startswith(("rtsp://", "rtsps://")):
            cap = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG)
        else:
            cap = cv2.VideoCapture(self.source)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _reader_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._cap is None or not self._cap.isOpened():
                self._cap = self._open_capture()
                if not self._cap.isOpened():
                    self._cap.release()
                    self._cap = None
                    print(
                        f"[WARN] Belum bisa membuka stream, coba lagi dalam {self.reconnect_delay:.0f}s..."
                    )
                    if self._stop_event.wait(self.reconnect_delay):
                        break
                    continue

            ok, frame = self._cap.read()
            if not ok or frame is None:
                self._cap.release()
                self._cap = None
                print(
                    f"[WARN] Stream terputus, menyambung ulang dalam {self.reconnect_delay:.0f}s..."
                )
                if self._stop_event.wait(self.reconnect_delay):
                    break
                continue

            with self._lock:
                self._frame = frame
                self._frame_id += 1

    def read(self, last_id: int) -> tuple[int, any]:
        """Return (frame_id, frame_copy) if a newer frame is available, else (last_id, None)."""
        with self._lock:
            if self._frame is None or self._frame_id == last_id:
                return last_id, None
            return self._frame_id, self._frame.copy()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        if self._cap is not None:
            self._cap.release()
            self._cap = None


def resolve_device(requested: str) -> str:
    """Pick CUDA device 0 automatically when available unless overridden."""
    if requested != "auto":
        return requested
    return "0" if torch.cuda.is_available() else "cpu"


def run_detection(args: argparse.Namespace) -> None:
    source = parse_source(args.source)
    live = is_live_source(source)
    device = resolve_device(args.device)
    use_half = device != "cpu" and torch.cuda.is_available()

    print(f"[INFO] Loading model: {args.model} (device={device}, half={use_half})")
    model = YOLO(args.model)

    save_dir = Path(args.save_dir) if args.save_dir else None
    if save_dir is not None:
        save_dir.mkdir(parents=True, exist_ok=True)

    print(f"[INFO] Connecting to source: {source}")
    reader: LatestFrameReader | None = None
    file_cap: cv2.VideoCapture | None = None

    if live:
        reader = LatestFrameReader(source, reconnect_delay=args.reconnect_delay).start()
    else:
        file_cap = cv2.VideoCapture(str(source))
        if not file_cap.isOpened():
            raise RuntimeError(f"Gagal membuka file video: {source}")

    last_id = 0
    last_snapshot_time = 0.0
    processed_frames = 0
    prev_time = time.perf_counter()
    fps_smooth = 0.0
    waiting_logged = False

    try:
        while True:
            if reader is not None:
                new_id, frame = reader.read(last_id)
                if frame is None:
                    if not waiting_logged:
                        print("[INFO] Menunggu frame dari stream...")
                        waiting_logged = True
                    time.sleep(0.01)
                    if not args.no_show and (cv2.waitKey(1) & 0xFF) in (ord("q"), 27):
                        break
                    continue
                last_id = new_id
                waiting_logged = False
            else:
                ok, frame = file_cap.read()
                if not ok or frame is None:
                    print("[INFO] Selesai membaca video.")
                    break

            results = model.predict(
                frame,
                conf=args.conf,
                imgsz=args.imgsz,
                classes=args.classes,
                device=device,
                half=use_half,
                verbose=False,
            )
            result = results[0]
            annotated = result.plot()

            now = time.perf_counter()
            dt = max(now - prev_time, 1e-6)
            prev_time = now
            instant_fps = 1.0 / dt
            fps_smooth = instant_fps if fps_smooth == 0.0 else (0.9 * fps_smooth + 0.1 * instant_fps)

            det_count = len(result.boxes) if result.boxes is not None else 0
            status_text = f"FPS: {fps_smooth:.1f} | Device: {device} | Deteksi: {det_count}"
            cv2.putText(
                annotated,
                status_text,
                (12, 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.75,
                (0, 255, 0),
                2,
                cv2.LINE_AA,
            )

            if save_dir is not None and det_count > 0 and (now - last_snapshot_time) >= args.cooldown:
                timestamp = time.strftime("%Y%m%d_%H%M%S")
                out_path = save_dir / f"det_{timestamp}.jpg"
                cv2.imwrite(str(out_path), annotated)
                last_snapshot_time = now
                print(f"[SNAPSHOT] {det_count} objek terdeteksi -> {out_path}")

            if not args.no_show:
                cv2.imshow("Xiaomi AW300 - YOLOv8n", annotated)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break

            processed_frames += 1
            if args.max_frames and processed_frames >= args.max_frames:
                break
    except KeyboardInterrupt:
        print("\n[INFO] Dihentikan oleh pengguna.")
    finally:
        if reader is not None:
            reader.stop()
        if file_cap is not None:
            file_cap.release()
        if not args.no_show:
            cv2.destroyAllWindows()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stream CCTV Xiaomi AW300 (via go2rtc RTSP) dengan deteksi objek YOLOv8n."
    )
    parser.add_argument(
        "--source",
        default="rtsp://127.0.0.1:8554/aw300",
        help="URL RTSP dari go2rtc, index webcam (mis. 0), atau path file video.",
    )
    parser.add_argument(
        "--model",
        default="yolov8n.pt",
        help="Path atau nama model Ultralytics YOLO (default: yolov8n.pt).",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=0.4,
        help="Confidence threshold deteksi (default: 0.4).",
    )
    parser.add_argument(
        "--imgsz",
        type=int,
        default=640,
        help="Ukuran input gambar YOLO (default: 640).",
    )
    parser.add_argument(
        "--classes",
        type=int,
        nargs="+",
        default=None,
        help="Filter class ID COCO (mis. 0 untuk person, 0 2 3 untuk person/car/motorcycle).",
    )
    parser.add_argument(
        "--device",
        default="auto",
        help="Device inferensi: 'auto', '0' (GPU), atau 'cpu'.",
    )
    parser.add_argument(
        "--save-dir",
        default=None,
        help="Folder opsional untuk menyimpan snapshot otomatis saat ada deteksi.",
    )
    parser.add_argument(
        "--cooldown",
        type=float,
        default=5.0,
        help="Jeda minimal (detik) antar penyimpanan snapshot (default: 5.0).",
    )
    parser.add_argument(
        "--reconnect-delay",
        type=float,
        default=6.0,
        help="Jeda tunggu (detik) saat menyambung ulang stream (default: 6.0).",
    )
    parser.add_argument(
        "--no-show",
        action="store_true",
        help="Jalankan tanpa jendela GUI OpenCV.",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=0,
        help="Berhenti otomatis setelah N frame (0 = tanpa batas).",
    )
    return parser


if __name__ == "__main__":
    run_detection(build_parser().parse_args())

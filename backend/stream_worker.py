"""Background RTSP/camera reader, live-toggle YOLOv8n runner, and MJPEG encoder."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

# Force TCP for RTSP and isolate Ultralytics settings inside the workspace.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np
import torch
from ultralytics import YOLO

from backend.history_db import HistoryDB


def _parse_source(raw: str) -> int | str:
    return int(raw) if raw.isdigit() else raw


def _is_live_source(source: int | str) -> bool:
    if isinstance(source, int):
        return True
    return source.lower().startswith(("rtsp://", "rtsps://", "http://", "https://", "rtmp://"))


class StreamWorker:
    """Streams video, runs toggleable YOLOv8n detection, and serves MJPEG frames."""

    def __init__(
        self,
        *,
        root_dir: Path,
        history_db: HistoryDB,
        initial_source: str,
        initial_detection: dict[str, Any],
        wifi_ssid_provider: Callable[[], str],
    ) -> None:
        self.root_dir = root_dir
        self.history_db = history_db
        self.wifi_ssid_provider = wifi_ssid_provider

        self.device = "0" if torch.cuda.is_available() else "cpu"
        self.use_half = self.device != "cpu" and torch.cuda.is_available()
        model_path = root_dir / "yolov8n.pt"
        self.model = YOLO(str(model_path if model_path.exists() else "yolov8n.pt"))

        self._cfg_lock = threading.Lock()
        self._source_raw = initial_source
        self._yolo_enabled = bool(initial_detection.get("yolo_enabled", True))
        self._conf = float(initial_detection.get("conf", 0.4))
        self._imgsz = int(initial_detection.get("imgsz", 640))
        self._classes = initial_detection.get("classes")
        self._auto_snapshot = bool(initial_detection.get("auto_snapshot", True))
        self._cooldown = float(initial_detection.get("cooldown", 8.0))
        self._paused = False
        self._reconnect_requested = False

        self._frame_lock = threading.Lock()
        self._frame_cond = threading.Condition(self._frame_lock)
        self._latest_bgr: np.ndarray | None = None
        self._latest_jpeg: bytes | None = None
        self._frame_seq = 0
        self._last_detections: list[dict[str, Any]] = []
        self._fps = 0.0
        self._status = "connecting"
        self._last_error: str | None = None
        self._resolution: str | None = None
        self._last_snapshot_time = 0.0

        self._stop_event = threading.Event()
        self._cap: cv2.VideoCapture | None = None
        self._raw_lock = threading.Lock()
        self._raw_frame: np.ndarray | None = None
        self._raw_seq = 0

        self._reader_thread: threading.Thread | None = None
        self._infer_thread: threading.Thread | None = None

    def start(self) -> None:
        self._reader_thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._infer_thread = threading.Thread(target=self._process_loop, daemon=True)
        self._reader_thread.start()
        self._infer_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._frame_cond:
            self._frame_cond.notify_all()
        if self._reader_thread:
            self._reader_thread.join(timeout=2.0)
        if self._infer_thread:
            self._infer_thread.join(timeout=2.0)
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def update_detection_settings(self, updates: dict[str, Any]) -> None:
        with self._cfg_lock:
            if "yolo_enabled" in updates:
                self._yolo_enabled = bool(updates["yolo_enabled"])
            if "conf" in updates:
                self._conf = float(updates["conf"])
            if "imgsz" in updates:
                self._imgsz = int(updates["imgsz"])
            if "classes" in updates:
                self._classes = updates["classes"]
            if "auto_snapshot" in updates:
                self._auto_snapshot = bool(updates["auto_snapshot"])
            if "cooldown" in updates:
                self._cooldown = float(updates["cooldown"])

    def set_source(self, source: str) -> None:
        with self._cfg_lock:
            self._source_raw = source
            self._reconnect_requested = True

    def reconnect(self) -> None:
        with self._cfg_lock:
            self._paused = False
            self._reconnect_requested = True

    def set_paused(self, paused: bool) -> None:
        with self._cfg_lock:
            self._paused = paused
            if paused:
                self._status = "paused"
            else:
                self._reconnect_requested = True

    def _open_capture(self, source_raw: str) -> cv2.VideoCapture:
        source = _parse_source(source_raw)
        if isinstance(source, str) and source.lower().startswith(("rtsp://", "rtsps://")):
            cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
        else:
            cap = cv2.VideoCapture(source)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _capture_loop(self) -> None:
        reconnect_delay = 6.0
        while not self._stop_event.is_set():
            with self._cfg_lock:
                paused = self._paused
                source_raw = self._source_raw
                need_reconnect = self._reconnect_requested
                self._reconnect_requested = False

            if paused:
                if self._cap is not None:
                    self._cap.release()
                    self._cap = None
                self._status = "paused"
                time.sleep(0.2)
                continue

            if need_reconnect and self._cap is not None:
                self._cap.release()
                self._cap = None

            if self._cap is None or not self._cap.isOpened():
                self._status = "connecting"
                self._cap = self._open_capture(source_raw)
                if not self._cap.isOpened():
                    self._cap.release()
                    self._cap = None
                    self._status = "reconnecting"
                    self._last_error = f"Menunggu stream tersedia ({source_raw})"
                    if self._stop_event.wait(reconnect_delay):
                        break
                    continue

            ok, frame = self._cap.read()
            if not ok or frame is None:
                self._cap.release()
                self._cap = None
                if not _is_live_source(_parse_source(source_raw)):
                    # Loop local test videos smoothly if used as demo source.
                    time.sleep(0.1)
                    continue
                self._status = "reconnecting"
                self._last_error = "Koneksi stream terputus, menyambung ulang..."
                if self._stop_event.wait(reconnect_delay):
                    break
                continue

            h, w = frame.shape[:2]
            self._resolution = f"{w}x{h}"
            self._status = "live"
            self._last_error = None
            with self._raw_lock:
                self._raw_frame = frame
                self._raw_seq += 1

    def _process_loop(self) -> None:
        last_raw_seq = 0
        prev_time = time.perf_counter()

        while not self._stop_event.is_set():
            with self._raw_lock:
                if self._raw_frame is None or self._raw_seq == last_raw_seq:
                    frame = None
                else:
                    last_raw_seq = self._raw_seq
                    frame = self._raw_frame.copy()

            if frame is None:
                time.sleep(0.015)
                continue

            with self._cfg_lock:
                yolo_on = self._yolo_enabled
                conf = self._conf
                imgsz = self._imgsz
                classes = self._classes
                auto_snap = self._auto_snapshot
                cooldown = self._cooldown
                source_raw = self._source_raw

            detections: list[dict[str, Any]] = []
            if yolo_on:
                results = self.model.predict(
                    frame,
                    conf=conf,
                    imgsz=imgsz,
                    classes=classes,
                    device=self.device,
                    half=self.use_half,
                    verbose=False,
                )
                result = results[0]
                output_frame = result.plot()
                if result.boxes is not None:
                    names = result.names
                    for box in result.boxes:
                        cls_id = int(box.cls[0].item())
                        score = float(box.conf[0].item())
                        label = str(names.get(cls_id, cls_id))
                        detections.append({"class_id": cls_id, "label": label, "conf": round(score, 3)})
            else:
                output_frame = frame

            now = time.perf_counter()
            dt = max(now - prev_time, 1e-6)
            prev_time = now
            inst_fps = 1.0 / dt
            self._fps = inst_fps if self._fps == 0.0 else (0.85 * self._fps + 0.15 * inst_fps)

            if (
                yolo_on
                and auto_snap
                and detections
                and (time.time() - self._last_snapshot_time) >= cooldown
            ):
                self._save_snapshot(output_frame, detections, source_raw, manual=False)
                self._last_snapshot_time = time.time()

            ok, buf = cv2.imencode(".jpg", output_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            if not ok:
                continue

            with self._frame_cond:
                self._latest_bgr = output_frame
                self._latest_jpeg = buf.tobytes()
                self._last_detections = detections
                self._frame_seq += 1
                self._frame_cond.notify_all()

    def _save_snapshot(
        self,
        frame: np.ndarray,
        detections: list[dict[str, Any]],
        source_raw: str,
        *,
        manual: bool,
    ) -> dict[str, Any]:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        ms = int((time.time() % 1) * 1000)
        filename = f"{'manual' if manual else 'det'}_{stamp}_{ms:03d}.jpg"
        out_path = self.history_db.snapshots_dir / filename
        cv2.imwrite(str(out_path), frame)
        return self.history_db.add_event(
            wifi_ssid=self.wifi_ssid_provider(),
            source=source_raw,
            detections=detections,
            snapshot_filename=filename,
            manual=manual,
        )

    def capture_manual_snapshot(self) -> dict[str, Any] | None:
        with self._frame_lock:
            if self._latest_bgr is None:
                return None
            frame = self._latest_bgr.copy()
            detections = list(self._last_detections)
        with self._cfg_lock:
            source_raw = self._source_raw
        return self._save_snapshot(frame, detections, source_raw, manual=True)

    def get_status(self) -> dict[str, Any]:
        with self._cfg_lock:
            yolo_on = self._yolo_enabled
            conf = self._conf
            imgsz = self._imgsz
            classes = self._classes
            auto_snap = self._auto_snapshot
            cooldown = self._cooldown
            source_raw = self._source_raw
            paused = self._paused

        with self._frame_lock:
            detections = list(self._last_detections)

        return {
            "status": self._status,
            "paused": paused,
            "source": source_raw,
            "device": self.device,
            "gpu_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
            "fps": round(self._fps, 1),
            "resolution": self._resolution,
            "last_error": self._last_error,
            "yolo_enabled": yolo_on,
            "conf": conf,
            "imgsz": imgsz,
            "classes": classes,
            "auto_snapshot": auto_snap,
            "cooldown": cooldown,
            "det_count": len(detections),
            "detections": detections,
        }

    def mjpeg_generator(self):
        """Yield MJPEG multipart frames for smooth zero-codec browser playback."""
        last_seq = 0
        placeholder = self._make_placeholder_jpeg()
        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n\r\n" + placeholder + b"\r\n"
        )

        while not self._stop_event.is_set():
            with self._frame_cond:
                if self._frame_seq == last_seq:
                    self._frame_cond.wait(timeout=1.0)
                if self._frame_seq != last_seq and self._latest_jpeg is not None:
                    last_seq = self._frame_seq
                    jpeg = self._latest_jpeg
                else:
                    jpeg = None

            if jpeg is None:
                if self._status != "live":
                    jpeg = self._make_placeholder_jpeg()
                else:
                    continue

            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
            )

    def _make_placeholder_jpeg(self) -> bytes:
        canvas = np.zeros((360, 640, 3), dtype=np.uint8)
        canvas[:] = (18, 22, 31)
        msg = "STREAM PAUSED" if self._status == "paused" else "CONNECTING TO XIAOMI AW300..."
        sub = self._last_error or "Menunggu paket video dari go2rtc RTSP"
        cv2.putText(canvas, msg, (95, 165), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (94, 234, 212), 2, cv2.LINE_AA)
        cv2.putText(canvas, sub[:62], (95, 205), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (148, 163, 184), 1, cv2.LINE_AA)
        _, buf = cv2.imencode(".jpg", canvas)
        return buf.tobytes()

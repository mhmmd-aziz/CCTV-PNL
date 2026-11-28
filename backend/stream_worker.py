"""Background RTSP/camera reader, shared YOLOv8n runner, MP4 recorder, and MJPEG encoder."""

from __future__ import annotations

import os
import threading
import time
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

# Force TCP for RTSP and isolate Ultralytics settings inside the workspace.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(__file__).resolve().parent.parent))

import av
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


class SharedYOLODetector:
    """Thread-safe shared YOLOv8n instance so multi-camera grids share GPU VRAM cleanly."""

    def __init__(self, root_dir: Path) -> None:
        self.device = "0" if torch.cuda.is_available() else "cpu"
        self.use_half = self.device != "cpu" and torch.cuda.is_available()
        self.gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
        model_path = root_dir / "yolov8n.pt"
        self.model = YOLO(str(model_path if model_path.exists() else "yolov8n.pt"))
        self._lock = threading.Lock()

    def predict(
        self,
        frame: np.ndarray,
        *,
        conf: float,
        imgsz: int,
        classes: list[int] | None,
    ):
        with self._lock:
            return self.model.predict(
                frame,
                conf=conf,
                imgsz=imgsz,
                classes=classes,
                device=self.device,
                half=self.use_half,
                verbose=False,
            )


class _ClipRecorder:
    """Writes H.264 MP4 clips using bundled PyAV libx264 with monotonic millisecond PTS."""

    def __init__(self, out_path: Path, width: int, height: int, *, with_yolo: bool) -> None:
        self.out_path = out_path
        self.with_yolo = with_yolo
        # libx264 requires even dimensions for yuv420p
        self.width = max(2, width - (width % 2))
        self.height = max(2, height - (height % 2))
        self.container = av.open(str(out_path), mode="w", format="mp4")
        self.stream = self.container.add_stream("libx264", rate=20)
        self.stream.width = self.width
        self.stream.height = self.height
        self.stream.pix_fmt = "yuv420p"
        self.stream.time_base = Fraction(1, 1000)
        self.stream.options = {"preset": "veryfast", "crf": "23", "tune": "zerolatency"}
        self.start_ts = time.perf_counter()
        self.last_pts = -1
        self.frame_count = 0

    def write_frame(self, bgr: np.ndarray) -> None:
        if bgr.shape[1] != self.width or bgr.shape[0] != self.height:
            bgr = cv2.resize(bgr, (self.width, self.height))
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        vframe = av.VideoFrame.from_ndarray(rgb, format="rgb24")
        pts = max(self.last_pts + 1, int((time.perf_counter() - self.start_ts) * 1000))
        self.last_pts = pts
        vframe.pts = pts
        vframe.time_base = Fraction(1, 1000)
        for packet in self.stream.encode(vframe):
            self.container.mux(packet)
        self.frame_count += 1

    def close(self) -> dict[str, Any]:
        duration = max(0.2, time.perf_counter() - self.start_ts)
        try:
            for packet in self.stream.encode(None):
                self.container.mux(packet)
        except Exception:
            pass
        try:
            self.container.close()
        except Exception:
            pass
        file_size = self.out_path.stat().st_size if self.out_path.exists() else 0
        return {
            "duration_sec": duration,
            "frame_count": self.frame_count,
            "resolution": f"{self.width}x{self.height}",
            "filename": self.out_path.name,
            "file_size": file_size,
            "with_yolo": self.with_yolo,
        }


_BOX_PALETTE = [
    (250, 204, 21),   # yellow
    (56, 189, 248),   # sky
    (74, 222, 128),   # green
    (251, 146, 60),   # orange
    (244, 114, 182),  # pink
    (167, 139, 250),  # violet
]


def _normalize_rotation(angle: Any) -> int:
    try:
        val = int(angle or 0) % 360
    except (TypeError, ValueError):
        return 0
    return val if val in (0, 90, 180, 270) else 0


def _apply_orientation(frame: np.ndarray, rotation: int, flip_h: bool) -> np.ndarray:
    out = frame
    if rotation == 90:
        out = cv2.rotate(out, cv2.ROTATE_90_CLOCKWISE)
    elif rotation == 180:
        out = cv2.rotate(out, cv2.ROTATE_180)
    elif rotation == 270:
        out = cv2.rotate(out, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if flip_h:
        out = cv2.flip(out, 1)
    return out


def _draw_boxes(frame: np.ndarray, boxes: list[dict[str, Any]]) -> np.ndarray:
    if not boxes:
        return frame
    out = frame.copy()
    h, w = out.shape[:2]
    scale = max(0.45, min(1.0, w / 960.0))
    thickness = max(1, int(round(w / 480.0)))
    for b in boxes:
        cls_id = int(b.get("class_id", 0))
        color = _BOX_PALETTE[cls_id % len(_BOX_PALETTE)]
        x1 = max(0, min(w - 1, int(b["x1n"] * w)))
        y1 = max(0, min(h - 1, int(b["y1n"] * h)))
        x2 = max(0, min(w - 1, int(b["x2n"] * w)))
        y2 = max(0, min(h - 1, int(b["y2n"] * h)))
        cv2.rectangle(out, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
        tag = f"{b['label']} {int(round(b['conf'] * 100))}%"
        (tw, th), baseline = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, scale, max(1, thickness))
        top = max(0, y1 - th - baseline - 6)
        cv2.rectangle(out, (x1, top), (min(w - 1, x1 + tw + 8), top + th + baseline + 6), color, -1)
        cv2.putText(
            out,
            tag,
            (x1 + 4, top + th + 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale,
            (17, 24, 39),
            max(1, thickness),
            cv2.LINE_AA,
        )
    return out


class StreamWorker:
    """Streams video, runs non-blocking shared YOLOv8n detection, records MP4 clips, and serves smooth MJPEG."""

    def __init__(
        self,
        *,
        cam_id: str,
        cam_name: str,
        root_dir: Path,
        history_db: HistoryDB,
        initial_source: str,
        initial_detection: dict[str, Any],
        wifi_ssid_provider: Callable[[], str],
        shared_yolo: SharedYOLODetector | None = None,
        yolo_enabled_override: bool | None = None,
        rotation: int = 0,
        flip_h: bool = False,
    ) -> None:
        self.cam_id = cam_id
        self.cam_name = cam_name
        self.root_dir = root_dir
        self.history_db = history_db
        self.wifi_ssid_provider = wifi_ssid_provider
        self.detector = shared_yolo or SharedYOLODetector(root_dir)
        self.device = self.detector.device

        self._cfg_lock = threading.Lock()
        self._source_raw = initial_source
        base_yolo = bool(initial_detection.get("yolo_enabled", True))
        self._yolo_enabled = bool(yolo_enabled_override) if yolo_enabled_override is not None else base_yolo
        self._conf = float(initial_detection.get("conf", 0.4))
        self._imgsz = int(initial_detection.get("imgsz", 640))
        self._classes = initial_detection.get("classes")
        self._auto_snapshot = bool(initial_detection.get("auto_snapshot", True))
        self._cooldown = float(initial_detection.get("cooldown", 8.0))
        self._rotation = _normalize_rotation(rotation)
        self._flip_h = bool(flip_h)
        self._paused = False
        self._reconnect_requested = False

        self._frame_lock = threading.Lock()
        self._frame_cond = threading.Condition(self._frame_lock)
        self._latest_bgr: np.ndarray | None = None
        self._latest_jpeg: bytes | None = None
        self._frame_seq = 0
        self._last_detections: list[dict[str, Any]] = []
        self._latest_boxes: list[dict[str, Any]] = []
        self._last_det_ts = 0.0
        self._det_lock = threading.Lock()
        self._fps = 0.0
        self._status = "connecting"
        self._last_error: str | None = None
        self._resolution: str | None = None
        self._last_snapshot_time = 0.0
        self._snap_busy = threading.Lock()

        self._rec_lock = threading.Lock()
        self._recorder: _ClipRecorder | None = None

        self._stop_event = threading.Event()
        self._cap: cv2.VideoCapture | None = None
        self._raw_lock = threading.Lock()
        self._raw_cond = threading.Condition(self._raw_lock)
        self._yolo_cond = threading.Condition(self._raw_lock)
        self._raw_frame: np.ndarray | None = None
        self._raw_seq = 0
        self._render_seq = 0

        self._reader_thread: threading.Thread | None = None
        self._render_thread: threading.Thread | None = None
        self._infer_thread: threading.Thread | None = None

    def start(self) -> None:
        self._reader_thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._render_thread = threading.Thread(target=self._render_loop, daemon=True)
        self._infer_thread = threading.Thread(target=self._yolo_loop, daemon=True)
        self._reader_thread.start()
        self._render_thread.start()
        self._infer_thread.start()

    def stop(self) -> None:
        self.stop_recording()
        self._stop_event.set()
        with self._raw_lock:
            self._raw_cond.notify_all()
            self._yolo_cond.notify_all()
        with self._frame_cond:
            self._frame_cond.notify_all()
        for t in (self._reader_thread, self._render_thread, self._infer_thread):
            if t:
                t.join(timeout=2.0)
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def update_meta(
        self,
        *,
        cam_name: str | None = None,
        rotation: int | None = None,
        flip_h: bool | None = None,
    ) -> None:
        if cam_name:
            self.cam_name = cam_name
        if rotation is not None or flip_h is not None:
            self.set_orientation(rotation=rotation, flip_h=flip_h)

    def set_orientation(self, *, rotation: int | None = None, flip_h: bool | None = None) -> None:
        with self._cfg_lock:
            if rotation is not None:
                self._rotation = _normalize_rotation(rotation)
            if flip_h is not None:
                self._flip_h = bool(flip_h)
        with self._det_lock:
            self._latest_boxes = []
        with self._raw_lock:
            if self._raw_frame is not None:
                self._render_seq += 1
                self._raw_cond.notify_all()
                self._yolo_cond.notify_all()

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

    def set_yolo_enabled(self, enabled: bool) -> None:
        with self._cfg_lock:
            self._yolo_enabled = bool(enabled)
        if not enabled:
            with self._det_lock:
                self._latest_boxes = []
                self._last_detections = []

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
        if paused:
            with self._frame_cond:
                self._frame_cond.notify_all()

    def start_recording(self) -> dict[str, Any] | None:
        with self._rec_lock:
            if self._recorder is not None:
                return {
                    "recording": True,
                    "filename": self._recorder.out_path.name,
                    "duration_sec": round(time.perf_counter() - self._recorder.start_ts, 1),
                }
            with self._frame_lock:
                bgr = self._latest_bgr.copy() if self._latest_bgr is not None else None
            if bgr is None:
                return None
            h, w = bgr.shape[:2]
            stamp = time.strftime("%Y%m%d_%H%M%S")
            filename = f"rec_{self.cam_id}_{stamp}.mp4"
            out_path = self.history_db.recordings_dir / filename
            with self._cfg_lock:
                yolo_on = self._yolo_enabled
            rec = _ClipRecorder(out_path, w, h, with_yolo=yolo_on)
            rec.write_frame(bgr)
            self._recorder = rec
            return {"recording": True, "filename": filename, "duration_sec": 0.0}

    def stop_recording(self) -> dict[str, Any] | None:
        with self._rec_lock:
            rec = self._recorder
            self._recorder = None
        if rec is None:
            return None
        meta = rec.close()
        if meta["frame_count"] <= 0 or meta["file_size"] <= 0:
            rec.out_path.unlink(missing_ok=True)
            return None
        return self.history_db.add_recording(
            camera_id=self.cam_id,
            camera_name=self.cam_name,
            duration_sec=meta["duration_sec"],
            frame_count=meta["frame_count"],
            resolution=meta["resolution"],
            filename=meta["filename"],
            file_size=meta["file_size"],
            with_yolo=meta["with_yolo"],
        )

    def _open_capture(self, source_raw: str) -> cv2.VideoCapture:
        source = _parse_source(source_raw)
        if isinstance(source, str) and source.lower().startswith(("rtsp://", "rtsps://")):
            cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
        else:
            cap = cv2.VideoCapture(source)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _publish_raw_frame(self, frame: np.ndarray, prev_tick: float) -> float:
        now = time.perf_counter()
        dt = max(now - prev_tick, 1e-6)
        inst_fps = 1.0 / dt
        if dt < 2.0:
            self._fps = inst_fps if self._fps == 0.0 else (0.85 * self._fps + 0.15 * inst_fps)
        self._status = "live"
        self._last_error = None
        with self._raw_lock:
            self._raw_frame = frame
            self._raw_seq += 1
            self._render_seq += 1
            self._raw_cond.notify_all()
            self._yolo_cond.notify_all()
        return now

    def _run_pyav_stream(self, source_raw: str, last_tick: float) -> float:
        opts = {
            "rtsp_transport": "tcp",
            "fflags": "nobuffer",
            "flags": "low_delay",
            "max_delay": "200000",
        }
        self._status = "connecting"
        container = av.open(source_raw, options=opts, timeout=11.0)
        try:
            if not container.streams.video:
                raise RuntimeError("Tidak ada track video di stream")
            vstream = container.streams.video[0]
            vstream.thread_type = "AUTO"
            for packet in container.demux(video=0):
                with self._cfg_lock:
                    if self._stop_event.is_set() or self._paused or self._reconnect_requested:
                        return last_tick
                for vframe in packet.decode():
                    bgr = vframe.to_ndarray(format="bgr24")
                    last_tick = self._publish_raw_frame(bgr, last_tick)
                    with self._cfg_lock:
                        if self._stop_event.is_set() or self._paused or self._reconnect_requested:
                            return last_tick
            return last_tick
        finally:
            try:
                container.close()
            except Exception:
                pass

    def _capture_loop(self) -> None:
        reconnect_delay = 1.2
        last_tick = time.perf_counter()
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
                time.sleep(0.15)
                continue

            if need_reconnect and self._cap is not None:
                self._cap.release()
                self._cap = None

            if not source_raw:
                self._status = "reconnecting"
                self._last_error = "URL/source kamera belum diisi"
                if self._stop_event.wait(1.5):
                    break
                continue

            parsed = _parse_source(source_raw)
            is_low_latency_net = isinstance(parsed, str) and parsed.lower().startswith(
                ("rtsp://", "rtsps://", "rtmp://")
            )
            if is_low_latency_net:
                if self._cap is not None:
                    self._cap.release()
                    self._cap = None
                try:
                    last_tick = self._run_pyav_stream(source_raw, last_tick)
                    reconnect_delay = 1.0
                except Exception as exc:
                    with self._cfg_lock:
                        paused_now = self._paused
                        reconn_now = self._reconnect_requested
                    if self._stop_event.is_set():
                        break
                    if paused_now or reconn_now:
                        reconnect_delay = 0.6
                        continue
                    self._status = "reconnecting"
                    self._last_error = f"Menyambung stream ({exc.__class__.__name__})..."
                    if self._stop_event.wait(reconnect_delay):
                        break
                    reconnect_delay = min(3.0, reconnect_delay * 1.25)
                continue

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
                    reconnect_delay = min(3.5, reconnect_delay * 1.25)
                    continue

            ok, frame = self._cap.read()
            if not ok or frame is None:
                self._cap.release()
                self._cap = None
                if not _is_live_source(parsed):
                    time.sleep(0.1)
                    continue
                self._status = "reconnecting"
                self._last_error = "Koneksi stream terputus, menyambung ulang..."
                if self._stop_event.wait(reconnect_delay):
                    break
                continue

            reconnect_delay = 1.0
            last_tick = self._publish_raw_frame(frame, last_tick)

    def _yolo_loop(self) -> None:
        last_seen_seq = -1
        last_ori: tuple[int, bool] | None = None

        while not self._stop_event.is_set():
            with self._raw_lock:
                while (
                    not self._stop_event.is_set()
                    and (self._raw_frame is None or self._raw_seq == last_seen_seq)
                ):
                    with self._cfg_lock:
                        cur_ori = (self._rotation, self._flip_h)
                    if self._raw_frame is not None and last_ori != cur_ori:
                        break
                    self._yolo_cond.wait(timeout=0.5)
                if self._stop_event.is_set():
                    break
                raw = self._raw_frame
                seq = self._raw_seq

            with self._cfg_lock:
                yolo_on = self._yolo_enabled
                conf = self._conf
                imgsz = self._imgsz
                classes = self._classes
                auto_snap = self._auto_snapshot
                cooldown = self._cooldown
                source_raw = self._source_raw
                rot = self._rotation
                flip_h = self._flip_h
                paused = self._paused

            last_seen_seq = seq
            last_ori = (rot, flip_h)
            if raw is None or paused or not yolo_on:
                continue

            frame = _apply_orientation(raw, rot, flip_h)
            fh, fw = frame.shape[:2]
            if fh <= 0 or fw <= 0:
                continue

            try:
                results = self.detector.predict(
                    frame,
                    conf=conf,
                    imgsz=imgsz,
                    classes=classes,
                )
            except Exception:
                continue

            result = results[0]
            detections: list[dict[str, Any]] = []
            boxes: list[dict[str, Any]] = []
            if result.boxes is not None:
                names = result.names
                for box in result.boxes:
                    cls_id = int(box.cls[0].item())
                    score = float(box.conf[0].item())
                    label = str(names.get(cls_id, cls_id))
                    x1, y1, x2, y2 = [float(v) for v in box.xyxy[0].tolist()]
                    detections.append({"class_id": cls_id, "label": label, "conf": round(score, 3)})
                    boxes.append(
                        {
                            "class_id": cls_id,
                            "label": label,
                            "conf": score,
                            "x1n": max(0.0, min(1.0, x1 / fw)),
                            "y1n": max(0.0, min(1.0, y1 / fh)),
                            "x2n": max(0.0, min(1.0, x2 / fw)),
                            "y2n": max(0.0, min(1.0, y2 / fh)),
                        }
                    )

            with self._det_lock:
                self._latest_boxes = boxes
                self._last_detections = detections
                self._last_det_ts = time.perf_counter()

            with self._frame_lock:
                self._last_detections = detections

            if (
                auto_snap
                and detections
                and (time.time() - self._last_snapshot_time) >= cooldown
                and self._snap_busy.acquire(blocking=False)
            ):
                self._last_snapshot_time = time.time()
                snap_img = _draw_boxes(frame, boxes)

                def _async_snap(img=snap_img, dets=list(detections), src=source_raw) -> None:
                    try:
                        self._save_snapshot(img, dets, src, manual=False)
                    finally:
                        self._snap_busy.release()

                threading.Thread(target=_async_snap, daemon=True).start()

    def _render_loop(self) -> None:
        last_render_seq = -1

        while not self._stop_event.is_set():
            with self._raw_lock:
                while not self._stop_event.is_set() and (
                    self._raw_frame is None or self._render_seq == last_render_seq
                ):
                    self._raw_cond.wait(timeout=0.5)
                if self._stop_event.is_set():
                    break
                raw = self._raw_frame
                last_render_seq = self._render_seq

            if raw is None:
                continue

            with self._cfg_lock:
                rot = self._rotation
                flip_h = self._flip_h
                yolo_on = self._yolo_enabled

            oriented = _apply_orientation(raw, rot, flip_h)
            h, w = oriented.shape[:2]
            self._resolution = f"{w}x{h}"

            boxes: list[dict[str, Any]] = []
            if yolo_on:
                with self._det_lock:
                    if self._latest_boxes and (time.perf_counter() - self._last_det_ts) <= 0.85:
                        boxes = list(self._latest_boxes)
                    elif (time.perf_counter() - self._last_det_ts) > 0.85:
                        self._latest_boxes = []
                        self._last_detections = []

            output_frame = _draw_boxes(oriented, boxes) if boxes else oriented

            with self._rec_lock:
                if self._recorder is not None:
                    try:
                        self._recorder.write_frame(output_frame)
                    except Exception:
                        pass

            ok, buf = cv2.imencode(".jpg", output_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
            if not ok:
                continue

            with self._frame_cond:
                self._latest_bgr = output_frame
                self._latest_jpeg = buf.tobytes()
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
        filename = f"{'manual' if manual else 'det'}_{self.cam_id}_{stamp}_{ms:03d}.jpg"
        out_path = self.history_db.snapshots_dir / filename
        cv2.imwrite(str(out_path), frame)
        return self.history_db.add_event(
            wifi_ssid=self.wifi_ssid_provider(),
            source=source_raw,
            detections=detections,
            snapshot_filename=filename,
            manual=manual,
            camera_id=self.cam_id,
            camera_name=self.cam_name,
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
            rotation = self._rotation
            flip_h = self._flip_h

        with self._det_lock:
            detections = list(self._last_detections) if yolo_on else []

        with self._rec_lock:
            is_rec = self._recorder is not None
            rec_sec = round(time.perf_counter() - self._recorder.start_ts, 1) if self._recorder is not None else 0.0

        return {
            "cam_id": self.cam_id,
            "cam_name": self.cam_name,
            "status": self._status,
            "paused": paused,
            "source": source_raw,
            "device": self.device,
            "gpu_name": self.detector.gpu_name,
            "fps": round(self._fps, 1),
            "resolution": self._resolution,
            "rotation": rotation,
            "flip_h": flip_h,
            "last_error": self._last_error,
            "yolo_enabled": yolo_on,
            "conf": conf,
            "imgsz": imgsz,
            "classes": classes,
            "auto_snapshot": auto_snap,
            "cooldown": cooldown,
            "det_count": len(detections),
            "detections": detections,
            "recording": is_rec,
            "recording_sec": rec_sec,
        }

    def mjpeg_generator(self):
        """Yield MJPEG multipart frames with Content-Length for zero-stutter browser rendering."""
        last_seq = 0
        placeholder = self._make_placeholder_jpeg()
        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            + f"Content-Length: {len(placeholder)}\r\n\r\n".encode("ascii")
            + placeholder
            + b"\r\n"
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
                b"Content-Type: image/jpeg\r\n"
                + f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii")
                + jpeg
                + b"\r\n"
            )

    def _make_placeholder_jpeg(self) -> bytes:
        with self._cfg_lock:
            rot = self._rotation
        portrait = rot in (90, 270)
        w, h = (360, 640) if portrait else (640, 360)
        canvas = np.zeros((h, w, 3), dtype=np.uint8)
        canvas[:] = (18, 22, 31)
        msg = "STREAM PAUSED" if self._status == "paused" else f"CONNECTING {self.cam_name[:22].upper()}..."
        sub = self._last_error or "Menunggu paket video dari kamera / go2rtc"
        x0 = 24 if portrait else 48
        y0 = 280 if portrait else 165
        cv2.putText(canvas, msg, (x0, y0), cv2.FONT_HERSHEY_SIMPLEX, 0.56 if portrait else 0.68, (250, 204, 21), 2, cv2.LINE_AA)
        cv2.putText(canvas, sub[:42 if portrait else 62], (x0, y0 + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.42 if portrait else 0.48, (148, 163, 184), 1, cv2.LINE_AA)
        _, buf = cv2.imencode(".jpg", canvas)
        return buf.tobytes()

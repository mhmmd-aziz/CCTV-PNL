"""Single-command FastAPI server + go2rtc supervisor + multi-camera React dashboard."""

from __future__ import annotations

import argparse
import asyncio
import os
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT_DIR = Path(__file__).resolve().parent
os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT_DIR))

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn
import websockets

from backend.config_manager import ConfigManager, _build_xiaomi_url, normalize_xiaomi_subtype
from backend.go2rtc_manager import Go2RTCManager
from backend.history_db import HistoryDB
from backend.miio_client import (
    cache_tokens_from_go2rtc_logs,
    invalidate_token,
    read_hardware_state,
    resolve_device_token,
    set_image_rollover,
    set_white_light,
    trigger_siren,
)
from backend.stream_worker import SharedYOLODetector, StreamWorker
from backend.wifi_manager import (
    connect_wifi,
    discover_camera_ip,
    get_wifi_status,
    list_saved_profiles,
    list_xiaomi_devices,
    login_xiaomi_account,
    ping_host,
    scan_nearby_networks,
)

FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"


class DetectionUpdate(BaseModel):
    yolo_enabled: bool | None = None
    conf: float | None = None
    imgsz: int | None = None
    classes: list[int] | None = None
    auto_snapshot: bool | None = None
    cooldown: float | None = None


class StreamAction(BaseModel):
    action: str


class WifiConnectReq(BaseModel):
    ssid: str


class WifiProfileReq(BaseModel):
    ssid: str
    label: str | None = None
    account_id: str | None = None
    region: str | None = None
    ip: str | None = None
    did: str | None = None
    model: str | None = None
    subtype: str | None = None
    mac: str | None = None
    source_mode: str | None = None
    custom_source: str | None = None
    set_as_default: bool = False


class AutoSwitchReq(BaseModel):
    enabled: bool


class DiscoverReq(BaseModel):
    mac: str | None = None
    account_id: str | None = None
    region: str | None = None
    did: str | None = None


class PingReq(BaseModel):
    ip: str


class XiaomiSelectDeviceReq(BaseModel):
    account_id: str
    region: str = "sg"
    ip: str
    did: str
    model: str = "mxiang.camera.mod13"
    mac: str | None = None
    name: str | None = None
    subtype: str | None = None
    ssid: str | None = None
    set_as_default: bool = False


class XiaomiLoginReq(BaseModel):
    username: str | None = None
    password: str | None = None
    captcha: str | None = None
    verify: str | None = None


class CameraCreateReq(BaseModel):
    id: str | None = None
    name: str
    brand: str = "xiaomi"
    source_mode: str = "xiaomi"  # xiaomi | rtsp | webcam
    enabled: bool = True
    is_primary: bool = False
    yolo_enabled: bool = True
    account_id: str | None = None
    region: str = "sg"
    ip: str | None = None
    did: str | None = None
    model: str = "mxiang.camera.mod13"
    subtype: str = "1"
    mac: str | None = None
    ssid: str | None = None
    rtsp_url: str | None = None
    webcam_index: str = "0"
    use_go2rtc: bool = True
    audio_supported: bool | None = None
    talk_supported: bool | None = None
    rotation: int = 0
    flip_h: bool = False


class CameraUpdateReq(BaseModel):
    name: str | None = None
    brand: str | None = None
    source_mode: str | None = None
    enabled: bool | None = None
    is_primary: bool | None = None
    yolo_enabled: bool | None = None
    account_id: str | None = None
    region: str | None = None
    ip: str | None = None
    did: str | None = None
    model: str | None = None
    subtype: str | None = None
    mac: str | None = None
    rtsp_url: str | None = None
    webcam_index: str | None = None
    use_go2rtc: bool | None = None
    audio_supported: bool | None = None
    talk_supported: bool | None = None
    rotation: int | None = None
    flip_h: bool | None = None


_audio_lock = threading.Lock()
_audio_dirty_ts: dict[str, float] = {}
_audio_active_ws: dict[str, int] = {}
_audio_release_lock = threading.Lock()


class BulkXiaomiReq(BaseModel):
    devices: list[XiaomiSelectDeviceReq]


class AppState:
    def __init__(self) -> None:
        self.config_mgr = ConfigManager(ROOT_DIR)
        self.history_db = HistoryDB(self.config_mgr.data_dir)
        self.go2rtc_mgr = Go2RTCManager(ROOT_DIR)
        self.wifi_lock = threading.Lock()
        self.workers_lock = threading.Lock()
        self._sync_lock = threading.Lock()
        self._last_auto_sync_ts = 0.0
        self.last_xiaomi_sync: dict[str, Any] | None = None
        self.wifi_status = get_wifi_status()
        cam, match_mode = self.config_mgr.resolve_camera_for_ssid(self.wifi_status.get("ssid"))
        self.active_cam = cam
        self.wifi_match_mode = match_mode
        self.shared_yolo: SharedYOLODetector | None = None
        self.workers: dict[str, StreamWorker] = {}
        self.hardware_states: dict[str, dict[str, Any]] = {}
        self._watcher_stop = threading.Event()
        self._watcher_thread: threading.Thread | None = None

    @property
    def worker(self) -> StreamWorker | None:
        """Primary active worker for single-camera / backward-compatible endpoints."""
        cameras = self.config_mgr.list_cameras()
        primary = next((c for c in cameras if c.get("is_primary") and c.get("enabled", True)), None)
        with self.workers_lock:
            if primary and primary["id"] in self.workers:
                return self.workers[primary["id"]]
            if "aw300" in self.workers:
                return self.workers["aw300"]
            return next(iter(self.workers.values()), None)

    def get_worker(self, cam_id: str) -> StreamWorker | None:
        with self.workers_lock:
            return self.workers.get(cam_id)

    def current_ssid_label(self) -> str:
        with self.wifi_lock:
            return self.wifi_status.get("ssid") or "Tidak Terhubung"

    def sync_cameras_runtime(self, *, force_go2rtc_restart: bool = False) -> bool:
        """Sync go2rtc.yaml and background StreamWorkers to match configured cameras."""
        changed_yaml = self.config_mgr.sync_go2rtc_yaml_all()
        if changed_yaml or force_go2rtc_restart:
            self.go2rtc_mgr.restart()
        else:
            self.go2rtc_mgr.ensure_running()

        cameras = self.config_mgr.list_cameras()
        cfg = self.config_mgr.get_config()
        det_cfg = cfg.get("detection", {})
        enabled_cams = {c["id"]: c for c in cameras if c.get("enabled", True)}

        if self.shared_yolo is None:
            return changed_yaml

        to_stop: list[StreamWorker] = []
        with self.workers_lock:
            for existing_id in list(self.workers.keys()):
                if existing_id not in enabled_cams:
                    to_stop.append(self.workers.pop(existing_id))

            for cid, cam in enabled_cams.items():
                target_source = self.config_mgr.get_rtsp_or_source(cam)
                existing_worker = self.workers.get(cid)
                if existing_worker is not None:
                    existing_worker.update_meta(
                        cam_name=cam.get("name") or cid,
                        rotation=int(cam.get("rotation") or 0),
                        flip_h=bool(cam.get("flip_h", False)),
                    )
                    existing_worker.set_yolo_enabled(bool(cam.get("yolo_enabled", True)))
                    prev_source = existing_worker.get_status().get("source")
                    if prev_source != target_source or (
                        (changed_yaml or force_go2rtc_restart) and cam.get("use_go2rtc", True)
                    ):
                        existing_worker.set_source(target_source)
                else:
                    w = StreamWorker(
                        cam_id=cid,
                        cam_name=cam.get("name") or cid,
                        root_dir=ROOT_DIR,
                        history_db=self.history_db,
                        initial_source=target_source,
                        initial_detection=det_cfg,
                        wifi_ssid_provider=self.current_ssid_label,
                        shared_yolo=self.shared_yolo,
                        yolo_enabled_override=bool(cam.get("yolo_enabled", True)),
                        rotation=int(cam.get("rotation") or 0),
                        flip_h=bool(cam.get("flip_h", False)),
                    )
                    w.start()
                    self.workers[cid] = w

        for w in to_stop:
            w.stop()

        return changed_yaml

    def apply_wifi_camera_config(self, ssid: str | None, *, force_restart: bool = False) -> bool:
        cam, match_mode = self.config_mgr.resolve_camera_for_ssid(ssid)
        self.config_mgr.sync_primary_camera_from_wifi(cam)
        with self.wifi_lock:
            self.active_cam = cam
            self.wifi_match_mode = match_mode
        return self.sync_cameras_runtime(force_go2rtc_restart=force_restart)

    def select_xiaomi_device(
        self,
        dev: dict[str, Any],
        *,
        target_ssid: str | None = None,
        set_as_default: bool = False,
        reason: str = "manual",
    ) -> dict[str, Any]:
        with self.wifi_lock:
            current_ssid = target_ssid if target_ssid is not None else self.wifi_status.get("ssid")
            existing_cam = dict(self.active_cam)

        updates = {
            "account_id": dev.get("account_id"),
            "region": dev.get("region") or existing_cam.get("region") or "sg",
            "ip": dev.get("ip"),
            "did": dev.get("did"),
            "model": dev.get("model") or "mxiang.camera.mod13",
            "mac": dev.get("mac") or existing_cam.get("mac"),
            "subtype": dev.get("subtype") or existing_cam.get("subtype") or "1",
        }
        if dev.get("name"):
            updates["label"] = dev["name"]

        saved = self.config_mgr.apply_camera_to_ssid(
            current_ssid,
            updates,
            set_as_default=set_as_default,
        )
        primary_live = self.worker is not None and self.worker.get_status().get("status") == "live"
        self.apply_wifi_camera_config(
            current_ssid or saved.get("ssid"),
            force_restart=not primary_live,
        )
        self._last_auto_sync_ts = time.time()
        self.last_xiaomi_sync = {
            "time": time.time(),
            "reason": reason,
            "name": dev.get("name") or updates["model"],
            "ip": updates["ip"],
            "did": updates["did"],
            "account_id": updates["account_id"],
        }
        return saved

    def auto_sync_xiaomi_device(
        self,
        *,
        region: str | None = None,
        force: bool = False,
        reason: str = "auto",
    ) -> dict[str, Any]:
        if not self._sync_lock.acquire(blocking=force):
            return {"ok": False, "updated": False, "message": "Sinkronisasi sedang berjalan."}
        try:
            self._last_auto_sync_ts = time.time()
            with self.wifi_lock:
                active_cam = dict(self.active_cam)
                current_ssid = self.wifi_status.get("ssid")

            if active_cam.get("source_mode") == "custom" and not force:
                return {"ok": False, "updated": False, "message": "Sumber video sedang mode custom."}

            target_region = region or active_cam.get("region") or "sg"
            cloud = list_xiaomi_devices(region=target_region)
            cache_tokens_from_go2rtc_logs(self.go2rtc_mgr.get_logs())
            all_devices = cloud.get("devices") or []
            cameras = [d for d in all_devices if d.get("is_camera")] or all_devices
            if not cameras:
                return {
                    "ok": False,
                    "updated": False,
                    "devices": [],
                    "accounts": cloud.get("accounts", []),
                    "message": "Belum ada kamera terdeteksi di akun Mi Home yang terhubung.",
                }

            # Also refresh IP of any additional registered Xiaomi cameras in config['cameras']
            by_did = {str(d.get("did")): d for d in cameras if d.get("did")}
            multi_changed = False
            for reg_cam in self.config_mgr.list_cameras():
                if reg_cam.get("source_mode") != "xiaomi" or reg_cam.get("is_primary"):
                    continue
                matched = by_did.get(str(reg_cam.get("did") or ""))
                if matched and matched.get("ip") and matched.get("ip") != reg_cam.get("ip"):
                    self.config_mgr.update_camera(
                        reg_cam["id"],
                        {
                            "ip": matched["ip"],
                            "account_id": matched.get("account_id"),
                            "mac": matched.get("mac") or reg_cam.get("mac"),
                        },
                    )
                    multi_changed = True

            old_did = str(active_cam.get("did") or "").strip()
            old_acc = str(active_cam.get("account_id") or "").strip()
            old_mac = str(active_cam.get("mac") or "").strip().lower()

            chosen = next(
                (d for d in cameras if d.get("did") == old_did and d.get("account_id") == old_acc),
                None,
            )
            if chosen is None and old_mac:
                chosen = next((d for d in cameras if d.get("mac") == old_mac), None)
            if chosen is None and old_did:
                chosen = next((d for d in cameras if d.get("did") == old_did), None)
            if chosen is None:
                for cand in cameras:
                    if cand.get("ip") and ping_host(cand["ip"]).get("reachable"):
                        chosen = cand
                        break
                if chosen is None:
                    chosen = cameras[0]

            changed = (
                chosen.get("ip") != active_cam.get("ip")
                or chosen.get("did") != active_cam.get("did")
                or chosen.get("account_id") != active_cam.get("account_id")
                or chosen.get("model") != active_cam.get("model")
                or (chosen.get("mac") and chosen.get("mac") != old_mac)
            )
            primary_live = self.worker is not None and self.worker.get_status().get("status") == "live"
            if changed or multi_changed or (force and not primary_live):
                self.select_xiaomi_device(chosen, target_ssid=current_ssid, reason=reason)
                return {
                    "ok": True,
                    "updated": True,
                    "changed": changed or multi_changed,
                    "device": chosen,
                    "message": f"Tersinkronisasi ke {chosen['name']} ({chosen['ip']})",
                }
            return {
                "ok": True,
                "updated": False,
                "changed": False,
                "device": chosen,
                "message": f"Perangkat sudah sinkron ({chosen['name']} @ {chosen['ip']})",
            }
        finally:
            self._sync_lock.release()

    def _wifi_watcher_loop(self) -> None:
        last_ssid = self.wifi_status.get("ssid")
        while not self._watcher_stop.wait(5.0):
            status = get_wifi_status()
            with self.wifi_lock:
                self.wifi_status = status
            new_ssid = status.get("ssid")
            cfg = self.config_mgr.get_config()
            if new_ssid != last_ssid:
                last_ssid = new_ssid
                if cfg.get("auto_wifi_switch", True):
                    self.apply_wifi_camera_config(new_ssid)
                if cfg.get("auto_xiaomi_sync", True):
                    self.auto_sync_xiaomi_device(reason="wifi_switch")
                continue

            if (
                cfg.get("auto_xiaomi_sync", True)
                and self.worker is not None
                and self.worker.get_status().get("status") != "live"
                and (time.time() - self._last_auto_sync_ts) >= 25.0
                and self.go2rtc_mgr.is_api_alive()
            ):
                self.auto_sync_xiaomi_device(reason="auto_recovery")

    def startup(self) -> None:
        self.config_mgr.sync_primary_camera_from_wifi(self.active_cam)
        self.config_mgr.sync_go2rtc_yaml_all()
        self.go2rtc_mgr.ensure_running()
        self.shared_yolo = SharedYOLODetector(ROOT_DIR)
        self.sync_cameras_runtime(force_go2rtc_restart=False)
        cfg = self.config_mgr.get_config()
        self._watcher_thread = threading.Thread(target=self._wifi_watcher_loop, daemon=True)
        self._watcher_thread.start()
        if cfg.get("auto_xiaomi_sync", True):
            threading.Thread(
                target=self._startup_auto_sync,
                daemon=True,
            ).start()

    def _startup_auto_sync(self) -> None:
        time.sleep(1.5)
        self.auto_sync_xiaomi_device(reason="startup")
        # Warm initial hardware state (spotlight / alarm) for Xiaomi cameras
        for cam in self.config_mgr.list_cameras():
            if cam.get("source_mode") == "xiaomi" and cam.get("ip") and cam.get("did"):
                tok = resolve_device_token(
                    cam["did"],
                    account_id=cam.get("account_id"),
                    region=cam.get("region", "sg"),
                    go2rtc_mgr=self.go2rtc_mgr,
                )
                if tok:
                    try:
                        hw = read_hardware_state(cam["ip"], cam["did"], tok)
                        self.hardware_states[cam["id"]] = {
                            "siren_on": False,
                            "siren_until": 0.0,
                            "light_on": hw.get("light_on", False),
                        }
                    except Exception:
                        pass

    def build_cameras_snapshot(self) -> list[dict[str, Any]]:
        cameras = self.config_mgr.list_cameras()
        now = time.time()
        out: list[dict[str, Any]] = []
        for cam in cameras:
            cid = cam["id"]
            worker = self.get_worker(cid)
            hw = dict(self.hardware_states.get(cid) or {"siren_on": False, "siren_until": 0.0, "light_on": False})
            if hw.get("siren_on") and hw.get("siren_until", 0.0) > 0 and now >= hw["siren_until"]:
                hw["siren_on"] = False
                if cid in self.hardware_states:
                    self.hardware_states[cid]["siren_on"] = False
            runtime = worker.get_status() if worker is not None else {
                "cam_id": cid,
                "cam_name": cam.get("name") or cid,
                "status": "disabled" if not cam.get("enabled", True) else "connecting",
                "paused": not cam.get("enabled", True),
                "source": self.config_mgr.get_rtsp_or_source(cam),
                "device": self.shared_yolo.device if self.shared_yolo else "cpu",
                "gpu_name": self.shared_yolo.gpu_name if self.shared_yolo else "YOLOv8n",
                "fps": 0.0,
                "resolution": None,
                "last_error": None,
                "yolo_enabled": bool(cam.get("yolo_enabled", True)),
                "det_count": 0,
                "detections": [],
                "recording": False,
                "recording_sec": 0.0,
            }
            go2rtc_stream = (
                self.go2rtc_mgr.get_stream_info(cid)
                if cam.get("source_mode") in ("xiaomi", "rtsp") and cam.get("use_go2rtc", True)
                else {"alive": True, "managed": False, "producers": 0, "consumers": 0, "has_media": False}
            )
            out.append({
                **cam,
                "hardware": {
                    "siren_on": bool(hw.get("siren_on")),
                    "siren_mode": "miot" if hw.get("siren_on") else None,
                    "light_on": bool(hw.get("light_on")),
                },
                "runtime": runtime,
                "go2rtc": go2rtc_stream,
            })
        return out

    def shutdown(self) -> None:
        self._watcher_stop.set()
        with self.workers_lock:
            all_workers = list(self.workers.values())
            self.workers.clear()
        for w in all_workers:
            w.stop()
        self.go2rtc_mgr.stop()


state = AppState()


@asynccontextmanager
async def lifespan(_: FastAPI):
    state.startup()
    try:
        yield
    finally:
        state.shutdown()


app = FastAPI(title="CCTV AI TIK Citra Digital", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/snapshots", StaticFiles(directory=str(state.history_db.snapshots_dir)), name="snapshots")
app.mount("/recordings", StaticFiles(directory=str(state.history_db.recordings_dir)), name="recordings")


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    with state.wifi_lock:
        wifi = dict(state.wifi_status)
        active_cam = dict(state.active_cam)
        match_mode = state.wifi_match_mode

    cfg = state.config_mgr.get_config()
    stream_stats = state.worker.get_status() if state.worker else {}
    go2rtc_info = state.go2rtc_mgr.get_stream_info("aw300")
    history_stats = state.history_db.get_stats()

    return {
        "stream": stream_stats,
        "cameras": state.build_cameras_snapshot(),
        "wifi": {
            **wifi,
            "match_mode": match_mode,
            "auto_wifi_switch": cfg.get("auto_wifi_switch", True),
            "auto_xiaomi_sync": cfg.get("auto_xiaomi_sync", True),
            "default_wifi_ssid": cfg.get("default_wifi_ssid"),
            "active_camera": active_cam,
        },
        "xiaomi_sync": state.last_xiaomi_sync,
        "go2rtc": go2rtc_info,
        "history": history_stats,
    }


@app.get("/api/video_feed")
def video_feed():
    if state.worker is None:
        raise HTTPException(status_code=503, detail="Stream worker belum siap")
    return StreamingResponse(
        state.worker.mjpeg_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/api/cameras")
def list_cameras() -> dict[str, Any]:
    return {"cameras": state.build_cameras_snapshot()}


@app.post("/api/cameras")
def create_camera(payload: CameraCreateReq) -> dict[str, Any]:
    saved = state.config_mgr.add_camera(payload.model_dump())
    state.sync_cameras_runtime(force_go2rtc_restart=False)
    return {"ok": True, "camera": saved, "cameras": state.build_cameras_snapshot()}


@app.put("/api/cameras/{cam_id}")
def update_camera(cam_id: str, payload: CameraUpdateReq) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True)
    saved = state.config_mgr.update_camera(cam_id, updates)
    if saved is None:
        raise HTTPException(status_code=404, detail=f"Kamera '{cam_id}' tidak ditemukan")
    state.sync_cameras_runtime(force_go2rtc_restart=False)
    return {"ok": True, "camera": saved, "cameras": state.build_cameras_snapshot()}


@app.delete("/api/cameras/{cam_id}")
def remove_camera(cam_id: str) -> dict[str, Any]:
    ok = state.config_mgr.delete_camera(cam_id)
    if not ok:
        raise HTTPException(
            status_code=400,
            detail="Kamera tidak ditemukan atau minimal harus menyisakan 1 kamera aktif",
        )
    state.sync_cameras_runtime(force_go2rtc_restart=False)
    return {"ok": True, "cameras": state.build_cameras_snapshot()}


@app.post("/api/cameras/bulk-xiaomi")
def bulk_add_xiaomi_cameras(payload: BulkXiaomiReq) -> dict[str, Any]:
    added = []
    for dev in payload.devices:
        item = state.config_mgr.add_camera(
            {
                "name": dev.name or f"Xiaomi {dev.did[-4:]}",
                "brand": "xiaomi",
                "source_mode": "xiaomi",
                "enabled": True,
                "account_id": dev.account_id,
                "region": dev.region or "sg",
                "ip": dev.ip,
                "did": dev.did,
                "model": dev.model or "mxiang.camera.mod13",
                "subtype": dev.subtype or "1",
                "mac": dev.mac or "",
                "audio_supported": True,
                "talk_supported": True,
                "use_go2rtc": True,
            }
        )
        added.append(item)
    state.sync_cameras_runtime(force_go2rtc_restart=False)
    return {"ok": True, "added": added, "cameras": state.build_cameras_snapshot()}


@app.get("/api/cameras/{cam_id}/video_feed")
def camera_video_feed(cam_id: str):
    w = state.get_worker(cam_id)
    if w is None:
        raise HTTPException(status_code=404, detail=f"Stream kamera '{cam_id}' tidak aktif")
    return StreamingResponse(
        w.mjpeg_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


def _release_camera_audio(cam_id: str, *, resume_after: bool = True) -> bool:
    """Reset the camera's go2rtc P2P stream so any stuck WebRTC audio/speaker DSP session clears cleanly.

    Returns True if an active StreamWorker was paused and caller should unpause it when ready.
    """
    with _audio_release_lock:
        cam = next((c for c in state.config_mgr.list_cameras() if c.get("id") == cam_id), None)
        w = state.get_worker(cam_id)
        new_src: str | None = None
        if cam:
            if cam.get("source_mode") == "xiaomi" and cam.get("account_id") and cam.get("ip") and cam.get("did"):
                new_src = _build_xiaomi_url(cam)
            elif cam.get("source_mode") == "rtsp" and cam.get("use_go2rtc", True) and cam.get("rtsp_url"):
                new_src = str(cam.get("rtsp_url") or "").strip()

        was_paused = w.get_status().get("paused", False) if w is not None else True
        if w is not None and not was_paused:
            w.set_paused(True)

        if state.go2rtc_mgr.is_api_alive() and (cam is None or cam.get("use_go2rtc", True)):
            state.go2rtc_mgr.reset_stream(cam_id, new_src)
            time.sleep(0.85)

        with _audio_lock:
            _audio_dirty_ts.pop(cam_id, None)

        if resume_after and w is not None and not was_paused:
            w.set_paused(False)
            return False
        return (w is not None) and (not was_paused)


@app.post("/api/cameras/{cam_id}/action")
def camera_action(cam_id: str, payload: StreamAction) -> dict[str, Any]:
    w = state.get_worker(cam_id)
    act = payload.action.lower().strip()
    hardware_acts = {
        "siren_on",
        "siren_off",
        "light_on",
        "light_off",
        "rollover_hw",
        "quality_auto",
        "quality_sd",
        "quality_hd",
        "rotate_cw",
        "rotate_ccw",
        "flip_180",
        "flip_h",
        "release_audio",
    }
    if w is None and act not in ({"enable", "restart_go2rtc"} | hardware_acts):
        raise HTTPException(status_code=404, detail=f"Kamera '{cam_id}' belum aktif")

    if act == "release_audio":
        _release_camera_audio(cam_id, resume_after=True)
        return {"ok": True, "action": act}

    if act in ("rotate_cw", "rotate_ccw", "flip_180", "flip_h"):
        cam = next((c for c in state.config_mgr.list_cameras() if c.get("id") == cam_id), None)
        if cam is None:
            raise HTTPException(status_code=404, detail=f"Kamera '{cam_id}' tidak ditemukan")
        cur_rot = int(cam.get("rotation") or 0) % 360
        cur_flip = bool(cam.get("flip_h", False))
        if act == "rotate_cw":
            cur_rot = (cur_rot + 90) % 360
        elif act == "rotate_ccw":
            cur_rot = (cur_rot - 90) % 360
        elif act == "flip_180":
            cur_rot = (cur_rot + 180) % 360
        elif act == "flip_h":
            cur_flip = not cur_flip
        saved = state.config_mgr.update_camera(cam_id, {"rotation": cur_rot, "flip_h": cur_flip})
        if w is not None:
            w.set_orientation(rotation=cur_rot, flip_h=cur_flip)
        return {"ok": True, "action": act, "rotation": cur_rot, "flip_h": cur_flip, "camera": saved}

    if act in ("siren_on", "siren_off", "light_on", "light_off", "rollover_hw"):
        cam = next((c for c in state.config_mgr.list_cameras() if c.get("id") == cam_id), None)
        if cam is None:
            raise HTTPException(status_code=404, detail=f"Kamera '{cam_id}' tidak ditemukan")
        if cam.get("source_mode") != "xiaomi" or not cam.get("ip") or not cam.get("did"):
            raise HTTPException(
                status_code=400,
                detail="Kontrol sirine & lampu hardware hanya mendukung kamera Xiaomi Mi Home",
            )
        tok = resolve_device_token(
            cam["did"],
            account_id=cam.get("account_id"),
            region=cam.get("region", "sg"),
            go2rtc_mgr=state.go2rtc_mgr,
        )
        if not tok:
            raise HTTPException(status_code=503, detail="Token Mi Home perangkat belum terbaca; coba klik Sync Mi Home")
        try:
            hw = state.hardware_states.setdefault(cam_id, {"siren_on": False, "siren_until": 0.0, "light_on": False})
            resume_after_siren = False
            if act == "siren_on":
                with _audio_lock:
                    audio_dirty = cam_id in _audio_dirty_ts or _audio_active_ws.get(cam_id, 0) > 0
                if audio_dirty or state.go2rtc_mgr.get_stream_audio_busy(cam_id):
                    resume_after_siren = _release_camera_audio(cam_id, resume_after=False)

            try:
                try:
                    if act in ("siren_on", "siren_off"):
                        play = act == "siren_on"
                        res = trigger_siren(cam["ip"], cam["did"], tok, play=play)
                    elif act == "rollover_hw":
                        cur_hw = read_hardware_state(cam["ip"], cam["did"], tok)
                        next_angle = 0 if int(cur_hw.get("rollover") or 0) == 180 else 180
                        res = set_image_rollover(cam["ip"], cam["did"], tok, next_angle)
                    else:
                        on = act == "light_on"
                        res = set_white_light(cam["ip"], cam["did"], tok, on=on, brightness=100)
                except Exception:
                    invalidate_token(cam["did"])
                    fresh_tok = resolve_device_token(
                        cam["did"],
                        account_id=cam.get("account_id"),
                        region=cam.get("region", "sg"),
                        go2rtc_mgr=state.go2rtc_mgr,
                    )
                    if not fresh_tok or fresh_tok == tok:
                        raise
                    if act in ("siren_on", "siren_off"):
                        play = act == "siren_on"
                        res = trigger_siren(cam["ip"], cam["did"], fresh_tok, play=play)
                    elif act == "rollover_hw":
                        cur_hw = read_hardware_state(cam["ip"], cam["did"], fresh_tok)
                        next_angle = 0 if int(cur_hw.get("rollover") or 0) == 180 else 180
                        res = set_image_rollover(cam["ip"], cam["did"], fresh_tok, next_angle)
                    else:
                        on = act == "light_on"
                        res = set_white_light(cam["ip"], cam["did"], fresh_tok, on=on, brightness=100)
            finally:
                if resume_after_siren:
                    time.sleep(0.35)
                    w_cur = state.get_worker(cam_id)
                    if w_cur is not None:
                        w_cur.set_paused(False)

            if act in ("siren_on", "siren_off"):
                play = act == "siren_on"
                hw["siren_on"] = play
                hw["siren_until"] = (time.time() + 12.0) if play else 0.0
                return {"ok": True, "action": act, **res}
            if act == "rollover_hw":
                return {"ok": True, "action": act, **res}
            on = act == "light_on"
            hw["light_on"] = on
            return {"ok": True, "action": act, **res}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Gagal kirim perintah ke kamera ({cam['ip']}): {exc}")

    if act in ("quality_auto", "quality_sd", "quality_hd"):
        subtype = "auto" if act == "quality_auto" else ("0" if act == "quality_hd" else "1")
        cam = next((c for c in state.config_mgr.list_cameras() if c.get("id") == cam_id), None)
        if cam is None:
            raise HTTPException(status_code=404, detail=f"Kamera '{cam_id}' tidak ditemukan")
        updated_cam = state.config_mgr.update_camera(cam_id, {"subtype": subtype}) or cam
        if cam.get("is_primary"):
            with state.wifi_lock:
                ssid = state.wifi_status.get("ssid")
            state.config_mgr.apply_camera_to_ssid(ssid, {"subtype": subtype})
            with state.wifi_lock:
                state.active_cam["subtype"] = subtype

        state.config_mgr.sync_go2rtc_yaml_all()
        w_cur = state.get_worker(cam_id)
        was_paused = w_cur.get_status().get("paused", False) if w_cur is not None else True
        if w_cur is not None and not was_paused:
            w_cur.set_paused(True)

        reset_ok = False
        if updated_cam.get("source_mode") == "xiaomi" and updated_cam.get("account_id") and updated_cam.get("ip") and updated_cam.get("did"):
            new_src = _build_xiaomi_url(updated_cam)
            reset_ok = state.go2rtc_mgr.reset_stream(cam_id, new_src)

        if reset_ok:
            time.sleep(0.45)
            state.sync_cameras_runtime(force_go2rtc_restart=False)
        else:
            state.sync_cameras_runtime(force_go2rtc_restart=True)
        if w_cur is not None and not was_paused:
            w_cur.set_paused(False)

        return {
            "ok": True,
            "action": act,
            "subtype": subtype,
            "resolved_subtype": normalize_xiaomi_subtype(subtype),
        }

    if act == "pause":
        w.set_paused(True)
    elif act == "resume":
        state.go2rtc_mgr.ensure_running()
        w.set_paused(False)
    elif act == "reconnect":
        state.go2rtc_mgr.ensure_running()
        w.reconnect()
    elif act == "restart_go2rtc":
        state.go2rtc_mgr.restart()
        if w is not None:
            w.reconnect()
    elif act == "yolo_on":
        state.config_mgr.update_camera(cam_id, {"yolo_enabled": True})
        w.set_yolo_enabled(True)
    elif act == "yolo_off":
        state.config_mgr.update_camera(cam_id, {"yolo_enabled": False})
        w.set_yolo_enabled(False)
    elif act == "snapshot":
        event = w.capture_manual_snapshot()
        if event is None:
            raise HTTPException(status_code=409, detail="Belum ada frame video yang tersedia")
        return {"ok": True, "action": act, "event": event}
    elif act == "record_start":
        res = w.start_recording()
        if res is None:
            raise HTTPException(status_code=409, detail="Belum ada frame video untuk direkam")
        return {"ok": True, "action": act, **res}
    elif act == "record_stop":
        rec = w.stop_recording()
        return {"ok": True, "action": act, "recording": rec}
    else:
        raise HTTPException(status_code=400, detail=f"Aksi tidak dikenal: {act}")
    return {"ok": True, "action": act}


@app.post("/api/detection/settings")
def update_detection(payload: DetectionUpdate) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True)
    saved = state.config_mgr.update_detection(updates)
    with state.workers_lock:
        all_workers = list(state.workers.values())
    for w in all_workers:
        w.update_detection_settings(updates)
    if "yolo_enabled" in updates:
        for c in state.config_mgr.list_cameras():
            state.config_mgr.update_camera(c["id"], {"yolo_enabled": bool(updates["yolo_enabled"])})
    return {"ok": True, "detection": saved}


@app.post("/api/stream/action")
def stream_action(payload: StreamAction) -> dict[str, Any]:
    if state.worker is None:
        raise HTTPException(status_code=503, detail="Stream worker belum siap")
    act = payload.action.lower()
    if act == "reconnect":
        state.go2rtc_mgr.ensure_running()
        state.worker.reconnect()
    elif act == "restart_go2rtc":
        state.go2rtc_mgr.restart()
        with state.workers_lock:
            for w in state.workers.values():
                w.reconnect()
    elif act == "pause":
        state.worker.set_paused(True)
    elif act == "resume":
        state.worker.set_paused(False)
    else:
        raise HTTPException(status_code=400, detail=f"Aksi tidak dikenal: {act}")
    return {"ok": True, "action": act}


@app.post("/api/snapshots/capture")
def capture_snapshot(cam_id: str | None = Query(None)) -> dict[str, Any]:
    w = state.get_worker(cam_id) if cam_id else state.worker
    if w is None:
        raise HTTPException(status_code=503, detail="Stream worker belum siap")
    event = w.capture_manual_snapshot()
    if event is None:
        raise HTTPException(status_code=409, detail="Belum ada frame video yang tersedia")
    return {"ok": True, "event": event}


@app.get("/api/history")
def get_history(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    label: str | None = Query(None),
    search: str | None = Query(None),
    camera_id: str | None = Query(None),
) -> dict[str, Any]:
    return state.history_db.list_events(
        limit=limit,
        offset=offset,
        label=label,
        search=search,
        camera_id=camera_id,
    )


@app.delete("/api/history/{event_id}")
def remove_history_item(event_id: int) -> dict[str, Any]:
    deleted = state.history_db.delete_event(event_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Riwayat tidak ditemukan")
    return {"ok": True}


@app.delete("/api/history")
def clear_history() -> dict[str, Any]:
    count = state.history_db.clear_events()
    return {"ok": True, "deleted": count}


@app.get("/api/recordings")
def get_recordings(
    limit: int = Query(50, ge=1, le=200),
    camera_id: str | None = Query(None),
) -> dict[str, Any]:
    return state.history_db.list_recordings(limit=limit, camera_id=camera_id)


@app.delete("/api/recordings/{rec_id}")
def remove_recording(rec_id: int) -> dict[str, Any]:
    deleted = state.history_db.delete_recording(rec_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Rekaman tidak ditemukan")
    return {"ok": True}


@app.delete("/api/recordings")
def clear_recordings() -> dict[str, Any]:
    count = state.history_db.clear_recordings()
    return {"ok": True, "deleted": count}


@app.get("/api/wifi")
def get_wifi_details(scan: bool = Query(False)) -> dict[str, Any]:
    live_wifi = get_wifi_status()
    with state.wifi_lock:
        state.wifi_status = live_wifi
        active_cam = dict(state.active_cam)
        match_mode = state.wifi_match_mode

    cfg = state.config_mgr.get_config()
    return {
        "current": live_wifi,
        "match_mode": match_mode,
        "active_camera": active_cam,
        "auto_wifi_switch": cfg.get("auto_wifi_switch", True),
        "auto_xiaomi_sync": cfg.get("auto_xiaomi_sync", True),
        "last_xiaomi_sync": state.last_xiaomi_sync,
        "default_wifi_ssid": cfg.get("default_wifi_ssid"),
        "profiles": list((cfg.get("wifi_profiles") or {}).values()),
        "windows_saved_ssids": list_saved_profiles(),
        "nearby_networks": scan_nearby_networks() if scan else [],
    }


@app.post("/api/wifi/connect")
def switch_windows_wifi(payload: WifiConnectReq) -> dict[str, Any]:
    res = connect_wifi(payload.ssid)
    if res["ok"]:
        time.sleep(2.5)
        live = get_wifi_status()
        with state.wifi_lock:
            state.wifi_status = live
        state.apply_wifi_camera_config(live.get("ssid"), force_restart=True)
    return res


@app.post("/api/wifi/profile")
def save_wifi_profile(payload: WifiProfileReq) -> dict[str, Any]:
    saved = state.config_mgr.upsert_wifi_profile(payload.model_dump())
    live = get_wifi_status()
    with state.wifi_lock:
        state.wifi_status = live
    current_ssid = live.get("ssid")
    if current_ssid == saved["ssid"] or payload.set_as_default:
        state.apply_wifi_camera_config(current_ssid or saved["ssid"], force_restart=True)
    return {"ok": True, "profile": saved}


@app.delete("/api/wifi/profile/{ssid}")
def remove_wifi_profile(ssid: str) -> dict[str, Any]:
    ok = state.config_mgr.delete_wifi_profile(ssid)
    if not ok:
        raise HTTPException(
            status_code=400,
            detail="Minimal harus ada 1 profil Wi-Fi tersimpan",
        )
    return {"ok": True}


@app.post("/api/wifi/auto-switch")
def toggle_auto_switch(payload: AutoSwitchReq) -> dict[str, Any]:
    enabled = state.config_mgr.set_auto_wifi_switch(payload.enabled)
    return {"ok": True, "auto_wifi_switch": enabled}


@app.post("/api/wifi/discover-camera")
def scan_camera_ip(payload: DiscoverReq) -> dict[str, Any]:
    with state.wifi_lock:
        cam = dict(state.active_cam)
    return discover_camera_ip(
        mac=payload.mac or cam.get("mac", "98:a8:29:61:49:de"),
        account_id=payload.account_id or cam.get("account_id"),
        region=payload.region or cam.get("region", "sg"),
        did=payload.did or cam.get("did"),
    )


@app.post("/api/wifi/ping")
def test_ping(payload: PingReq) -> dict[str, Any]:
    return ping_host(payload.ip)


@app.get("/api/xiaomi/devices")
def get_xiaomi_devices(
    account_id: str | None = Query(None),
    region: str | None = Query(None),
) -> dict[str, Any]:
    state.go2rtc_mgr.ensure_running()
    with state.wifi_lock:
        active_cam = dict(state.active_cam)
    res = list_xiaomi_devices(
        account_id=account_id,
        region=region or active_cam.get("region") or "sg",
    )
    res["active_camera"] = active_cam
    return res


@app.post("/api/xiaomi/auto-sync")
def trigger_xiaomi_auto_sync(region: str | None = Query(None)) -> dict[str, Any]:
    state.go2rtc_mgr.ensure_running()
    return state.auto_sync_xiaomi_device(region=region, force=True, reason="manual_button")


@app.post("/api/xiaomi/select-device")
def select_xiaomi_device(payload: XiaomiSelectDeviceReq) -> dict[str, Any]:
    state.go2rtc_mgr.ensure_running()
    saved = state.select_xiaomi_device(
        payload.model_dump(),
        target_ssid=payload.ssid,
        set_as_default=payload.set_as_default,
        reason="manual_pick",
    )
    return {"ok": True, "profile": saved}


@app.post("/api/xiaomi/auto-sync-toggle")
def toggle_auto_xiaomi_sync(payload: AutoSwitchReq) -> dict[str, Any]:
    enabled = state.config_mgr.set_auto_xiaomi_sync(payload.enabled)
    return {"ok": True, "auto_xiaomi_sync": enabled}


@app.post("/api/xiaomi/login")
def xiaomi_login(payload: XiaomiLoginReq) -> dict[str, Any]:
    state.go2rtc_mgr.ensure_running()
    form = {k: v for k, v in payload.model_dump().items() if v}
    res = login_xiaomi_account(form)
    if res.get("ok"):
        sync_res = state.auto_sync_xiaomi_device(force=True, reason="post_login")
        res["sync"] = sync_res
    return res


@app.get("/api/go2rtc/logs")
def go2rtc_logs() -> dict[str, Any]:
    return {"logs": state.go2rtc_mgr.get_logs()}


@app.websocket("/api/go2rtc/ws")
async def go2rtc_ws_proxy(websocket: WebSocket, src: str = Query("aw300")) -> None:
    """Proxy WebRTC/MSE signaling directly from FastAPI (:8000) to go2rtc (:1984)."""
    await websocket.accept()
    state.go2rtc_mgr.ensure_running()
    target_url = f"ws://127.0.0.1:1984/api/ws?src={quote(src)}"
    with _audio_lock:
        _audio_active_ws[src] = _audio_active_ws.get(src, 0) + 1
        _audio_dirty_ts[src] = time.time()
    used_talk = False
    try:
        async with websockets.connect(target_url, open_timeout=5.0) as remote_ws:
            async def client_to_remote() -> None:
                nonlocal used_talk
                try:
                    while True:
                        msg = await websocket.receive()
                        if msg.get("type") == "websocket.disconnect":
                            break
                        if msg.get("text") is not None:
                            txt = msg["text"]
                            if "a=sendrecv" in txt or "a=sendonly" in txt:
                                used_talk = True
                            with _audio_lock:
                                _audio_dirty_ts[src] = time.time()
                            await remote_ws.send(txt)
                        elif msg.get("bytes") is not None:
                            await remote_ws.send(msg["bytes"])
                except WebSocketDisconnect:
                    pass

            async def remote_to_client() -> None:
                try:
                    async for payload in remote_ws:
                        if isinstance(payload, bytes):
                            await websocket.send_bytes(payload)
                        else:
                            await websocket.send_text(payload)
                except Exception:
                    pass

            tasks = [
                asyncio.create_task(client_to_remote()),
                asyncio.create_task(remote_to_client()),
            ]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
    except Exception as exc:
        try:
            await websocket.send_json({"type": "error", "value": f"go2rtc audio unavailable: {exc}"})
        except Exception:
            pass
    finally:
        with _audio_lock:
            _audio_active_ws[src] = max(0, _audio_active_ws.get(src, 1) - 1)
            remaining = _audio_active_ws[src]
        try:
            await websocket.close()
        except Exception:
            pass
        if remaining == 0:
            async def _deferred_audio_check() -> None:
                await asyncio.sleep(0.55)
                if state.go2rtc_mgr.get_stream_audio_busy(src):
                    await asyncio.to_thread(_release_camera_audio, src, resume_after=True)

            asyncio.create_task(_deferred_audio_check())


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))


def _open_browser_later(url: str) -> None:
    time.sleep(1.5)
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="CCTV AI TIK Citra Digital")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"
    print(f"[INFO] Dashboard aktif di {url}")
    if not args.no_browser:
        threading.Thread(target=_open_browser_later, args=(url,), daemon=True).start()

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()

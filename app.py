"""Single-command FastAPI server + go2rtc supervisor + React dashboard launcher."""

from __future__ import annotations

import argparse
import os
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT_DIR))

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

from backend.config_manager import ConfigManager
from backend.go2rtc_manager import Go2RTCManager
from backend.history_db import HistoryDB
from backend.stream_worker import StreamWorker
from backend.wifi_manager import (
    connect_wifi,
    discover_camera_ip,
    get_wifi_status,
    list_saved_profiles,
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


class AppState:
    def __init__(self) -> None:
        self.config_mgr = ConfigManager(ROOT_DIR)
        self.history_db = HistoryDB(self.config_mgr.data_dir)
        self.go2rtc_mgr = Go2RTCManager(ROOT_DIR)
        self.wifi_lock = threading.Lock()
        self.wifi_status = get_wifi_status()
        cam, match_mode = self.config_mgr.resolve_camera_for_ssid(self.wifi_status.get("ssid"))
        self.active_cam = cam
        self.wifi_match_mode = match_mode
        self.worker: StreamWorker | None = None
        self._watcher_stop = threading.Event()
        self._watcher_thread: threading.Thread | None = None

    def current_ssid_label(self) -> str:
        with self.wifi_lock:
            return self.wifi_status.get("ssid") or "Tidak Terhubung"

    def apply_wifi_camera_config(self, ssid: str | None, *, force_restart: bool = False) -> bool:
        cam, match_mode = self.config_mgr.resolve_camera_for_ssid(ssid)
        changed_yaml = self.config_mgr.sync_go2rtc_yaml(cam)
        new_source = self.config_mgr.get_rtsp_or_source(cam)

        with self.wifi_lock:
            old_source = self.config_mgr.get_rtsp_or_source(self.active_cam)
            self.active_cam = cam
            self.wifi_match_mode = match_mode

        if changed_yaml or force_restart:
            self.go2rtc_mgr.restart()

        if self.worker is not None and (changed_yaml or force_restart or new_source != old_source):
            self.worker.set_source(new_source)
        return changed_yaml

    def _wifi_watcher_loop(self) -> None:
        last_ssid = self.wifi_status.get("ssid")
        while not self._watcher_stop.wait(5.0):
            status = get_wifi_status()
            with self.wifi_lock:
                self.wifi_status = status
            new_ssid = status.get("ssid")
            if new_ssid != last_ssid:
                last_ssid = new_ssid
                cfg = self.config_mgr.get_config()
                if cfg.get("auto_wifi_switch", True):
                    self.apply_wifi_camera_config(new_ssid)

    def startup(self) -> None:
        self.config_mgr.sync_go2rtc_yaml(self.active_cam)
        self.go2rtc_mgr.ensure_running()
        cfg = self.config_mgr.get_config()
        initial_source = self.config_mgr.get_rtsp_or_source(self.active_cam)
        self.worker = StreamWorker(
            root_dir=ROOT_DIR,
            history_db=self.history_db,
            initial_source=initial_source,
            initial_detection=cfg.get("detection", {}),
            wifi_ssid_provider=self.current_ssid_label,
        )
        self.worker.start()
        self._watcher_thread = threading.Thread(target=self._wifi_watcher_loop, daemon=True)
        self._watcher_thread.start()

    def shutdown(self) -> None:
        self._watcher_stop.set()
        if self.worker is not None:
            self.worker.stop()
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
        "wifi": {
            **wifi,
            "match_mode": match_mode,
            "auto_wifi_switch": cfg.get("auto_wifi_switch", True),
            "default_wifi_ssid": cfg.get("default_wifi_ssid"),
            "active_camera": active_cam,
        },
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


@app.post("/api/detection/settings")
def update_detection(payload: DetectionUpdate) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True)
    saved = state.config_mgr.update_detection(updates)
    if state.worker is not None:
        state.worker.update_detection_settings(updates)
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
        state.worker.reconnect()
    elif act == "pause":
        state.worker.set_paused(True)
    elif act == "resume":
        state.worker.set_paused(False)
    else:
        raise HTTPException(status_code=400, detail=f"Aksi tidak dikenal: {act}")
    return {"ok": True, "action": act}


@app.post("/api/snapshots/capture")
def capture_snapshot() -> dict[str, Any]:
    if state.worker is None:
        raise HTTPException(status_code=503, detail="Stream worker belum siap")
    event = state.worker.capture_manual_snapshot()
    if event is None:
        raise HTTPException(status_code=409, detail="Belum ada frame video yang tersedia")
    return {"ok": True, "event": event}


@app.get("/api/history")
def get_history(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    label: str | None = Query(None),
    search: str | None = Query(None),
) -> dict[str, Any]:
    return state.history_db.list_events(limit=limit, offset=offset, label=label, search=search)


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


@app.get("/api/go2rtc/logs")
def go2rtc_logs() -> dict[str, Any]:
    return {"logs": state.go2rtc_mgr.get_logs()}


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
    parser = argparse.ArgumentParser(description="Xiaomi AW300 YOLOv8n Smart CCTV Dashboard")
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

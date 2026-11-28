"""Persistent configuration manager and go2rtc.yaml synchronizer."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CAMERA_MAC = "98:a8:29:61:49:de"
DEFAULT_WIFI_SSID = "Nanaue"


def _parse_xiaomi_url(url: str) -> dict[str, str]:
    """Extract account_id, region, ip, did, model, subtype from a go2rtc xiaomi:// URL."""
    match = re.match(
        r"^xiaomi://([^:]+):([^@]+)@([^?]+)\?(.+)$",
        url.strip(),
    )
    if not match:
        return {}
    account_id, region, ip, query = match.groups()
    params: dict[str, str] = {}
    for pair in query.split("&"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            params[k] = v
    return {
        "account_id": account_id,
        "region": region,
        "ip": ip,
        "did": params.get("did", ""),
        "model": params.get("model", "mxiang.camera.mod13"),
        "subtype": params.get("subtype", "1"),
    }


def normalize_xiaomi_subtype(raw_subtype: str | None) -> str:
    """Map UI quality levels to verified working AW300/Xiaomi subtypes.

    On mxiang.camera.mod13 (AW300):
    - '1' ('sd') -> subtype=1 (640x360, ~20 fps)
    - '0' / '2' ('hd') -> subtype=0 (2304x1296 2K HD, ~10 fps; subtype=2 times out)
    - '3' / 'auto' -> subtype=3 (2304x1296 2K Auto, ~10 fps; omitting subtype times out)
    """
    raw = str(raw_subtype or "1").strip().lower()
    if raw in ("1", "sd"):
        return "1"
    if raw in ("0", "2", "hd"):
        return "0"
    if raw in ("3", "auto", ""):
        return "3"
    return raw


def _build_xiaomi_url(cam: dict[str, Any], subtype_override: str | None = None) -> str:
    requested = subtype_override if subtype_override is not None else str(cam.get("subtype", "1"))
    resolved = normalize_xiaomi_subtype(requested)
    base = (
        f"xiaomi://{cam['account_id']}:{cam['region']}@{cam['ip']}"
        f"?did={cam['did']}&model={cam.get('model', 'mxiang.camera.mod13')}"
    )
    return f"{base}&subtype={resolved}"


def _slugify_id(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", (raw or "").strip().lower()).strip("_")
    return slug or "cam"


def _camera_from_profile(cam_cfg: dict[str, Any], cam_id: str = "aw300") -> dict[str, Any]:
    """Build a normalized camera entry for config['cameras'] from a Wi-Fi camera profile."""
    is_custom = cam_cfg.get("source_mode") == "custom"
    custom_src = str(cam_cfg.get("custom_source") or "").strip()
    is_webcam = is_custom and custom_src.isdigit()
    source_mode = "webcam" if is_webcam else ("rtsp" if is_custom else "xiaomi")
    return {
        "id": cam_id,
        "name": cam_cfg.get("label") or "Xiaomi Outdoor Camera AW300",
        "brand": "webcam" if is_webcam else ("rtsp" if is_custom else "xiaomi"),
        "source_mode": source_mode,
        "enabled": True,
        "is_primary": cam_id == "aw300",
        "yolo_enabled": True,
        "audio_supported": source_mode == "xiaomi",
        "talk_supported": source_mode == "xiaomi",
        "account_id": str(cam_cfg.get("account_id") or ""),
        "region": str(cam_cfg.get("region") or "sg"),
        "ip": str(cam_cfg.get("ip") or ""),
        "did": str(cam_cfg.get("did") or ""),
        "model": str(cam_cfg.get("model") or "mxiang.camera.mod13"),
        "subtype": str(cam_cfg.get("subtype") or "1"),
        "mac": str(cam_cfg.get("mac") or DEFAULT_CAMERA_MAC),
        "ssid": str(cam_cfg.get("ssid") or ""),
        "rtsp_url": "" if is_webcam else (custom_src if is_custom else ""),
        "webcam_index": custom_src if is_webcam else "0",
        "use_go2rtc": source_mode in ("xiaomi", "rtsp"),
        "rotation": int(cam_cfg.get("rotation") or 0) % 360,
        "flip_h": bool(cam_cfg.get("flip_h", False)),
    }


class ConfigManager:
    """Loads, persists, and syncs Wi-Fi profiles, multi-camera configs, detection settings, and go2rtc.yaml."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir
        self.data_dir = root_dir / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "config.json"
        self.go2rtc_yaml_path = root_dir / "go2rtc.yaml"
        self._lock = threading.Lock()
        self._config = self._load_or_init()

    def _seed_from_go2rtc(self) -> dict[str, Any]:
        default_cam = {
            "account_id": "6904798120",
            "region": "sg",
            "ip": "10.113.19.241",
            "did": "1107689604",
            "model": "mxiang.camera.mod13",
            "subtype": "1",
            "mac": DEFAULT_CAMERA_MAC,
            "source_mode": "go2rtc",
            "custom_source": "",
        }

        if self.go2rtc_yaml_path.exists():
            try:
                raw = yaml.safe_load(self.go2rtc_yaml_path.read_text(encoding="utf-8")) or {}
                streams = raw.get("streams") or {}
                aw300 = streams.get("aw300")
                if isinstance(aw300, str) and aw300.startswith("xiaomi://"):
                    parsed = _parse_xiaomi_url(aw300)
                    default_cam.update({k: v for k, v in parsed.items() if v})
            except Exception:
                pass

        return {
            "auto_wifi_switch": True,
            "auto_xiaomi_sync": True,
            "default_wifi_ssid": DEFAULT_WIFI_SSID,
            "default_camera": dict(default_cam),
            "wifi_profiles": {
                DEFAULT_WIFI_SSID: {
                    "ssid": DEFAULT_WIFI_SSID,
                    "label": "Wi-Fi Awal (Bawaan)",
                    **default_cam,
                }
            },
            "cameras": [_camera_from_profile(default_cam, cam_id="aw300")],
            "detection": {
                "yolo_enabled": True,
                "conf": 0.4,
                "imgsz": 640,
                "classes": None,
                "auto_snapshot": True,
                "cooldown": 8.0,
            },
        }

    def _ensure_cameras_initialized(self, data: dict[str, Any]) -> bool:
        changed = False
        if not isinstance(data.get("cameras"), list) or len(data["cameras"]) == 0:
            profiles = data.get("wifi_profiles") or {}
            default_ssid = data.get("default_wifi_ssid", DEFAULT_WIFI_SSID)
            seed_cam = profiles.get(default_ssid) or data.get("default_camera") or {}
            data["cameras"] = [_camera_from_profile(seed_cam, cam_id="aw300")]
            changed = True
        else:
            for idx, cam in enumerate(data["cameras"]):
                if not isinstance(cam, dict):
                    continue
                if not cam.get("id"):
                    cam["id"] = "aw300" if idx == 0 else f"cam_{idx + 1}"
                    changed = True
                cam.setdefault("enabled", True)
                cam.setdefault("yolo_enabled", True)
                cam.setdefault("brand", cam.get("source_mode", "xiaomi"))
                cam.setdefault("audio_supported", cam.get("source_mode", "xiaomi") == "xiaomi")
                cam.setdefault("talk_supported", cam.get("source_mode", "xiaomi") == "xiaomi")
                cam.setdefault("use_go2rtc", cam.get("source_mode", "xiaomi") in ("xiaomi", "rtsp"))
                cam.setdefault("rotation", 0)
                cam.setdefault("flip_h", False)
        return changed

    def _load_or_init(self) -> dict[str, Any]:
        if self.config_path.exists():
            try:
                data = json.loads(self.config_path.read_text(encoding="utf-8"))
                if self._ensure_cameras_initialized(data):
                    self._save_unlocked(data)
                return data
            except Exception:
                pass
        seeded = self._seed_from_go2rtc()
        self._save_unlocked(seeded)
        return seeded

    def _save_unlocked(self, data: dict[str, Any]) -> None:
        self.config_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def get_config(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._config))

    def update_detection(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            det = self._config.setdefault("detection", {})
            for key in ("yolo_enabled", "conf", "imgsz", "classes", "auto_snapshot", "cooldown"):
                if key in updates:
                    det[key] = updates[key]
            self._save_unlocked(self._config)
            return dict(det)

    def set_auto_wifi_switch(self, enabled: bool) -> bool:
        with self._lock:
            self._config["auto_wifi_switch"] = bool(enabled)
            self._save_unlocked(self._config)
            return self._config["auto_wifi_switch"]

    def set_auto_xiaomi_sync(self, enabled: bool) -> bool:
        with self._lock:
            self._config["auto_xiaomi_sync"] = bool(enabled)
            self._save_unlocked(self._config)
            return self._config["auto_xiaomi_sync"]

    def apply_camera_to_ssid(
        self,
        ssid: str | None,
        updates: dict[str, Any],
        *,
        set_as_default: bool = False,
    ) -> dict[str, Any]:
        """Update camera fields for target Wi-Fi SSID (or default profile if offline)."""
        target_ssid = (ssid or "").strip() or self._config.get("default_wifi_ssid", DEFAULT_WIFI_SSID)
        return self.upsert_wifi_profile(
            {
                "ssid": target_ssid,
                "source_mode": "go2rtc",
                "set_as_default": set_as_default or target_ssid == self._config.get("default_wifi_ssid", DEFAULT_WIFI_SSID),
                **{k: v for k, v in updates.items() if v is not None and v != ""},
            }
        )

    def upsert_wifi_profile(self, profile: dict[str, Any]) -> dict[str, Any]:
        ssid = (profile.get("ssid") or "").strip()
        if not ssid:
            raise ValueError("SSID Wi-Fi tidak boleh kosong")

        with self._lock:
            existing = self._config.setdefault("wifi_profiles", {}).get(ssid)
            base = dict(existing or self._config.get("default_camera") or {})
            for field in (
                "label",
                "account_id",
                "region",
                "ip",
                "did",
                "model",
                "subtype",
                "mac",
                "source_mode",
                "custom_source",
            ):
                if field in profile and profile[field] is not None:
                    base[field] = profile[field]
            base["ssid"] = ssid
            base.setdefault("label", ssid)
            base.setdefault("model", "mxiang.camera.mod13")
            base.setdefault("mac", DEFAULT_CAMERA_MAC)
            base.setdefault("source_mode", "go2rtc")
            base.setdefault("custom_source", "")

            self._config["wifi_profiles"][ssid] = base
            if profile.get("set_as_default"):
                self._config["default_wifi_ssid"] = ssid
                self._config["default_camera"] = {
                    k: v for k, v in base.items() if k not in ("ssid", "label")
                }
            self._save_unlocked(self._config)
            return dict(base)

    def delete_wifi_profile(self, ssid: str) -> bool:
        with self._lock:
            profiles = self._config.get("wifi_profiles", {})
            if ssid in profiles and len(profiles) > 1:
                del profiles[ssid]
                if self._config.get("default_wifi_ssid") == ssid:
                    first_ssid = next(iter(profiles))
                    self._config["default_wifi_ssid"] = first_ssid
                self._save_unlocked(self._config)
                return True
            return False

    def resolve_camera_for_ssid(self, ssid: str | None) -> tuple[dict[str, Any], str]:
        """Return (camera_config, match_mode) where match_mode is 'exact' or 'default_fallback'."""
        with self._lock:
            profiles = self._config.get("wifi_profiles", {})
            if ssid and ssid in profiles:
                return dict(profiles[ssid]), "exact"
            default_ssid = self._config.get("default_wifi_ssid", DEFAULT_WIFI_SSID)
            if default_ssid in profiles:
                return dict(profiles[default_ssid]), "default_fallback"
            return dict(self._config.get("default_camera", {})), "default_fallback"

    # ------------------------------------------------------------------
    # Multi-camera management
    # ------------------------------------------------------------------
    def list_cameras(self) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_cameras_initialized(self._config)
            return json.loads(json.dumps(self._config.get("cameras", [])))

    def sync_primary_camera_from_wifi(self, cam_cfg: dict[str, Any]) -> dict[str, Any]:
        """Keep primary camera entry synced when active Wi-Fi profile or Mi Home device changes."""
        with self._lock:
            self._ensure_cameras_initialized(self._config)
            cameras = self._config["cameras"]
            primary = next((c for c in cameras if c.get("is_primary")), None) or cameras[0]
            if primary.get("source_mode") != "xiaomi" and cam_cfg.get("source_mode") != "go2rtc":
                return dict(primary)
            updated = _camera_from_profile(cam_cfg, cam_id=primary["id"])
            updated["enabled"] = primary.get("enabled", True)
            updated["yolo_enabled"] = primary.get("yolo_enabled", True)
            updated["rotation"] = primary.get("rotation", 0)
            updated["flip_h"] = primary.get("flip_h", False)
            updated["is_primary"] = True
            primary.update(updated)
            self._save_unlocked(self._config)
            return dict(primary)

    def _next_camera_id(self, cameras: list[dict[str, Any]], desired: str | None = None) -> str:
        existing = {c.get("id") for c in cameras}
        if desired:
            base = _slugify_id(desired)
            if base not in existing:
                return base
            n = 2
            while f"{base}_{n}" in existing:
                n += 1
            return f"{base}_{n}"
        idx = 2
        while f"cam_{idx}" in existing:
            idx += 1
        return f"cam_{idx}"

    def add_camera(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._ensure_cameras_initialized(self._config)
            cameras = self._config["cameras"]

            source_mode = str(payload.get("source_mode") or "xiaomi").strip().lower()
            if source_mode not in ("xiaomi", "rtsp", "webcam"):
                source_mode = "rtsp"

            # Prevent duplicate Xiaomi DID if already registered -> update instead of duplicate
            did = str(payload.get("did") or "").strip()
            account_id = str(payload.get("account_id") or "").strip()
            if source_mode == "xiaomi" and did:
                existing = next(
                    (c for c in cameras if c.get("source_mode") == "xiaomi" and c.get("did") == did),
                    None,
                )
                if existing is not None:
                    for key in ("name", "account_id", "region", "ip", "model", "subtype", "mac", "ssid"):
                        if payload.get(key):
                            existing[key] = payload[key]
                    existing["enabled"] = payload.get("enabled", True)
                    self._save_unlocked(self._config)
                    return dict(existing)

            raw_id = payload.get("id") or (f"xiaomi_{did[-4:]}" if source_mode == "xiaomi" and did else payload.get("brand"))
            cam_id = self._next_camera_id(cameras, desired=str(raw_id or ""))
            brand = str(payload.get("brand") or source_mode).strip().lower()
            rtsp_url = str(payload.get("rtsp_url") or "").strip()
            webcam_index = str(payload.get("webcam_index") or "0").strip()
            use_go2rtc = bool(payload.get("use_go2rtc", source_mode in ("xiaomi", "rtsp")))

            entry = {
                "id": cam_id,
                "name": str(payload.get("name") or f"Kamera {len(cameras) + 1}").strip(),
                "brand": brand,
                "source_mode": source_mode,
                "enabled": bool(payload.get("enabled", True)),
                "is_primary": bool(payload.get("is_primary", False)),
                "yolo_enabled": bool(payload.get("yolo_enabled", True)),
                "audio_supported": bool(payload.get("audio_supported", source_mode == "xiaomi" or use_go2rtc)),
                "talk_supported": bool(payload.get("talk_supported", source_mode == "xiaomi")),
                "account_id": account_id,
                "region": str(payload.get("region") or "sg").strip(),
                "ip": str(payload.get("ip") or "").strip(),
                "did": did,
                "model": str(payload.get("model") or "mxiang.camera.mod13").strip(),
                "subtype": str(payload.get("subtype") or "1").strip(),
                "mac": str(payload.get("mac") or "").strip(),
                "ssid": str(payload.get("ssid") or "").strip(),
                "rtsp_url": rtsp_url,
                "webcam_index": webcam_index,
                "use_go2rtc": use_go2rtc,
                "rotation": int(payload.get("rotation") or 0) % 360,
                "flip_h": bool(payload.get("flip_h", False)),
            }
            if entry["is_primary"]:
                for c in cameras:
                    c["is_primary"] = False
            cameras.append(entry)
            self._save_unlocked(self._config)
            return dict(entry)

    def update_camera(self, cam_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            self._ensure_cameras_initialized(self._config)
            cameras = self._config["cameras"]
            cam = next((c for c in cameras if c.get("id") == cam_id), None)
            if cam is None:
                return None
            allowed = (
                "name",
                "brand",
                "source_mode",
                "enabled",
                "yolo_enabled",
                "account_id",
                "region",
                "ip",
                "did",
                "model",
                "subtype",
                "mac",
                "rtsp_url",
                "webcam_index",
                "use_go2rtc",
                "audio_supported",
                "talk_supported",
                "rotation",
                "flip_h",
            )
            for key in allowed:
                if key in updates and updates[key] is not None:
                    if key == "rotation":
                        rot = int(updates[key]) % 360
                        cam[key] = rot if rot in (0, 90, 180, 270) else 0
                    elif key in ("flip_h", "enabled", "yolo_enabled", "use_go2rtc", "audio_supported", "talk_supported"):
                        cam[key] = bool(updates[key])
                    else:
                        cam[key] = updates[key]
            if updates.get("is_primary"):
                for c in cameras:
                    c["is_primary"] = c["id"] == cam_id
            self._save_unlocked(self._config)
            return dict(cam)

    def delete_camera(self, cam_id: str) -> bool:
        with self._lock:
            self._ensure_cameras_initialized(self._config)
            cameras = self._config["cameras"]
            if len(cameras) <= 1:
                return False
            new_list = [c for c in cameras if c.get("id") != cam_id]
            if len(new_list) == len(cameras):
                return False
            if not any(c.get("is_primary") for c in new_list):
                new_list[0]["is_primary"] = True
            self._config["cameras"] = new_list
            self._save_unlocked(self._config)
            return True

    def get_rtsp_or_source(self, cam: dict[str, Any]) -> str:
        mode = cam.get("source_mode", "xiaomi")
        if mode == "custom" and cam.get("custom_source"):
            return str(cam["custom_source"])
        if mode == "webcam":
            return str(cam.get("webcam_index") or "0")
        if mode == "rtsp":
            if cam.get("use_go2rtc", True) and cam.get("id"):
                return f"rtsp://127.0.0.1:8554/{cam['id']}"
            return str(cam.get("rtsp_url") or "")
        cam_id = cam.get("id") or "aw300"
        return f"rtsp://127.0.0.1:8554/{cam_id}"

    def sync_go2rtc_yaml(self, cam: dict[str, Any]) -> bool:
        """Backward-compatible wrapper: sync all configured cameras + active primary camera."""
        self.sync_primary_camera_from_wifi(cam)
        return self.sync_go2rtc_yaml_all()

    def sync_go2rtc_yaml_all(self) -> bool:
        """Update go2rtc.yaml streams for all enabled go2rtc cameras while preserving Xiaomi tokens."""
        with self._lock:
            self._ensure_cameras_initialized(self._config)
            cameras = self._config.get("cameras", [])
            existing: dict[str, Any] = {}
            if self.go2rtc_yaml_path.exists():
                try:
                    existing = yaml.safe_load(self.go2rtc_yaml_path.read_text(encoding="utf-8")) or {}
                except Exception:
                    existing = {}

            new_streams: dict[str, str] = {}
            for cam in cameras:
                if not cam.get("enabled", True):
                    continue
                mode = cam.get("source_mode", "xiaomi")
                cid = cam.get("id") or "aw300"
                if mode == "xiaomi" and cam.get("account_id") and cam.get("ip") and cam.get("did"):
                    new_streams[cid] = _build_xiaomi_url(cam)
                elif mode == "rtsp" and cam.get("use_go2rtc", True) and cam.get("rtsp_url"):
                    new_streams[cid] = str(cam["rtsp_url"]).strip()

            # Preserve aw300 aliases if primary is not named aw300
            if "aw300" not in new_streams and cameras:
                primary = next((c for c in cameras if c.get("is_primary")), cameras[0])
                pid = primary.get("id")
                if pid and pid in new_streams:
                    new_streams["aw300"] = new_streams[pid]

            old_streams = existing.get("streams") or {}
            old_api = existing.get("api") or {}
            want_origin = old_api.get("origin") == "*"
            if old_streams == new_streams and want_origin:
                return False

            existing["api"] = {"listen": ":1984", "origin": "*"}
            existing.setdefault("rtsp", {"listen": ":8554"})
            existing.setdefault("log", {"xiaomi": "trace"})
            existing["streams"] = new_streams

            self.go2rtc_yaml_path.write_text(
                yaml.safe_dump(existing, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
            return True

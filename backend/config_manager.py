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


def _build_xiaomi_url(cam: dict[str, Any], subtype_override: str | None = None) -> str:
    subtype = subtype_override if subtype_override is not None else str(cam.get("subtype", "1"))
    base = (
        f"xiaomi://{cam['account_id']}:{cam['region']}@{cam['ip']}"
        f"?did={cam['did']}&model={cam.get('model', 'mxiang.camera.mod13')}"
    )
    if subtype and subtype != "auto":
        return f"{base}&subtype={subtype}"
    return base


class ConfigManager:
    """Loads, persists, and syncs Wi-Fi profiles, detection settings, and go2rtc.yaml."""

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
            "default_wifi_ssid": DEFAULT_WIFI_SSID,
            "default_camera": dict(default_cam),
            "wifi_profiles": {
                DEFAULT_WIFI_SSID: {
                    "ssid": DEFAULT_WIFI_SSID,
                    "label": "Wi-Fi Awal (Bawaan)",
                    **default_cam,
                }
            },
            "detection": {
                "yolo_enabled": True,
                "conf": 0.4,
                "imgsz": 640,
                "classes": None,
                "auto_snapshot": True,
                "cooldown": 8.0,
            },
        }

    def _load_or_init(self) -> dict[str, Any]:
        if self.config_path.exists():
            try:
                data = json.loads(self.config_path.read_text(encoding="utf-8"))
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

    def get_rtsp_or_source(self, cam: dict[str, Any]) -> str:
        if cam.get("source_mode") == "custom" and cam.get("custom_source"):
            return str(cam["custom_source"])
        return "rtsp://127.0.0.1:8554/aw300"

    def sync_go2rtc_yaml(self, cam: dict[str, Any]) -> bool:
        """Update go2rtc.yaml streams while preserving Xiaomi account tokens. Return True if changed."""
        if cam.get("source_mode") == "custom":
            return False

        with self._lock:
            existing: dict[str, Any] = {}
            if self.go2rtc_yaml_path.exists():
                try:
                    existing = yaml.safe_load(self.go2rtc_yaml_path.read_text(encoding="utf-8")) or {}
                except Exception:
                    existing = {}

            new_streams = {
                "aw300": _build_xiaomi_url(cam),
                "aw300_hd": _build_xiaomi_url(cam, "2"),
                "aw300_auto": _build_xiaomi_url(cam, "auto"),
            }
            old_streams = existing.get("streams") or {}
            if (
                old_streams.get("aw300") == new_streams["aw300"]
                and old_streams.get("aw300_hd") == new_streams["aw300_hd"]
                and old_streams.get("aw300_auto") == new_streams["aw300_auto"]
            ):
                return False

            existing.setdefault("api", {"listen": ":1984"})
            existing.setdefault("rtsp", {"listen": ":8554"})
            existing.setdefault("log", {"xiaomi": "trace"})
            existing["streams"] = new_streams

            self.go2rtc_yaml_path.write_text(
                yaml.safe_dump(existing, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
            return True

"""Local MiIO UDP client for Xiaomi AW300 hardware Siren and Spotlight control."""

from __future__ import annotations

import hashlib
import json
import re
import socket
import struct
import threading
import time
from typing import Any
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_CACHE_LOCK = threading.Lock()
_RPC_ID = 100


def _next_rpc_id() -> int:
    global _RPC_ID
    with _CACHE_LOCK:
        _RPC_ID += 1
        return _RPC_ID


def cache_tokens_from_go2rtc_logs(logs: list[str]) -> int:
    """Scan go2rtc trace log lines for device tokens mapped by DID."""
    found = 0
    now = time.time()
    for line in logs:
        if "devices list:" not in line:
            continue
        for m in re.finditer(r'"did":"([^"]+)"[^}]*"token":"([0-9a-fA-F]{32})"', line):
            did, tok = m.group(1), m.group(2).lower()
            with _CACHE_LOCK:
                _TOKEN_CACHE[did] = (tok, now)
            found += 1
    return found


def resolve_device_token(
    did: str,
    *,
    account_id: str | None = None,
    region: str = "sg",
    go2rtc_mgr: Any = None,
) -> str | None:
    """Return 32-char MiIO token for `did` from cache, go2rtc logs, or Xiaomi source refresh."""
    clean_did = str(did or "").strip()
    if not clean_did:
        return None

    with _CACHE_LOCK:
        cached = _TOKEN_CACHE.get(clean_did)
        if cached and (time.time() - cached[1]) < 3600:
            return cached[0]

    if go2rtc_mgr is not None:
        cache_tokens_from_go2rtc_logs(go2rtc_mgr.get_logs())
        with _CACHE_LOCK:
            cached = _TOKEN_CACHE.get(clean_did)
            if cached:
                return cached[0]

        # Ask go2rtc to fetch Xiaomi device list so trace logs emit the current token
        acc = (account_id or "").strip()
        if acc:
            try:
                qs = urlencode({"region": (region or "sg").strip() or "sg", "id": acc})
                with urlopen(f"{go2rtc_mgr.api_base}/api/xiaomi?{qs}", timeout=5.0) as resp:
                    resp.read()
                time.sleep(0.15)
                cache_tokens_from_go2rtc_logs(go2rtc_mgr.get_logs())
                with _CACHE_LOCK:
                    cached = _TOKEN_CACHE.get(clean_did)
                    if cached:
                        return cached[0]
            except (URLError, OSError):
                pass

    return None


def invalidate_token(did: str) -> None:
    clean_did = str(did or "").strip()
    if clean_did:
        with _CACHE_LOCK:
            _TOKEN_CACHE.pop(clean_did, None)


def miio_rpc(
    ip: str,
    token_hex: str,
    payload: dict[str, Any],
    timeout: float = 1.6,
    retries: int = 3,
) -> dict[str, Any]:
    """Send encrypted local MiIO UDP packet to device on port 54321 with retry on Wi-Fi packet loss."""
    clean_ip = (ip or "").strip()
    if not clean_ip:
        raise ValueError("IP kamera kosong")
    token = bytes.fromhex(token_hex.strip())
    key = hashlib.md5(token).digest()
    iv = hashlib.md5(key + token).digest()
    raw_json = json.dumps(payload, separators=(",", ":")).encode("utf-8") + b"\x00"
    enc = AES.new(key, AES.MODE_CBC, iv).encrypt(pad(raw_json, 16))
    hello = bytes.fromhex("21310020ffffffffffffffffffffffffffffffffffffffffffffffffffffffff")

    last_err: Exception | None = None
    for attempt in range(max(1, retries)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        try:
            sock.sendto(hello, (clean_ip, 54321))
            resp, _ = sock.recvfrom(1024)
            if len(resp) < 16:
                raise RuntimeError("Handshake MiIO gagal (respons tidak lengkap)")
            device_id = resp[8:12]
            stamp = struct.unpack(">I", resp[12:16])[0] + 1

            length = 32 + len(enc)
            header = struct.pack(">HH4s4sI", 0x2131, length, b"\x00\x00\x00\x00", device_id, stamp)
            checksum = hashlib.md5(header + token + enc).digest()

            sock.sendto(header + checksum + enc, (clean_ip, 54321))
            reply, _ = sock.recvfrom(4096)
            if len(reply) <= 32:
                raise RuntimeError("Balasan MiIO tidak valid")
            dec = unpad(AES.new(key, AES.MODE_CBC, iv).decrypt(reply[32:]), 16)
            return json.loads(dec.rstrip(b"\x00").decode("utf-8", errors="replace"))
        except Exception as exc:
            last_err = exc
            if attempt + 1 < max(1, retries):
                time.sleep(0.15)
        finally:
            sock.close()

    raise RuntimeError(str(last_err or "Timeout komunikasi MiIO ke kamera"))


def trigger_siren(ip: str, did: str, token_hex: str, *, play: bool) -> dict[str, Any]:
    """Trigger native Mi Home hardware siren without altering the camera's configured sound preset (piid 5)."""
    if play:
        miio_rpc(
            ip,
            token_hex,
            {
                "id": _next_rpc_id(),
                "method": "set_properties",
                "params": [
                    {"did": str(did), "siid": 4, "piid": 4, "value": True},
                    {"did": str(did), "siid": 4, "piid": 7, "value": 80},
                ],
            },
            timeout=2.5,
        )
        res = miio_rpc(
            ip,
            token_hex,
            {
                "id": _next_rpc_id(),
                "method": "action",
                "params": {"did": str(did), "siid": 4, "aiid": 1, "in": []},
            },
            timeout=2.5,
        )
    else:
        res = miio_rpc(
            ip,
            token_hex,
            {
                "id": _next_rpc_id(),
                "method": "action",
                "params": {"did": str(did), "siid": 4, "aiid": 3, "in": []},
            },
            timeout=2.5,
        )
        try:
            miio_rpc(
                ip,
                token_hex,
                {
                    "id": _next_rpc_id(),
                    "method": "set_properties",
                    "params": [{"did": str(did), "siid": 4, "piid": 4, "value": False}],
                },
                retries=2,
            )
        except Exception:
            pass

    result = res.get("result") or {}
    code = result.get("code", -1)
    if code != 0:
        raise RuntimeError(f"Kamera menolak perintah sirine (code={code})")
    return {"ok": True, "siren_on": play, "code": code}


def set_white_light(ip: str, did: str, token_hex: str, *, on: bool, brightness: int = 100) -> dict[str, Any]:
    """Toggle AW300 hardware white spotlight LED (siid 4, piid 15, value 0..100)."""
    val = max(1, min(100, int(brightness))) if on else 0
    res = miio_rpc(
        ip,
        token_hex,
        {
            "id": _next_rpc_id(),
            "method": "set_properties",
            "params": [{"did": str(did), "siid": 4, "piid": 15, "value": val}],
        },
    )
    items = res.get("result") or []
    code = items[0].get("code", -1) if items else -1
    if code != 0:
        raise RuntimeError(f"Kamera menolak perintah lampu (code={code})")
    return {"ok": True, "light_on": on, "brightness": val, "code": code}


def set_image_rollover(ip: str, did: str, token_hex: str, angle: int) -> dict[str, Any]:
    """Toggle AW300 hardware image rollover 0 vs 180 degrees (siid 2, piid 2)."""
    val = 180 if int(angle) == 180 else 0
    res = miio_rpc(
        ip,
        token_hex,
        {
            "id": _next_rpc_id(),
            "method": "set_properties",
            "params": [{"did": str(did), "siid": 2, "piid": 2, "value": val}],
        },
    )
    items = res.get("result") or []
    code = items[0].get("code", -1) if items else -1
    if code != 0:
        raise RuntimeError(f"Kamera menolak flip gambar hardware (code={code})")
    return {"ok": True, "rollover": val, "code": code}


def read_hardware_state(ip: str, did: str, token_hex: str) -> dict[str, Any]:
    """Read current spotlight, audible alarm, and rollover status from AW300."""
    res = miio_rpc(
        ip,
        token_hex,
        {
            "id": _next_rpc_id(),
            "method": "get_properties",
            "params": [
                {"did": str(did), "siid": 2, "piid": 2},   # image-rollover (0 / 180)
                {"did": str(did), "siid": 4, "piid": 4},   # audible-alarm-switch
                {"did": str(did), "siid": 4, "piid": 14},  # audible-sound-time
                {"did": str(did), "siid": 4, "piid": 15},  # white-light-switch
            ],
        },
        timeout=1.5,
    )
    by_pair = {
        (item.get("siid"), item.get("piid")): item.get("value")
        for item in (res.get("result") or [])
        if item.get("code") == 0
    }
    return {
        "rollover": int(by_pair.get((2, 2), 0) or 0),
        "alarm_enabled": bool(by_pair.get((4, 4), False)),
        "alarm_duration": int(by_pair.get((4, 14), 30) or 30),
        "light_on": int(by_pair.get((4, 15), 0) or 0) > 0,
    }

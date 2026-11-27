"""Windows Wi-Fi inspection, profile switching, and local camera IP discovery."""

from __future__ import annotations

import ipaddress
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen
import json

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run_cmd(args: list[str], timeout: float = 6.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode, output.strip()
    except Exception as exc:
        return 1, str(exc)


def get_local_ip() -> str:
    """Best-effort local LAN IPv4 address used for outbound traffic."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"
    finally:
        sock.close()


def get_wifi_status() -> dict[str, Any]:
    """Read current Windows Wi-Fi connection info via netsh wlan show interfaces."""
    code, out = _run_cmd(["netsh", "wlan", "show", "interfaces"])
    info: dict[str, Any] = {
        "connected": False,
        "ssid": None,
        "bssid": None,
        "signal": None,
        "radio": None,
        "local_ip": get_local_ip(),
        "error": None if code == 0 else out,
    }
    if code != 0 or not out:
        return info

    for line in out.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        k = key.strip().lower()
        v = val.strip()
        if k == "state":
            info["connected"] = v.lower() == "connected"
        elif k == "ssid" and v:
            info["ssid"] = v
        elif k in ("ap bssid", "bssid") and v:
            info["bssid"] = v
        elif k == "signal":
            digits = re.sub(r"[^0-9]", "", v)
            info["signal"] = int(digits) if digits else None
        elif k == "radio type":
            info["radio"] = v

    if not info["connected"]:
        info["ssid"] = None
    return info


def list_saved_profiles() -> list[str]:
    """List Wi-Fi SSIDs saved in Windows WLAN profiles."""
    code, out = _run_cmd(["netsh", "wlan", "show", "profiles"])
    if code != 0 or not out:
        return []
    profiles: list[str] = []
    for line in out.splitlines():
        match = re.search(r":\s+(.+)$", line)
        if "profile" in line.lower() and match:
            name = match.group(1).strip()
            if name and name not in profiles:
                profiles.append(name)
    return profiles


def scan_nearby_networks() -> list[dict[str, Any]]:
    """List visible nearby Wi-Fi networks and signal strengths."""
    code, out = _run_cmd(["netsh", "wlan", "show", "networks", "mode=bssid"], timeout=8.0)
    if code != 0 or not out:
        return []

    networks: dict[str, dict[str, Any]] = {}
    current_ssid: str | None = None
    for line in out.splitlines():
        stripped = line.strip()
        ssid_match = re.match(r"^SSID\s+\d+\s*:\s*(.*)$", stripped, re.IGNORECASE)
        if ssid_match:
            name = ssid_match.group(1).strip()
            current_ssid = name if name else None
            if current_ssid and current_ssid not in networks:
                networks[current_ssid] = {"ssid": current_ssid, "signal": None, "auth": ""}
            continue

        if not current_ssid or ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        k = key.strip().lower()
        v = val.strip()
        if k == "authentication":
            networks[current_ssid]["auth"] = v
        elif k == "signal":
            digits = re.sub(r"[^0-9]", "", v)
            if digits:
                sig = int(digits)
                prev = networks[current_ssid]["signal"]
                networks[current_ssid]["signal"] = max(prev, sig) if prev is not None else sig

    return sorted(
        networks.values(),
        key=lambda item: (item["signal"] if item["signal"] is not None else -1),
        reverse=True,
    )


def connect_wifi(ssid: str) -> dict[str, Any]:
    """Switch Windows Wi-Fi connection to a saved WLAN profile."""
    clean = ssid.strip()
    if not clean:
        return {"ok": False, "message": "Nama Wi-Fi kosong"}
    code, out = _run_cmd(["netsh", "wlan", "connect", f"name={clean}"], timeout=10.0)
    return {"ok": code == 0, "message": out or ("Berhasil meminta koneksi" if code == 0 else "Gagal")}


def ping_host(ip: str) -> dict[str, Any]:
    """Ping a camera IP twice and extract latency if reachable."""
    clean_ip = ip.strip()
    if not clean_ip:
        return {"reachable": False, "latency_ms": None, "output": "IP kosong"}
    code, out = _run_cmd(["ping", "-n", "2", "-w", "1000", clean_ip], timeout=5.0)
    avg_match = re.search(r"Average\s*=\s*(\d+)\s*ms", out, re.IGNORECASE)
    time_match = re.search(r"time[=<]\s*(\d+)\s*ms", out, re.IGNORECASE)
    latency = (
        int(avg_match.group(1))
        if avg_match
        else (int(time_match.group(1)) if time_match else None)
    )
    reachable = code == 0 and ("TTL=" in out.upper())
    return {"reachable": reachable, "latency_ms": latency, "output": out}


def _find_ip_by_mac_in_arp(target_mac: str) -> str | None:
    norm_mac = target_mac.strip().lower().replace(":", "-")
    code, out = _run_cmd(["arp", "-a"])
    if code != 0 or not out:
        return None
    for line in out.splitlines():
        if norm_mac in line.lower():
            ip_match = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
            if ip_match:
                return ip_match.group(1)
    return None


def _probe_tcp(ip: str, port: int = 27313) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.25)
    try:
        return sock.connect_ex((ip, port)) in (0, 10035)
    except OSError:
        return False
    finally:
        sock.close()


def discover_camera_ip(
    mac: str = "98:a8:29:61:49:de",
    account_id: str | None = None,
    region: str = "sg",
    did: str | None = None,
) -> dict[str, Any]:
    """Try Xiaomi cloud via go2rtc, ARP cache, and /24 subnet scan to find camera IP."""
    if account_id:
        try:
            url = f"http://127.0.0.1:1984/api/xiaomi?user={account_id}&region={region}"
            with urlopen(url, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            sources = data.get("sources") if isinstance(data, dict) else data
            if isinstance(sources, list):
                for item in sources:
                    src_url = str(item.get("url", ""))
                    if did and f"did={did}" not in src_url and "mxiang.camera.mod13" not in src_url:
                        continue
                    ip_match = re.search(r"@(\d+\.\d+\.\d+\.\d+)", src_url)
                    if ip_match:
                        return {
                            "found": True,
                            "ip": ip_match.group(1),
                            "method": "xiaomi_cloud",
                            "subnet": None,
                        }
        except (URLError, OSError, ValueError):
            pass

    existing = _find_ip_by_mac_in_arp(mac)
    if existing:
        return {"found": True, "ip": existing, "method": "arp_cache", "subnet": None}

    local_ip = get_local_ip()
    if local_ip == "127.0.0.1":
        return {"found": False, "ip": None, "method": "no_lan", "subnet": None}

    network = ipaddress.ip_network(f"{local_ip}/24", strict=False)
    hosts = [str(h) for h in network.hosts() if str(h) != local_ip]

    with ThreadPoolExecutor(max_workers=64) as pool:
        list(pool.map(lambda ip: _probe_tcp(ip, 27313), hosts))

    found_ip = _find_ip_by_mac_in_arp(mac)
    return {
        "found": bool(found_ip),
        "ip": found_ip,
        "method": "subnet_scan" if found_ip else "not_found",
        "subnet": str(network),
    }

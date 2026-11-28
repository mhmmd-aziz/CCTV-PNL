"""Managed go2rtc.exe lifecycle, stream status inspection, and log ring buffer."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Go2RTCManager:
    """Starts, restarts, and monitors the local go2rtc.exe gateway."""

    def __init__(self, root_dir: Path, api_port: int = 1984) -> None:
        self.root_dir = root_dir
        self.exe_path = root_dir / "go2rtc.exe"
        self.api_base = f"http://127.0.0.1:{api_port}"
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._logs: deque[str] = deque(maxlen=250)
        self._managed_by_us = False

    def is_api_alive(self) -> bool:
        try:
            with urlopen(f"{self.api_base}/api", timeout=1.2) as resp:
                return resp.status == 200
        except (URLError, OSError):
            return False

    def _read_output(self, proc: subprocess.Popen[str]) -> None:
        if proc.stdout is None:
            return
        for line in proc.stdout:
            text = line.rstrip()
            if text:
                self._logs.append(text)

    def ensure_running(self) -> bool:
        """Start go2rtc.exe if not already listening on :1984."""
        with self._lock:
            if self.is_api_alive():
                return True
            if not self.exe_path.exists():
                self._logs.append(f"[ERROR] go2rtc.exe tidak ditemukan di {self.exe_path}")
                return False

            self._proc = subprocess.Popen(
                [str(self.exe_path)],
                cwd=str(self.root_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=_NO_WINDOW,
            )
            self._managed_by_us = True
            threading.Thread(target=self._read_output, args=(self._proc,), daemon=True).start()

        deadline = time.time() + 6.0
        while time.time() < deadline:
            if self.is_api_alive():
                return True
            time.sleep(0.2)
        return self.is_api_alive()

    def restart(self) -> bool:
        """Restart go2rtc cleanly so changes in go2rtc.yaml take effect."""
        with self._lock:
            if self._managed_by_us and self._proc is not None and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                self._proc = None
                self._managed_by_us = False
            elif self.is_api_alive():
                try:
                    req = Request(f"{self.api_base}/api/restart", method="POST")
                    with urlopen(req, timeout=2.0):
                        pass
                    time.sleep(1.5)
                    return self.is_api_alive()
                except (URLError, OSError):
                    pass

        return self.ensure_running()

    def get_stream_info(self, stream_name: str = "aw300") -> dict[str, Any]:
        alive = self.is_api_alive()
        result: dict[str, Any] = {
            "alive": alive,
            "managed": self._managed_by_us,
            "producers": 0,
            "consumers": 0,
            "has_media": False,
        }
        if not alive:
            return result
        try:
            with urlopen(f"{self.api_base}/api/streams", timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            stream = data.get(stream_name) or {}
            producers = stream.get("producers") or []
            consumers = stream.get("consumers") or []
            result["producers"] = len(producers)
            result["consumers"] = len(consumers)
            result["has_media"] = any(bool(p.get("medias") or p.get("receivers")) for p in producers)
        except (URLError, OSError, ValueError):
            pass
        return result

    def get_stream_audio_busy(self, stream_name: str = "aw300") -> bool:
        """Return True if a WebRTC/audio consumer or active backchannel sender is attached."""
        if not self.is_api_alive():
            return False
        try:
            with urlopen(f"{self.api_base}/api/streams", timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            stream = data.get(stream_name) or {}
            for prod in stream.get("producers") or []:
                if prod.get("senders"):
                    return True
            for cons in stream.get("consumers") or []:
                fmt = str(cons.get("format_name") or "").lower()
                if fmt in ("webrtc", "mse", "mp4", "hls"):
                    return True
                if cons.get("receivers"):
                    return True
        except (URLError, OSError, ValueError):
            pass
        return False

    def reset_stream(self, stream_name: str, new_src: str | None = None) -> bool:
        """Force-close active P2P/RTSP session for one stream and re-register its source."""
        if not self.is_api_alive():
            return False
        from urllib.parse import quote

        try:
            del_req = Request(
                f"{self.api_base}/api/streams?src={quote(stream_name)}",
                method="DELETE",
            )
            with urlopen(del_req, timeout=3.0):
                pass
        except (URLError, OSError):
            pass

        if new_src:
            try:
                put_req = Request(
                    f"{self.api_base}/api/streams?name={quote(stream_name)}&src={quote(new_src)}",
                    method="PUT",
                )
                with urlopen(put_req, timeout=3.0):
                    return True
            except (URLError, OSError):
                return False
        return True

    def get_logs(self) -> list[str]:
        return list(self._logs)

    def stop(self) -> None:
        with self._lock:
            if self._managed_by_us and self._proc is not None and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                self._proc = None
                self._managed_by_us = False

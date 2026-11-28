"""Server-side real-time OPUS MPEG-TS siren streamer matching AW300 native 16kHz mono SILK OPUS."""

from __future__ import annotations

import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterator

import av
import numpy as np


class _ChunkCollector:
    """In-memory writable sink for PyAV muxing so MPEG-TS chunks can be yielded live."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def write(self, data: bytes) -> int:
        self._buf.extend(data)
        return len(data)

    def drain(self) -> bytes:
        if not self._buf:
            return b""
        out = bytes(self._buf)
        self._buf.clear()
        return out


class SirenManager:
    """Streams real-time paced 16kHz mono SILK OPUS (toc=0x50, 40ms) directly to AW300 speaker via go2rtc."""

    def __init__(self, go2rtc_api_base: str = "http://127.0.0.1:1984", server_port: int = 8000) -> None:
        self.go2rtc_api_base = go2rtc_api_base.rstrip("/")
        self.server_port = server_port
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}

    def is_active(self, cam_id: str) -> bool:
        with self._lock:
            sess = self._sessions.get(cam_id)
            if not sess:
                return False
            if sess["stop"].is_set() or time.time() >= sess["expires_at"]:
                self._sessions.pop(cam_id, None)
                return False
            return True

    def stop_siren(self, cam_id: str) -> None:
        with self._lock:
            sess = self._sessions.pop(cam_id, None)
        if sess:
            sess["stop"].set()

    def stop_all(self) -> None:
        with self._lock:
            items = list(self._sessions.values())
            self._sessions.clear()
        for sess in items:
            sess["stop"].set()

    def start_siren(self, cam_id: str, duration_sec: float = 30.0) -> dict[str, Any]:
        """Start streaming live OPUS siren into go2rtc `dst=cam_id` (0% browser/laptop audio)."""
        self.stop_siren(cam_id)
        stop_ev = threading.Event()
        token = str(int(time.time() * 1000))
        sess = {
            "token": token,
            "stop": stop_ev,
            "started_at": time.time(),
            "expires_at": time.time() + max(5.0, float(duration_sec)),
            "error": None,
            "connected": threading.Event(),
        }
        with self._lock:
            self._sessions[cam_id] = sess

        stream_url = f"http://127.0.0.1:{self.server_port}/api/siren/stream/{urllib.parse.quote(cam_id)}.ts?t={token}"
        qs = urllib.parse.urlencode({"dst": cam_id, "src": stream_url})
        post_url = f"{self.go2rtc_api_base}/api/streams?{qs}"

        def _push_worker() -> None:
            req = urllib.request.Request(post_url, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=8.0) as resp:
                    resp.read()
                sess["connected"].set()
            except urllib.error.HTTPError as exc:
                msg = exc.read().decode("utf-8", errors="replace").strip()
                sess["error"] = f"go2rtc HTTP {exc.code}: {msg}"
                stop_ev.set()
                sess["connected"].set()
            except Exception as exc:
                sess["error"] = str(exc)
                stop_ev.set()
                sess["connected"].set()

        threading.Thread(target=_push_worker, daemon=True).start()
        sess["connected"].wait(timeout=4.0)

        if sess["error"]:
            self.stop_siren(cam_id)
            raise RuntimeError(sess["error"])

        return {"ok": True, "siren_on": True, "mode": "go2rtc_speaker", "duration_sec": duration_sec}

    def generate_mpegts(self, cam_id: str, token: str) -> Iterator[bytes]:
        """Yield real-time paced MPEG-TS (16kHz mono 40ms SILK OPUS, toc=0x50) matching AW300 hardware."""
        with self._lock:
            sess = self._sessions.get(cam_id)
        if not sess or sess.get("token") != token:
            return

        stop_ev: threading.Event = sess["stop"]
        expires_at: float = sess["expires_at"]

        # Exact match to AW300 hardware OPUS profile (inspected from rtsp://127.0.0.1:8554/aw300: toc=0x50)
        sr = 16000
        frame_ms = 40
        frame_samples = (sr * frame_ms) // 1000  # 640 samples = 40ms
        sink = _ChunkCollector()
        container = av.open(sink, mode="w", format="mpegts")
        stream = container.add_stream("libopus", rate=sr, layout="mono")
        stream.bit_rate = 24000
        stream.options = {"application": "voip", "frame_duration": str(frame_ms)}

        pts = 0
        frame_idx = 0
        phase = 0.0
        sweep_hz = 1.6  # Clean urgent security siren sweep (1.6 wails/sec)
        start_perf = time.perf_counter()

        try:
            while not stop_ev.is_set() and time.time() < expires_at:
                # Continuous phase synthesis across every 40ms frame (zero clicks/jumps, zero amp clipping)
                t_block = (np.arange(frame_samples, dtype=np.float64) + frame_idx * frame_samples) / sr
                inst_freq = 1180.0 + 360.0 * np.sin(2.0 * math.pi * sweep_hz * t_block)
                dphase = 2.0 * math.pi * inst_freq / sr
                phases = phase + np.cumsum(dphase)
                phase = float(phases[-1] % (2.0 * math.pi))

                # Clean pure-sine + subtle 2nd harmonic at moderate headroom (0.58) so CCTV amp stays crystal clear
                wave = 0.52 * np.sin(phases) + 0.08 * np.sin(2.0 * phases)
                pcm_s16 = np.clip(wave * 32767.0, -32767, 32767).astype(np.int16).reshape(1, -1)

                af = av.AudioFrame.from_ndarray(pcm_s16, format="s16", layout="mono")
                af.sample_rate = sr
                af.pts = pts
                pts += frame_samples
                frame_idx += 1

                for pkt in stream.encode(af):
                    container.mux(pkt)

                chunk = sink.drain()
                if chunk:
                    yield chunk

                # Exact real-time pacing (40ms per frame) after 2 initial frames (80ms) for fast go2rtc handshake
                if frame_idx > 2:
                    target_elapsed = (frame_idx - 2) * (frame_ms / 1000.0)
                    now_elapsed = time.perf_counter() - start_perf
                    sleep_for = target_elapsed - now_elapsed
                    if sleep_for > 0:
                        if stop_ev.wait(timeout=sleep_for):
                            break

            for pkt in stream.encode(None):
                container.mux(pkt)
            tail = sink.drain()
            if tail:
                yield tail
        finally:
            try:
                container.close()
            except Exception:
                pass
            with self._lock:
                cur = self._sessions.get(cam_id)
                if cur and cur.get("token") == token:
                    self._sessions.pop(cam_id, None)

"""SQLite history, snapshot, and video recording storage for Smart CCTV AI."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


class HistoryDB:
    """Stores detection snapshot history and recorded video clips in SQLite + disk."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.snapshots_dir = data_dir / "snapshots"
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.recordings_dir = data_dir / "recordings"
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = data_dir / "history.db"
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    wifi_ssid TEXT NOT NULL,
                    source TEXT NOT NULL,
                    labels_json TEXT NOT NULL,
                    total_objects INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    snapshot_filename TEXT NOT NULL,
                    manual INTEGER NOT NULL DEFAULT 0,
                    camera_id TEXT NOT NULL DEFAULT 'aw300',
                    camera_name TEXT NOT NULL DEFAULT 'Xiaomi AW300'
                )
                """
            )
            for col, ddl in (
                ("camera_id", "ALTER TABLE events ADD COLUMN camera_id TEXT NOT NULL DEFAULT 'aw300'"),
                ("camera_name", "ALTER TABLE events ADD COLUMN camera_name TEXT NOT NULL DEFAULT 'Xiaomi AW300'"),
            ):
                try:
                    conn.execute(ddl)
                except sqlite3.OperationalError:
                    pass

            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_created_at ON events(created_at DESC)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS recordings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    camera_id TEXT NOT NULL,
                    camera_name TEXT NOT NULL,
                    duration_sec REAL NOT NULL DEFAULT 0,
                    frame_count INTEGER NOT NULL DEFAULT 0,
                    resolution TEXT NOT NULL DEFAULT '',
                    filename TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    with_yolo INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_recordings_created_at ON recordings(created_at DESC)"
            )
            conn.commit()

    def add_event(
        self,
        *,
        wifi_ssid: str,
        source: str,
        detections: list[dict[str, Any]],
        snapshot_filename: str,
        manual: bool = False,
        camera_id: str = "aw300",
        camera_name: str = "Xiaomi AW300",
    ) -> dict[str, Any]:
        counts: dict[str, dict[str, Any]] = {}
        for item in detections:
            label = str(item["label"])
            conf = float(item["conf"])
            if label not in counts:
                counts[label] = {"label": label, "count": 0, "max_conf": 0.0}
            counts[label]["count"] += 1
            counts[label]["max_conf"] = round(max(counts[label]["max_conf"], conf), 3)

        grouped = sorted(counts.values(), key=lambda x: (-x["count"], x["label"]))
        total_objects = sum(x["count"] for x in grouped)
        if grouped:
            summary = ", ".join(f"{x['count']} {x['label']}" for x in grouped)
        else:
            summary = "Screenshot Manual" if manual else "Tanpa objek"

        created_at = datetime.now().isoformat(timespec="seconds")
        labels_json = json.dumps(grouped, ensure_ascii=False)

        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO events (
                    created_at, wifi_ssid, source, labels_json,
                    total_objects, summary, snapshot_filename, manual, camera_id, camera_name
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at,
                    wifi_ssid or "Unknown",
                    source,
                    labels_json,
                    total_objects,
                    summary,
                    snapshot_filename,
                    1 if manual else 0,
                    camera_id or "aw300",
                    camera_name or camera_id or "Kamera",
                ),
            )
            conn.commit()
            event_id = cursor.lastrowid

        return {
            "id": event_id,
            "created_at": created_at,
            "wifi_ssid": wifi_ssid or "Unknown",
            "source": source,
            "labels": grouped,
            "total_objects": total_objects,
            "summary": summary,
            "snapshot_url": f"/snapshots/{snapshot_filename}",
            "manual": manual,
            "camera_id": camera_id or "aw300",
            "camera_name": camera_name or camera_id or "Kamera",
        }

    def list_events(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        label: str | None = None,
        search: str | None = None,
        camera_id: str | None = None,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if label and label != "all":
            clauses.append("labels_json LIKE ?")
            params.append(f'%"label": "{label}"%')
        if camera_id and camera_id != "all":
            clauses.append("camera_id = ?")
            params.append(camera_id)
        if search:
            clauses.append("(summary LIKE ? OR wifi_ssid LIKE ? OR created_at LIKE ? OR camera_name LIKE ?)")
            term = f"%{search}%"
            params.extend([term, term, term, term])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM events {where}", params).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT id, created_at, wifi_ssid, source, labels_json,
                       total_objects, summary, snapshot_filename, manual,
                       camera_id, camera_name
                FROM events
                {where}
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()

        items = []
        for row in rows:
            items.append(
                {
                    "id": row["id"],
                    "created_at": row["created_at"],
                    "wifi_ssid": row["wifi_ssid"],
                    "source": row["source"],
                    "labels": json.loads(row["labels_json"]),
                    "total_objects": row["total_objects"],
                    "summary": row["summary"],
                    "snapshot_url": f"/snapshots/{row['snapshot_filename']}",
                    "manual": bool(row["manual"]),
                    "camera_id": row["camera_id"] or "aw300",
                    "camera_name": row["camera_name"] or "Xiaomi AW300",
                }
            )
        return {"total": total, "items": items}

    def delete_event(self, event_id: int) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT snapshot_filename FROM events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if row is None:
                return False
            conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            conn.commit()
            snap_path = self.snapshots_dir / row["snapshot_filename"]
            if snap_path.exists():
                snap_path.unlink(missing_ok=True)
            return True

    def clear_events(self) -> int:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT snapshot_filename FROM events").fetchall()
            count = len(rows)
            conn.execute("DELETE FROM events")
            conn.commit()
        for row in rows:
            snap_path = self.snapshots_dir / row["snapshot_filename"]
            if snap_path.exists():
                snap_path.unlink(missing_ok=True)
        return count

    # ------------------------------------------------------------------
    # Video Recordings
    # ------------------------------------------------------------------
    def add_recording(
        self,
        *,
        camera_id: str,
        camera_name: str,
        duration_sec: float,
        frame_count: int,
        resolution: str,
        filename: str,
        file_size: int,
        with_yolo: bool = True,
    ) -> dict[str, Any]:
        created_at = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO recordings (
                    created_at, camera_id, camera_name, duration_sec,
                    frame_count, resolution, filename, file_size, with_yolo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at,
                    camera_id,
                    camera_name,
                    round(duration_sec, 1),
                    frame_count,
                    resolution,
                    filename,
                    file_size,
                    1 if with_yolo else 0,
                ),
            )
            conn.commit()
            rec_id = cursor.lastrowid
        return {
            "id": rec_id,
            "created_at": created_at,
            "camera_id": camera_id,
            "camera_name": camera_name,
            "duration_sec": round(duration_sec, 1),
            "frame_count": frame_count,
            "resolution": resolution,
            "filename": filename,
            "video_url": f"/recordings/{filename}",
            "file_size": file_size,
            "with_yolo": with_yolo,
        }

    def list_recordings(self, *, limit: int = 50, camera_id: str | None = None) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if camera_id and camera_id != "all":
            clauses.append("camera_id = ?")
            params.append(camera_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM recordings {where}", params).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT id, created_at, camera_id, camera_name, duration_sec,
                       frame_count, resolution, filename, file_size, with_yolo
                FROM recordings
                {where}
                ORDER BY id DESC
                LIMIT ?
                """,
                [*params, limit],
            ).fetchall()

        items = [
            {
                "id": r["id"],
                "created_at": r["created_at"],
                "camera_id": r["camera_id"],
                "camera_name": r["camera_name"],
                "duration_sec": r["duration_sec"],
                "frame_count": r["frame_count"],
                "resolution": r["resolution"],
                "filename": r["filename"],
                "video_url": f"/recordings/{r['filename']}",
                "file_size": r["file_size"],
                "with_yolo": bool(r["with_yolo"]),
            }
            for r in rows
        ]
        return {"total": total, "items": items}

    def delete_recording(self, rec_id: int) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT filename FROM recordings WHERE id = ?", (rec_id,)).fetchone()
            if row is None:
                return False
            conn.execute("DELETE FROM recordings WHERE id = ?", (rec_id,))
            conn.commit()
            path = self.recordings_dir / row["filename"]
            if path.exists():
                path.unlink(missing_ok=True)
            return True

    def clear_recordings(self) -> int:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT filename FROM recordings").fetchall()
            count = len(rows)
            conn.execute("DELETE FROM recordings")
            conn.commit()
        for row in rows:
            path = self.recordings_dir / row["filename"]
            if path.exists():
                path.unlink(missing_ok=True)
        return count

    def get_stats(self) -> dict[str, int]:
        today_prefix = datetime.now().strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            today = conn.execute(
                "SELECT COUNT(*) FROM events WHERE created_at LIKE ?",
                (f"{today_prefix}%",),
            ).fetchone()[0]
            total_rec = conn.execute("SELECT COUNT(*) FROM recordings").fetchone()[0]
        return {"total_events": total, "today_events": today, "total_recordings": total_rec}

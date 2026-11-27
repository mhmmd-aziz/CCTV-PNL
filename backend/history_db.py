"""SQLite history and snapshot storage for YOLOv8n detection events."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


class HistoryDB:
    """Stores detection history metadata in SQLite and snapshots on disk."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.snapshots_dir = data_dir / "snapshots"
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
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
                    manual INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_created_at ON events(created_at DESC)"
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
            summary = "Snapshot Manual" if manual else "Tanpa objek"

        created_at = datetime.now().isoformat(timespec="seconds")
        labels_json = json.dumps(grouped, ensure_ascii=False)

        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO events (
                    created_at, wifi_ssid, source, labels_json,
                    total_objects, summary, snapshot_filename, manual
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
        }

    def list_events(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        label: str | None = None,
        search: str | None = None,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if label and label != "all":
            clauses.append("labels_json LIKE ?")
            params.append(f'%"label": "{label}"%')
        if search:
            clauses.append("(summary LIKE ? OR wifi_ssid LIKE ? OR created_at LIKE ?)")
            term = f"%{search}%"
            params.extend([term, term, term])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM events {where}", params).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT id, created_at, wifi_ssid, source, labels_json,
                       total_objects, summary, snapshot_filename, manual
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
                }
            )
        return {"total": total, "items": items}

    def delete_event(self, event_id: int) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT snapshot_filename FROM events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if not row:
                return False
            snap = self.snapshots_dir / row["snapshot_filename"]
            conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            conn.commit()
        if snap.exists():
            try:
                snap.unlink()
            except OSError:
                pass
        return True

    def clear_events(self) -> int:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT snapshot_filename FROM events").fetchall()
            deleted = conn.execute("DELETE FROM events").rowcount
            conn.commit()
        for row in rows:
            snap = self.snapshots_dir / row["snapshot_filename"]
            if snap.exists():
                try:
                    snap.unlink()
                except OSError:
                    pass
        return deleted

    def get_stats(self) -> dict[str, Any]:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._lock, self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            today_count = conn.execute(
                "SELECT COUNT(*) FROM events WHERE created_at LIKE ?",
                (f"{today}%",),
            ).fetchone()[0]
        return {"total_events": total, "today_events": today_count}

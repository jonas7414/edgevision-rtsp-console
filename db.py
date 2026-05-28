#!/usr/bin/env python3

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS detection_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    mode_id TEXT,
    class_name TEXT,
    confidence REAL,
    x INTEGER,
    y INTEGER,
    width INTEGER,
    height INTEGER,
    snapshot_path TEXT,
    raw_metadata TEXT,
    created_at TEXT NOT NULL
);
"""


def _connect(db_path):
    path = Path(db_path)
    if path.parent != Path("."):
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def init_db(db_path="events.db"):
    with _connect(db_path) as conn:
        conn.execute(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(detection_events)").fetchall()}
        if "mode_id" not in columns:
            conn.execute("ALTER TABLE detection_events ADD COLUMN mode_id TEXT")
        conn.commit()


def insert_detection_event(
    class_name,
    confidence,
    x,
    y,
    width,
    height,
    snapshot_path,
    raw_metadata,
    mode_id=None,
    db_path="events.db",
):
    timestamp = _utc_now()
    created_at = timestamp
    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO detection_events (
                timestamp,
                mode_id,
                class_name,
                confidence,
                x,
                y,
                width,
                height,
                snapshot_path,
                raw_metadata,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                timestamp,
                mode_id,
                class_name,
                confidence,
                x,
                y,
                width,
                height,
                snapshot_path,
                raw_metadata,
                created_at,
            ),
        )
        conn.commit()
        return cursor.lastrowid


def get_recent_events(limit=50, db_path="events.db"):
    limit = max(1, min(int(limit), 200))
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                timestamp,
                mode_id,
                class_name,
                confidence,
                x,
                y,
                width,
                height,
                snapshot_path,
                raw_metadata,
                created_at
            FROM detection_events
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_event_count(db_path="events.db"):
    with _connect(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS count FROM detection_events").fetchone()
    return int(row["count"])


def get_event_count_today(db_path="events.db"):
    today_prefix = datetime.now(timezone.utc).date().isoformat()
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM detection_events
            WHERE created_at >= ? AND created_at < ?
            """,
            (f"{today_prefix}T00:00:00", f"{today_prefix}T23:59:59.999999"),
        ).fetchone()
    return int(row["count"])


def get_class_summary_today(db_path="events.db"):
    today_prefix = datetime.now(timezone.utc).date().isoformat()
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT COALESCE(class_name, 'unknown') AS class_name, COUNT(*) AS count
            FROM detection_events
            WHERE created_at >= ? AND created_at < ?
            GROUP BY COALESCE(class_name, 'unknown')
            ORDER BY count DESC, class_name ASC
            """,
            (f"{today_prefix}T00:00:00", f"{today_prefix}T23:59:59.999999"),
        ).fetchall()
    return [dict(row) for row in rows]


def clear_detection_events(db_path="events.db"):
    with _connect(db_path) as conn:
        cursor = conn.execute("DELETE FROM detection_events")
        conn.commit()
        return cursor.rowcount

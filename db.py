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

SCHEMA_VERSION = 1

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_detection_events_created_at ON detection_events(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_detection_events_mode_created_at ON detection_events(mode_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_detection_events_class_created_at ON detection_events(class_name, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_detection_events_snapshot_path ON detection_events(snapshot_path)",
)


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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        for statement in INDEXES:
            conn.execute(statement)
        conn.execute(
            """
            INSERT INTO schema_metadata (key, value)
            VALUES ('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (str(SCHEMA_VERSION),),
        )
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


def _event_filter_sql(filters=None):
    filters = filters or {}
    clauses = []
    params = []
    mode_id = (filters.get("mode_id") or "").strip()
    class_name = (filters.get("class_name") or "").strip()
    created_from = (filters.get("created_from") or "").strip()
    created_to = (filters.get("created_to") or "").strip()
    has_snapshot = filters.get("has_snapshot")

    if mode_id:
        clauses.append("mode_id = ?")
        params.append(mode_id)
    if class_name:
        clauses.append("LOWER(COALESCE(class_name, '')) LIKE ?")
        params.append(f"%{class_name.lower()}%")
    if created_from:
        if len(created_from) == 10:
            created_from = f"{created_from}T00:00:00"
        clauses.append("created_at >= ?")
        params.append(created_from)
    if created_to:
        if len(created_to) == 10:
            created_to = f"{created_to}T23:59:59.999999"
        clauses.append("created_at <= ?")
        params.append(created_to)
    if has_snapshot is True:
        clauses.append("snapshot_path IS NOT NULL AND snapshot_path != ''")
    elif has_snapshot is False:
        clauses.append("(snapshot_path IS NULL OR snapshot_path = '')")

    where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
    return where_sql, params


def query_detection_events(limit=50, offset=0, filters=None, db_path="events.db"):
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    where_sql, params = _event_filter_sql(filters)
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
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
            {where_sql}
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        ).fetchall()
        count_row = conn.execute(
            f"SELECT COUNT(*) AS count FROM detection_events {where_sql}",
            params,
        ).fetchone()
    return {"events": [dict(row) for row in rows], "total": int(count_row["count"])}


def get_event_management_summary(db_path="events.db"):
    with _connect(db_path) as conn:
        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN snapshot_path IS NOT NULL AND snapshot_path != '' THEN 1 ELSE 0 END) AS with_snapshots,
                MIN(created_at) AS first_event,
                MAX(created_at) AS last_event
            FROM detection_events
            """
        ).fetchone()
        mode_rows = conn.execute(
            """
            SELECT COALESCE(mode_id, 'unknown') AS mode_id, COUNT(*) AS count
            FROM detection_events
            GROUP BY COALESCE(mode_id, 'unknown')
            ORDER BY count DESC, mode_id ASC
            """
        ).fetchall()
        class_rows = conn.execute(
            """
            SELECT COALESCE(class_name, 'unknown') AS class_name, COUNT(*) AS count
            FROM detection_events
            GROUP BY COALESCE(class_name, 'unknown')
            ORDER BY count DESC, class_name ASC
            LIMIT 20
            """
        ).fetchall()
    return {
        "total": int(totals["total"] or 0),
        "with_snapshots": int(totals["with_snapshots"] or 0),
        "first_event": totals["first_event"],
        "last_event": totals["last_event"],
        "modes": [dict(row) for row in mode_rows],
        "classes": [dict(row) for row in class_rows],
    }


def delete_detection_events_by_ids(ids, db_path="events.db"):
    event_ids = sorted({int(value) for value in ids if str(value).strip()})
    if not event_ids:
        return []
    placeholders = ",".join("?" for _ in event_ids)
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT id, snapshot_path
            FROM detection_events
            WHERE id IN ({placeholders})
            """,
            event_ids,
        ).fetchall()
        conn.execute(f"DELETE FROM detection_events WHERE id IN ({placeholders})", event_ids)
        conn.commit()
    return [dict(row) for row in rows]


def delete_detection_events_older_than(cutoff_created_at, db_path="events.db"):
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, snapshot_path
            FROM detection_events
            WHERE created_at < ?
            """,
            (cutoff_created_at,),
        ).fetchall()
        conn.execute("DELETE FROM detection_events WHERE created_at < ?", (cutoff_created_at,))
        conn.commit()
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

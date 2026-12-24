"""Local memory + file register (SQLite, stdlib only).

This mirrors the planned Google Sheets (structured memory) and Google Drive
(files/media) split, so the assistant works before those are connected and
can sync to them later. Temporary files carry an expiry and are cleaned up;
permanent files stay.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

DB_PATH = Path(__file__).parent / "data" / "assistant.db"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'file',
            location TEXT NOT NULL DEFAULT '',
            retention TEXT NOT NULL CHECK (retention IN ('temp', 'permanent')),
            expires_at TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS quota_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            task_type TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    return conn


def remember(text: str, conn: sqlite3.Connection | None = None) -> int:
    conn = conn or connect()
    cur = conn.execute(
        "INSERT INTO memory (text, created_at) VALUES (?, ?)",
        (text.strip(), _now().isoformat()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_memory(conn: sqlite3.Connection | None = None) -> list[dict]:
    conn = conn or connect()
    rows = conn.execute("SELECT * FROM memory ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def add_task(title: str, conn: sqlite3.Connection | None = None) -> int:
    conn = conn or connect()
    cur = conn.execute(
        "INSERT INTO tasks (title, created_at) VALUES (?, ?)",
        (title.strip(), _now().isoformat()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_tasks(conn: sqlite3.Connection | None = None) -> list[dict]:
    conn = conn or connect()
    rows = conn.execute("SELECT * FROM tasks ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def register_file(
    name: str,
    kind: str = "file",
    location: str = "",
    retention: str = "temp",
    temp_days: int = 7,
    conn: sqlite3.Connection | None = None,
) -> int:
    if retention not in ("temp", "permanent"):
        raise ValueError("retention must be 'temp' or 'permanent'")
    expires = (_now() + timedelta(days=temp_days)).isoformat() if retention == "temp" else None
    conn = conn or connect()
    cur = conn.execute(
        "INSERT INTO files (name, kind, location, retention, expires_at, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (name.strip(), kind, location, retention, expires, _now().isoformat()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_files(conn: sqlite3.Connection | None = None) -> list[dict]:
    conn = conn or connect()
    rows = conn.execute("SELECT * FROM files ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def cleanup_expired(conn: sqlite3.Connection | None = None) -> int:
    """Delete expired temporary file records. Returns how many were removed."""
    conn = conn or connect()
    cur = conn.execute(
        "DELETE FROM files WHERE retention = 'temp' AND expires_at IS NOT NULL"
        " AND expires_at < ?",
        (_now().isoformat(),),
    )
    conn.commit()
    return cur.rowcount


def log_quota(provider: str, task_type: str, conn: sqlite3.Connection | None = None) -> None:
    conn = conn or connect()
    conn.execute(
        "INSERT INTO quota_log (provider, task_type, created_at) VALUES (?, ?, ?)",
        (provider, task_type, _now().isoformat()),
    )
    conn.commit()


def quota_today(conn: sqlite3.Connection | None = None) -> dict[str, int]:
    conn = conn or connect()
    start = _now().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    rows = conn.execute(
        "SELECT provider, COUNT(*) AS n FROM quota_log WHERE created_at >= ?"
        " GROUP BY provider",
        (start,),
    ).fetchall()
    return {r["provider"]: r["n"] for r in rows}

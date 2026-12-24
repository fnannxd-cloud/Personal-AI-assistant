"""Browser-employee task queue.

The assistant works like an employee at a browser, but transparently:
the owner logs in himself, approves sensitive actions, and every step is
logged. This module never stores passwords or secrets — only an account
*label* (e.g. "حساب الشغل") so the owner knows which account a task uses.
"""
from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from urllib.parse import urlparse

import storage

STATUSES = (
    "waiting_approval",  # بانتظار الموافقة
    "ready",             # جاهزة للتنفيذ
    "running",           # قيد التنفيذ
    "paused_login",      # متوقفة عند تسجيل الدخول / التحقق
    "done",              # تمت
    "cancelled",         # ملغاة
)

TRANSITIONS: dict[str, tuple[str, ...]] = {
    "waiting_approval": ("ready", "cancelled"),
    "ready": ("running", "paused_login", "cancelled"),
    "running": ("paused_login", "done", "cancelled"),
    "paused_login": ("running", "cancelled"),
    "done": (),
    "cancelled": (),
}

SAFETY_CHECKLIST = (
    "صاحب الحساب يسجّل الدخول بنفسه بشكل آمن، والباسورد لا يُحفظ هنا أبدًا.",
    "التوقف عند CAPTCHA أو كود التحقق وطلب تدخّل صاحب الحساب.",
    "موافقة صريحة قبل الإرسال أو النشر أو الدفع أو الحذف.",
    "احترام قواعد الموقع: لا انتحال صفة إنسان، لا حسابات وهمية أو متعددة لتجاوز الحدود.",
    "لا أتمتة لواجهات شات الذكاء الاصطناعي الاستهلاكية لحصد كوتا مجانية.",
    "تسجيل كل خطوة في سجل المهمة للمراجعة.",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(conn: sqlite3.Connection | None) -> sqlite3.Connection:
    conn = conn or storage.connect()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS browser_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            site TEXT NOT NULL,
            url TEXT NOT NULL,
            goal TEXT NOT NULL,
            account_label TEXT NOT NULL DEFAULT '',
            approval_required INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS browser_task_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES browser_tasks(id),
            note TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    return conn


def create_task(
    site: str,
    url: str,
    goal: str,
    account_label: str = "",
    approval_required: bool = True,
    conn: sqlite3.Connection | None = None,
) -> int:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("url must be a valid http(s) address")
    if not site.strip() or not goal.strip():
        raise ValueError("site and goal are required")
    conn = _connect(conn)
    status = "waiting_approval" if approval_required else "ready"
    cur = conn.execute(
        "INSERT INTO browser_tasks"
        " (site, url, goal, account_label, approval_required, status, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (site.strip(), url.strip(), goal.strip(), account_label.strip(),
         int(approval_required), status, _now(), _now()),
    )
    task_id = int(cur.lastrowid)
    conn.execute(
        "INSERT INTO browser_task_log (task_id, note, created_at) VALUES (?, ?, ?)",
        (task_id, f"اتعملت المهمة بحالة {status}.", _now()),
    )
    conn.commit()
    return task_id


def get_task(task_id: int, conn: sqlite3.Connection | None = None) -> dict | None:
    conn = _connect(conn)
    row = conn.execute("SELECT * FROM browser_tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        return None
    task = dict(row)
    task["approval_required"] = bool(task["approval_required"])
    logs = conn.execute(
        "SELECT note, created_at FROM browser_task_log WHERE task_id = ? ORDER BY id",
        (task_id,),
    ).fetchall()
    task["log"] = [dict(entry) for entry in logs]
    task["safety_checklist"] = list(SAFETY_CHECKLIST)
    return task


def list_tasks(conn: sqlite3.Connection | None = None) -> list[dict]:
    conn = _connect(conn)
    rows = conn.execute("SELECT id FROM browser_tasks ORDER BY id DESC").fetchall()
    return [get_task(row["id"], conn) for row in rows]


def set_status(task_id: int, status: str, conn: sqlite3.Connection | None = None) -> dict:
    if status not in STATUSES:
        raise ValueError(f"unknown status: {status}")
    conn = _connect(conn)
    task = get_task(task_id, conn)
    if task is None:
        raise ValueError(f"no browser task with id {task_id}")
    if status not in TRANSITIONS[task["status"]]:
        raise ValueError(f"cannot move from {task['status']} to {status}")
    conn.execute(
        "UPDATE browser_tasks SET status = ?, updated_at = ? WHERE id = ?",
        (status, _now(), task_id),
    )
    conn.execute(
        "INSERT INTO browser_task_log (task_id, note, created_at) VALUES (?, ?, ?)",
        (task_id, f"الحالة بقت {status}.", _now()),
    )
    conn.commit()
    return get_task(task_id, conn)


def approve(task_id: int, conn: sqlite3.Connection | None = None) -> dict:
    return set_status(task_id, "ready", conn)


def add_log(task_id: int, note: str, conn: sqlite3.Connection | None = None) -> dict:
    conn = _connect(conn)
    if get_task(task_id, conn) is None:
        raise ValueError(f"no browser task with id {task_id}")
    conn.execute(
        "INSERT INTO browser_task_log (task_id, note, created_at) VALUES (?, ?, ?)",
        (task_id, note.strip(), _now()),
    )
    conn.execute(
        "UPDATE browser_tasks SET updated_at = ? WHERE id = ?", (_now(), task_id)
    )
    conn.commit()
    return get_task(task_id, conn)

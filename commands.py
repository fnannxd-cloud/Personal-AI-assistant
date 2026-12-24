"""Chat command interpreter: everything is controlled from one chat.

The user writes naturally in Arabic; this layer figures out the action
(connect/disconnect an API, remember, create a browser task, stop a task,
show status, analyze a file, or route a normal request) and does it in the
background, replying with what happened. Secrets are never accepted in chat:
connecting an API starts a secure-entry flow and only records the status.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone

import browser_tasks
import files as file_analyzer
import providers
import storage
from router import route

PROVIDER_ALIASES = {
    "openai": ("openai", "gpt", "chatgpt", "جي بي تي", "جبتى", "جبتي"),
    "gemini": ("gemini", "جيمناي", "جيميناي", "ai studio", "ايه اي ستوديو"),
    "groq": ("groq", "جروك"),
    "openrouter": ("openrouter", "اوبن راوتر", "أوبن راوتر"),
    "google_drive": ("drive", "درايف", "جوجل درايف"),
    "google_sheets": ("sheets", "شيت", "جوجل شيت"),
    "gmail": ("gmail", "جيميل"),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(conn: sqlite3.Connection | None) -> sqlite3.Connection:
    conn = conn or storage.connect()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS provider_status ("
        " provider TEXT PRIMARY KEY, status TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    return conn


def set_provider_status(provider: str, status: str,
                        conn: sqlite3.Connection | None = None) -> None:
    conn = _connect(conn)
    conn.execute(
        "INSERT INTO provider_status (provider, status, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT(provider) DO UPDATE SET status = excluded.status,"
        " updated_at = excluded.updated_at",
        (provider, status, _now()),
    )
    conn.commit()


def provider_statuses(conn: sqlite3.Connection | None = None) -> dict[str, str]:
    conn = _connect(conn)
    rows = conn.execute("SELECT provider, status FROM provider_status").fetchall()
    return {row["provider"]: row["status"] for row in rows}


def _find_provider(text: str) -> str | None:
    lowered = text.lower()
    for provider, aliases in PROVIDER_ALIASES.items():
        if any(alias in lowered for alias in aliases):
            return provider
    match = re.search(r"(?:api|ربط|اربط|وصل)\s+(?:لـ?|ل)?\s*([\w\-]+)", lowered)
    return match.group(1) if match else None


def execute_chat(text: str, conn: sqlite3.Connection | None = None) -> dict:
    """Run one chat message. Returns {action, reply, data}."""
    conn = _connect(conn)
    message = text.strip()
    lowered = message.lower()

    # Connect / disconnect an API or service — from chat, key via secure entry.
    if any(w in lowered for w in ("اربط", "وصل", "connect")) and (
        "api" in lowered or _find_provider(message)
    ):
        provider = _find_provider(message) or "خدمة غير محددة"
        set_provider_status(provider, "pending_secure", conn)
        return {
            "action": "connect_api",
            "data": {"provider": provider, "status": "pending_secure"},
            "reply": (
                f"تمام، بدأت ربط {provider}. الخطوة الجاية إدخال المفتاح في "
                "شاشة آمنة مخصوصة — متكتبش المفتاح هنا في الشات أبدًا. "
                "أول ما يتحفظ هناك هرجع أقولك إنه اشتغل."
            ),
        }
    if any(w in lowered for w in ("افصل", "فك الربط", "disconnect")):
        provider = _find_provider(message) or "الخدمة"
        set_provider_status(provider, "disconnected", conn)
        return {
            "action": "disconnect_api",
            "data": {"provider": provider, "status": "disconnected"},
            "reply": f"تمام، فصلت {provider}. تقدر تقولي «اربط {provider}» في أي وقت ونرجّعه.",
        }

    # Memory.
    memory_match = re.search(r"(?:افتكر|احفظ|خليك فاكر)(?:\s+إن|\s+ان)?\s+(.+)", message)
    if memory_match:
        storage.remember(memory_match.group(1), conn)
        return {"action": "remember", "data": {"text": memory_match.group(1)},
                "reply": "حفظتها في ذاكرتي."}

    # Browser task.
    url_match = re.search(r"https?://\S+", message)
    if url_match and any(w in lowered for w in ("متصفح", "موقع", "افتح", "ادخل", "دوّر", "دور")):
        task_id = browser_tasks.create_task(
            site=url_match.group(0).split("/")[2],
            url=url_match.group(0),
            goal=message,
            conn=conn,
        )
        return {
            "action": "browser_task",
            "data": {"task_id": task_id, "status": "waiting_approval"},
            "reply": (
                f"عملت مهمة متصفح رقم {task_id} وهي بانتظار موافقتك. "
                "قولي «شغّل مهمة المتصفح» وأبدأ، وهقف عند تسجيل الدخول أو التحقق عشان تكمّل بنفسك."
            ),
        }

    # Start / stop tasks.
    if any(w in lowered for w in ("شغّل", "شغل", "ابدأ", "ابدا")) and "متصفح" in lowered:
        pending = [t for t in browser_tasks.list_tasks(conn)
                   if t["status"] == "waiting_approval"]
        if not pending:
            return {"action": "start_browser_task", "data": {},
                    "reply": "مفيش مهمة متصفح مستنية موافقة دلوقتي."}
        task = browser_tasks.approve(pending[0]["id"], conn)
        return {"action": "start_browser_task", "data": {"task_id": task["id"]},
                "reply": f"اعتمدت مهمة المتصفح رقم {task['id']} وبقت جاهزة للتنفيذ."}
    if any(w in lowered for w in ("وقف", "الغي", "إلغاء", "cancel")):
        active = [t for t in browser_tasks.list_tasks(conn)
                  if t["status"] in ("waiting_approval", "ready", "running", "paused_login")]
        if not active:
            return {"action": "cancel_task", "data": {},
                    "reply": "مفيش مهام شغالة أوقفها."}
        task = browser_tasks.set_status(active[0]["id"], "cancelled", conn)
        return {"action": "cancel_task", "data": {"task_id": task["id"]},
                "reply": f"وقفت المهمة رقم {task['id']}."}

    # Analyze a file by path (the chat UI passes attachments the same way).
    file_match = re.search(r"(?:حلل|اقرا|اقرأ|افتح)\s+(?:الملف\s+)?(\S+\.\w+)", message)
    if file_match:
        analysis = file_analyzer.analyze_file(file_match.group(1))
        return {"action": "analyze_file", "data": analysis,
                "reply": f"{analysis['summary']}\n\n{analysis['text_preview']}"}

    # Status.
    if any(w in lowered for w in ("الحالة", "اعرض", "ايه اللي مربوط", "إيه اللي مربوط")):
        data = {
            "providers": provider_statuses(conn),
            "memory_count": len(storage.list_memory(conn)),
            "tasks": len(storage.list_tasks(conn)),
            "browser_tasks": len(browser_tasks.list_tasks(conn)),
            "files": len(storage.list_files(conn)),
        }
        return {"action": "status", "data": data,
                "reply": f"الحالة دلوقتي: {data}"}

    # Ordinary request: search the free catalogs, ask the best anonymous
    # provider, and bring the real answer back. No connection step needed.
    decision = route(message)
    errors: list[str] = []
    for provider_key in decision.fallback_chain:
        try:
            answer = providers.call_provider(
                provider_key, decision.optimized_prompt, decision.task_type
            )
        except Exception as exc:  # quota, timeout, or not connected: fall back
            errors.append(f"{provider_key}: {exc}")
            continue
        storage.log_quota(provider_key, decision.task_type, conn)
        return {
            "action": "route_request",
            "data": {
                "task_type": decision.task_type,
                "provider": provider_key,
                "fallback_chain": decision.fallback_chain,
                "optimized_prompt": decision.optimized_prompt,
            },
            "reply": answer,
        }
    return {
        "action": "route_request",
        "data": {
            "task_type": decision.task_type,
            "provider": decision.provider,
            "fallback_chain": decision.fallback_chain,
            "optimized_prompt": decision.optimized_prompt,
            "errors": errors,
        },
        "reply": (
            "لسه مفيش مزوّد رسمي مربوط، والمزودين المجانيين من غير مفتاح "
            "موقوفين عشان الخصوصية. اربط مزوّد رسمي بشروط واضحة وأنا أنفّذ."
        ),
    }

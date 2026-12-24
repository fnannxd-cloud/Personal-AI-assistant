"""Browser employee: does website tasks on Eslam's behalf, transparently.

Design, per Eslam's vision of a human-like assistant that works for him:
- A real, visible browser with a persistent profile. Eslam logs in himself
  once; passwords are never stored or typed by the agent.
- Tasks are step plans (open, click, fill, extract, screenshot) executed in
  the background and logged step by step.
- It pauses for Eslam at login, CAPTCHA, or verification. It never solves
  CAPTCHAs, impersonates a human, or evades bot detection.
- Sending, posting, paying, or deleting requires his explicit approval.
- Consumer AI chat sites (ChatGPT, Gemini, AI Studio) and personal
  WhatsApp Web are blocked for automation: AI models are used through
  official APIs, and WhatsApp stays in Eslam's own hands.

Requires Playwright for live runs:  pip install playwright
                                    playwright install chromium
Planning/validation works with the standard library only.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

BLOCKED_HOSTS = {
    "chatgpt.com",
    "chat.openai.com",
    "gemini.google.com",
    "aistudio.google.com",
    "web.whatsapp.com",
}
APPROVAL_ACTIONS = {"submit", "send", "post", "pay", "delete", "publish"}
KNOWN_ACTIONS = {
    "goto", "click_text", "fill_label", "type", "extract_text",
    "screenshot", "wait_user", "scroll",
} | APPROVAL_ACTIONS
CAPTCHA_HINTS = ("captcha", "verify you are human", "are you a robot",
                 "تحقق أنك إنسان", "لست روبوت")
LOGIN_HINTS = ("sign in", "log in", "تسجيل الدخول", "two-factor",
               "verification code", "رمز التحقق")


class BlockedSite(ValueError):
    pass


class ApprovalRequired(RuntimeError):
    pass


@dataclass
class Step:
    action: str
    target: str = ""
    value: str = ""

    def validate(self) -> None:
        if self.action not in KNOWN_ACTIONS:
            raise ValueError(f"خطوة غير معروفة: {self.action}")
        if self.action == "goto":
            host = urlparse(self.target).hostname or ""
            if host in BLOCKED_HOSTS or any(
                host.endswith("." + blocked) for blocked in BLOCKED_HOSTS
            ):
                raise BlockedSite(
                    f"الموقع {host} ممنوع أتمتته. نماذج الذكاء تُستخدم "
                    "بالربط الرسمي، وواتساب الشخصي يفضل في إيد حضرتك."
                )


@dataclass
class BrowserTask:
    goal: str
    steps: list[Step]
    approved_actions: set[str] = field(default_factory=set)
    log: list[str] = field(default_factory=list)

    def validate(self) -> None:
        if not self.steps:
            raise ValueError("المهمة من غير خطوات")
        for step in self.steps:
            step.validate()
            if step.action in APPROVAL_ACTIONS and step.action not in self.approved_actions:
                raise ApprovalRequired(
                    f"خطوة «{step.action}» محتاجة موافقة صريحة من حضرتك قبل التنفيذ"
                )

    @classmethod
    def from_json(cls, path: str | Path) -> "BrowserTask":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            goal=data["goal"],
            steps=[Step(**step) for step in data["steps"]],
            approved_actions=set(data.get("approved_actions", [])),
        )


def page_needs_user(page_text: str) -> str | None:
    """Return why the agent must pause for Eslam, or None to continue."""
    lowered = page_text.lower()
    if any(hint in lowered for hint in CAPTCHA_HINTS):
        return "captcha"
    if any(hint in lowered for hint in LOGIN_HINTS):
        return "login"
    return None


def run_task(task: BrowserTask, profile_dir: str | Path,
             headless: bool = False) -> list[str]:
    """Execute a validated plan in a visible persistent browser."""
    task.validate()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "شغّل: pip install playwright && playwright install chromium"
        ) from exc

    profile = Path(profile_dir)
    profile.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile), headless=headless
        )
        page = context.pages[0] if context.pages else context.new_page()
        for step in task.steps:
            if step.action == "goto":
                page.goto(step.target, wait_until="domcontentloaded")
                task.log.append(f"فتحت {step.target}")
                reason = page_needs_user(page.inner_text("body")[:4000])
                if reason:
                    task.log.append(f"وقفت عند {reason} عشان حضرتك تكمّل بنفسك")
                    input("كمّل تسجيل الدخول/التحقق واضغط Enter للمتابعة…")
            elif step.action == "click_text":
                page.get_by_text(step.target, exact=False).first.click()
                task.log.append(f"ضغطت: {step.target}")
            elif step.action == "fill_label":
                page.get_by_label(step.target, exact=False).first.fill(step.value)
                task.log.append(f"ملأت خانة: {step.target}")
            elif step.action == "type":
                page.keyboard.type(step.value)
                task.log.append("كتبت النص المطلوب")
            elif step.action == "extract_text":
                text = page.inner_text("body")
                task.log.append(f"استخرجت {len(text)} حرف من الصفحة")
                Path(step.target or "extracted.txt").write_text(
                    text, encoding="utf-8")
            elif step.action == "screenshot":
                page.screenshot(path=step.target or "screenshot.png")
                task.log.append(f"حفظت لقطة: {step.target}")
            elif step.action == "scroll":
                page.mouse.wheel(0, int(step.value or 800))
                task.log.append("نزلت في الصفحة")
            elif step.action == "wait_user":
                input(step.target or "اضغط Enter للمتابعة…")
                task.log.append("حضرتك كمّلت الخطوة اليدوية")
            elif step.action in APPROVAL_ACTIONS:
                # Approval was checked in validate(); click the named control.
                page.get_by_role("button", name=step.target, exact=False).first.click()
                task.log.append(f"نفّذت بموافقة حضرتك: {step.action} ({step.target})")
        context.close()
    return task.log

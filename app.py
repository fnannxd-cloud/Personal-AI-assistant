#!/usr/bin/env python3
"""CLI for the first version of Eslam's lightweight assistant.

Examples:
    python3 app.py "اكتب كود بايثون يجمع أرقام"
    python3 app.py --remember "أفضل الرد بالعربي"
    python3 app.py --add-file "صورة المنتج" --kind image --retention temp
    python3 app.py --status
    python3 app.py --live "اشرح لي الذكاء الاصطناعي ببساطة"
"""
from __future__ import annotations

import argparse
import json
import sys

import browser_tasks
import commands
import files as file_analyzer
import providers
import storage
from router import route


def main() -> int:
    parser = argparse.ArgumentParser(description="مساعد إسلام الخفيف — النسخة الأولى")
    parser.add_argument("request", nargs="*", help="طلبك للمساعد")
    parser.add_argument("--live", action="store_true",
                        help="نفّذ فعليًا على أول مزوّد موصّل بمفتاح رسمي")
    parser.add_argument("--remember", metavar="TEXT", help="احفظ معلومة في الذاكرة")
    parser.add_argument("--add-task", metavar="TITLE", help="أضف مهمة")
    parser.add_argument("--add-file", metavar="NAME", help="سجّل ملفًا في الخزنة")
    parser.add_argument("--kind", default="file", help="نوع الملف: image/video/audio/file")
    parser.add_argument("--location", default="", help="رابط أو مكان الملف (Drive لاحقًا)")
    parser.add_argument("--retention", choices=["temp", "permanent"], default="temp",
                        help="temp = مؤقت ويتمسح، permanent = دائم")
    parser.add_argument("--temp-days", type=int, default=7)
    parser.add_argument("--cleanup", action="store_true", help="امسح المؤقت المنتهي")
    parser.add_argument("--status", action="store_true", help="حالة المزوّدين والذاكرة والكوتا")
    parser.add_argument("--browser-task", metavar="GOAL", help="أنشئ مهمة متصفح (موظف)")
    parser.add_argument("--site", default="", help="اسم الموقع لمهمة المتصفح")
    parser.add_argument("--url", default="", help="رابط الموقع لمهمة المتصفح")
    parser.add_argument("--account", default="",
                        help="اسم/وصف الحساب فقط، ممنوع الباسورد")
    parser.add_argument("--no-approval", action="store_true",
                        help="مهمة متصفح من غير انتظار موافقة")
    parser.add_argument("--browser-list", action="store_true", help="اعرض مهام المتصفح")
    parser.add_argument("--browser-approve", type=int, metavar="ID",
                        help="وافق على مهمة متصفح")
    parser.add_argument("--browser-set-status", nargs=2, metavar=("ID", "STATUS"),
                        help="غيّر حالة مهمة متصفح")
    parser.add_argument("--browser-log", nargs=2, metavar=("ID", "NOTE"),
                        help="أضف خطوة لسجل مهمة متصفح")
    parser.add_argument("--chat", metavar="TEXT",
                        help="اكتب أمر بالعربي زي الشات بالظبط")
    parser.add_argument("--analyze-file", metavar="PATH", help="حلّل ملف وافصصه")
    args = parser.parse_args()

    if args.chat:
        result = commands.execute_chat(args.chat)
        print(result["reply"])
        print(json.dumps(result["data"], ensure_ascii=False, indent=2))
        return 0
    if args.analyze_file:
        print(json.dumps(file_analyzer.analyze_file(args.analyze_file),
                         ensure_ascii=False, indent=2))
        return 0
    if args.browser_task:
        task_id = browser_tasks.create_task(
            args.site, args.url, args.browser_task, args.account,
            approval_required=not args.no_approval,
        )
        print(json.dumps(browser_tasks.get_task(task_id), ensure_ascii=False, indent=2))
        return 0
    if args.browser_list:
        print(json.dumps(browser_tasks.list_tasks(), ensure_ascii=False, indent=2))
        return 0
    if args.browser_approve:
        print(json.dumps(browser_tasks.approve(args.browser_approve),
                         ensure_ascii=False, indent=2))
        return 0
    if args.browser_set_status:
        task_id, status = args.browser_set_status
        print(json.dumps(browser_tasks.set_status(int(task_id), status),
                         ensure_ascii=False, indent=2))
        return 0
    if args.browser_log:
        task_id, note = args.browser_log
        print(json.dumps(browser_tasks.add_log(int(task_id), note),
                         ensure_ascii=False, indent=2))
        return 0

    if args.remember:
        storage.remember(args.remember)
        print("اتحفظت في الذاكرة.")
        return 0
    if args.add_task:
        storage.add_task(args.add_task)
        print("اتضافت المهمة.")
        return 0
    if args.add_file:
        storage.register_file(args.add_file, args.kind, args.location,
                              args.retention, args.temp_days)
        label = "مؤقت" if args.retention == "temp" else "دائم"
        print(f"اتسجّل الملف كـ{label}.")
        return 0
    if args.cleanup:
        print(f"اتمسح {storage.cleanup_expired()} ملف مؤقت منتهي.")
        return 0
    if args.status:
        print(json.dumps({
            "providers_connected": providers.connected_providers(),
            "memory_count": len(storage.list_memory()),
            "tasks": storage.list_tasks(),
            "files": storage.list_files(),
            "quota_used_today": storage.quota_today(),
        }, ensure_ascii=False, indent=2))
        return 0

    request = " ".join(args.request).strip()
    if not request:
        parser.print_help()
        return 2

    decision = route(request)
    print(f"نوع المهمة: {decision.task_type}")
    print(f"المزوّد المختار: {decision.provider_name}")
    print(f"البدائل: {' ← '.join(decision.fallback_chain)}")
    print(f"السبب: {decision.reason}")
    print(f"\nالبرومبت المحسّن:\n{decision.optimized_prompt}")

    if not args.live:
        print("\n(وضع تجريبي: لسه مفيش مفاتيح موصّلة. استخدم --live بعد الربط.)")
        return 0

    last_error: Exception | None = None
    for provider_key in decision.fallback_chain:
        try:
            answer = providers.call_provider(provider_key, decision.optimized_prompt)
        except (providers.ProviderNotConnected, providers.QuotaExhausted) as exc:
            last_error = exc
            continue
        storage.log_quota(provider_key, decision.task_type)
        print(f"\nالرد من {provider_key}:\n{answer}")
        return 0
    print(f"\nمفيش مزوّد متاح دلوقتي: {last_error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

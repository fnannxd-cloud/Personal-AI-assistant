"""Lightweight task router for Eslam's personal assistant.

Stdlib only. The router itself is deliberately small: it classifies a request,
chooses an official free-tier provider, builds a better prompt, and returns a
fallback chain. Intelligence comes from the external model, not from this code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re


@dataclass
class Provider:
    key: str
    name: str
    best_for: tuple[str, ...]
    env_key: str
    note: str


PROVIDERS: dict[str, Provider] = {
    # Intended anonymous free access: no account, no key, no connection step.
    # The assistant discovers models from their public catalogs, asks, and
    # brings the answer back. Rate limits are respected; on 429 it falls
    # back to the next legitimate provider.
    "kilo": Provider(
        key="kilo",
        name="Kilo AI Gateway (مجاني من غير مفتاح)",
        best_for=("coding", "research", "writing", "translation", "general"),
        env_key="",
        note="Anonymous free models, per-IP hourly limit. Prompts may be logged upstream; no sensitive data.",
    ),
    "ovh": Provider(
        key="ovh",
        name="OVHcloud AI Endpoints (مجاني من غير مفتاح)",
        best_for=("coding", "research", "general", "translation"),
        env_key="",
        note="Anonymous access, 2 requests/minute per IP per model.",
    ),
    "openai": Provider(
        key="openai",
        name="GPT (OpenAI API الرسمي)",
        best_for=("coding", "research", "writing", "general", "file"),
        env_key="OPENAI_API_KEY",
        note="Official API. Data not used for training by default. Paid/billing required; ChatGPT subscription is separate.",
    ),
    "gemini": Provider(
        key="gemini",
        name="Gemini (Google AI Studio API)",
        best_for=("research", "media", "file", "general", "writing"),
        env_key="GEMINI_API_KEY",
        note="Free tier, no card. Do not send sensitive data on the free tier.",
    ),
    "groq": Provider(
        key="groq",
        name="Groq (open models)",
        best_for=("coding", "general", "translation", "writing"),
        env_key="GROQ_API_KEY",
        note="Very fast free tier with daily limits.",
    ),
    "openrouter": Provider(
        key="openrouter",
        name="OpenRouter (:free models)",
        best_for=("coding", "research", "general", "translation"),
        env_key="OPENROUTER_API_KEY",
        note="Free model variants with a small daily request cap.",
    ),
}

# Ordered fallback chains per task type. Respect each provider's quota:
# when one is exhausted, move to the next legitimate provider or wait.
ROUTES: dict[str, list[str]] = {
    # Privacy first: anonymous free providers (kilo/ovh) are excluded
    # because prompts may be logged upstream. Only official providers
    # Eslam connects himself are used.
    "research": ["gemini", "openai", "openrouter", "groq"],
    "coding": ["openai", "groq", "gemini", "openrouter"],
    "writing": ["openai", "gemini", "groq", "openrouter"],
    "translation": ["groq", "gemini", "openrouter"],
    "media": ["gemini", "openrouter"],
    "file": ["gemini", "openrouter", "groq"],
    "general": ["openai", "gemini", "groq", "openrouter"],
}

KEYWORDS: dict[str, tuple[str, ...]] = {
    "coding": (
        "كود", "برمجة", "برنامج", "تطبيق", "خطأ", "bug", "code", "python",
        "javascript", "api", "موقع", "سكربت", "قاعدة بيانات",
    ),
    "research": (
        "ابحث", "بحث", "معلومات", "مصادر", "أخبار", "قارن", "مقارنة",
        "research", "search", "latest", "news", "compare",
    ),
    "translation": (
        "ترجم", "ترجمة", "translate", "translation", "بالإنجليزي", "بالعربي",
    ),
    "media": (
        "صورة", "صور", "فيديو", "صوت", "ريلز", "image", "video", "audio",
        "photo", "تصميم",
    ),
    "file": (
        "ملف", "مستند", "pdf", "اكسل", "شيت", "درايف", "file", "document",
        "spreadsheet", "drive", "sheets",
    ),
    "writing": (
        "اكتب", "مقال", "بوست", "منشور", "رسالة", "إيميل", "ايميل", "خطاب",
        "write", "post", "email", "article", "caption",
    ),
}

PROMPT_TEMPLATES: dict[str, str] = {
    "research": (
        "ابحث وقارن من مصادر موثوقة، واذكر المصادر والتواريخ، وفرّق بين "
        "الحقيقة المؤكدة والاحتمال. الطلب: {request}"
    ),
    "coding": (
        "تصرّف كمهندس برمجيات. اديني حل عملي بكود كامل قابل للتشغيل، "
        "مع شرح قصير وطريقة اختبار. الطلب: {request}"
    ),
    "writing": (
        "اكتب بالعربية البسيطة القريبة من اللهجة المصرية، بشكل واضح وجاهز "
        "للاستخدام مباشرة. الطلب: {request}"
    ),
    "translation": (
        "ترجم بدقة مع الحفاظ على المعنى والنبرة، واديني الترجمة فقط إلا لو "
        "فيه ملحوظة مهمة. الطلب: {request}"
    ),
    "media": (
        "حلّل الوسائط المرفقة واوصف أهم ما فيها، ثم نفّذ المطلوب خطوة "
        "بخطوة. الطلب: {request}"
    ),
    "file": (
        "اشتغل على الملف/البيانات المرفقة، لخّص المهم، واستخرج النقاط "
        "القابلة للتنفيذ. الطلب: {request}"
    ),
    "general": "جاوب بالعربية بوضوح واختصار مفيد. الطلب: {request}",
}


@dataclass
class RouteDecision:
    task_type: str
    provider: str
    provider_name: str
    fallback_chain: list[str]
    optimized_prompt: str
    reason: str
    matched_keywords: list[str] = field(default_factory=list)


def classify(request: str) -> tuple[str, list[str]]:
    text = request.lower()
    scores: dict[str, list[str]] = {}
    for task_type, words in KEYWORDS.items():
        hits = [w for w in words if w.lower() in text]
        if hits:
            scores[task_type] = hits
    if not scores:
        return "general", []
    # Most keyword hits wins; ties keep the order defined in KEYWORDS.
    best = max(scores, key=lambda k: len(scores[k]))
    return best, scores[best]


def route(request: str) -> RouteDecision:
    request = re.sub(r"\s+", " ", request).strip()
    task_type, hits = classify(request)
    chain = ROUTES[task_type]
    provider = PROVIDERS[chain[0]]
    reason = (
        f"نوع المهمة: {task_type}. اخترنا {provider.name} لأنه الأنسب "
        f"لها في المستوى المجاني، وبعده بدائل لو الكوتا خلصت."
    )
    return RouteDecision(
        task_type=task_type,
        provider=provider.key,
        provider_name=provider.name,
        fallback_chain=chain,
        optimized_prompt=PROMPT_TEMPLATES[task_type].format(request=request),
        reason=reason,
        matched_keywords=hits,
    )

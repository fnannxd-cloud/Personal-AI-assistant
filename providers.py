"""Official free-tier provider adapters.

Keys come from environment variables only — never from chat, never stored in
Sheets or in this repo. A provider is only called when its key exists and the
caller explicitly asks for a live call. Quotas are respected: on a 429 the
caller falls back to the next legitimate provider or waits.
"""
from __future__ import annotations
import re

import json
import os
import urllib.error
import urllib.request

from router import PROVIDERS


class ProviderNotConnected(RuntimeError):
    pass


class QuotaExhausted(RuntimeError):
    pass


ANONYMOUS = {
    "kilo": {
        "chat_url": "https://ai-gateway.kilo.ai/api/v1/chat/completions",
        "models_url": "https://api.kilo.ai/api/gateway/models",
        "default_model": "kilo-auto/free",
    },
    "ovh": {
        "chat_url": "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions",
        "models_url": "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/models",
        "default_model": "gpt-oss-20b",
    },
}


def connected_providers() -> dict[str, bool]:
    # Anonymous providers need no connection; key providers need their key.
    # Privacy first (Eslam, 2026-12-23): anonymous free providers are
    # DISABLED because prompts may be logged upstream. They are never
    # called unless he explicitly re-enables them.
    return {
        key: bool(p.env_key) and bool(os.environ.get(p.env_key))
        for key, p in PROVIDERS.items()
    }


def discover_models(provider_key: str) -> list[str]:
    """Search the provider's public catalog for available models."""
    config = ANONYMOUS[provider_key]
    req = urllib.request.Request(
        config["models_url"],
        headers={"User-Agent": "eslam-assistant/0.1"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    items = data.get("data", data if isinstance(data, list) else [])
    return [item["id"] for item in items if isinstance(item, dict) and item.get("id")]


def free_models(provider_key: str, catalog: list[str]) -> list[str]:
    if provider_key == "kilo":
        return [m for m in catalog
                if m == "kilo-auto/free" or ":free" in m or m.endswith("-free")]
    return catalog


def select_model(provider_key: str, task_type: str,
                 catalog: list[str] | None = None) -> str:
    """Pick a model for the task from the discovered free catalog."""
    default = ANONYMOUS[provider_key]["default_model"]
    if not catalog:
        return default
    candidates = free_models(provider_key, catalog)
    hints = {
        "coding": ("coder", "code", "deepseek", "qwen"),
        "research": ("deepseek", "qwen", "llama", "gemma"),
        "media": ("vl", "vision", "omni", "gemma"),
        "translation": ("qwen", "llama", "gemma"),
    }.get(task_type, ())
    for hint in hints:
        for model in candidates:
            if hint in model.lower():
                return model
    return default if default in candidates or provider_key == "kilo" else (
        candidates[0] if candidates else default
    )


def _post_json(url: str, payload: dict, headers: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise QuotaExhausted("quota exhausted (429)") from exc
        raise


def call_provider(provider_key: str, prompt: str,
                  task_type: str = "general") -> str:
    provider = PROVIDERS[provider_key]

    # Anonymous intended free access: discover, ask, bring the answer back.
    # No account, no key, no Authorization header.
    if provider_key in ANONYMOUS and os.environ.get("ALLOW_ANONYMOUS_PROVIDERS") == "1":
        config = ANONYMOUS[provider_key]
        try:
            catalog = discover_models(provider_key)
        except Exception:
            catalog = []
        model = select_model(provider_key, task_type, catalog)
        data = _post_json(
            config["chat_url"],
            {"model": model,
             "messages": [{"role": "user", "content": prompt}]},
            {"User-Agent": "eslam-assistant/0.1"},
        )
        return data["choices"][0]["message"]["content"]

    api_key = os.environ.get(provider.env_key)
    if not api_key:
        raise ProviderNotConnected(
            f"{provider.name} is not connected yet (missing {provider.env_key})."
        )

    if provider_key == "openai":
        model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        data = _post_json(
            "https://api.openai.com/v1/chat/completions",
            {"model": model, "messages": [{"role": "user", "content": prompt}]},
            {"Authorization": f"Bearer {api_key}"},
        )
        return data["choices"][0]["message"]["content"]

    if provider_key == "gemini":
        override = os.environ.get("GEMINI_MODEL")
        models = [override] if override else ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite"]
        keys = [k.strip() for k in re.split(r"[,;\n]", api_key) if k.strip()]
        last = None
        for key in keys:
            for model in list(models):
                try:
                    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
                           f"{model}:generateContent")
                    data = _post_json(url, {"contents": [{"parts": [{"text": prompt}]}]},
                                      {"x-goog-api-key": key})
                    return data["candidates"][0]["content"]["parts"][0]["text"]
                except Exception as e:
                    last = e
                    m = re.search(r"models/(gemini-[\w.-]+)", str(e))
                    if m and m.group(1) not in models:
                        models.append(m.group(1))
                    if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                        break
        raise last

    if provider_key == "groq":
        model = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")
        data = _post_json(
            "https://api.groq.com/openai/v1/chat/completions",
            {"model": model, "messages": [{"role": "user", "content": prompt}]},
            {"Authorization": f"Bearer {api_key}"},
        )
        return data["choices"][0]["message"]["content"]

    if provider_key == "openrouter":
        model = os.environ.get("OPENROUTER_MODEL", "openrouter/free")
        data = _post_json(
            "https://openrouter.ai/api/v1/chat/completions",
            {"model": model, "messages": [{"role": "user", "content": prompt}]},
            {"Authorization": f"Bearer {api_key}"},
        )
        return data["choices"][0]["message"]["content"]

    raise ValueError(f"unknown provider: {provider_key}")

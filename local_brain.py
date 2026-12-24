"""Local open-source brain adapters: Ollama/llama.cpp (language) + Stable Diffusion/ComfyUI (images).
No cloud, no keys. Quality/speed depend on the user's device and chosen model."""
import json, os, urllib.request

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b-instruct-q4_K_M")
SD_URL = os.environ.get("SD_URL", "http://localhost:7860")  # AUTOMATIC1111 / Forge API

def _post(url, payload, timeout=300):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())

def local_chat(prompt, system="أنت مساعد شخصي محترف يرد بالعربية بأسلوب موحد."):
    out = _post(f"{OLLAMA_URL}/api/chat", {"model": OLLAMA_MODEL, "stream": False,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": prompt}]})
    return out["message"]["content"]

def local_image(prompt, width=1024, height=1024, steps=30):
    out = _post(f"{SD_URL}/sdapi/v1/txt2img", {"prompt": prompt + ", photorealistic, ultra detailed",
        "negative_prompt": "blurry, deformed, low quality", "width": width,
        "height": height, "steps": steps, "cfg_scale": 7})
    return out["images"][0]  # base64 PNG

def status():
    s = {}
    for name, url in [("ollama", f"{OLLAMA_URL}/api/tags"), ("stable_diffusion", f"{SD_URL}/sdapi/v1/options")]:
        try:
            urllib.request.urlopen(url, timeout=3); s[name] = "شغال"
        except Exception:
            s[name] = "مش شغال"
    return s

RECOMMENDED = {  # by RAM (GB): (language model, image model)
    8:  ("qwen2.5:3b-instruct-q4_K_M", "SD 1.5 / SDXL-Turbo مضغوط"),
    16: ("qwen2.5:7b-instruct-q4_K_M", "SDXL / Flux Schnell مضغوط"),
    32: ("qwen2.5:14b-instruct-q4_K_M", "Flux Dev مضغوط"),
}

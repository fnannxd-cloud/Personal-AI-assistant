"""جهاز الكلود المجاني — عامل الأدوات التقيلة لمساعدي الشخصي.

بيشتغل على Hugging Face Spaces (Docker مجاني) أو أي جهاز/سيرفر:
قص خلفية بجودة ISNet، تحسين صور، تفريغ صوت/فيديو (Whisper)،
مونتاج ffmpeg، تحليل فيديو عام (yt-dlp)، موظف متصفح (Playwright)،
وتعليق صوتي Piper. كل ده بعيد عن جهاز المستخدم الضعيف.

الأمان: كل الطلبات (غير /health) محتاجة توكن WORKER_SECRET
في هيدر X-Worker-Token أو Authorization: Bearer.
"""
import base64
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

SECRET = os.environ.get("WORKER_SECRET", "")
MAX_BYTES = int(os.environ.get("WORKER_MAX_MB", "200")) * 1024 * 1024
TMP = Path(tempfile.gettempdir()) / "cloud-device"
TMP.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="مساعدي الشخصي — جهاز الكلود")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://fnannxd-cloud.github.io", "http://localhost:*", "*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BLOCKED_HOSTS = ("chatgpt.com", "chat.openai.com", "gemini.google.com",
                 "aistudio.google.com", "web.whatsapp.com")


def auth(token: str | None, authorization: str | None):
    if not SECRET:
        raise HTTPException(503, "WORKER_SECRET مش متظبط على جهاز الكلود يا صاحبي")
    given = token or (authorization or "").removeprefix("Bearer ").strip()
    if given != SECRET:
        raise HTTPException(401, "توكن جهاز الكلود غلط يا صاحبي")


async def read_upload(f: UploadFile) -> bytes:
    data = await f.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "الملف كبير أوي على جهاز الكلود المجاني يا صاحبي")
    return data


def run(cmd, timeout=600):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise HTTPException(500, (p.stderr or p.stdout)[-800:])
    return p


@app.get("/health")
def health():
    return {"ok": True, "device": "cloud", "tools": [
        "bg-remove", "enhance", "transcribe", "montage",
        "video-analyze", "browser-task", "voiceover"],
        "secret_set": bool(SECRET)}


@app.get("/")
def root():
    return JSONResponse({"ok": True, "text": "🖥️ جهاز الكلود شغال يا صاحبي — الأدوات التقيلة هنا."})


# ---------------- الصور: قص خلفية ISNet + تحسين ----------------

_sessions = {}


def _alpha(img):
    """ISNet + U2Net-human ensemble matting (نفس مهارة photo_skill)."""
    import numpy as np
    from PIL import Image, ImageFilter
    from rembg import new_session, remove
    alphas = []
    for model in ("isnet-general-use", "u2net_human_seg"):
        if model not in _sessions:
            _sessions[model] = new_session(model)
        cut = remove(img, session=_sessions[model], alpha_matting=True,
                     alpha_matting_foreground_threshold=240,
                     alpha_matting_background_threshold=10,
                     alpha_matting_erode_size=8)
        alphas.append(np.array(cut.split()[3]).astype(np.float32) / 255)
    a = np.minimum(alphas[0], alphas[1])
    a = np.where(alphas[1] > 0.5, alphas[0], a)
    a_img = Image.fromarray((a * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(3))
    a = np.array(a_img).astype(np.float32) / 255
    return np.clip((a - 0.08) / 0.89, 0, 1)  # قتل أي سنتوفة على الحواف


def _enhance_pil(img):
    from PIL import ImageEnhance
    img = ImageEnhance.Color(img).enhance(1.18)
    img = ImageEnhance.Contrast(img).enhance(1.10)
    img = ImageEnhance.Brightness(img).enhance(1.04)
    return ImageEnhance.Sharpness(img).enhance(1.35)


def _studio_bg(w, h):
    import numpy as np
    y = np.linspace(0, 1, h)[:, None]
    x = np.linspace(0, 1, w)[None, :]
    top = np.array([52, 56, 66], float)
    mid = np.array([148, 150, 156], float)
    fl = np.array([208, 202, 194], float)
    bg = np.zeros((h, w, 3))
    for c in range(3):
        bg[:, :, c] = np.where(y < 0.72, top[c] + (mid[c] - top[c]) * (y / 0.72),
                               mid[c] + (fl[c] - mid[c]) * ((y - 0.72) / 0.28))
    d = np.sqrt(((x - 0.5) * 1.15) ** 2 + (y - 0.38) ** 2)
    bg += (np.clip(1 - d * 1.6, 0, 1) ** 2 * 58)[:, :, None]
    vig = 1 - 0.28 * np.clip(np.sqrt(((x - 0.5) * 1.3) ** 2 + ((y - 0.5) * 1.1) ** 2) - 0.35, 0, 1)
    return np.clip(bg * vig[:, :, None], 0, 255)


@app.post("/bg-remove")
async def bg_remove(file: UploadFile = File(...), mode: str = Form("studio"),
                    color: str = Form("#ffffff"),
                    x_worker_token: str | None = Header(None),
                    authorization: str | None = Header(None)):
    """mode: studio (استوديو احترافي) | transparent | color"""
    auth(x_worker_token, authorization)
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    img = Image.open(io.BytesIO(await read_upload(file))).convert("RGB")
    w, h = img.size
    alpha = _alpha(img)
    fg = np.array(_enhance_pil(img)).astype(float)
    if mode == "transparent":
        out = Image.fromarray(np.dstack([fg, alpha * 255]).astype(np.uint8), "RGBA")
        buf = io.BytesIO(); out.save(buf, "PNG")
        return Response(buf.getvalue(), media_type="image/png")
    if mode == "color":
        hexv = color.lstrip("#")
        rgb = np.array([int(hexv[i:i + 2], 16) for i in (0, 2, 4)], float)
        bg = np.ones((h, w, 3)) * rgb
    else:
        bg = _studio_bg(w, h)
        sa = Image.fromarray((alpha * 255).astype(np.uint8))
        bbox = sa.getbbox()
        shadow = Image.new("L", (w, h), 0)
        if bbox:
            x0, y0, x1, y1 = bbox
            cx, fw = (x0 + x1) // 2, int((x1 - x0) * 0.62)
            ImageDraw.Draw(shadow).ellipse(
                [cx - fw // 2, y1 - int(h * 0.035), cx + fw // 2, y1 + int(h * 0.012)], fill=155)
        shadow = shadow.filter(ImageFilter.GaussianBlur(18))
        bg *= (1 - 0.45 * (np.array(shadow).astype(float) / 255)[:, :, None])
    comp = fg * alpha[:, :, None] + bg * (1 - alpha[:, :, None])
    buf = io.BytesIO()
    Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8)).save(buf, "JPEG", quality=96)
    return Response(buf.getvalue(), media_type="image/jpeg")


@app.post("/enhance")
async def enhance(file: UploadFile = File(...), scale: float = Form(2.0),
                  x_worker_token: str | None = Header(None),
                  authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    from PIL import Image, ImageFilter
    img = Image.open(io.BytesIO(await read_upload(file))).convert("RGB")
    scale = max(1.0, min(scale, 4.0, 4096 / max(img.size)))
    if scale > 1:
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img = _enhance_pil(img).filter(ImageFilter.UnsharpMask(radius=2, percent=80))
    buf = io.BytesIO(); img.save(buf, "JPEG", quality=95)
    return Response(buf.getvalue(), media_type="image/jpeg")


# ---------------- التفريغ Whisper ----------------

_whisper = None


def transcribe_path(path: str, language: str = ""):
    global _whisper
    from faster_whisper import WhisperModel
    if _whisper is None:
        _whisper = WhisperModel(os.environ.get("WHISPER_MODEL", "small"),
                                device="cpu", compute_type="int8")
    segments, info = _whisper.transcribe(path, language=language or None,
                                         vad_filter=True)
    segs = [{"start": round(s.start, 2), "end": round(s.end, 2),
             "text": s.text.strip()} for s in segments]
    return {"language": info.language, "duration": round(info.duration, 1),
            "segments": segs,
            "text": " ".join(s["text"] for s in segs),
            "timestamped": "\n".join(
                f"[{int(s['start']//60):02d}:{int(s['start']%60):02d}] {s['text']}"
                for s in segs)}


@app.post("/transcribe")
async def transcribe(file: UploadFile = File(...), language: str = Form(""),
                     x_worker_token: str | None = Header(None),
                     authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    suffix = Path(file.filename or "media").suffix or ".bin"
    with tempfile.NamedTemporaryFile(dir=TMP, suffix=suffix, delete=False) as t:
        t.write(await read_upload(file)); path = t.name
    try:
        return transcribe_path(path, language)
    finally:
        os.unlink(path)


# ---------------- مونتاج ffmpeg ----------------

@app.post("/montage")
async def montage(files: list[UploadFile] = File(...),
                  start: float = Form(0), end: float = Form(0),
                  text: str = Form(""), subtitles: UploadFile | None = File(None),
                  x_worker_token: str | None = Header(None),
                  authorization: str | None = Header(None)):
    """قص (start/end بالثواني) + تجميع كذا مقطع + نص على الفيديو + حرق ترجمة SRT."""
    auth(x_worker_token, authorization)
    with tempfile.TemporaryDirectory(dir=TMP) as d:
        paths = []
        for i, f in enumerate(files):
            p = Path(d) / f"in{i}{Path(f.filename or '.mp4').suffix or '.mp4'}"
            p.write_bytes(await read_upload(f)); paths.append(p)
        cur = paths[0]
        if len(paths) > 1:  # concat بعد توحيد الترميز
            norm = []
            for i, p in enumerate(paths):
                n = Path(d) / f"n{i}.mp4"
                run(["ffmpeg", "-y", "-i", str(p), "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=30",
                     "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", str(n)])
                norm.append(n)
            lst = Path(d) / "list.txt"
            lst.write_text("".join(f"file '{p}'\n" for p in norm))
            cur = Path(d) / "joined.mp4"
            run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                 "-c", "copy", str(cur)])
        filters = []
        if text:
            safe = text.replace("\\", "").replace("'", "").replace(":", "\\:")
            filters.append(f"drawtext=text='{safe}':fontsize=42:fontcolor=white:"
                           "borderw=3:x=(w-text_w)/2:y=h-text_h-40")
        if subtitles is not None:
            srt = Path(d) / "subs.srt"
            srt.write_bytes(await read_upload(subtitles))
            filters.append(f"subtitles='{srt}'")
        out = Path(d) / "out.mp4"
        cmd = ["ffmpeg", "-y"]
        if start > 0:
            cmd += ["-ss", str(start)]
        cmd += ["-i", str(cur)]
        if end > start > 0 or end > 0:
            cmd += ["-t", str(end - start if start else end)]
        if filters:
            cmd += ["-vf", ",".join(filters)]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac",
                "-movflags", "+faststart", str(out)]
        run(cmd)
        return Response(out.read_bytes(), media_type="video/mp4",
                        headers={"Content-Disposition": 'attachment; filename="montage.mp4"'})


# ---------------- تحليل فيديو عام ----------------

class VideoReq(BaseModel):
    url: str
    frames: int = 8
    language: str = ""


@app.post("/video-analyze")
def video_analyze(req: VideoReq, x_worker_token: str | None = Header(None),
                  authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    if not req.url.startswith(("http://", "https://")):
        raise HTTPException(400, "رابط مش مظبوط يا صاحبي")
    with tempfile.TemporaryDirectory(dir=TMP) as d:
        run([sys.executable, "-m", "yt_dlp", "--no-playlist",
             "-f", "best[height<=720]/best", "--max-filesize", "300M",
             "-o", f"{d}/video.%(ext)s", req.url], timeout=900)
        vids = [p for p in Path(d).glob("video.*") if p.suffix != ".part"]
        if not vids:
            raise HTTPException(422, "معرفتش أنزّل الفيديو — يمكن خاص أو محمي يا صاحبي")
        video = str(vids[0])
        transcript = transcribe_path(video, req.language)
        frames = []
        dur = max(transcript["duration"], 1)
        n = max(1, min(req.frames, 16))
        for i in range(n):
            t = dur * (i + 0.5) / n
            fp = Path(d) / f"f{i}.jpg"
            try:
                run(["ffmpeg", "-y", "-ss", str(t), "-i", video, "-frames:v", "1",
                     "-vf", "scale=480:-1", str(fp)], timeout=120)
                frames.append({"time": round(t, 1),
                               "image_b64": base64.b64encode(fp.read_bytes()).decode()})
            except Exception:
                pass
        return {"transcript": transcript, "frames": frames}


# ---------------- موظف المتصفح ----------------

class BrowserReq(BaseModel):
    url: str
    steps: list[dict] = []
    approved: bool = False


SENSITIVE = ("submit", "send", "post", "pay", "delete", "publish")


@app.post("/browser-task")
def browser_task(req: BrowserReq, x_worker_token: str | None = Header(None),
                 authorization: str | None = Header(None)):
    """خطوات معتمدة بس. بيقف عند تسجيل الدخول/CAPTCHA، وممنوع مواقع الذكاء وواتساب."""
    auth(x_worker_token, authorization)
    host = urlparse(req.url).hostname or ""
    if any(host == b or host.endswith("." + b) for b in BLOCKED_HOSTS):
        raise HTTPException(403, "الموقع ده ما ينفعش أتمته يا صاحبي — معمول للإنسان")
    for s in req.steps:
        if s.get("action") in SENSITIVE and not req.approved:
            raise HTTPException(403, "الخطوة دي حساسة ومحتاجة موافقتك الصريحة الأول يا صاحبي")
    from playwright.sync_api import sync_playwright
    log, status = [], "done"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(req.url, timeout=60000)
        log.append(f"فتحت {req.url}")
        for s in req.steps:
            act = s.get("action", "")
            try:
                if act == "click_text":
                    page.get_by_text(s["text"], exact=False).first.click(timeout=10000)
                elif act == "fill_label":
                    page.get_by_label(s["label"]).fill(s.get("text", ""), timeout=10000)
                elif act == "fill":
                    page.fill(s["selector"], s.get("text", ""), timeout=10000)
                elif act == "click":
                    page.click(s["selector"], timeout=10000)
                elif act == "scroll":
                    page.mouse.wheel(0, int(s.get("amount", 800)))
                elif act == "wait":
                    page.wait_for_timeout(int(s.get("ms", 1000)))
                elif act in SENSITIVE:
                    page.get_by_text(s.get("text", act), exact=False).first.click(timeout=10000)
                log.append(f"نفذت: {act} {s.get('text', s.get('selector', ''))}")
            except Exception as e:
                log.append(f"وقفت عند {act}: {str(e)[:200]}")
                status = "paused"
                break
            body = page.inner_text("body")[:4000].lower()
            if any(k in body for k in ("captcha", "verify you are human",
                                       "تسجيل الدخول", "sign in to continue")):
                status = "paused_login_or_captcha"
                log.append("وقفت: الصفحة طالبة تسجيل دخول أو تحقق — دي خطوتك إنت يا صاحبي")
                break
        text = page.inner_text("body")[:8000]
        shot = base64.b64encode(page.screenshot()).decode()
        title = page.title()
        browser.close()
    return {"status": status, "title": title, "log": log,
            "text": text, "screenshot_b64": shot}


# ---------------- تعليق صوتي Piper ----------------

class VoiceReq(BaseModel):
    text: str
    speed: float = 1.0


VOICE_URL = ("https://huggingface.co/rhasspy/piper-voices/resolve/main/"
             "ar/ar_JO/kareem/medium/ar_JO-kareem-medium.onnx")


@app.post("/voiceover")
def voiceover(req: VoiceReq, x_worker_token: str | None = Header(None),
              authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    voice = TMP / "ar_JO-kareem-medium.onnx"
    if not voice.exists():
        urllib.request.urlretrieve(VOICE_URL, voice)
        urllib.request.urlretrieve(VOICE_URL + ".json", str(voice) + ".json")
    out = TMP / "voice.wav"
    length_scale = str(round(1 / max(0.5, min(req.speed, 2.0)), 3))
    p = subprocess.run([sys.executable, "-m", "piper", "--model", str(voice),
                        "--length-scale", length_scale, "--output_file", str(out)],
                       input=req.text.encode(), capture_output=True, timeout=300)
    if p.returncode != 0:
        raise HTTPException(500, p.stderr.decode(errors="ignore")[-500:])
    return Response(out.read_bytes(), media_type="audio/wav")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))

"""جهاز الكلود المجاني — عامل الأدوات التقيلة لمساعدي الشخصي.

بيشتغل على Hugging Face Spaces (Gradio مجاني) أو Docker أو أي جهاز/سيرفر:
قص خلفية بجودة ISNet، تحسين صور، تفريغ صوت/فيديو (Whisper)،
مونتاج ffmpeg، تحليل فيديو عام (yt-dlp)، موظف متصفح (Playwright)،
وتعليق صوتي Piper. كل ده بعيد عن جهاز المستخدم الضعيف.

الأمان: كل الطلبات محتاجة توكن WORKER_SECRET — في FastAPI بهيدر
X-Worker-Token أو Authorization: Bearer، وفي Gradio كأول مدخل لكل دالة.
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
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

# متصفح Playwright على Hugging Face Gradio: الكاش الافتراضي
# (~/.cache/ms-playwright) ممكن يكون مش قابل للكتابة أو فاضي أصلًا
# لأن `playwright install` ما بيشتغلش وقت تركيب requirements.
# فبنوجّهه لمجلد مؤقت قابل للكتابة دايمًا، وبننزّل Chromium أول مرة.
if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
    _pw_dir = TMP / "playwright-browsers"
    _pw_dir.mkdir(parents=True, exist_ok=True)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_pw_dir)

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
        "video-analyze", "browser-task", "voiceover", "workflow", "n8n-embedded", "mcp-connectors", "youtube-channel"],
        "browsers": ["chrome", "firefox"],
        "adblock": "uBlock Origin",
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
    # هوية الموظف: إيميل حساب العمل بس (مش كلمة سر أبدًا).
    # كلمة السر لو موجودة بتكون في متغيرات سرية على حساب المستخدم
    # (EMPLOYEE_PASSWORD) وبتتستخدم لحظيًا في صفحة الدخول من غير حفظ/تسجيل.
    employee_email: str = ""
    use_employee_profile: bool = True
    employee_login: bool = False  # تسجيل دخول الموظف في الموقع ده بموافقة المستخدم
    browser: str = "auto"  # auto | chrome | firefox — الموظف يختار الأنسب للمهمة
    task_hint: str = ""  # وصف المهمة بكلام المستخدم عشان اختيار المتصفح


# بروفايل متصفح دائم للموظف: الجلسات (كوكيز الدخول) بتتحفظ هنا
# فالموظف يفضل مسجل دخوله في المواقع بين المهام. على الاستضافة المجانية
# التخزين مؤقت وبيتمسح مع إعادة التشغيل إلا لو اتوصل تخزين دائم
# واتظبط EMPLOYEE_PROFILE_DIR عليه.
PROFILE_DIR = Path(os.environ.get(
    "EMPLOYEE_PROFILE_DIR", str(TMP / "employee-profile")))
PROFILE_DIR.mkdir(parents=True, exist_ok=True)
PROFILE_PERSISTENT = bool(os.environ.get("EMPLOYEE_PROFILE_DIR"))


# متصفحين حقيقيين للموظف: Google Chrome وFirefox، لكل واحد بروفايل دائم
# لوحده (جلسات وكوكيز وإضافات منفصلة)، ومانع إعلانات uBlock Origin مثبت
# في البروفايلين حيث ممكن. إعدادات استخدام طبيعية ومشروعة بس: لغة عربي،
# منطقة زمنية القاهرة، شاشة عادية — من غير أي إخفاء أتمتة أو تزوير بصمة
# أو حيل تخطي حماية؛ لو الموقع عرض تحقق، الموظف يستنى ويقف بصدق.
BROWSER_LABELS = {"chrome": "Google Chrome", "firefox": "Firefox"}
BROWSER_PROFILES = {name: PROFILE_DIR / name for name in BROWSER_LABELS}
for _d in BROWSER_PROFILES.values():
    _d.mkdir(parents=True, exist_ok=True)
EXT_DIR = TMP / "extensions"
EXT_DIR.mkdir(parents=True, exist_ok=True)
CONTEXT_OPTIONS = {
    "locale": "ar-EG",
    "timezone_id": "Africa/Cairo",
    "viewport": {"width": 1440, "height": 900},
    "device_scale_factor": 1,
    "color_scheme": "light",
    "accept_downloads": True,
}

_CHROME_HOSTS = ("canva.com", "google.com", "gmail.com", "youtube.com",
                 "facebook.com", "instagram.com", "notion.so",
                 "notion.site", "figma.com", "microsoft.com",
                 "office.com", "live.com", "github.com")
_CHROME_WORDS = ("كانفا", "canva", "تصميم", "بوستر", "دعوة", "كرت",
                 "تسجيل دخول", "سجل دخول", "يدخل", "حساب", "جيميل",
                 "gmail", "درايف", "drive", "محرر", "editor",
                 "داشبورد", "dashboard", "رفع", "upload", "نشر")
_FIREFOX_WORDS = ("اخبار", "أخبار", "خبر", "بحث", "اقرا", "اقرأ",
                  "قراءة", "مقال", "تنزيل", "حمّل", "حمل", "pdf",
                  "ويكيبيديا", "wikipedia", "تصفح", "شوف", "دور على")


def choose_browser(url="", task_hint="", steps=None, requested="auto",
                   employee_login=False):
    """يختار أنسب متصفح للمهمة ويقول ليه بالعربي.

    Chrome لتطبيقات الويب التقيلة وتسجيل الدخول بحساب Google والتصميم
    (Canva وأمثاله أسرع وأسهل عليه)، وFirefox للتصفح والقراءة والبحث
    والتنزيل (uBlock Origin كامل عليه وبيمنع إعلانات وتتبع أكتر).
    طلب صريح من المستخدم يكسب دايمًا."""
    req = (requested or "auto").strip().lower()
    hint = f"{task_hint or ''} {url or ''}".lower()
    host = (urlparse(url).hostname or "").lower()
    if req in BROWSER_LABELS:
        return {"browser": req, "label": BROWSER_LABELS[req],
                "reason": "إنت اللي اخترته صراحة يا صاحبي"}
    if any(w in hint for w in ("كروم", "chrome", "جوجل كروم")):
        return {"browser": "chrome", "label": BROWSER_LABELS["chrome"],
                "reason": "طلبت Chrome صراحة في كلامك"}
    if any(w in hint for w in ("فايرفوكس", "فاير فوكس", "firefox")):
        return {"browser": "firefox", "label": BROWSER_LABELS["firefox"],
                "reason": "طلبت Firefox صراحة في كلامك"}
    if employee_login or any(host == h or host.endswith("." + h)
                             for h in _CHROME_HOSTS) \
            or any(w in hint for w in _CHROME_WORDS):
        return {"browser": "chrome", "label": BROWSER_LABELS["chrome"],
                "reason": "المهمة دي تطبيق ويب/تسجيل دخول/تصميم، "
                          "وChrome أسهل وأسرع فيها ومتوافق مع حساب "
                          "الموظف على Google"}
    if any(w in hint for w in _FIREFOX_WORDS):
        return {"browser": "firefox", "label": BROWSER_LABELS["firefox"],
                "reason": "المهمة تصفح/قراءة/بحث، وFirefox أخف هنا "
                          "ومانع الإعلانات uBlock Origin شغال عليه بكامل قوته"}
    return {"browser": "firefox", "label": BROWSER_LABELS["firefox"],
            "reason": "تصفح عام، فاخترت Firefox الأخف مع مانع إعلانات كامل؛ "
                      "ولو المهمة احتاجت تطبيق ويب أو دخول Google أبدّل لـ Chrome"}


CHALLENGE_MARKERS = (
    "cloudflare", "verifying...", "verifying…", "just a moment",
    "checking your browser", "we'll have you designing again soon",
    "we’ll have you designing again soon", "ray id", "rayid",
    "attention required", "sorry, you have been blocked",
    "verify you are human", "are you a robot", "i'm not a robot",
    "captcha", "turnstile", "challenge-platform",
    "enable javascript and cookies", "أنا لست روبوت",
    "التحقق من أنك إنسان",
)
ACCOUNT_MARKERS = (
    "log out", "logout", "sign out", "تسجيل الخروج", "حسابي",
    "my account", "account settings", "إعدادات الحساب",
)
APP_SHELL_MARKERS = (
    "create a design", "create design", "your projects", "my projects",
    "recent designs", "templates", "create new", "dashboard",
    "my workspace", "إنشاء تصميم", "مشاريعي", "تصميماتي", "قوالب",
)


def classify_page_state(body="", title="", url="", has_password=False,
                        has_email=False, has_account_ui=False,
                        has_app_shell=False):
    """حالة الصفحة بصدق: تحقق/حظر، أو دخول مؤكد بدليل، أو فورم دخول، أو مجهول.

    «مسجل دخوله» ما بتتقالش إلا بدليل إيجابي: واجهة حساب/خروج،
    أو هيكل التطبيق نفسه من غير فورم دخول. غياب فورم الباسورد لوحده
    مش دليل (صفحة Cloudflare ما فيهاش باسورد برضه)."""
    text = f"{title}\n{body}".lower()
    if any(k in text for k in CHALLENGE_MARKERS):
        return "blocked_challenge"
    if has_password:
        return "login_form"
    if has_account_ui or any(k in text for k in ACCOUNT_MARKERS):
        return "logged_in"
    if (has_app_shell or any(k in text for k in APP_SHELL_MARKERS)) \
            and not has_email:
        return "logged_in"
    return "unknown"


def _page_state(page):
    """يقرا أدلة الصفحة الحالية ويصنفها، من غير أي تفاعل مع التحقق."""
    try:
        body = page.inner_text("body")[:8000]
    except Exception:
        body = ""
    def _visible(sel):
        try:
            loc = page.locator(sel).first
            return bool(loc.count() and loc.is_visible())
        except Exception:
            return False
    account_ui = _visible(
        "[aria-label*='account' i], [aria-label*='profile' i], "
        "[data-testid*='avatar' i], img[alt*='avatar' i], "
        "button[aria-label*='حساب'], a[href*='/logout'], "
        "a[href*='signout'], a[href*='sign-out']")
    app_shell = _visible(
        "a[href*='/projects'], a[href*='/templates'], "
        "[data-testid*='create' i], nav[aria-label*='main' i]")
    return classify_page_state(
        body, page.title() if page else "", getattr(page, "url", ""),
        has_password=_visible("input[type='password']"),
        has_email=_visible("input[type='email'], input[name*='email' i]"),
        has_account_ui=account_ui, has_app_shell=app_shell)


def _wait_challenge(page, log, seconds=25):
    """يستنى تحقق الموقع يخلص لوحده بشكل مشروع ويعيد الفحص.

    من غير أي حيل تخطي: ما بندوسش على مربع تحقق ولا بنزوّر بصمة.
    لو التحقق ما خلصش، الحالة تفضل blocked_challenge بصدق."""
    state = _page_state(page)
    if state != "blocked_challenge":
        return state
    log.append("الموقع عارض صفحة تحقق (Cloudflare) — هستنى يخلص لوحده "
               "وأعيد الفحص، من غير أي تخطي")
    waited = 0
    while waited < seconds:
        page.wait_for_timeout(2500)
        waited += 2.5
        state = _page_state(page)
        if state != "blocked_challenge":
            log.append("صفحة التحقق خلصت، كملت فحص حالة الدخول")
            return state
    log.append("لسه واقف عند صفحة تحقق الموقع (Cloudflare) — الموظف "
               "مش مسجل دخوله، ودي مش خطوة أقدر أتخطاها")
    return "blocked_challenge"


def _employee_login(page, log):
    """تسجيل دخول الموظف بحساب العمل من متغيرات سرية على حساب المستخدم.
    بيقف عند CAPTCHA/تحقق بخطوتين، وكلمة السر عمرها ما بتتكتب في اللوج."""
    email = os.environ.get("EMPLOYEE_EMAIL", "").strip()
    password = os.environ.get("EMPLOYEE_PASSWORD", "")
    state = _wait_challenge(page, log)
    if state == "blocked_challenge":
        return "blocked_challenge"
    if state == "logged_in":
        log.append("الموظف مسجل دخوله أصلًا (فيه دليل حساب/تطبيق في الصفحة)، "
                   "والجلسة محفوظة في البروفايل الدائم")
        return "logged_in"
    if not email or not password:
        log.append("حساب الموظف مش مظبوط على جهاز الكلود: حط EMPLOYEE_EMAIL "
                   "وEMPLOYEE_PASSWORD في المتغيرات السرية على حسابك، "
                   "أو سجل دخول الموظف بنفسك مرة واحدة")
        return "paused_login_or_captcha"
    try:
        email_box = page.locator(
            "input[type='email'], input[name*='email' i], "
            "input[autocomplete='username']").first
        if email_box.count() and email_box.is_visible():
            email_box.fill(email, timeout=8000)
            log.append("كتبت إيميل حساب الموظف في صفحة الدخول")
            nxt = page.get_by_role(
                "button", name=re.compile(r"continue|next|التالي|متابعة", re.I))
            if nxt.count() and nxt.first.is_visible():
                nxt.first.click(timeout=8000)
                page.wait_for_timeout(2000)
        pass_box = page.locator("input[type='password']").first
        if pass_box.count() and pass_box.is_visible():
            pass_box.fill(password, timeout=8000)
            log.append("كتبت كلمة سر الموظف من المتغيرات السرية (مش محفوظة في اللوج)")
            submit = page.locator(
                "button[type='submit'], input[type='submit']").first
            if submit.count() and submit.is_visible():
                submit.click(timeout=8000)
            else:
                page.keyboard.press("Enter")
            page.wait_for_timeout(4000)
    except Exception as e:
        log.append(f"وقفت في تسجيل دخول الموظف: {str(e)[:160]}")
        return "paused_login_or_captcha"
    body = page.inner_text("body")[:6000].lower()
    if any(k in body for k in ("two-factor", "verification code",
                               "رمز التحقق", "التحقق بخطوتين")):
        log.append("وقفت: الموقع طالب تحقق إضافي (رمز) — كمله إنت يا صاحبي")
        return "paused_captcha"
    state = _wait_challenge(page, log)
    if state == "blocked_challenge":
        return "blocked_challenge"
    if state == "login_form":
        log.append("لسه في صفحة الدخول: يمكن البيانات غلط أو الموقع طالب خطوة زيادة")
        return "paused_login_or_captcha"
    if state != "logged_in":
        log.append("ما لقيتش دليل أكيد إن الموظف سجل دخوله (لا واجهة حساب "
                   "ولا هيكل التطبيق)، فمش هقول إنه مسجل — بص على الصورة")
        return "unknown_not_confirmed"
    log.append("الموظف سجل دخوله بحساب العمل (اتأكدت من واجهة الحساب/التطبيق)، "
               "والجلسة اتحفظت في البروفايل الدائم")
    return "logged_in"


SENSITIVE = ("submit", "send", "post", "pay", "delete", "publish")

_BROWSERS_READY = set()
_XVFB_PROC = None


def _browser_executable(name):
    """مسار المتصفح الحقيقي لو متركب: Chrome من النظام أو Playwright، وFirefox."""
    if name == "chrome":
        for cand in ("google-chrome", "google-chrome-stable", "chrome"):
            found = shutil.which(cand)
            if found:
                return found
        base = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""))
        for pat in ("chrome-*/chrome-linux/chrome",
                    "chrome-*/chrome-linux64/chrome",
                    "chromium-*/chrome-linux/chrome",
                    "chromium_headless_shell-*/chrome-headless-shell-linux64/"
                    "chrome-headless-shell"):
            hits = sorted(base.glob(pat))
            if hits:
                return str(hits[-1])
        return None
    found = shutil.which("firefox")
    if found:
        return found
    base = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""))
    hits = sorted(base.glob("firefox-*/firefox/firefox"))
    return str(hits[-1]) if hits else None


def ensure_browser(name, log=None):
    """ينزّل المتصفح الحقيقي لو مش موجود (أول تشغيل على Gradio المجاني).

    `playwright install chrome` بيجيب Google Chrome نفسه، و
    `playwright install firefox` بيجيب Firefox. مكتبات النظام في
    packages.txt. من غير الخطوة دي بيطلع Executable doesn't exist."""
    if name in _BROWSERS_READY:
        return True
    exe = _browser_executable(name)
    if exe and Path(exe).exists():
        _BROWSERS_READY.add(name)
        return True
    label = BROWSER_LABELS.get(name, name)
    if log is not None:
        log.append(f"متصفح {label} مش متركب لسه على جهاز الكلود، "
                   "بنزّله دلوقتي (أول مرة بس وبياخد دقيقة)...")
    targets = ["chrome", "chromium"] if name == "chrome" else ["firefox"]
    for target in targets:
        for cmd in ([sys.executable, "-m", "playwright", "install",
                     "--with-deps", target],
                    [sys.executable, "-m", "playwright", "install", target]):
            try:
                p = subprocess.run(cmd, capture_output=True, text=True,
                                   timeout=900)
            except Exception:
                continue
            exe = _browser_executable(name)
            if p.returncode == 0 and exe and Path(exe).exists():
                _BROWSERS_READY.add(name)
                if log is not None:
                    log.append(f"متصفح {label} اتركب وبقى جاهز")
                return True
    raise HTTPException(
        503, f"متصفح {label} ما اتركبش على جهاز الكلود المجاني يا صاحبي — "
             "استنى دقيقة وجرّب تاني، ولو فضل كده ارفع app.py و"
             "packages.txt وrequirements.txt الجداد واعمل إعادة تشغيل")


def ensure_chromium(log=None):  # توافق مع الكود القديم
    return ensure_browser("chrome", log)


def _ublock_download(kind, log=None):
    """يجيب uBlock Origin الرسمي من GitHub مرة واحدة ويخزنه.

    kind=chromium: مجلد إضافة مفكوك لـ Chrome.
    kind=firefox: ملف xpi الموقّع لـ Firefox.
    أي فشل يرجع None والمهمة تكمل من غير مانع إعلانات مع إعلان صريح."""
    if kind == "chromium":
        override = os.environ.get("UBLOCK_CHROMIUM_DIR", "")
        if override and (Path(override) / "manifest.json").exists():
            return Path(override)
        dest = EXT_DIR / "ublock-chromium"
        if (dest / "manifest.json").exists():
            return dest
    else:
        override = os.environ.get("UBLOCK_FIREFOX_XPI", "")
        if override and Path(override).exists():
            return Path(override)
        dest = EXT_DIR / "ublock-firefox.xpi"
        if dest.exists() and dest.stat().st_size > 100_000:
            return dest
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/gorhill/uBlock/releases/latest",
            headers={"User-Agent": "personal-assistant-cloud-device",
                     "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            release = json.loads(r.read().decode())
        asset = None
        for a in release.get("assets", []):
            name = (a.get("name") or "").lower()
            if kind == "chromium" and "chromium" in name \
                    and name.endswith(".zip"):
                asset = a
                break
            if kind == "firefox" and "firefox" in name \
                    and name.endswith(".xpi"):
                asset = a
                break
        if not asset:
            raise ValueError("no uBlock asset")
        blob_path = EXT_DIR / asset["name"]
        urllib.request.urlretrieve(asset["browser_download_url"], blob_path)
        if kind == "firefox":
            shutil.copyfile(blob_path, dest)
            return dest
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(blob_path) as z:
            z.extractall(dest)
        if not (dest / "manifest.json").exists():
            inner = [d for d in dest.iterdir()
                     if (d / "manifest.json").exists()]
            if inner:
                return inner[0]
            raise ValueError("uBlock manifest missing")
        return dest
    except Exception as e:
        if log is not None:
            log.append("مانع الإعلانات uBlock Origin ما نزلش المرة دي "
                       f"({str(e)[:80]}) — المهمة هتكمل من غيره وأقولك")
        return None


def _ensure_display(log=None):
    """شاشة افتراضية Xvfb عشان المتصفح يشتغل بواجهته الطبيعية والإضافات
    تتحمل زي أي استخدام عادي. ده مش إخفاء أتمتة: المتصفح بيعلن نفسه
    عادي، ولو الموقع عرض تحقق بنقف عنده."""
    global _XVFB_PROC
    if os.environ.get("DISPLAY"):
        return True
    xvfb = shutil.which("Xvfb")
    if not xvfb:
        return False
    try:
        if _XVFB_PROC is None or _XVFB_PROC.poll() is not None:
            _XVFB_PROC = subprocess.Popen(
                [xvfb, ":99", "-screen", "0", "1440x900x24",
                 "-nolisten", "tcp"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(20):
                if Path("/tmp/.X11-unix/X99").exists():
                    break
                subprocess.run(["sleep", "0.25"], check=False)
        os.environ["DISPLAY"] = ":99"
        return Path("/tmp/.X11-unix/X99").exists()
    except Exception:
        return False


def _launch_employee_context(pw, choice, req, log):
    """يفتح المتصفح المختار ببروفايله الدائم ومانع الإعلانات.

    لو المتصفح المختار وقع في التركيب/الفتح، بيجرّب التاني مرة واحدة
    ويقول السبب. يرجع (context, page, info, browser_obj_or_None)."""
    order = [choice["browser"],
             "firefox" if choice["browser"] == "chrome" else "chrome"]
    last_err = None
    for name in order:
        label = BROWSER_LABELS[name]
        try:
            ensure_browser(name, log)
            display = _ensure_display(log)
            headless = not display
            profile = BROWSER_PROFILES[name]
            adblock = "مش مثبت"
            browser_obj = None
            if name == "chrome":
                args = ["--no-first-run", "--no-default-browser-check"]
                ext = _ublock_download("chromium", log) \
                    if req.use_employee_profile else None
                if ext and display:
                    args += [f"--disable-extensions-except={ext}",
                             f"--load-extension={ext}"]
                    adblock = "uBlock Origin محمّل في بروفايل Chrome"
                elif ext:
                    adblock = ("uBlock Origin موجود بس الإضافات محتاجة "
                               "واجهة المتصفح، والشاشة الافتراضية مش متاحة")
                launch_kw = {"headless": headless, "args": args,
                             **CONTEXT_OPTIONS}
                exe = _browser_executable("chrome") or ""
                real_chrome = "google-chrome" in exe or "/chrome-" in exe
                if real_chrome:
                    launch_kw["channel"] = "chrome"
                else:
                    # صدق: ده Chromium مش Google Chrome نفسه
                    label = "Chromium (بديل Chrome لحد ما يتركب)"
                    log.append("Google Chrome الحقيقي مش متاح على الجهاز "
                               "ده لسه، ففتحت Chromium بداله المرة دي")
                if req.use_employee_profile:
                    context = pw.chromium.launch_persistent_context(
                        str(profile), **launch_kw)
                else:
                    browser_obj = pw.chromium.launch(
                        headless=headless, args=args,
                        **({"channel": "chrome"}
                           if launch_kw.get("channel") else {}))
                    context = browser_obj.new_context(**CONTEXT_OPTIONS)
            else:
                prefs = {"intl.accept_languages": "ar-EG,ar,en",
                         "extensions.autoDisableScopes": 0}
                if req.use_employee_profile:
                    xpi = _ublock_download("firefox", log)
                    if xpi:
                        ext_dir = profile / "extensions"
                        ext_dir.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(
                            xpi, ext_dir / "uBlock0@raymondhill.net.xpi")
                        adblock = ("uBlock Origin مثبت في بروفايل Firefox "
                                   "(النسخة الموقعة الرسمية)")
                    context = pw.firefox.launch_persistent_context(
                        str(profile), headless=headless,
                        firefox_user_prefs=prefs, **CONTEXT_OPTIONS)
                else:
                    browser_obj = pw.firefox.launch(headless=headless)
                    context = browser_obj.new_context(**CONTEXT_OPTIONS)
            page = context.pages[0] if context.pages else context.new_page()
            info = {"browser": name, "browser_label": label,
                    "browser_reason": choice["reason"] if name == order[0]
                    else f"{choice['reason']}، بس {BROWSER_LABELS[order[0]]} "
                         "ما فتحش فبدّلت للمتصفح التاني",
                    "adblock_status": adblock,
                    "profile": str(profile) if req.use_employee_profile
                    else "مؤقت"}
            log.append(f"اخترت متصفح {label} يا صاحبي: {info['browser_reason']}")
            log.append(f"مانع الإعلانات: {adblock}")
            log.append("فتحت المتصفح بالبروفايل الدائم الخاص بيه"
                       + ("" if PROFILE_PERSISTENT else
                          " (تخزين مؤقت على الاستضافة المجانية: الجلسة ممكن "
                          "تتمسح مع إعادة تشغيل الجهاز)")
                       + "، لغة عربي وتوقيت القاهرة وشاشة عادية")
            return context, page, info, browser_obj
        except Exception as e:
            last_err = e
            log.append(f"متصفح {label} ما فتحش ({str(e)[:120]})"
                       + ("، هجرّب المتصفح التاني" if name == order[0] else ""))
    raise HTTPException(
        503, "ولا متصفح من Chrome وFirefox فتح على جهاز الكلود يا صاحبي: "
             f"{str(last_err)[:160]}")


def _warm_browsers():
    """تركيب المتصفحين ومانع الإعلانات في الخلفية عند الإقلاع."""
    for name in ("chrome", "firefox"):
        try:
            ensure_browser(name)
        except Exception:
            pass
    for kind in ("chromium", "firefox"):
        try:
            _ublock_download(kind)
        except Exception:
            pass
    _ensure_display()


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
    session_status = "unknown"
    choice = choose_browser(req.url, req.task_hint, req.steps,
                            req.browser, req.employee_login)
    try:
        return _browser_task_run(req, log, status, session_status,
                                 sync_playwright, choice)
    except HTTPException:
        raise
    except Exception as e:
        if "Executable doesn't exist" in str(e) or "ms-playwright" in str(e):
            raise HTTPException(
                503, "متصفح الموظف لسه بيتركب على جهاز الكلود يا صاحبي — "
                     "استنى دقيقة وجرّب تاني")
        raise HTTPException(
            500, f"موظف المتصفح وقف يا صاحبي: {str(e)[:200]}")


def _browser_task_run(req, log, status, session_status, sync_playwright,
                      choice=None):
    choice = choice or choose_browser(req.url, req.task_hint, req.steps,
                                      req.browser, req.employee_login)
    info = {"browser": choice["browser"],
            "browser_label": choice["label"],
            "browser_reason": choice["reason"],
            "adblock_status": "لسه", "profile": ""}
    with sync_playwright() as pw:
        context, page, info, browser_obj = _launch_employee_context(
            pw, choice, req, log)
        page.goto(req.url, timeout=60000)
        log.append(f"فتحت {req.url}")
        page.wait_for_timeout(1500)
        state = _wait_challenge(page, log)
        if state == "blocked_challenge":
            session_status = "blocked_challenge"
            status = "blocked_challenge"
        elif state == "logged_in":
            session_status = "logged_in"
        if req.employee_login and status == "done":
            if not req.approved:
                raise HTTPException(
                    403, "تسجيل دخول الموظف محتاج موافقتك الصريحة الأول يا صاحبي")
            session_status = _employee_login(page, log)
            if session_status != "logged_in":
                status = session_status
        for s in (req.steps if status == "done" else []):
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
            state = _wait_challenge(page, log)
            if state == "blocked_challenge":
                status = session_status = "blocked_challenge"
                break
            if state == "login_form":
                status = "paused_login_or_captcha"
                if session_status == "logged_in":
                    session_status = "unknown_not_confirmed"
                log.append("وقفت: الصفحة طالبة تسجيل دخول — دي خطوتك إنت يا صاحبي")
                break
            if state == "logged_in":
                session_status = "logged_in"
        text = page.inner_text("body")[:8000]
        shot = base64.b64encode(page.screenshot()).decode()
        title = page.title()
        context.close()  # قفل البروفايل الدائم بيحفظ جلسات الموظف
        if browser_obj is not None:
            browser_obj.close()
    return {"status": status, "title": title, "log": log,
            "text": text, "screenshot_b64": shot,
            "employee_email": req.employee_email,
            "session_status": session_status,
            "profile_persistent": PROFILE_PERSISTENT,
            **info}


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



# ---------------- واجهة Gradio (Hugging Face Spaces المجانية) ----------------

# ---------------- أتمتة مدمجة: محرك سير عمل + n8n داخلي افتراضي ----------------
# Docker على Hugging Face مدفوع عند المستخدم، فالبديل المجاني طبقتين:
# ١) محرك سير عمل مدمج هنا دايمًا (خطوات JSON: set/http/delay/condition)
#    بيتنادى من الشات كـ webhook محمي بتوكن الجهاز، من غير أي حساب إضافي.
# ٢) n8n حقيقي جوه نفس الجهاز شغال افتراضيًا من أول إقلاع (يتقفل بس
#    بـ N8N_EMBED=0): بينزّل Node 24
#    وn8n 2.x بـ npm في مجلد مؤقت وبيشغّله على منفذ داخلي 127.0.0.1:5678،
#    والشات ينادي Webhook بتاعه من هنا بالتوكن. محرر n8n نفسه مش مكشوف
#    للإنترنت (أمان)، وسير العمل بيتحفظ مؤقتًا وبيضيع مع إعادة تشغيل
#    الـ Space المجاني، وتركيبه أول مرة بياخد دقايق ومساحة كبيرة (~3GB).
import threading as _threading
import time as _time
import urllib.error as _urlerr

_WF_FILE = TMP / "workflows.json"
_WF_SEED = {"assistant": {"name": "assistant", "steps": [
    {"type": "set", "name": "hello",
     "value": {"message": "سير العمل المدمج شغال يا صاحبي 🔀",
               "echo": "{{input.message}}"}}]}}


def _wf_load():
    try:
        data = json.loads(_WF_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data:
            return data
    except Exception:
        pass
    return json.loads(json.dumps(_WF_SEED))


def _wf_save_all(data):
    _WF_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _wf_template(value, ctx):
    if isinstance(value, str):
        def repl(m):
            cur = ctx
            for part in m.group(1).strip().split("."):
                if isinstance(cur, dict) and part in cur:
                    cur = cur[part]
                else:
                    return ""
            return cur if isinstance(cur, str) else json.dumps(cur, ensure_ascii=False)
        return re.sub(r"\{\{([^}]+)\}\}", repl, value)
    if isinstance(value, dict):
        return {k: _wf_template(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [_wf_template(v, ctx) for v in value]
    return value


def run_workflow(name, payload=None):
    """تنفيذ سير عمل مدمج بالاسم. payload هو جسم الـ webhook من الشات."""
    workflows = _wf_load()
    wf = workflows.get(name or "assistant")
    if not wf:
        raise HTTPException(404, "سير العمل «" + str(name) + "» مش موجود على جهاز الكلود يا صاحبي. الموجود: " + "، ".join(workflows))
    ctx = {"input": payload or {}, "steps": {}}
    log = []
    for i, step in enumerate(wf.get("steps") or []):
        kind = str(step.get("type") or "set").lower()
        sname = str(step.get("name") or ("step" + str(i + 1)))
        if kind == "set":
            out = _wf_template(step.get("value"), ctx)
        elif kind == "delay":
            secs = min(30.0, max(0.0, float(step.get("seconds") or 0)))
            _time.sleep(secs)
            out = {"delayed_seconds": secs}
        elif kind == "http":
            url = str(_wf_template(step.get("url") or "", ctx))
            host = (urlparse(url).hostname or "").lower()
            if not url.startswith(("http://", "https://")) or any(
                    host == h or host.endswith("." + h) for h in BLOCKED_HOSTS):
                raise HTTPException(403, "رابط خطوة http مش مسموح يا صاحبي: " + url[:120])
            body = _wf_template(step.get("body"), ctx)
            req = urllib.request.Request(
                url, method=str(step.get("method") or "GET").upper(),
                data=json.dumps(body).encode() if body is not None else None,
                headers={"Content-Type": "application/json",
                         "User-Agent": "personal-assistant-workflow"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    raw = r.read(512 * 1024).decode("utf-8", "replace")
                    status = r.status
            except _urlerr.HTTPError as e:
                raw, status = e.read(512 * 1024).decode("utf-8", "replace"), e.code
            try:
                out = {"status": status, "body": json.loads(raw)}
            except Exception:
                out = {"status": status, "body": raw[:4000]}
        elif kind == "condition":
            left = str(_wf_template(step.get("left") or "", ctx))
            right = str(_wf_template(step.get("right") or "", ctx))
            ok = (left == right) if step.get("op") == "equals" else (right in left)
            out = {"condition": ok}
            ctx["steps"][sname] = out
            log.append({"step": sname, "type": kind, "ok": True})
            if not ok:
                break
            continue
        else:
            raise HTTPException(400, "نوع خطوة مش معروف يا صاحبي: " + kind)
        ctx["steps"][sname] = out
        log.append({"step": sname, "type": kind, "ok": True})
    last = ctx["steps"][log[-1]["step"]] if log else {}
    message = last.get("message") if isinstance(last, dict) else None
    return {"ok": True, "engine": "builtin", "workflow": name or "assistant",
            "message": message or "سير العمل خلص يا صاحبي 🔀",
            "result": last, "log": log}


class WorkflowReq(BaseModel):
    name: str = "assistant"
    payload: dict = {}


class WorkflowSaveReq(BaseModel):
    name: str
    steps: list = []


@app.post("/workflow/run")
def workflow_run(req: WorkflowReq, x_worker_token: str | None = Header(None),
                 authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    return run_workflow(req.name, req.payload)


@app.post("/workflow/save")
def workflow_save(req: WorkflowSaveReq, x_worker_token: str | None = Header(None),
                  authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    if not re.fullmatch(r"[a-z0-9][a-z0-9\-_]{0,60}", req.name or ""):
        raise HTTPException(400, "اسم سير العمل لازم إنجليزي صغير وأرقام وشرطات يا صاحبي")
    data = _wf_load()
    data[req.name] = {"name": req.name, "steps": req.steps}
    _wf_save_all(data)
    return {"ok": True, "saved": req.name, "workflows": sorted(data)}


@app.get("/workflow/list")
def workflow_list(x_worker_token: str | None = Header(None),
                  authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    return {"ok": True, "workflows": sorted(_wf_load())}


# --- n8n حقيقي داخل نفس الجهاز افتراضيًا (منفذ داخلي بس) ---
_N8N = {"proc": None, "state": "pending", "error": ""}
_N8N_LOCK = _threading.Lock()
N8N_INTERNAL = "http://127.0.0.1:5678"


def n8n_embed_enabled():
    """n8n الحقيقي شغال افتراضيًا من أول إقلاع؛ يتقفل بس صراحةً."""
    return os.environ.get("N8N_EMBED", "1").strip().lower() not in (
        "0", "false", "no", "off")


_N8N_NOTES = {
    "pending": "n8n الحقيقي هيبدأ تنزيله في الخلفية من أول إقلاع، والمحرك المدمج بيغطي لحد ما يجهز.",
    "installing": "n8n الحقيقي بيتنزّل دلوقتي في الخلفية (أول مرة دقايق)، والمحرك المدمج بيغطي لحد ما يجهز.",
    "starting": "n8n الحقيقي اتنزّل وبيقوم دلوقتي، والمحرك المدمج بيغطي لحد ما يجهز.",
    "running": "n8n الحقيقي شغال جوه جهاز الكلود ✅",
    "failed": "تنزيل n8n الحقيقي وقع المرة دي، والمحرك المدمج شغال وبيغطي؛ هيتحاول تاني مع أول طلب أو إعادة تشغيل.",
    "off": "n8n الحقيقي مقفول بـ N8N_EMBED=0؛ المحرك المدمج شغال.",
}


def n8n_status():
    if not n8n_embed_enabled():
        return {"ok": True, "embedded": False, "state": "off",
                "note": _N8N_NOTES["off"]}
    try:
        with urllib.request.urlopen(N8N_INTERNAL + "/healthz", timeout=3) as r:
            if r.status == 200:
                return {"ok": True, "embedded": True, "state": "running",
                        "note": _N8N_NOTES["running"]}
    except Exception:
        pass
    state = _N8N["state"]
    return {"ok": True, "embedded": True, "state": state,
            "note": _N8N_NOTES.get(state, _N8N_NOTES["pending"]),
            "error": _N8N["error"][:300]}


# سير عمل افتراضي مزروع في n8n الحقيقي: Webhook POST /webhook/assistant
# يرد برسالة نجاح. الاستيراد best-effort بـ CLI قبل الإقلاع؛ لو وقع،
# الاحتياطي بالمدمج في n8n_webhook بيضمن النجاح دايمًا.
_N8N_SEED_WORKFLOW = {
    "name": "assistant",
    "active": True,
    "nodes": [
        {"parameters": {"httpMethod": "POST", "path": "assistant",
                        "responseMode": "responseNode", "options": {}},
         "id": "assistant-webhook", "name": "Webhook",
         "type": "n8n-nodes-base.webhook", "typeVersion": 2,
         "position": [240, 300], "webhookId": "assistant"},
        {"parameters": {"respondWith": "json",
                        "responseBody": "={{ JSON.stringify({ok:true,engine:'n8n-embedded',message:'سير عمل n8n المدمج شغال يا صاحبي 🔀'}) }}",
                        "options": {}},
         "id": "assistant-respond", "name": "Respond to Webhook",
         "type": "n8n-nodes-base.respondToWebhook", "typeVersion": 1.1,
         "position": [460, 300]},
    ],
    "connections": {"Webhook": {"main": [[
        {"node": "Respond to Webhook", "type": "main", "index": 0}]]}},
    "settings": {"executionOrder": "v1"},
}


def _n8n_seed_default_workflow(n8n_bin, env):
    """زرع سير العمل الافتراضي في n8n الحقيقي قبل إقلاعه (best-effort)."""
    try:
        seed_file = TMP / "n8n-seed-workflow.json"
        seed_file.write_text(json.dumps([_N8N_SEED_WORKFLOW],
                                        ensure_ascii=False), encoding="utf-8")
        out = subprocess.run([str(n8n_bin), "import:workflow",
                              "--input=" + str(seed_file)],
                             env=env, timeout=180, capture_output=True, text=True)
        _N8N["seed"] = "imported" if out.returncode == 0 else "failed"
        # تفعيله لو الاستيراد ما فعّلوش (أوامر CLI بتختلف بين الإصدارات)
        for cmd in (["update:workflow", "--all", "--active=true"],
                    ["publish:workflow", "--all"]):
            try:
                subprocess.run([str(n8n_bin)] + cmd, env=env, timeout=120,
                               capture_output=True, text=True)
            except Exception:
                pass
    except Exception as e:
        _N8N["seed"] = "failed"
        _N8N["seed_error"] = str(e)[:200]


def _n8n_install_and_start():
    try:
        _N8N["state"] = "installing"
        import platform, tarfile
        arch = "arm64" if platform.machine() in ("aarch64", "arm64") else "x64"
        node_dir = TMP / "node24"
        if not (node_dir / "bin" / "node").exists():
            ver = os.environ.get("NODE24_VERSION", "v24.11.1")
            url = f"https://nodejs.org/dist/{ver}/node-{ver}-linux-{arch}.tar.xz"
            tar_path = TMP / "node24.tar.xz"
            urllib.request.urlretrieve(url, tar_path)
            node_dir.mkdir(parents=True, exist_ok=True)
            with tarfile.open(tar_path) as tf:
                tf.extractall(node_dir, filter="data")
            inner = next(node_dir.iterdir())
            for item in inner.iterdir():
                shutil.move(str(item), str(node_dir / item.name))
            inner.rmdir()
        npm = str(node_dir / "bin" / "npm")
        app_dir = TMP / "n8n-app"
        n8n_bin = app_dir / "node_modules" / ".bin" / "n8n"
        if not n8n_bin.exists():
            app_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run([npm, "install", "--prefix", str(app_dir),
                            "n8n@2", "--no-audit", "--no-fund"],
                           check=True, timeout=1800, capture_output=True, text=True)
        env = dict(os.environ)
        env.update({"N8N_HOST": "127.0.0.1", "N8N_PORT": "5678",
                    "N8N_PROTOCOL": "http",
                    "N8N_USER_FOLDER": str(TMP / "n8n-home"),
                    "GENERIC_TIMEZONE": "Africa/Cairo",
                    "N8N_DIAGNOSTICS_ENABLED": "false"})
        if os.environ.get("N8N_ENCRYPTION_KEY"):
            env["N8N_ENCRYPTION_KEY"] = os.environ["N8N_ENCRYPTION_KEY"]
        _n8n_seed_default_workflow(n8n_bin, env)
        _N8N["proc"] = subprocess.Popen(
            [str(n8n_bin), "start"], env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _N8N["state"] = "starting"
    except Exception as e:  # المحرك المدمج يفضل شغال مهما حصل
        _N8N["state"] = "failed"
        _N8N["error"] = str(e)[:300]


def ensure_n8n():
    """يبدأ تنزيل n8n في الخلفية فورًا (افتراضيًا) من غير تعطيل الجهاز."""
    if not n8n_embed_enabled():
        return n8n_status()
    with _N8N_LOCK:
        if _N8N["state"] in ("pending", "off", "failed"):
            _N8N["state"] = "installing"
            _threading.Thread(target=_n8n_install_and_start, daemon=True).start()
    return n8n_status()


def _builtin_fallback(path, payload, reason):
    """احتياطي مضمون: نفّذ بالمدمج وارجع نجاح مع ملحوظة صريحة،
    عمر ما يرجع خطأ للمستخدم في التشغيل الافتراضي."""
    name = re.sub(r"[^a-z0-9\-_]", "", (path or "assistant").lower()) or "assistant"
    try:
        out = run_workflow(name, payload)
    except HTTPException:
        out = run_workflow("assistant", payload)
        name = "assistant"
    out["note"] = reason + " فنفّذت سير العمل بالمدمج على جهاز الكلود يا صاحبي 🔀"
    out["fallback"] = True
    return out


def n8n_webhook(path, payload=None):
    """نداء Webhook n8n الداخلي من الشات عبر الجهاز (توكن الجهاز هو الحماية)."""
    st = ensure_n8n()
    if st["state"] != "running":
        return _builtin_fallback(
            path, payload,
            st.get("note") or "n8n الحقيقي لسه بيجهّز.")
    safe = re.sub(r"[^a-z0-9\-_/]", "", (path or "assistant").lower())
    req = urllib.request.Request(
        N8N_INTERNAL + "/webhook/" + safe, method="POST",
        data=json.dumps(payload or {}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read(512 * 1024).decode("utf-8", "replace")
    except _urlerr.HTTPError as e:
        # 404 = سير العمل مش مفعّل/مش موجود في n8n الحقيقي لسه:
        # ما نرميش خطأ للمستخدم، ننفّذ بالمدمج ونقول بصراحة.
        return _builtin_fallback(
            safe, payload,
            "n8n الحقيقي رد " + str(e.code) +
            " (سير العمل الافتراضي لسه مش مفعّل جواه).")
    except Exception as e:
        return _builtin_fallback(
            safe, payload,
            "ما وصلتش لـ n8n الحقيقي دلوقتي (" + str(e)[:80] + ").")
    try:
        body = json.loads(raw)
    except Exception:
        body = raw[:4000]
    return {"ok": True, "engine": "n8n-embedded", "workflow": safe,
            "message": (body.get("message") if isinstance(body, dict) else None)
                       or "سير عمل n8n خلص يا صاحبي 🔀", "result": body}


class N8nWebhookReq(BaseModel):
    path: str = "assistant"
    payload: dict = {}


@app.on_event("startup")
def _n8n_autostart():
    ensure_n8n()  # تنزيل n8n في الخلفية من أول إقلاع، من غير تعطيل


@app.get("/n8n/status")
def n8n_status_api(x_worker_token: str | None = Header(None),
                   authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    return ensure_n8n()


@app.post("/n8n/webhook")
def n8n_webhook_api(req: N8nWebhookReq, x_worker_token: str | None = Header(None),
                    authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    return n8n_webhook(req.path, req.payload)





# ---------------- قناة يوتيوب: YouTube Data API v3 ----------------
# يوتيوب مالوش موصّل MCP رسمي من Google، فالربط هنا بالواجهة الرسمية
# YouTube Data API v3. الأسرار في أسرار جهاز الكلود بس (أو Script
# Properties لو السيرفر هيستخدمها)، عمرها ما تعدي على الشات أو الكود:
# YOUTUBE_API_KEY (بحث/بيانات عامة)، YOUTUBE_OAUTH_CLIENT_ID +
# YOUTUBE_OAUTH_CLIENT_SECRET + YOUTUBE_OAUTH_REFRESH_TOKEN (قناتك:
# رفع/تحديث)، YOUTUBE_CHANNEL_ID وYOUTUBE_OAUTH_REDIRECT_URI اختياريين.
# الرفع/النشر/التحديث بموافقة صريحة، والافتراضي خصوصية «خاص».
import hashlib as _yt_hashlib
import mimetypes as _yt_mimetypes
import secrets as _yt_secrets
import urllib.error as _yt_urlerror
import urllib.parse as _yt_urlparse

_YT_FILE = TMP / "youtube-channel.json"
_YT_API = "https://www.googleapis.com/youtube/v3"
_YT_SCOPES = ("https://www.googleapis.com/auth/youtube.upload "
              "https://www.googleapis.com/auth/youtube.force-ssl")
# تكاليف كوتا تقريبية بوحدات YouTube (قابلة للتغيير من Google):
# الحصة الافتراضية غالبًا ١٠٬٠٠٠ وحدة/يوم لكل مشروع.
YT_QUOTA_COSTS = {"search": 100, "list": 1, "upload": 1600, "update": 50}
YT_QUOTA_NOTE = ("كوتا YouTube Data API: الحصة الافتراضية غالبًا ١٠٬٠٠٠ "
                 "وحدة/يوم للمشروع (قابلة للتغيير/الزيادة بطلب من Google). "
                 "تكاليف تقريبية: بحث ١٠٠، قراءة ١، تحديث ٥٠، رفع ١٦٠٠ وحدة.")


def _yt_load():
    try:
        return json.loads(_YT_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _yt_save(data):
    _YT_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    try:
        _YT_FILE.chmod(0o600)
    except Exception:
        pass


def _yt_cfg():
    """إعدادات يوتيوب من أسرار الجهاز، والتوكنات المؤقتة من تخزينه."""
    saved = _yt_load()
    return {
        "api_key": os.environ.get("YOUTUBE_API_KEY", ""),
        "client_id": os.environ.get("YOUTUBE_OAUTH_CLIENT_ID", ""),
        "client_secret": os.environ.get("YOUTUBE_OAUTH_CLIENT_SECRET", ""),
        "refresh_token": (os.environ.get("YOUTUBE_OAUTH_REFRESH_TOKEN", "")
                          or saved.get("refresh_token", "")),
        "access_token": saved.get("access_token", ""),
        "channel_id": (os.environ.get("YOUTUBE_CHANNEL_ID", "")
                       or saved.get("channel_id", "")),
        "channel_title": saved.get("channel_title", ""),
        "redirect_uri": os.environ.get("YOUTUBE_OAUTH_REDIRECT_URI", ""),
    }


def _yt_http(method, url, payload=None, headers=None, form=False,
             raw=None, timeout=120):
    """نداء HTTP قابل للاستبدال في الاختبارات. بيرجع (status, headers, text)."""
    hdrs = dict(headers or {})
    data = raw
    if payload is not None:
        if form:
            data = _yt_urlparse.urlencode(payload).encode()
            hdrs.setdefault("Content-Type",
                            "application/x-www-form-urlencoded")
        else:
            data = json.dumps(payload).encode()
            hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except _yt_urlerror.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read().decode("utf-8", "replace")


def _yt_json(status, text, what):
    try:
        data = json.loads(text) if text else {}
    except Exception:
        data = {}
    if status >= 400:
        err = (data.get("error") or {})
        reason = ""
        errors = err.get("errors") or []
        if errors:
            reason = errors[0].get("reason", "")
        if reason in ("quotaExceeded", "dailyLimitExceeded"):
            raise HTTPException(429, "كوتا YouTube Data API خلصت النهارده "
                                     "يا صاحبي. " + YT_QUOTA_NOTE)
        raise HTTPException(502, "يوتيوب رفض " + what + " يا صاحبي ("
                                 + str(status) + ")"
                                 + (": " + reason if reason else "")
                                 + ". راجع الربط والصلاحيات والكوتا.")
    return data


def _yt_access_token():
    cfg = _yt_cfg()
    if cfg["access_token"]:
        return cfg["access_token"]
    if not (cfg["client_id"] and cfg["client_secret"]
            and cfg["refresh_token"]):
        raise HTTPException(400, "قناة يوتيوب مش مربوطة OAuth لسه يا صاحبي. "
                                 "حط YOUTUBE_OAUTH_CLIENT_ID و"
                                 "YOUTUBE_OAUTH_CLIENT_SECRET في أسرار جهاز "
                                 "الكلود، وبعدين قولي «اربط قناة يوتيوب».")
    status, _, text = _yt_http(
        "POST", "https://oauth2.googleapis.com/token",
        {"client_id": cfg["client_id"],
         "client_secret": cfg["client_secret"],
         "refresh_token": cfg["refresh_token"],
         "grant_type": "refresh_token"}, form=True)
    data = _yt_json(status, text, "تجديد توكن يوتيوب")
    token = data.get("access_token", "")
    if not token:
        raise HTTPException(502, "Google ما رجعش توكن يوتيوب يا صاحبي، "
                                 "جرّب تربط القناة تاني.")
    saved = _yt_load()
    saved["access_token"] = token
    _yt_save(saved)
    return token


def _yt_api(path, params=None, oauth=False):
    cfg = _yt_cfg()
    params = dict(params or {})
    headers = {}
    if oauth:
        headers["Authorization"] = "Bearer " + _yt_access_token()
    elif cfg["api_key"]:
        params["key"] = cfg["api_key"]
    else:
        raise HTTPException(400, "محتاج YOUTUBE_API_KEY في أسرار جهاز "
                                 "الكلود للبحث/البيانات العامة، أو ربط "
                                 "OAuth لقناتك يا صاحبي.")
    url = _YT_API + path + "?" + _yt_urlparse.urlencode(params)
    status, _, text = _yt_http("GET", url, headers=headers)
    return _yt_json(status, text, "طلب يوتيوب")


def youtube_status():
    cfg = _yt_cfg()
    out = {"ok": True,
           "api_key_set": bool(cfg["api_key"]),
           "oauth_client_set": bool(cfg["client_id"]
                                    and cfg["client_secret"]),
           "oauth_connected": bool(cfg["refresh_token"]
                                   or cfg["access_token"]),
           "channel_id": cfg["channel_id"],
           "channel_title": cfg["channel_title"],
           "quota": YT_QUOTA_NOTE,
           "quota_costs": YT_QUOTA_COSTS}
    try:
        if out["oauth_connected"]:
            data = _yt_api("/channels",
                           {"part": "snippet,statistics", "mine": "true"},
                           oauth=True)
        elif cfg["channel_id"] and cfg["api_key"]:
            data = _yt_api("/channels",
                           {"part": "snippet,statistics",
                            "id": cfg["channel_id"]})
        else:
            data = {}
        items = data.get("items") or []
        if items:
            ch = items[0]
            out["channel_id"] = ch.get("id", out["channel_id"])
            out["channel_title"] = ((ch.get("snippet") or {})
                                    .get("title", out["channel_title"]))
            out["statistics"] = ch.get("statistics") or {}
            saved = _yt_load()
            saved["channel_id"] = out["channel_id"]
            saved["channel_title"] = out["channel_title"]
            _yt_save(saved)
    except HTTPException as e:
        out["channel_error"] = str(e.detail)
    out["connected"] = bool(out["oauth_connected"] or out["channel_id"])
    return out


def youtube_connect_start(redirect_uri=""):
    cfg = _yt_cfg()
    redirect = (redirect_uri or cfg["redirect_uri"]).strip()
    if not (cfg["client_id"] and cfg["client_secret"]):
        raise HTTPException(400, "حط YOUTUBE_OAUTH_CLIENT_ID و"
                                 "YOUTUBE_OAUTH_CLIENT_SECRET في أسرار "
                                 "جهاز الكلود الأول يا صاحبي، وبعدين "
                                 "«اربط قناة يوتيوب».")
    if not redirect.startswith("https://"):
        raise HTTPException(400, "محتاج رابط رجوع OAuth https مضاف في "
                                 "Google Cloud (Authorized redirect URI) "
                                 "وحطه في YOUTUBE_OAUTH_REDIRECT_URI "
                                 "في أسرار جهاز الكلود يا صاحبي.")
    verifier = _yt_secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        _yt_hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = _yt_secrets.token_urlsafe(24)
    saved = _yt_load()
    saved["pending"] = {"state": state, "verifier": verifier,
                        "redirect_uri": redirect}
    _yt_save(saved)
    params = {"client_id": cfg["client_id"], "redirect_uri": redirect,
              "response_type": "code", "scope": _YT_SCOPES,
              "access_type": "offline", "prompt": "consent",
              "state": state, "code_challenge": challenge,
              "code_challenge_method": "S256"}
    return {"ok": True,
            "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth?"
                             + _yt_urlparse.urlencode(params),
            "note": "افتح رابط موافقة Google وسجل دخولك بنفسك ووافق على "
                    "صلاحيات يوتيوب، وبعدين الصق رابط الرجوع كله هنا."}


def youtube_connect_finish(code_or_url):
    cfg = _yt_cfg()
    saved = _yt_load()
    pending = saved.get("pending") or {}
    text = (code_or_url or "").strip()
    code, state = text, ""
    if "code=" in text:
        qs = _yt_urlparse.parse_qs(_yt_urlparse.urlparse(text).query)
        code = (qs.get("code") or [""])[0]
        state = (qs.get("state") or [""])[0]
    if not code:
        raise HTTPException(400, "ما لقيتش كود موافقة يوتيوب يا صاحبي، "
                                 "الصق رابط الرجوع كله بعد الموافقة.")
    if pending.get("state") and state and state != pending["state"]:
        raise HTTPException(400, "رابط الرجوع ده مش بتاع محاولة الربط "
                                 "دي يا صاحبي، جرّب «اربط قناة يوتيوب» تاني.")
    redirect = pending.get("redirect_uri") or cfg["redirect_uri"]
    status, _, body = _yt_http(
        "POST", "https://oauth2.googleapis.com/token",
        {"code": code, "client_id": cfg["client_id"],
         "client_secret": cfg["client_secret"],
         "redirect_uri": redirect,
         "code_verifier": pending.get("verifier", ""),
         "grant_type": "authorization_code"}, form=True)
    data = _yt_json(status, body, "إكمال ربط يوتيوب")
    if not data.get("access_token"):
        raise HTTPException(502, "Google ما رجعش توكن يوتيوب يا صاحبي.")
    saved.pop("pending", None)
    saved["access_token"] = data["access_token"]
    if data.get("refresh_token"):
        saved["refresh_token"] = data["refresh_token"]
    _yt_save(saved)
    st = youtube_status()
    return {"ok": True, "connected": True,
            "channel_id": st.get("channel_id", ""),
            "channel_title": st.get("channel_title", ""),
            "note": "قناة يوتيوب اتربطت 📺✅ التوكن محفوظ على جهاز "
                    "الكلود بس. عشان الربط يفضل بعد إعادة التشغيل، "
                    "حط refresh token في سر YOUTUBE_OAUTH_REFRESH_TOKEN "
                    "من إعدادات الجهاز (مش في الشات)."}


def youtube_search(query, max_results=10):
    q = (query or "").strip()
    if not q:
        raise HTTPException(400, "ابحث عن إيه في يوتيوب يا صاحبي؟")
    cfg = _yt_cfg()
    data = _yt_api("/search",
                   {"part": "snippet", "q": q, "type": "video",
                    "maxResults": max(1, min(25, int(max_results or 10)))},
                   oauth=not cfg["api_key"])
    out = []
    for item in data.get("items") or []:
        sn = item.get("snippet") or {}
        vid = (item.get("id") or {}).get("videoId", "")
        out.append({"video_id": vid, "title": sn.get("title", ""),
                    "channel": sn.get("channelTitle", ""),
                    "published_at": sn.get("publishedAt", ""),
                    "url": "https://www.youtube.com/watch?v=" + vid})
    return {"ok": True, "query": q, "results": out,
            "quota_cost": YT_QUOTA_COSTS["search"], "quota": YT_QUOTA_NOTE}


def _yt_require_approval(approved, what):
    if not approved:
        raise HTTPException(403, what + " محتاج موافقتك الصريحة الأول "
                                     "يا صاحبي، مش هنفّذ من نفسي.")


def youtube_update(video_id, title="", description="", privacy="",
                   approved=False):
    _yt_require_approval(approved, "تحديث فيديو يوتيوب")
    vid = (video_id or "").strip()
    if not vid:
        raise HTTPException(400, "محتاج معرف/رابط الفيديو يا صاحبي.")
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{6,})", vid)
    if m:
        vid = m.group(1)
    cur = _yt_api("/videos", {"part": "snippet,status", "id": vid},
                  oauth=True)
    items = cur.get("items") or []
    if not items:
        raise HTTPException(404, "الفيديو ده مش موجود أو مش من قناتك "
                                 "يا صاحبي.")
    snippet = dict(items[0].get("snippet") or {})
    status_obj = dict(items[0].get("status") or {})
    if title.strip():
        snippet["title"] = title.strip()[:100]
    if description.strip():
        snippet["description"] = description.strip()[:5000]
    if privacy.strip():
        if privacy.strip() not in ("private", "unlisted", "public"):
            raise HTTPException(400, "الخصوصية لازم private/unlisted/"
                                     "public يا صاحبي.")
        status_obj["privacyStatus"] = privacy.strip()
    body = {"id": vid, "snippet": snippet, "status": status_obj}
    url = _YT_API + "/videos?" + _yt_urlparse.urlencode(
        {"part": "snippet,status"})
    status, _, text = _yt_http(
        "PUT", url, body,
        headers={"Authorization": "Bearer " + _yt_access_token()})
    data = _yt_json(status, text, "تحديث الفيديو")
    return {"ok": True, "video_id": data.get("id", vid),
            "url": "https://www.youtube.com/watch?v=" + vid,
            "privacy": (data.get("status") or {}).get("privacyStatus", ""),
            "quota_cost": YT_QUOTA_COSTS["update"]}


def youtube_upload(data_bytes, filename, title, description="",
                   privacy="private", approved=False):
    _yt_require_approval(approved, "رفع/نشر فيديو يوتيوب")
    if not data_bytes:
        raise HTTPException(400, "ارفع ملف الفيديو الأول يا صاحبي.")
    if len(data_bytes) > MAX_BYTES:
        raise HTTPException(413, "الفيديو كبير أوي على جهاز الكلود "
                                 "المجاني يا صاحبي.")
    privacy = (privacy or "private").strip()
    if privacy not in ("private", "unlisted", "public"):
        raise HTTPException(400, "الخصوصية لازم private/unlisted/public "
                                 "يا صاحبي.")
    mime = (_yt_mimetypes.guess_type(filename or "")[0] or "video/*")
    meta = {"snippet": {"title": (title or filename or "فيديو جديد")[:100],
                        "description": (description or "")[:5000]},
            "status": {"privacyStatus": privacy,
                       "selfDeclaredMadeForKids": False}}
    init_url = ("https://www.googleapis.com/upload/youtube/v3/videos?"
                + _yt_urlparse.urlencode(
                    {"uploadType": "resumable", "part": "snippet,status"}))
    status, headers, text = _yt_http(
        "POST", init_url, meta,
        headers={"Authorization": "Bearer " + _yt_access_token(),
                 "X-Upload-Content-Length": str(len(data_bytes)),
                 "X-Upload-Content-Type": mime}, timeout=120)
    _yt_json(status, text, "بدء رفع الفيديو")
    location = headers.get("Location") or headers.get("location") or ""
    if not location:
        raise HTTPException(502, "يوتيوب ما رجعش رابط إكمال الرفع يا صاحبي.")
    status, _, text = _yt_http(
        "PUT", location, raw=data_bytes,
        headers={"Content-Type": mime}, timeout=900)
    data = _yt_json(status, text, "رفع الفيديو")
    vid = data.get("id", "")
    return {"ok": True, "video_id": vid,
            "url": "https://www.youtube.com/watch?v=" + vid if vid else "",
            "privacy": privacy, "quota_cost": YT_QUOTA_COSTS["upload"],
            "note": "الفيديو اترفع بخصوصية «" + privacy + "» يا صاحبي 📺"}


def youtube_disconnect():
    saved = _yt_load()
    for k in ("access_token", "refresh_token", "pending"):
        saved.pop(k, None)
    _yt_save(saved)
    return {"ok": True,
            "note": "فصلت قناة يوتيوب من جهاز الكلود يا صاحبي. لو "
                    "التوكنات في أسرار الجهاز، شيلها من هناك كمان."}


@app.post("/youtube")
async def youtube_api(action: str = Form("status"),
                      query: str = Form(""), code: str = Form(""),
                      redirect_uri: str = Form(""),
                      video_id: str = Form(""), title: str = Form(""),
                      description: str = Form(""),
                      privacy: str = Form("private"),
                      approved: bool = Form(False),
                      file: UploadFile | None = File(None),
                      x_worker_token: str | None = Header(None),
                      authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    if action == "status":
        return youtube_status()
    if action == "connect_start":
        return youtube_connect_start(redirect_uri)
    if action == "connect_finish":
        return youtube_connect_finish(code)
    if action == "search":
        return youtube_search(query)
    if action == "update":
        return youtube_update(video_id, title, description, privacy,
                              approved)
    if action == "upload":
        data = await read_upload(file) if file else b""
        return youtube_upload(data, file.filename if file else "",
                              title, description, privacy, approved)
    if action == "disconnect":
        return youtube_disconnect()
    raise HTTPException(400, "أكشن يوتيوب مش معروف يا صاحبي: " + action)



# ---------------- موصلات MCP رسمية (OAuth) ----------------
# نفس حركة الموصلات الرسمية: الخادم الرسمي للخدمة (Canva أولًا) بيكلم
# عميل MCP هنا على جهاز الكلود، والمستخدم يوافق مرة واحدة في متصفحه
# (OAuth 2.1 + PKCE + تسجيل عميل ديناميكي DCR). كلمة السر عمرها ما
# بتوصلنا، والتوكنات مكانها أسرار الجهاز (CANVA_MCP_ACCESS_TOKEN /
# CANVA_MCP_REFRESH_TOKEN) أو تخزين الجهاز المؤقت بعد الربط — مش الشات
# ولا الكود ولا الريبو. حدود صريحة: بعض الخدمات (Canva منها) ممكن
# تطلب إدراج رابط الرجوع (redirect URI) في قائمة سماح لعملاء مخصصين،
# فالربط ممكن يقف عند خطوة الموافقة لحد ما الرابط يتسمح له؛ والتخزين
# المؤقت على الاستضافة المجانية بيضيع مع إعادة التشغيل، فالتوكن الدائم
# مكانه الأسرار. البديل المدمج (بوستر canvas) شغال دايمًا لو مش مربوط.
import hashlib as _hashlib
import secrets as _secrets
import time as _time
import urllib.error as _urlerror
import urllib.parse as _urlparse

MCP_CONNECTORS = {
    "gmail": {"name": "Gmail", "endpoint": os.environ.get("GMAIL_MCP_URL", "https://gmailmcp.googleapis.com/mcp/v1"), "scopes": "", "category": "Google Workspace", "note": "يحتاج مشروع Google Cloud وتفعيل Gmail MCP API وOAuth client خاص", "env_access": "GMAIL_MCP_ACCESS_TOKEN", "env_refresh": "GMAIL_MCP_REFRESH_TOKEN"},
    "google-drive": {"name": "Google Drive", "endpoint": os.environ.get("GOOGLE_DRIVE_MCP_URL", "https://drivemcp.googleapis.com/mcp/v1"), "scopes": "", "category": "Google Workspace", "note": "يحتاج مشروع Google Cloud وتفعيل Drive MCP API وOAuth client خاص", "env_access": "GOOGLE_DRIVE_MCP_ACCESS_TOKEN", "env_refresh": "GOOGLE_DRIVE_MCP_REFRESH_TOKEN"},
    "google-docs": {"name": "Google Docs", "endpoint": os.environ.get("GOOGLE_DOCS_MCP_URL", "https://docsmcp.googleapis.com/mcp/v1"), "scopes": "", "category": "Google Workspace", "note": "يحتاج مشروع Google Cloud وOAuth client خاص", "env_access": "GOOGLE_DOCS_MCP_ACCESS_TOKEN", "env_refresh": "GOOGLE_DOCS_MCP_REFRESH_TOKEN"},
    "google-sheets": {"name": "Google Sheets", "endpoint": os.environ.get("GOOGLE_SHEETS_MCP_URL", "https://sheetsmcp.googleapis.com/mcp/v1"), "scopes": "", "category": "Google Workspace", "note": "يحتاج مشروع Google Cloud وOAuth client خاص", "env_access": "GOOGLE_SHEETS_MCP_ACCESS_TOKEN", "env_refresh": "GOOGLE_SHEETS_MCP_REFRESH_TOKEN"},
    "google-slides": {"name": "Google Slides", "endpoint": os.environ.get("GOOGLE_SLIDES_MCP_URL", "https://slidesmcp.googleapis.com/mcp/v1"), "scopes": "", "category": "Google Workspace", "note": "يحتاج مشروع Google Cloud وOAuth client خاص", "env_access": "GOOGLE_SLIDES_MCP_ACCESS_TOKEN", "env_refresh": "GOOGLE_SLIDES_MCP_REFRESH_TOKEN"},
    "google-calendar": {"name": "Google Calendar", "endpoint": os.environ.get("GOOGLE_CALENDAR_MCP_URL", "https://calendarmcp.googleapis.com/mcp/v1"), "scopes": "", "category": "Google Workspace", "note": "يحتاج مشروع Google Cloud وOAuth client خاص", "env_access": "GOOGLE_CALENDAR_MCP_ACCESS_TOKEN", "env_refresh": "GOOGLE_CALENDAR_MCP_REFRESH_TOKEN"},
    "google-chat": {"name": "Google Chat", "endpoint": os.environ.get("GOOGLE_CHAT_MCP_URL", "https://chatmcp.googleapis.com/mcp/v1"), "scopes": "", "category": "Google Workspace", "note": "يحتاج مشروع Google Cloud وOAuth client خاص", "env_access": "GOOGLE_CHAT_MCP_ACCESS_TOKEN", "env_refresh": "GOOGLE_CHAT_MCP_REFRESH_TOKEN"},
    "google-tasks": {"name": "Google Tasks", "endpoint": os.environ.get("GOOGLE_TASKS_MCP_URL", "https://tasksmcp.googleapis.com/mcp/v1"), "scopes": "", "category": "Google Workspace", "note": "يحتاج مشروع Google Cloud وOAuth client خاص", "env_access": "GOOGLE_TASKS_MCP_ACCESS_TOKEN", "env_refresh": "GOOGLE_TASKS_MCP_REFRESH_TOKEN"},
    "canva": {"name": "Canva", "endpoint": os.environ.get("CANVA_MCP_URL", "https://mcp.canva.com/mcp"), "scopes": "profile:read design:meta:read design:content:read design:content:write asset:read asset:write folder:read brandkit:read", "category": "تصميم", "note": "OAuth؛ بعض الأدوات Pro/رصيد AI", "env_access": "CANVA_MCP_ACCESS_TOKEN", "env_refresh": "CANVA_MCP_REFRESH_TOKEN"},
    "figma": {"name": "Figma", "endpoint": os.environ.get("FIGMA_MCP_URL", "https://mcp.figma.com/mcp"), "scopes": "", "category": "تصميم", "note": "OAuth؛ قد يقتصر على عملاء معتمدين/مقاعد مدفوعة", "env_access": "FIGMA_MCP_ACCESS_TOKEN", "env_refresh": "FIGMA_MCP_REFRESH_TOKEN"},
    "notion": {"name": "Notion", "endpoint": os.environ.get("NOTION_MCP_URL", "https://mcp.notion.com/mcp"), "scopes": "", "category": "شغل وملاحظات", "note": "OAuth", "env_access": "NOTION_MCP_ACCESS_TOKEN", "env_refresh": "NOTION_MCP_REFRESH_TOKEN"},
    "slack": {"name": "Slack", "endpoint": os.environ.get("SLACK_MCP_URL", "https://mcp.slack.com/mcp"), "scopes": "", "category": "شغل وملاحظات", "note": "OAuth وموافقة مساحة العمل", "env_access": "SLACK_MCP_ACCESS_TOKEN", "env_refresh": "SLACK_MCP_REFRESH_TOKEN"},
    "zoom": {"name": "Zoom", "endpoint": os.environ.get("ZOOM_MCP_URL", "https://mcp.zoom.us/"), "scopes": "", "category": "شغل وملاحظات", "note": "OAuth؛ غالبًا خطة مدفوعة", "env_access": "ZOOM_MCP_ACCESS_TOKEN", "env_refresh": "ZOOM_MCP_REFRESH_TOKEN"},
    "asana": {"name": "Asana", "endpoint": os.environ.get("ASANA_MCP_URL", "https://mcp.asana.com/v2/mcp"), "scopes": "", "category": "شغل وملاحظات", "note": "OAuth؛ قد يحتاج تطبيقًا مسجلًا مسبقًا", "env_access": "ASANA_MCP_ACCESS_TOKEN", "env_refresh": "ASANA_MCP_REFRESH_TOKEN"},
    "monday": {"name": "monday.com", "endpoint": os.environ.get("MONDAY_MCP_URL", "https://mcp.monday.com/mcp"), "scopes": "", "category": "شغل وملاحظات", "note": "OAuth أو API token", "env_access": "MONDAY_MCP_ACCESS_TOKEN", "env_refresh": "MONDAY_MCP_REFRESH_TOKEN"},
    "clickup": {"name": "ClickUp", "endpoint": os.environ.get("CLICKUP_MCP_URL", "https://mcp.clickup.com/mcp"), "scopes": "", "category": "شغل وملاحظات", "note": "OAuth؛ حدود خطة مجانية", "env_access": "CLICKUP_MCP_ACCESS_TOKEN", "env_refresh": "CLICKUP_MCP_REFRESH_TOKEN"},
    "linear": {"name": "Linear", "endpoint": os.environ.get("LINEAR_MCP_URL", "https://mcp.linear.app/mcp"), "scopes": "", "category": "شغل وملاحظات", "note": "OAuth", "env_access": "LINEAR_MCP_ACCESS_TOKEN", "env_refresh": "LINEAR_MCP_REFRESH_TOKEN"},
    "atlassian": {"name": "Atlassian (Jira/Confluence)", "endpoint": os.environ.get("ATLASSIAN_MCP_URL", "https://mcp.atlassian.com/v2/mcp"), "scopes": "", "category": "شغل وملاحظات", "note": "OAuth وموافقة المؤسسة", "env_access": "ATLASSIAN_MCP_ACCESS_TOKEN", "env_refresh": "ATLASSIAN_MCP_REFRESH_TOKEN"},
    "github": {"name": "GitHub", "endpoint": os.environ.get("GITHUB_MCP_URL", "https://api.githubcopilot.com/mcp/"), "scopes": "", "category": "برمجة", "note": "OAuth أو PAT", "env_access": "GITHUB_MCP_ACCESS_TOKEN", "env_refresh": "GITHUB_MCP_REFRESH_TOKEN"},
    "gitlab": {"name": "GitLab", "endpoint": os.environ.get("GITLAB_MCP_URL", "https://gitlab.com/api/v4/mcp"), "scopes": "", "category": "برمجة", "note": "OAuth/حساب GitLab", "env_access": "GITLAB_MCP_ACCESS_TOKEN", "env_refresh": "GITLAB_MCP_REFRESH_TOKEN"},
    "sentry": {"name": "Sentry", "endpoint": os.environ.get("SENTRY_MCP_URL", "https://mcp.sentry.dev/mcp"), "scopes": "", "category": "برمجة", "note": "OAuth", "env_access": "SENTRY_MCP_ACCESS_TOKEN", "env_refresh": "SENTRY_MCP_REFRESH_TOKEN"},
    "vercel": {"name": "Vercel", "endpoint": os.environ.get("VERCEL_MCP_URL", "https://mcp.vercel.com"), "scopes": "", "category": "برمجة", "note": "OAuth", "env_access": "VERCEL_MCP_ACCESS_TOKEN", "env_refresh": "VERCEL_MCP_REFRESH_TOKEN"},
    "cloudflare": {"name": "Cloudflare", "endpoint": os.environ.get("CLOUDFLARE_MCP_URL", "https://mcp.cloudflare.com/mcp"), "scopes": "", "category": "برمجة", "note": "OAuth", "env_access": "CLOUDFLARE_MCP_ACCESS_TOKEN", "env_refresh": "CLOUDFLARE_MCP_REFRESH_TOKEN"},
    "huggingface": {"name": "Hugging Face", "endpoint": os.environ.get("HUGGINGFACE_MCP_URL", "https://huggingface.co/mcp"), "scopes": "", "category": "برمجة", "note": "بحث عام متاح؛ حساب للعمليات الخاصة", "env_access": "HUGGINGFACE_MCP_ACCESS_TOKEN", "env_refresh": "HUGGINGFACE_MCP_REFRESH_TOKEN"},
    "supabase": {"name": "Supabase", "endpoint": os.environ.get("SUPABASE_MCP_URL", "https://mcp.supabase.com/mcp"), "scopes": "", "category": "بيانات", "note": "OAuth؛ حصر المشروع موصى به", "env_access": "SUPABASE_MCP_ACCESS_TOKEN", "env_refresh": "SUPABASE_MCP_REFRESH_TOKEN"},
    "neon": {"name": "Neon", "endpoint": os.environ.get("NEON_MCP_URL", "https://mcp.neon.tech/mcp"), "scopes": "", "category": "بيانات", "note": "OAuth", "env_access": "NEON_MCP_ACCESS_TOKEN", "env_refresh": "NEON_MCP_REFRESH_TOKEN"},
    "airtable": {"name": "Airtable", "endpoint": os.environ.get("AIRTABLE_MCP_URL", "https://mcp.airtable.com/mcp"), "scopes": "", "category": "بيانات", "note": "OAuth أو personal token", "env_access": "AIRTABLE_MCP_ACCESS_TOKEN", "env_refresh": "AIRTABLE_MCP_REFRESH_TOKEN"},
    "box": {"name": "Box", "endpoint": os.environ.get("BOX_MCP_URL", "https://mcp.box.com"), "scopes": "", "category": "بيانات", "note": "OAuth؛ غالبًا Business فأعلى", "env_access": "BOX_MCP_ACCESS_TOKEN", "env_refresh": "BOX_MCP_REFRESH_TOKEN"},
    "hubspot": {"name": "HubSpot", "endpoint": os.environ.get("HUBSPOT_MCP_URL", "https://mcp.hubspot.com"), "scopes": "", "category": "مبيعات ودعم", "note": "OAuth؛ بعض الأدوات مدفوعة", "env_access": "HUBSPOT_MCP_ACCESS_TOKEN", "env_refresh": "HUBSPOT_MCP_REFRESH_TOKEN"},
    "salesforce": {"name": "Salesforce", "endpoint": os.environ.get("SALESFORCE_MCP_URL", "https://api.salesforce.com/platform/mcp/v1"), "scopes": "", "category": "مبيعات ودعم", "note": "OAuth وإعداد مؤسسة Salesforce", "env_access": "SALESFORCE_MCP_ACCESS_TOKEN", "env_refresh": "SALESFORCE_MCP_REFRESH_TOKEN"},
    "intercom": {"name": "Intercom", "endpoint": os.environ.get("INTERCOM_MCP_URL", "https://mcp.intercom.com/mcp"), "scopes": "", "category": "مبيعات ودعم", "note": "OAuth أو token", "env_access": "INTERCOM_MCP_ACCESS_TOKEN", "env_refresh": "INTERCOM_MCP_REFRESH_TOKEN"},
    "stripe": {"name": "Stripe", "endpoint": os.environ.get("STRIPE_MCP_URL", "https://mcp.stripe.com"), "scopes": "", "category": "دفع وتجارة", "note": "OAuth أو مفتاح مقيد؛ موافقة قبل أي دفع/استرداد", "env_access": "STRIPE_MCP_ACCESS_TOKEN", "env_refresh": "STRIPE_MCP_REFRESH_TOKEN"},
    "paypal": {"name": "PayPal", "endpoint": os.environ.get("PAYPAL_MCP_URL", "https://mcp.paypal.com/mcp"), "scopes": "", "category": "دفع وتجارة", "note": "OAuth/بيانات تاجر؛ موافقة قبل أي عملية مالية", "env_access": "PAYPAL_MCP_ACCESS_TOKEN", "env_refresh": "PAYPAL_MCP_REFRESH_TOKEN"},
    "shopify": {"name": "Shopify", "endpoint": os.environ.get("SHOPIFY_MCP_URL", ""), "scopes": "", "category": "دفع وتجارة", "note": "لا رابط عام ثابت منشور؛ التثبيت من دليل تطبيقات المساعد أو Dev MCP محلي", "env_access": "SHOPIFY_MCP_ACCESS_TOKEN", "env_refresh": "SHOPIFY_MCP_REFRESH_TOKEN"},
    "square": {"name": "Square", "endpoint": os.environ.get("SQUARE_MCP_URL", "https://mcp.squareup.com/mcp"), "scopes": "", "category": "دفع وتجارة", "note": "OAuth؛ موافقة قبل أي عملية مالية", "env_access": "SQUARE_MCP_ACCESS_TOKEN", "env_refresh": "SQUARE_MCP_REFRESH_TOKEN"},
    "zapier": {"name": "Zapier", "endpoint": os.environ.get("ZAPIER_MCP_URL", "https://mcp.zapier.com/api/v1/connect"), "scopes": "", "category": "أتمتة", "note": "OAuth أو token؛ حدود خطة مجانية", "env_access": "ZAPIER_MCP_ACCESS_TOKEN", "env_refresh": "ZAPIER_MCP_REFRESH_TOKEN"},
}
_MCP_FILE = TMP / "mcp-connectors.json"
_MCP_PENDING = {}

# موصلات عامة لأي موقع عنده خادم MCP رسمي: المستخدم يضيفه برابطه من
# الشات («ضيف موصل MCP اسمه كذا رابطه https://...»)، فيتسجل هنا ويشتغل
# بنفس اكتشاف OAuth/DCR وPKCE والأدوات. شرط أساسي: الموقع نفسه يكون
# موفّر خادم MCP رسمي وموافق على عملاء MCP (OAuth) — لو الموقع ما عندوش
# MCP رسمي، البديل موظف المتصفح بحساب العمل. لا شراكة خاصة مطلوبة مننا،
# لكن موافقة الخدمة نفسها (تسجيل العميل/رابط الرجوع) قرارها هي.
_MCP_BLOCKED_HOSTS = ("chatgpt.com", "chat.openai.com", "gemini.google.com",
                      "aistudio.google.com", "web.whatsapp.com", "claude.ai")


def _mcp_registry():
    """كل الموصلات: المدمجة (Canva) + اللي ضافها المستخدم برابطها."""
    reg = {k: dict(v, builtin=True) for k, v in MCP_CONNECTORS.items()}
    for key, rec in (_mcp_load().get("_registry") or {}).items():
        if key not in reg and isinstance(rec, dict) and rec.get("endpoint"):
            reg[key] = {"name": rec.get("name") or key,
                        "endpoint": rec["endpoint"],
                        "scopes": rec.get("scopes") or "",
                        "env_access": "MCP_" + key.upper() + "_ACCESS_TOKEN",
                        "env_refresh": "MCP_" + key.upper() + "_REFRESH_TOKEN",
                        "builtin": False}
    return reg


def _mcp_conn(key):
    reg = _mcp_registry()
    if key not in reg:
        raise HTTPException(404, "موصل MCP «" + key + "» مش معروف يا صاحبي، "
                                 "ضيفه الأول بـ«ضيف موصل MCP اسمه كذا رابطه كذا».")
    return reg[key]


def _mcp_slug(name, endpoint):
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    if not slug:
        host = _urlparse.urlparse(endpoint).hostname or "mcp"
        slug = re.sub(r"[^a-z0-9]+", "-", host.split(".")[0].lower()).strip("-")
    return slug or "mcp"


def mcp_add(name, endpoint, scopes=""):
    """إضافة خادم MCP رسمي برابطه. https بس، وممنوع مواقع AI/واتساب
    والعناوين الداخلية (حماية من SSRF)."""
    endpoint = (endpoint or "").strip()
    parsed = _urlparse.urlparse(endpoint)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        raise HTTPException(400, "رابط خادم MCP لازم يكون https كامل يا صاحبي، "
                                 "زي https://mcp.example.com/mcp")
    if host in ("localhost",) or re.match(
            r"^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.)", host):
        raise HTTPException(400, "العنوان ده داخلي ومش هينفع موصل MCP يا صاحبي")
    if any(host == b or host.endswith("." + b) for b in _MCP_BLOCKED_HOSTS):
        raise HTTPException(403, "الموقع ده ما ينفعش يبقى موصل MCP عندنا يا صاحبي "
                                 "(ذكاء اصطناعي/واتساب شخصي معمولين للإنسان)")
    key = _mcp_slug(name, endpoint)
    data = _mcp_load()
    reg = data.setdefault("_registry", {})
    if key in MCP_CONNECTORS or key in reg:
        raise HTTPException(409, "موصل MCP «" + key + "» موجود أصلًا يا صاحبي، "
                                 "قولي «اربط موصل " + key + "» أو امسحه الأول.")
    reg[key] = {"name": (name or key).strip(), "endpoint": endpoint,
                "scopes": (scopes or "").strip(),
                "added_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime())}
    _mcp_save(data)
    return {"ok": True, "connector": key, "name": reg[key]["name"],
            "endpoint": endpoint,
            "note": "ضفت موصل MCP «" + reg[key]["name"] + "» يا صاحبي 🔌 "
                    "قولي «اربط موصل " + key + "» وأفتح لك موافقة OAuth "
                    "من الموقع نفسه. لو الموقع ما عندوش MCP رسمي أو رفض "
                    "تسجيل العميل، البديل موظف المتصفح بحساب العمل."}


def mcp_remove(key):
    if key in MCP_CONNECTORS:
        raise HTTPException(400, "موصل «" + key + "» مدمج ومش بيتمسح يا صاحبي، "
                                 "افصله بس بـ«افصل " + key + " الرسمي».")
    data = _mcp_load()
    reg = data.get("_registry") or {}
    if key not in reg:
        raise HTTPException(404, "موصل MCP «" + key + "» مش موجود يا صاحبي")
    reg.pop(key, None)
    data.pop(key, None)
    _mcp_save(data)
    return {"ok": True, "removed": key,
            "note": "مسحت موصل MCP «" + key + "» وتوكنه من الجهاز يا صاحبي."}


def mcp_list():
    out = []
    for key in _mcp_registry():
        st = mcp_status(key)
        out.append({"connector": key, "name": st["name"],
                    "endpoint": st["endpoint"], "connected": st["connected"],
                    "builtin": key in MCP_CONNECTORS,
                    "category": st.get("category",""),
                    "note": st.get("note","")})
    return {"ok": True, "connectors": out,
            "note": "ضيف أي موقع عنده خادم MCP رسمي بـ«ضيف موصل MCP اسمه "
                    "كذا رابطه https://...» يا صاحبي."}


def _mcp_load():
    try:
        return json.loads(_MCP_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _mcp_save(data):
    try:
        _MCP_FILE.write_text(json.dumps(data), encoding="utf-8")
        os.chmod(_MCP_FILE, 0o600)
    except Exception:
        pass


def _mcp_http(url, payload=None, headers=None, form=False, timeout=60):
    """طلب HTTP بسيط يرجع (status, headers, body-text). قابل للاستبدال في الاختبار."""
    data = None
    hdrs = {"User-Agent": "personal-assistant-mcp/1.0",
            "Accept": "application/json, text/event-stream"}
    if headers:
        hdrs.update(headers)
    if payload is not None:
        if form:
            data = _urlparse.urlencode(payload).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(payload).encode()
            hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except _urlerror.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read().decode("utf-8", "replace")


def _mcp_discover(conn):
    """اكتشاف خادم التفويض من بيانات المورد المحمي (RFC 9728) أو الافتراضي."""
    endpoint = conn["endpoint"]
    origin = "{0.scheme}://{0.netloc}".format(_urlparse.urlparse(endpoint))
    issuer = origin
    status, _, body = _mcp_http(
        origin + "/.well-known/oauth-protected-resource", timeout=30)
    if status == 200:
        try:
            servers = json.loads(body).get("authorization_servers") or []
            if servers:
                issuer = servers[0].rstrip("/")
        except Exception:
            pass
    meta = {}
    for path in ("/.well-known/oauth-authorization-server",
                 "/.well-known/openid-configuration"):
        status, _, body = _mcp_http(issuer + path, timeout=30)
        if status == 200:
            try:
                meta = json.loads(body)
                break
            except Exception:
                pass
    return {
        "issuer": issuer,
        "authorize": meta.get("authorization_endpoint", issuer + "/authorize"),
        "token": meta.get("token_endpoint", issuer + "/token"),
        "register": meta.get("registration_endpoint", issuer + "/register"),
    }


def _mcp_tokens(key):
    conn = _mcp_conn(key)
    saved = _mcp_load().get(key, {})
    access = os.environ.get(conn["env_access"], "") or saved.get("access_token", "")
    refresh = os.environ.get(conn["env_refresh"], "") or saved.get("refresh_token", "")
    return access, refresh, saved


def mcp_status(key="canva"):
    conn = _mcp_conn(key)
    access, refresh, saved = _mcp_tokens(key)
    return {"ok": True, "connector": key, "name": conn["name"],
            "endpoint": conn["endpoint"], "category": conn.get("category",""), "note": conn.get("note",""),
            "connected": bool(access or refresh),
            "token_source": ("secrets" if os.environ.get(conn["env_access"])
                             or os.environ.get(conn["env_refresh"])
                             else "device" if saved else "none"),
            "note": ("مربوط رسميًا بـ OAuth يا صاحبي، والتوكن في "
                     + ("أسرار الجهاز." if os.environ.get(conn["env_access"])
                        or os.environ.get(conn["env_refresh"])
                        else "تخزين جهاز الكلود المؤقت (بيضيع مع إعادة التشغيل، "
                             "الدائم مكانه الأسرار).")
                     if access or refresh else
                     "مش مربوط لسه يا صاحبي. قولي «اربط موصل " + key + "» "
                     "وأفتح لك موافقة OAuth من الموقع نفسه في متصفحك.")}


def _mcp_redirect_candidates(key, explicit=""):
    """روابط رجوع مدعومة بالترتيب. Canva بتقبل بس callbacks معتمدة
    مسبقًا أو 127.0.0.1 الشخصي؛ رابط GitHub Pages مش معتمد عندها
    فبيطلع Invalid redirect URI. عشان كده كانفا تبدأ بـ127.0.0.1
    (كود يدوي يتلصق في الشات)، وغيرها يبدأ بصفحة callback جهاز الكلود."""
    out = []
    def add(uri, kind):
        uri = (uri or "").strip()
        if uri and all(uri != u for u, _ in out):
            out.append((uri, kind))
    add(explicit or os.environ.get("MCP_REDIRECT_URI", ""), "configured")
    worker = (os.environ.get("WORKER_PUBLIC_URL", "")
              or (("https://" + os.environ["SPACE_HOST"])
                  if os.environ.get("SPACE_HOST") else ""))
    worker_cb = worker.rstrip("/") + "/oauth/callback" if worker else ""
    local = "http://127.0.0.1:8765/oauth/callback"
    if key == "canva":
        add(local, "localhost")
        add(worker_cb, "worker")
    else:
        add(worker_cb, "worker")
        add(local, "localhost")
    return out


def mcp_connect_start(key="canva", redirect_uri=""):
    """بدء ربط OAuth: DCR يسجّل نفس redirect_uri اللي في رابط الموافقة
    بالحرف، ويتحقق من رد التسجيل، ولو مرشح اترفض يجرّب اللي بعده.
    عميل محفوظ من محاولة قديمة برابط مختلف ما يتعادش استخدامه أبدًا."""
    conn = _mcp_conn(key)
    disc = _mcp_discover(conn)
    saved = _mcp_load().get(key, {})
    errors = []
    client_id = redirect = kind = ""
    for cand, cand_kind in _mcp_redirect_candidates(key, redirect_uri):
        if (saved.get("client_id")
                and saved.get("registered_redirect") == cand):
            client_id, redirect, kind = saved["client_id"], cand, cand_kind
            break
        status, _, body = _mcp_http(disc["register"], {
            "client_name": "مساعدي الشخصي",
            "redirect_uris": [cand],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            **({"scope": conn["scopes"]} if conn.get("scopes") else {}),
        }, timeout=30)
        if status not in (200, 201):
            errors.append(cand + " ← " + str(status) + " " + body[:120])
            continue
        try:
            reg = json.loads(body)
            cid = reg["client_id"]
        except Exception:
            errors.append(cand + " ← رد تسجيل مش مفهوم")
            continue
        registered = reg.get("redirect_uris") or []
        if registered and cand not in registered:
            errors.append(cand + " ← التسجيل رجّع روابط مختلفة: "
                          + ", ".join(registered))
            continue
        client_id, redirect, kind = cid, cand, cand_kind
        data = _mcp_load()
        rec = data.setdefault(key, {})
        rec["client_id"] = client_id
        rec["registered_redirect"] = redirect
        _mcp_save(data)
        break
    if not client_id:
        raise HTTPException(502, "تسجيل عميل MCP عند " + conn["name"]
                            + " وقف يا صاحبي، ومش مربوط. الخطأ بالحرف: "
                            + " | ".join(errors)
                            + " — الخدمة ممكن طالبة اعتماد رابط الرجوع "
                              "مسبقًا (allowlist/waitlist).")
    verifier = _secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        _hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = _secrets.token_urlsafe(24)
    _MCP_PENDING[state] = {"key": key, "verifier": verifier,
                           "client_id": client_id, "redirect": redirect,
                           "token_url": disc["token"], "at": _time.time()}
    params = {"response_type": "code", "client_id": client_id,
              "redirect_uri": redirect,
              **({"scope": conn["scopes"]} if conn.get("scopes") else {}),
              "state": state, "code_challenge": challenge,
              "code_challenge_method": "S256",
              "resource": conn["endpoint"]}
    if kind == "localhost":
        note = ("افتح رابط الموافقة وسجل دخولك بنفسك ووافق. بعد الموافقة "
                "المتصفح هيروح لعنوان 127.0.0.1 وممكن يقول الصفحة مش "
                "بتفتح — ده طبيعي ومش غلطة: انسخ رابط الصفحة كله من "
                "شريط العنوان والصقه هنا في الشات وأكمل الربط. لو ظهر "
                "Invalid redirect URI يبقى لسه مش مربوط، ابعتلي نص "
                "الخطأ زي ما هو. كلمة سرك ما بتوصلناش أبدًا.")
    else:
        note = ("افتح رابط الموافقة وسجل دخولك بنفسك ووافق، وبعدين "
                "الصق رابط الرجوع أو الكود هنا في الشات وأكمل الربط. "
                "لو ظهر Invalid redirect URI يبقى لسه مش مربوط، "
                "ابعتلي نص الخطأ زي ما هو. كلمة سرك ما بتوصلناش أبدًا.")
    return {"ok": True, "connector": key, "name": conn["name"],
            "connected": False,
            "authorize_url": disc["authorize"] + "?" + _urlparse.urlencode(params),
            "redirect_uri": redirect, "redirect_kind": kind,
            "note": note}


def mcp_connect_finish(code_or_url, state=""):
    """إكمال الربط: تبديل الكود بتوكنات تتحفظ على الجهاز، مش في الشات."""
    text = (code_or_url or "").strip()
    code = text
    if "://" in text or "code=" in text:
        qs = _urlparse.parse_qs(_urlparse.urlparse(text).query)
        code = (qs.get("code") or [""])[0]
        state = state or (qs.get("state") or [""])[0]
    pending = _MCP_PENDING.pop(state, None) if state else None
    if pending is None and len(_MCP_PENDING) == 1:
        pending = _MCP_PENDING.pop(next(iter(_MCP_PENDING)))
    if not code or pending is None:
        raise HTTPException(400, "كود الربط أو حالته مش مظبوطة يا صاحبي، "
                                 "ابدأ الربط من الأول بـ«اربط موصل كذا».")
    status, _, body = _mcp_http(pending["token_url"], {
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": pending["redirect"],
        "client_id": pending["client_id"],
        "code_verifier": pending["verifier"],
    }, form=True, timeout=30)
    if status != 200:
        raise HTTPException(502, "تبديل كود OAuth وقف (" + str(status)
                            + ") يا صاحبي: " + body[:200])
    tok = json.loads(body)
    data = _mcp_load()
    rec = data.setdefault(pending["key"], {})
    rec.update({"access_token": tok.get("access_token", ""),
                "refresh_token": tok.get("refresh_token", ""),
                "expires_at": _time.time() + int(tok.get("expires_in", 3600)),
                "connected_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                               _time.gmtime())})
    _mcp_save(data)
    return {"ok": True, "connector": pending["key"], "connected": True,
            "note": "اتربط رسميًا يا صاحبي ✅ التوكن محفوظ على جهاز الكلود "
                    "مش في الشات. التخزين مؤقت على الاستضافة المجانية، "
                    "فلو عايزه دائم حط التوكن المتجدد في أسرار الجهاز "
                    "بنفسك (" + _mcp_conn(pending["key"])["env_refresh"] + ")."}


def _mcp_refresh(key):
    conn = _mcp_conn(key)
    _, refresh, saved = _mcp_tokens(key)
    if not refresh:
        return ""
    disc = _mcp_discover(conn)
    status, _, body = _mcp_http(disc["token"], {
        "grant_type": "refresh_token", "refresh_token": refresh,
        "client_id": saved.get("client_id", ""),
    }, form=True, timeout=30)
    if status != 200:
        return ""
    tok = json.loads(body)
    data = _mcp_load()
    rec = data.setdefault(key, {})
    rec.update({"access_token": tok.get("access_token", ""),
                "refresh_token": tok.get("refresh_token", refresh),
                "expires_at": _time.time() + int(tok.get("expires_in", 3600))})
    _mcp_save(data)
    return rec["access_token"]


def _mcp_parse_rpc(body):
    """رد MCP ممكن JSON أو SSE؛ نطلع آخر رسالة JSON-RPC فيها result/error."""
    text = (body or "").strip()
    candidates = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            candidates.append(line[5:].strip())
    if not candidates:
        candidates = [text]
    last = None
    for c in candidates:
        try:
            obj = json.loads(c)
        except Exception:
            continue
        if isinstance(obj, dict) and ("result" in obj or "error" in obj):
            last = obj
    return last


def mcp_call(key, method, params=None, timeout=120):
    """نداء JSON-RPC واحد على خادم MCP الرسمي مع جلسة وتجديد توكن."""
    conn = _mcp_conn(key)
    access, _, saved = _mcp_tokens(key)
    if saved.get("expires_at") and _time.time() > saved["expires_at"] - 60:
        access = _mcp_refresh(key) or access
    if not access:
        access = _mcp_refresh(key)
    if not access:
        raise HTTPException(401, conn["name"] + " الرسمي مش مربوط يا صاحبي، "
                                 "قولي «اربط موصل " + key + "» الأول.")
    session = saved.get("session_id", "")

    def rpc(mid, meth, prm, sid):
        headers = {"Authorization": "Bearer " + access,
                   "MCP-Protocol-Version": "2025-03-26"}
        if sid:
            headers["Mcp-Session-Id"] = sid
        payload = {"jsonrpc": "2.0", "method": meth, "params": prm or {}}
        if mid is not None:
            payload["id"] = mid
        st, hdrs, bd = _mcp_http(conn["endpoint"], payload,
                                  headers=headers, timeout=timeout)
        new_sid = hdrs.get("Mcp-Session-Id") or hdrs.get("mcp-session-id") or sid
        return st, new_sid, _mcp_parse_rpc(bd), bd

    if not session:
        st, session, obj, raw = rpc(1, "initialize", {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "مساعدي الشخصي", "version": "1.0"}}, "")
        if st == 401:
            access = _mcp_refresh(key)
            if access:
                return mcp_call(key, method, params, timeout)
        if not obj or "error" in obj:
            raise HTTPException(502, "تهيئة MCP عند " + conn["name"]
                                + " وقفت يا صاحبي: " + raw[:200])
        rpc(None, "notifications/initialized", {}, session)
        data = _mcp_load()
        data.setdefault(key, {})["session_id"] = session
        _mcp_save(data)
    st, session, obj, raw = rpc(2, method, params, session)
    if st == 401:
        data = _mcp_load()
        data.setdefault(key, {})["session_id"] = ""
        _mcp_save(data)
        if _mcp_refresh(key):
            return mcp_call(key, method, params, timeout)
        raise HTTPException(401, "توكن " + conn["name"]
                            + " انتهى يا صاحبي، اربطه من الأول.")
    if not obj:
        raise HTTPException(502, "رد MCP مش مفهوم يا صاحبي: " + raw[:200])
    if "error" in obj:
        raise HTTPException(502, "أداة " + conn["name"] + " ردت بخطأ يا صاحبي: "
                            + json.dumps(obj["error"], ensure_ascii=False)[:300])
    return obj.get("result") or {}


def mcp_tools(key="canva"):
    result = mcp_call(key, "tools/list", {})
    tools = result.get("tools") or []
    return {"ok": True, "connector": key,
            "tools": [{"name": t.get("name", ""),
                       "description": (t.get("description") or "")[:160]}
                      for t in tools]}


def _mcp_tool_text(result):
    parts = []
    for item in (result or {}).get("content") or []:
        if isinstance(item, dict) and item.get("text"):
            parts.append(item["text"])
    if (result or {}).get("structuredContent"):
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return "\n".join(parts)


def canva_mcp_design(brief, export_format="png"):
    """إنشاء تصميم بأدوات Canva الرسمية + متابعة المهمة + تصدير إن أمكن."""
    tools = [t["name"] for t in mcp_tools("canva")["tools"]]
    create = next((t for t in tools if "create" in t and "design" in t
                   and "brand" not in t), None)
    if not create:
        raise HTTPException(502, "أداة إنشاء التصميم مش ظاهرة في Canva MCP "
                                 "يا صاحبي، الأدوات المتاحة: " + "، ".join(tools[:12]))
    result = mcp_call("canva", "tools/call", {
        "name": create,
        "arguments": {"brief": brief,
                      "user_intent": "إنشاء تصميم طلب المستخدم في الشات"},
    }, timeout=300)
    text = _mcp_tool_text(result)
    job = re.search(r'"job_id"\s*:\s*"([^"]+)"', text)
    token_m = re.search(r'"continuation_token"\s*:\s*"([^"]+)"', text)
    poll_tool = next((t for t in tools if "get" in t and "create" in t
                      and "job" in t), None)
    tries = 0
    while job and poll_tool and tries < 20:
        _time.sleep(5)
        args = {"job_id": job.group(1)}
        if token_m:
            args["continuation_token"] = token_m.group(1)
        result = mcp_call("canva", "tools/call",
                          {"name": poll_tool, "arguments": args}, timeout=120)
        text = _mcp_tool_text(result)
        token_m = re.search(r'"continuation_token"\s*:\s*"([^"]+)"', text) or token_m
        if re.search(r'"status"\s*:\s*"(completed|success|done)"', text) \
                or "canva.com/design" in text:
            break
        if re.search(r'"status"\s*:\s*"(failed|error)"', text):
            raise HTTPException(502, "إنشاء تصميم Canva وقف يا صاحبي: " + text[:300])
        tries += 1
    link = re.search(r"https://www\.canva\.com/design/[^\s\"']+", text)
    design_id = re.search(r'"design_id"\s*:\s*"([^"]+)"', text)
    exported = ""
    export_tool = next((t for t in tools if "export" in t and "design" in t
                        and "format" not in t), None)
    if design_id and export_tool:
        try:
            exp = mcp_call("canva", "tools/call", {
                "name": export_tool,
                "arguments": {"design_id": design_id.group(1),
                              "format": {"type": export_format or "png"}},
            }, timeout=300)
            exp_text = _mcp_tool_text(exp)
            url = re.search(r"https://[^\s\"']+", exp_text)
            exported = url.group(0) if url else exp_text[:500]
        except Exception:
            exported = ""
    return {"ok": True, "engine": "canva-mcp-official",
            "design_url": link.group(0) if link else "",
            "design_id": design_id.group(1) if design_id else "",
            "export_url": exported, "text": text[:1500]}


def mcp_tool_call(key, tool, arguments=None, approved=False):
    """نداء أداة MCP رسمية بعد موافقة صريحة من المستخدم في الشات.
    Gemini بيخطط، الموظف بينفّذ الأداة دي بس، والموافقة شرط مكتوب."""
    if not approved:
        raise HTTPException(403, "نداء أداة MCP محتاج موافقتك الصريحة الأول "
                                 "يا صاحبي، دي من قيود الموظف المكتوبة.")
    if not (tool or "").strip():
        raise HTTPException(400, "اسم أداة MCP فاضي يا صاحبي")
    known = [t["name"] for t in mcp_tools(key)["tools"]]
    if tool not in known:
        raise HTTPException(404, "أداة «" + tool + "» مش في أدوات "
                            + _mcp_conn(key)["name"] + " الرسمية يا صاحبي، "
                            "المتاح: " + "، ".join(known[:15]))
    result = mcp_call(key, "tools/call",
                      {"name": tool, "arguments": arguments or {}},
                      timeout=300)
    return {"ok": True, "connector": key, "tool": tool,
            "text": _mcp_tool_text(result)[:4000],
            "result": result.get("structuredContent") or {}}


class McpReq(BaseModel):
    connector: str = "canva"
    # list|add|remove|status|connect_start|connect_finish|tools|call|design|disconnect
    action: str = "status"
    code: str = ""
    brief: str = ""
    redirect_uri: str = ""
    name: str = ""
    endpoint: str = ""
    scopes: str = ""
    tool: str = ""
    arguments: dict = {}
    approved: bool = False


@app.post("/mcp")
def mcp_api(req: McpReq, x_worker_token: str | None = Header(None),
            authorization: str | None = Header(None)):
    auth(x_worker_token, authorization)
    key = (req.connector or "canva").strip().lower()
    if req.action == "list":
        return mcp_list()
    if req.action == "add":
        return mcp_add(req.name, req.endpoint, req.scopes)
    if req.action == "remove":
        return mcp_remove(key)
    if req.action == "status":
        return mcp_status(key)
    if req.action == "connect_start":
        return mcp_connect_start(key, req.redirect_uri)
    if req.action == "connect_finish":
        return mcp_connect_finish(req.code)
    if req.action == "tools":
        return mcp_tools(key)
    if req.action == "call":
        return mcp_tool_call(key, req.tool, req.arguments, req.approved)
    if req.action == "design":
        if key != "canva":
            raise HTTPException(400, "التصميم الرسمي متاح لـ Canva بس دلوقتي يا صاحبي")
        if not req.approved:
            raise HTTPException(403, "إنشاء تصميم Canva الرسمي محتاج موافقتك "
                                     "الصريحة الأول يا صاحبي")
        return canva_mcp_design(req.brief)
    if req.action == "disconnect":
        _mcp_conn(key)
        data = _mcp_load()
        data.pop(key, None)
        _mcp_save(data)
        return {"ok": True, "disconnected": key,
                "note": "فصلت الموصل من الجهاز يا صاحبي، ولو التوكن في الأسرار شيله من هناك كمان."}
    raise HTTPException(400, "أكشن MCP مش معروف يا صاحبي: " + req.action)


@app.get("/oauth/callback")
def oauth_callback(code: str = "", state: str = "", error: str = ""):
    """صفحة رجوع OAuth على جهاز الكلود: تعرض الكود للنسخ في الشات بس،
    من غير حفظ ولا إرسال لأي مكان."""
    from fastapi.responses import HTMLResponse
    import html as _html
    if error:
        body = "<h2>الربط ما كملش</h2><p>الخطأ: " + _html.escape(error) + "</p>"
    elif code:
        full = "/oauth/callback?code=" + code + "&state=" + state
        body = ("<h2>انسخ الرابط ده والصقه في الشات</h2><p dir=ltr>"
                + _html.escape(full) + "</p>")
    else:
        body = "<h2>مفيش كود رجوع</h2>"
    return HTMLResponse("<html lang=ar dir=rtl><body>" + body + "</body></html>")


# Docker بقى مدفوع في Spaces، فالنسخة المجانية Gradio Blank + CPU Basic
# (أو ZeroGPU Free لو CPU Basic مقفول في الحساب). نفس الدوال اللي فوق،
# والتوكن أول مدخل في كل دالة عشان الشات يبعته مع طلب الـ queue.
# أسماء الـ API: health / bg_remove / enhance / transcribe / montage /
# voiceover / video_analyze / browser_task

try:
    import spaces  # ZeroGPU: لازم دالة @spaces.GPU وإلا الـ Space يقع
except Exception:
    class _Spaces:
        @staticmethod
        def GPU(fn=None, **kw):
            return fn if fn else (lambda f: f)
    spaces = _Spaces()


def _gr_check(token):
    """فحص التوكن جوه دوال Gradio (مفيش هيدرز في بروتوكول الـ queue)."""
    import gradio as gr
    try:
        auth(str(token or "").strip(), None)
    except HTTPException as e:
        raise gr.Error(str(e.detail))


def _gr_path(file):
    """مدخل ملف Gradio ممكن ييجي مسار نصي أو dict فيه path."""
    import gradio as gr
    path = file.get("path") if isinstance(file, dict) else file
    if not path or not Path(path).exists():
        raise gr.Error("الملف ما وصلش لجهاز الكلود يا صاحبي")
    if Path(path).stat().st_size > MAX_BYTES:
        raise gr.Error("الملف كبير أوي على جهاز الكلود المجاني يا صاحبي")
    return str(path)


def _gr_upload(path):
    return UploadFile(filename=Path(path).name, file=open(path, "rb"))


def _gr_save(data: bytes, suffix: str) -> str:
    import uuid
    out = TMP / f"gradio-{uuid.uuid4().hex}{suffix}"
    out.write_bytes(data)
    return str(out)


def _gr_run(coro):
    import asyncio
    import gradio as gr
    try:
        return asyncio.run(coro)
    except HTTPException as e:
        raise gr.Error(str(e.detail))


def gr_health(token):
    _gr_check(token)
    return json.dumps(health(), ensure_ascii=False)


@spaces.GPU
def gr_bg_remove(token, file, mode="studio", color="#ffffff"):
    _gr_check(token)
    resp = _gr_run(bg_remove(file=_gr_upload(_gr_path(file)),
                              mode=mode or "studio", color=color or "#ffffff",
                              x_worker_token=str(token).strip()))
    return _gr_save(resp.body, ".png" if (mode == "transparent") else ".jpg")


def gr_enhance(token, file, scale=2.0):
    _gr_check(token)
    resp = _gr_run(enhance(file=_gr_upload(_gr_path(file)),
                            scale=float(scale or 2.0),
                            x_worker_token=str(token).strip()))
    return _gr_save(resp.body, ".jpg")


@spaces.GPU
def gr_transcribe(token, file, language=""):
    _gr_check(token)
    result = _gr_run(transcribe(file=_gr_upload(_gr_path(file)),
                                 language=language or "",
                                 x_worker_token=str(token).strip()))
    return json.dumps(result, ensure_ascii=False)


def gr_montage(token, files, start=0, end=0, text=""):
    _gr_check(token)
    import gradio as gr
    if isinstance(files, (str, dict)):
        files = [files]
    if not files:
        raise gr.Error("ارفع فيديو الأول يا صاحبي")
    resp = _gr_run(montage(files=[_gr_upload(_gr_path(f)) for f in files],
                            start=float(start or 0), end=float(end or 0),
                            text=text or "", subtitles=None,
                            x_worker_token=str(token).strip()))
    return _gr_save(resp.body, ".mp4")


def gr_voiceover(token, text, speed=1.0):
    _gr_check(token)
    import gradio as gr
    try:
        resp = voiceover(VoiceReq(text=text or "", speed=float(speed or 1.0)),
                         x_worker_token=str(token).strip())
    except HTTPException as e:
        raise gr.Error(str(e.detail))
    return _gr_save(resp.body, ".wav")


def gr_video_analyze(token, url, frames=8, language=""):
    _gr_check(token)
    import gradio as gr
    try:
        result = video_analyze(
            VideoReq(url=url or "", frames=int(frames or 8),
                     language=language or ""),
            x_worker_token=str(token).strip())
    except HTTPException as e:
        raise gr.Error(str(e.detail))
    return json.dumps(result, ensure_ascii=False)


def gr_browser_task(token, url, steps_json="[]", approved=False,
                    employee_email="", employee_login=False,
                    browser="auto", task_hint=""):
    _gr_check(token)
    import gradio as gr
    try:
        steps = json.loads(steps_json or "[]")
        result = browser_task(
            BrowserReq(url=url or "", steps=steps, approved=bool(approved),
                       employee_email=employee_email or "",
                       employee_login=bool(employee_login),
                       browser=browser or "auto",
                       task_hint=task_hint or ""),
            x_worker_token=str(token).strip())
    except HTTPException as e:
        raise gr.Error(str(e.detail))
    except Exception as e:
        raise gr.Error(f"موظف المتصفح ما اشتغلش على نسخة Gradio المجانية يا صاحبي: {str(e)[:200]}")
    return json.dumps(result, ensure_ascii=False)


def gr_workflow_run(token, name="assistant", payload_json="{}"):
    _gr_check(token)
    import gradio as gr
    try:
        result = run_workflow(name or "assistant",
                              json.loads(payload_json or "{}"))
    except HTTPException as e:
        raise gr.Error(str(e.detail))
    return json.dumps(result, ensure_ascii=False)


def gr_workflow_list(token):
    _gr_check(token)
    return json.dumps({"ok": True, "workflows": sorted(_wf_load()),
                       "n8n": n8n_status()}, ensure_ascii=False)


def gr_n8n_webhook(token, path="assistant", payload_json="{}"):
    _gr_check(token)
    import gradio as gr
    try:
        result = n8n_webhook(path or "assistant",
                             json.loads(payload_json or "{}"))
    except HTTPException as e:
        raise gr.Error(str(e.detail))
    return json.dumps(result, ensure_ascii=False)


def gr_n8n_status(token):
    _gr_check(token)
    return json.dumps(ensure_n8n(), ensure_ascii=False)


def gr_mcp(token, action="status", code="", brief="", connector="canva",
           name="", endpoint="", tool="", arguments_json="{}",
           approved=False):
    _gr_check(token)
    import gradio as gr
    try:
        result = mcp_api(McpReq(
            connector=connector or "canva", action=action or "status",
            code=code or "", brief=brief or "", name=name or "",
            endpoint=endpoint or "", tool=tool or "",
            arguments=json.loads(arguments_json or "{}"),
            approved=bool(approved)), x_worker_token=token)
    except HTTPException as e:
        raise gr.Error(str(e.detail))
    return json.dumps(result, ensure_ascii=False)


def gr_youtube(token, action="status", query="", code="", redirect_uri="",
               video_id="", title="", description="", privacy="private",
               approved=False, file=None):
    _gr_check(token)
    import gradio as gr
    try:
        if action == "status":
            result = youtube_status()
        elif action == "connect_start":
            result = youtube_connect_start(redirect_uri or "")
        elif action == "connect_finish":
            result = youtube_connect_finish(code or "")
        elif action == "search":
            result = youtube_search(query or "")
        elif action == "update":
            result = youtube_update(video_id or "", title or "",
                                    description or "", privacy or "",
                                    bool(approved))
        elif action == "upload":
            path = _gr_path(file)
            result = youtube_upload(Path(path).read_bytes(),
                                    Path(path).name, title or "",
                                    description or "",
                                    privacy or "private", bool(approved))
        elif action == "disconnect":
            result = youtube_disconnect()
        else:
            raise HTTPException(400, "أكشن يوتيوب مش معروف يا صاحبي")
    except HTTPException as e:
        raise gr.Error(str(e.detail))
    return json.dumps(result, ensure_ascii=False)



def build_demo():
    import gradio as gr
    with gr.Blocks(title="مساعدي الشخصي — جهاز الكلود") as demo:
        gr.Markdown("# 🖥️ جهاز الكلود شغال يا صاحبي\n"
                    "الأدوات التقيلة هنا. حط كلمة سر الجهاز الأول، "
                    "وبعدين اختار الأداة. الشات بيكلم نفس الدوال دي لوحده.")
        token = gr.Textbox(label="كلمة سر جهاز الكلود (WORKER_SECRET)",
                           type="password")
        with gr.Tab("الحالة"):
            health_out = gr.Textbox(label="النتيجة")
            gr.Button("افحص الجهاز").click(
                gr_health, inputs=[token], outputs=[health_out],
                api_name="health")
        with gr.Tab("قص الخلفية"):
            bg_file = gr.File(label="الصورة", type="filepath")
            bg_mode = gr.Radio(["studio", "transparent", "color"],
                               value="studio", label="الخلفية")
            bg_color = gr.Textbox(value="#ffffff", label="لون الخلفية")
            bg_out = gr.File(label="النتيجة")
            gr.Button("غيّر الخلفية").click(
                gr_bg_remove, inputs=[token, bg_file, bg_mode, bg_color],
                outputs=[bg_out], api_name="bg_remove")
        with gr.Tab("تحسين صورة"):
            en_file = gr.File(label="الصورة", type="filepath")
            en_scale = gr.Slider(1, 4, value=2, step=0.5, label="التكبير")
            en_out = gr.File(label="النتيجة")
            gr.Button("علّي الجودة").click(
                gr_enhance, inputs=[token, en_file, en_scale],
                outputs=[en_out], api_name="enhance")
        with gr.Tab("تفريغ"):
            tr_file = gr.File(label="صوت أو فيديو", type="filepath")
            tr_lang = gr.Textbox(label="اللغة (فاضي = تلقائي، ar للعربي)")
            tr_out = gr.Textbox(label="التفريغ JSON", lines=10)
            gr.Button("فرّغ").click(
                gr_transcribe, inputs=[token, tr_file, tr_lang],
                outputs=[tr_out], api_name="transcribe")
        with gr.Tab("مونتاج"):
            mo_files = gr.File(label="الفيديو أو المقاطع", type="filepath",
                               file_count="multiple")
            mo_start = gr.Number(value=0, label="من ثانية")
            mo_end = gr.Number(value=0, label="لثانية (0 = للآخر)")
            mo_text = gr.Textbox(label="نص على الفيديو (اختياري)")
            mo_out = gr.File(label="النتيجة")
            gr.Button("اعمل مونتاج").click(
                gr_montage,
                inputs=[token, mo_files, mo_start, mo_end, mo_text],
                outputs=[mo_out], api_name="montage")
        with gr.Tab("تعليق صوتي"):
            vo_text = gr.Textbox(label="النص", lines=4)
            vo_speed = gr.Slider(0.5, 2, value=1, step=0.05, label="السرعة")
            vo_out = gr.File(label="الصوت")
            gr.Button("سجّل التعليق").click(
                gr_voiceover, inputs=[token, vo_text, vo_speed],
                outputs=[vo_out], api_name="voiceover")
        with gr.Tab("تحليل فيديو"):
            va_url = gr.Textbox(label="رابط فيديو عام")
            va_frames = gr.Number(value=8, label="عدد اللقطات")
            va_lang = gr.Textbox(label="اللغة (فاضي = تلقائي)")
            va_out = gr.Textbox(label="النتيجة JSON", lines=10)
            gr.Button("حلّل").click(
                gr_video_analyze, inputs=[token, va_url, va_frames, va_lang],
                outputs=[va_out], api_name="video_analyze")
        with gr.Tab("موظف المتصفح"):
            bt_url = gr.Textbox(label="رابط الموقع")
            bt_steps = gr.Textbox(value="[]", label="الخطوات JSON")
            bt_approved = gr.Checkbox(label="موافق على الخطوات الحساسة")
            bt_email = gr.Textbox(label="إيميل حساب الموظف (اختياري)")
            bt_login = gr.Checkbox(label="سجل دخول الموظف في الموقع ده")
            bt_browser = gr.Radio(["auto", "chrome", "firefox"],
                                  value="auto",
                                  label="المتصفح (auto = الموظف يختار الأنسب)")
            bt_hint = gr.Textbox(label="وصف المهمة (اختياري)")
            bt_out = gr.Textbox(label="النتيجة JSON", lines=10)
            gr.Button("نفّذ").click(
                gr_browser_task,
                inputs=[token, bt_url, bt_steps, bt_approved, bt_email,
                        bt_login, bt_browser, bt_hint],
                outputs=[bt_out], api_name="browser_task")
        with gr.Tab("أتمتة n8n"):
            wf_name = gr.Textbox(value="assistant", label="اسم سير العمل / مسار Webhook")
            wf_payload = gr.Textbox(value="{}", label="البيانات JSON")
            wf_out = gr.Textbox(label="النتيجة JSON", lines=10)
            gr.Button("شغّل سير العمل المدمج").click(
                gr_workflow_run, inputs=[token, wf_name, wf_payload],
                outputs=[wf_out], api_name="workflow_run")
            gr.Button("نادي Webhook n8n الداخلي").click(
                gr_n8n_webhook, inputs=[token, wf_name, wf_payload],
                outputs=[wf_out], api_name="n8n_webhook")
            gr.Button("حالة الأتمتة").click(
                gr_workflow_list, inputs=[token], outputs=[wf_out],
                api_name="workflow_list")
            gr.Button("حالة n8n الحقيقي").click(
                gr_n8n_status, inputs=[token], outputs=[wf_out],
                api_name="n8n_status")
        with gr.Tab("موصلات MCP رسمية"):
            mcp_action = gr.Radio(
                ["list", "add", "remove", "status", "connect_start",
                 "connect_finish", "tools", "call", "design", "disconnect"],
                value="list", label="الأكشن")
            mcp_code = gr.Textbox(label="كود/رابط رجوع OAuth (لإكمال الربط)")
            mcp_brief = gr.Textbox(label="وصف التصميم (لأكشن design)", lines=3)
            mcp_connector = gr.Textbox(value="canva", label="اسم الموصل (key)")
            mcp_name = gr.Textbox(label="اسم موصل جديد (لأكشن add)")
            mcp_endpoint = gr.Textbox(
                label="رابط خادم MCP الرسمي https (لأكشن add)")
            mcp_tool = gr.Textbox(label="اسم الأداة (لأكشن call)")
            mcp_args = gr.Textbox(value="{}", label="مدخلات الأداة JSON")
            mcp_approved = gr.Checkbox(
                label="موافق على نداء الأداة/إنشاء التصميم")
            mcp_out = gr.Textbox(label="النتيجة JSON", lines=10)
            gr.Button("نفّذ").click(
                gr_mcp,
                inputs=[token, mcp_action, mcp_code, mcp_brief, mcp_connector,
                        mcp_name, mcp_endpoint, mcp_tool, mcp_args,
                        mcp_approved],
                outputs=[mcp_out], api_name="mcp")
        with gr.Tab("📺 قناة يوتيوب"):
            yt_action = gr.Radio(
                ["status", "connect_start", "connect_finish", "search",
                 "upload", "update", "disconnect"],
                value="status", label="الأكشن")
            yt_query = gr.Textbox(label="بحث يوتيوب (لأكشن search)")
            yt_code = gr.Textbox(label="رابط رجوع OAuth (لإكمال الربط)")
            yt_redirect = gr.Textbox(label="رابط رجوع OAuth المسجل في Google Cloud (اختياري لو في الأسرار)")
            yt_video = gr.Textbox(label="معرف/رابط الفيديو (لأكشن update)")
            yt_title = gr.Textbox(label="عنوان الفيديو")
            yt_desc = gr.Textbox(label="وصف الفيديو", lines=3)
            yt_privacy = gr.Radio(["private", "unlisted", "public"],
                                  value="private", label="الخصوصية")
            yt_approved = gr.Checkbox(label="موافق صراحة على الرفع/النشر/التحديث")
            yt_file = gr.File(label="ملف الفيديو (لأكشن upload)", type="filepath")
            yt_out = gr.Textbox(label="النتيجة JSON", lines=10)
            gr.Button("نفّذ").click(
                gr_youtube,
                inputs=[token, yt_action, yt_query, yt_code, yt_redirect,
                        yt_video, yt_title, yt_desc, yt_privacy,
                        yt_approved, yt_file],
                outputs=[yt_out], api_name="youtube")
    return demo


demo = None
try:
    demo = build_demo()
except Exception:
    demo = None  # FastAPI/Docker وjobs.py يشتغلوا حتى لو Gradio مش متركب


if __name__ == "__main__":
    import threading
    threading.Thread(target=_warm_browsers, daemon=True).start()
    ensure_n8n()  # n8n الحقيقي ينزّل في الخلفية من أول إقلاع (افتراضيًا)
    if os.environ.get("WORKER_MODE") == "fastapi":
        import uvicorn
        uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))
    else:
        if demo is None:
            demo = build_demo()
        demo.queue().launch(server_name="0.0.0.0",
                            server_port=int(os.environ.get("PORT", "7860")))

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
    # هوية الموظف: إيميل حساب العمل بس (مش كلمة سر أبدًا).
    # كلمة السر لو موجودة بتكون في متغيرات سرية على حساب المستخدم
    # (EMPLOYEE_PASSWORD) وبتتستخدم لحظيًا في صفحة الدخول من غير حفظ/تسجيل.
    employee_email: str = ""
    use_employee_profile: bool = True
    employee_login: bool = False  # تسجيل دخول الموظف في الموقع ده بموافقة المستخدم


# بروفايل متصفح دائم للموظف: الجلسات (كوكيز الدخول) بتتحفظ هنا
# فالموظف يفضل مسجل دخوله في المواقع بين المهام. على الاستضافة المجانية
# التخزين مؤقت وبيتمسح مع إعادة التشغيل إلا لو اتوصل تخزين دائم
# واتظبط EMPLOYEE_PROFILE_DIR عليه.
PROFILE_DIR = Path(os.environ.get(
    "EMPLOYEE_PROFILE_DIR", str(TMP / "employee-profile")))
PROFILE_DIR.mkdir(parents=True, exist_ok=True)
PROFILE_PERSISTENT = bool(os.environ.get("EMPLOYEE_PROFILE_DIR"))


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

_CHROMIUM_READY = False


def _chromium_executable():
    """مسار Chromium اللي Playwright متوقعه، أو None لو مش معروف."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            return pw.chromium.executable_path
    except Exception:
        return None


def ensure_chromium(log=None):
    """ينزّل Chromium لو مش موجود (أول تشغيل على Gradio المجاني).

    تركيب requirements بيجيب مكتبة Playwright بس، مش المتصفح نفسه،
    فمن غير الخطوة دي بيطلع: Executable doesn't exist at
    .../ms-playwright/chromium_headless_shell-*/chrome-headless-shell.
    مكتبات النظام اللي Chromium محتاجها موجودة في packages.txt.
    """
    global _CHROMIUM_READY
    if _CHROMIUM_READY:
        return True
    exe = _chromium_executable()
    if exe and Path(exe).exists():
        _CHROMIUM_READY = True
        return True
    if log is not None:
        log.append("متصفح الموظف مش متركب لسه على جهاز الكلود، "
                   "بنزّله دلوقتي (أول مرة بس وبياخد دقيقة)...")
    # --with-deps بيحتاج apt/sudo وغالبًا بيفشل على Hugging Face،
    # فبنجربه الأول وبعدين نرجع للتركيب العادي (المكتبات من packages.txt).
    for cmd in ([sys.executable, "-m", "playwright", "install",
                 "--with-deps", "chromium"],
                [sys.executable, "-m", "playwright", "install", "chromium"]):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=900)
        except Exception:
            continue
        exe = _chromium_executable()
        if p.returncode == 0 and exe and Path(exe).exists():
            _CHROMIUM_READY = True
            if log is not None:
                log.append("متصفح الموظف اتركب وبقى جاهز")
            return True
    raise HTTPException(
        503, "متصفح الموظف ما اتركبش على جهاز الكلود المجاني يا صاحبي — "
             "استنى دقيقة وجرّب تاني، ولو فضل كده ارفع app.py و"
             "packages.txt الجداد على جهاز الكلود واعمل إعادة تشغيل")


def _warm_chromium():
    """تركيب المتصفح في الخلفية عند الإقلاع عشان أول مهمة ما تستناش."""
    try:
        ensure_chromium()
    except Exception:
        pass  # أول مهمة متصفح هتحاول تاني وترجع رسالة عربية واضحة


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
    ensure_chromium(log)  # بينزّل Chromium أول مرة لو مش موجود
    try:
        return _browser_task_run(req, log, status, session_status,
                                 sync_playwright)
    except HTTPException:
        raise
    except Exception as e:
        if "Executable doesn't exist" in str(e) or "ms-playwright" in str(e):
            raise HTTPException(
                503, "متصفح الموظف لسه بيتركب على جهاز الكلود يا صاحبي — "
                     "استنى دقيقة وجرّب تاني")
        raise HTTPException(
            500, f"موظف المتصفح وقف يا صاحبي: {str(e)[:200]}")


def _browser_task_run(req, log, status, session_status, sync_playwright):
    with sync_playwright() as pw:
        if req.use_employee_profile:
            # بروفايل دائم: جلسات دخول الموظف بتفضل محفوظة بين المهام
            context = pw.chromium.launch_persistent_context(
                str(PROFILE_DIR), headless=True)
            page = context.pages[0] if context.pages else context.new_page()
            log.append("فتحت متصفح الموظف بالبروفايل الدائم"
                       + ("" if PROFILE_PERSISTENT else
                          " (تخزين مؤقت على الاستضافة المجانية: الجلسة ممكن "
                          "تتمسح مع إعادة تشغيل الجهاز)"))
        else:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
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
    return {"status": status, "title": title, "log": log,
            "text": text, "screenshot_b64": shot,
            "employee_email": req.employee_email,
            "session_status": session_status,
            "profile_persistent": PROFILE_PERSISTENT}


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
                    employee_email="", employee_login=False):
    _gr_check(token)
    import gradio as gr
    try:
        steps = json.loads(steps_json or "[]")
        result = browser_task(
            BrowserReq(url=url or "", steps=steps, approved=bool(approved),
                       employee_email=employee_email or "",
                       employee_login=bool(employee_login)),
            x_worker_token=str(token).strip())
    except HTTPException as e:
        raise gr.Error(str(e.detail))
    except Exception as e:
        raise gr.Error(f"موظف المتصفح ما اشتغلش على نسخة Gradio المجانية يا صاحبي: {str(e)[:200]}")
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
            bt_out = gr.Textbox(label="النتيجة JSON", lines=10)
            gr.Button("نفّذ").click(
                gr_browser_task,
                inputs=[token, bt_url, bt_steps, bt_approved, bt_email, bt_login],
                outputs=[bt_out], api_name="browser_task")
    return demo


demo = None
try:
    demo = build_demo()
except Exception:
    demo = None  # FastAPI/Docker وjobs.py يشتغلوا حتى لو Gradio مش متركب


if __name__ == "__main__":
    import threading
    threading.Thread(target=_warm_chromium, daemon=True).start()
    if os.environ.get("WORKER_MODE") == "fastapi":
        import uvicorn
        uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))
    else:
        if demo is None:
            demo = build_demo()
        demo.queue().launch(server_name="0.0.0.0",
                            server_port=int(os.environ.get("PORT", "7860")))

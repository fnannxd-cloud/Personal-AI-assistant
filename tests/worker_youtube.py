"""اختبار قناة يوتيوب على جهاز الكلود بمزود وهمي.
تشغيل: WORKER_SECRET=<redacted> python3 tests/worker_youtube.py
(محتاج fastapi+pydantic زي بيئة الجهاز)"""
import importlib.util
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

os.environ["YOUTUBE_API_KEY"] = "test-key"
os.environ["YOUTUBE_OAUTH_CLIENT_ID"] = "cid"
os.environ["YOUTUBE_OAUTH_CLIENT_SECRET"] = "csecret"
os.environ["YOUTUBE_OAUTH_REDIRECT_URI"] = "https://example.github.io/app/"

root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("w", root / "worker" / "app.py")
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
w._YT_FILE = Path(tempfile.mkdtemp()) / "youtube.json"

calls = []


def fake_http(method, url, payload=None, headers=None, form=False,
              raw=None, timeout=120):
    calls.append((method, url, payload, headers or {}, raw))
    if url == "https://oauth2.googleapis.com/token":
        assert payload["client_secret"] == "csecret"
        return 200, {}, json.dumps({"access_token": "at-1",
                                     "refresh_token": "rt-1"})
    if "/youtube/v3/channels" in url:
        return 200, {}, json.dumps({"items": [{
            "id": "UC123", "snippet": {"title": "قناتي"},
            "statistics": {"subscriberCount": "10"}}]})
    if "/youtube/v3/search" in url:
        assert "key=test-key" in url
        return 200, {}, json.dumps({"items": [{
            "id": {"videoId": "abc"},
            "snippet": {"title": "فيديو", "channelTitle": "قناة"}}]})
    if "/youtube/v3/videos" in url and method == "GET":
        return 200, {}, json.dumps({"items": [{
            "id": "abc12345678",
            "snippet": {"title": "قديم", "description": "",
                        "categoryId": "22"},
            "status": {"privacyStatus": "private"}}]})
    if "/youtube/v3/videos" in url and method == "PUT":
        assert headers["Authorization"] == "Bearer at-1"
        assert payload["snippet"]["title"] == "جديد"
        return 200, {}, json.dumps({"id": payload["id"],
                                     "status": payload["status"]})
    if "upload/youtube/v3/videos" in url and method == "POST":
        assert payload["status"]["privacyStatus"] == "private"
        return 200, {"Location": "https://upload.example/session"}, "{}"
    if url == "https://upload.example/session" and method == "PUT":
        assert raw == b"video-bytes"
        return 200, {}, json.dumps({"id": "new1"})
    raise AssertionError(url)


w._yt_http = fake_http

# ربط OAuth: رابط موافقة بـ PKCE ثم إكمال من رابط الرجوع
start = w.youtube_connect_start()
qs = parse_qs(urlparse(start["authorize_url"]).query)
assert qs["code_challenge_method"] == ["S256"]
assert "youtube.upload" in qs["scope"][0]
fin = w.youtube_connect_finish(
    "https://example.github.io/app/?code=abc&state=" + qs["state"][0])
assert fin["connected"] and fin["channel_title"] == "قناتي"
assert "rt-1" not in json.dumps(fin)  # التوكن ما يرجعش في الرد

st = w.youtube_status()
assert st["oauth_connected"] and st["api_key_set"]
assert st["channel_id"] == "UC123" and "١٠٬٠٠٠" in st["quota"]
assert "test-key" not in json.dumps(st)

out = w.youtube_search("عقارات مدينتي")
assert out["results"][0]["url"].endswith("watch?v=abc")
assert out["quota_cost"] == 100

# بوابات الموافقة: رفع/تحديث من غير موافقة صريحة ممنوع
for fn in (lambda: w.youtube_update("abc12345678", "جديد",
                                     approved=False),
           lambda: w.youtube_upload(b"video-bytes", "clip.mp4", "عنوان",
                                     approved=False)):
    try:
        fn()
        raise AssertionError("approval gate")
    except w.HTTPException as e:
        assert e.status_code == 403

upd = w.youtube_update("https://youtu.be/abc12345678", "جديد",
                       approved=True)
assert upd["video_id"] == "abc12345678" and upd["quota_cost"] == 50

up = w.youtube_upload(b"video-bytes", "clip.mp4", "شقة في مدينتي",
                      approved=True)
assert up["url"].endswith("watch?v=new1") and up["privacy"] == "private"
assert up["quota_cost"] == 1600

assert "فصلت" in w.youtube_disconnect()["note"]
print("WORKER YOUTUBE PASS")

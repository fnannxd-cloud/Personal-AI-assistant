"""Canva MCP redirect: DCR exact-match, localhost manual code, stale client.
Run: WORKER_SECRET=x python3 tests/worker_mcp_redirect.py (needs fastapi)"""
import importlib.util, json, os, tempfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs

os.environ.setdefault("WORKER_SECRET", "test")
root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("w", root / "worker" / "app.py")
w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
w._MCP_FILE = Path(tempfile.mkdtemp()) / "mcp.json"
# stale client from old github.io attempt must not be reused
w._mcp_save({"canva": {"client_id": "stale",
                        "registered_redirect":
                        "https://fnannxd-cloud.github.io/Personal-AI-assistant/"}})
seen = []

def fake_http(url, payload=None, headers=None, form=False, timeout=60):
    if "oauth-protected-resource" in url:
        return 200, {}, json.dumps({"authorization_servers": ["https://mcp.canva.com"]})
    if "oauth-authorization-server" in url or "openid" in url:
        return 200, {}, json.dumps({
            "authorization_endpoint": "https://mcp.canva.com/authorize",
            "token_endpoint": "https://mcp.canva.com/token",
            "registration_endpoint": "https://mcp.canva.com/register"})
    if url.endswith("/register"):
        seen.append(payload["redirect_uris"][0])
        return 201, {}, json.dumps({"client_id": "cid-new",
            "redirect_uris": payload["redirect_uris"]})
    raise AssertionError(url)

w._mcp_http = fake_http
start = w.mcp_connect_start("canva")
qs = parse_qs(urlparse(start["authorize_url"]).query)
assert qs["redirect_uri"][0] == "http://127.0.0.1:8765/oauth/callback", qs
assert seen == [qs["redirect_uri"][0]], seen  # DCR == authorize, exact
assert qs["client_id"][0] == "cid-new" and start["connected"] is False
assert "127.0.0.1" in start["note"] and "Invalid redirect URI" in start["note"]
assert not w.mcp_status("canva")["connected"]

# DCR returning different redirect_uris -> candidate rejected, next tried
w._MCP_FILE = Path(tempfile.mkdtemp()) / "mcp.json"
os.environ["SPACE_HOST"] = "fnann-personal-assistant-cloud.hf.space"
calls = []
def mismatch(url, payload=None, headers=None, form=False, timeout=60):
    if url.endswith("/register"):
        calls.append(payload["redirect_uris"][0])
        if len(calls) == 1:
            return 201, {}, json.dumps({"client_id": "bad",
                "redirect_uris": ["https://other.example/cb"]})
        return 201, {}, json.dumps({"client_id": "good",
            "redirect_uris": payload["redirect_uris"]})
    return fake_http(url, payload, headers, form, timeout)
w._mcp_http = mismatch
start = w.mcp_connect_start("canva")
assert calls[0].startswith("http://127.0.0.1"), calls
assert start["redirect_uri"] == calls[1] and "hf.space/oauth/callback" in calls[1]

# all candidates rejected -> Arabic exact error, never connected
w._MCP_FILE = Path(tempfile.mkdtemp()) / "mcp.json"
def reject(url, payload=None, headers=None, form=False, timeout=60):
    if url.endswith("/register"):
        return 400, {}, '{"error":"invalid_redirect_uri"}'
    return fake_http(url, payload, headers, form, timeout)
w._mcp_http = reject
try:
    w.mcp_connect_start("canva"); raise AssertionError("must fail")
except w.HTTPException as e:
    assert "مش مربوط" in str(e.detail) and "invalid_redirect_uri" in str(e.detail), e.detail
assert not w.mcp_status("canva")["connected"]
print("WORKER MCP REDIRECT PASS")

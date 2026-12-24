"""اختبار موصلات MCP العامة على جهاز الكلود بمزود وهمي.
تشغيل: WORKER_SECRET=test python3 tests/worker_mcp_generic.py
(محتاج fastapi+pydantic زي بيئة الجهاز)"""
import importlib.util
import json
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("w", root / "worker" / "app.py")
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
w._MCP_FILE = Path(tempfile.mkdtemp()) / "mcp.json"

# إضافة موصل عام برابطه وظهوره في السجل جنب Canva المدمج
r = w.mcp_add("Notion", "https://mcp.notion.com/mcp")
assert r["connector"] == "notion", r
assert [c["connector"] for c in w.mcp_list()["connectors"]] == ["canva", "notion"]

# حظر: واتساب/ذكاء اصطناعي، عنوان داخلي، http مش https
for bad in [("x", "https://web.whatsapp.com/mcp"),
            ("y", "https://127.0.0.1/mcp"),
            ("z", "http://mcp.example.com/mcp")]:
    try:
        w.mcp_add(*bad)
        raise AssertionError(bad)
    except w.HTTPException:
        pass


def fake_http(url, payload=None, headers=None, form=False, timeout=60):
    if "oauth-protected-resource" in url:
        return 200, {}, json.dumps(
            {"authorization_servers": ["https://auth.notion.example"]})
    if "oauth-authorization-server" in url:
        return 200, {}, json.dumps({
            "authorization_endpoint": "https://auth.notion.example/authorize",
            "token_endpoint": "https://auth.notion.example/token",
            "registration_endpoint": "https://auth.notion.example/register"})
    if url.endswith("/register"):
        assert "scope" not in payload  # من غير scopes بيتحذف
        return 201, {}, json.dumps({"client_id": "cid-1"})
    if url.endswith("/token"):
        return 200, {}, json.dumps({"access_token": "at-1",
                                     "refresh_token": "rt-1",
                                     "expires_in": 3600})
    if url == "https://mcp.notion.com/mcp":
        meth = payload.get("method")
        if meth == "initialize":
            return 200, {"Mcp-Session-Id": "s1"}, json.dumps(
                {"jsonrpc": "2.0", "id": 1, "result": {}})
        if meth == "notifications/initialized":
            return 202, {}, ""
        if meth == "tools/list":
            return 200, {}, json.dumps({"jsonrpc": "2.0", "id": 2, "result": {
                "tools": [{"name": "search", "description": "بحث"}]}})
        if meth == "tools/call":
            return 200, {}, json.dumps({"jsonrpc": "2.0", "id": 2, "result": {
                "content": [{"type": "text", "text": "نتيجة رسمية"}]}})
    raise AssertionError(url)


w._mcp_http = fake_http
start = w.mcp_connect_start("notion")
assert "auth.notion.example/authorize" in start["authorize_url"]
assert "code_challenge" in start["authorize_url"]
state = next(iter(w._MCP_PENDING))
fin = w.mcp_connect_finish("https://example.com/?code=abc&state=" + state)
assert fin["connected"] and "MCP_NOTION_REFRESH_TOKEN" in fin["note"]
assert w.mcp_status("notion")["connected"]
assert w.mcp_tools("notion")["tools"][0]["name"] == "search"

# بوابة الموافقة: من غير موافقة صريحة مفيش نداء
try:
    w.mcp_tool_call("notion", "search", {}, approved=False)
    raise AssertionError("approval gate")
except w.HTTPException as e:
    assert e.status_code == 403
out = w.mcp_tool_call("notion", "search", {"q": "x"}, approved=True)
assert out["text"] == "نتيجة رسمية"
try:
    w.mcp_tool_call("notion", "nope", {}, approved=True)
    raise AssertionError("unknown tool")
except w.HTTPException as e:
    assert e.status_code == 404

assert w.mcp_remove("notion")["removed"] == "notion"
assert [c["connector"] for c in w.mcp_list()["connectors"]] == ["canva"]
print("WORKER MCP GENERIC PASS")

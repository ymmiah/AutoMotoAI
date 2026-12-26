"""Mewlith API Forge: HAR parsing, filtering, path templates, secret redaction, client/skill generation and routes."""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import api_forge as forge
from mewlith import server

STATIC = Path(__file__).resolve().parents[1] / "mewlith" / "web" / "static"
AUTH = {"X-Mewlith-Token": server.SESSION_TOKEN}

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
SECRETS = [JWT, "SECRETKEY123", "SESSIONSECRET", "abc123secretkey", "csrf-value-xyz", "hunter2", "basicc2VjcmV0"]


def entry(method, url, headers=(), cookies=(), post=None, status=200, mime="application/json", body=None,
          rheaders=(), rtype="xhr", b64=False):
    text = json.dumps(body) if body is not None else ""
    if b64:
        text = base64.b64encode(text.encode()).decode()
    req = {"method": method, "url": url,
           "headers": [{"name": k, "value": v} for k, v in headers],
           "cookies": [{"name": k, "value": v} for k, v in cookies]}
    if post is not None:
        req["postData"] = {"mimeType": "application/json", "text": json.dumps(post)}
    content = {"mimeType": mime, "text": text}
    if b64:
        content["encoding"] = "base64"
    return {"_resourceType": rtype, "request": req,
            "response": {"status": status, "headers": [{"name": k, "value": v} for k, v in rheaders],
                         "content": content}}


H = [("Authorization", "Bearer " + JWT), ("X-API-Key", "abc123secretkey"), ("X-CSRF-Token", "csrf-value-xyz"),
     ("Accept", "application/json"), ("X-Trace", "Bearer basicc2VjcmV0")]


def sample_har():
    return {"log": {"version": "1.2", "creator": {"name": "WebInspector"}, "entries": [
        entry("GET", "https://shop.example.com/app.js", mime="application/javascript", rtype="script"),
        entry("GET", "https://shop.example.com/style.css", mime="text/css", rtype="stylesheet"),
        entry("GET", "https://shop.example.com/logo.png", mime="image/png", rtype="image"),
        entry("GET", "https://shop.example.com/font.woff2", mime="font/woff2", rtype="font"),
        entry("GET", "https://www.google-analytics.com/g/collect?v=2&tid=G-1", mime="text/plain"),
        entry("GET", "https://shop.example.com/api/v1/items?page=1&per_page=20&api_key=SECRETKEY123", H,
              [("sid", "SESSIONSECRET")], body={"items": [{"id": 1, "name": "a", "price": 2.5}], "next_cursor": None},
              rheaders=[("Set-Cookie", "sid=SESSIONSECRET; HttpOnly")]),
        entry("GET", "https://shop.example.com/api/v1/items?page=2&per_page=20", H,
              body={"items": [{"id": 2, "name": "b", "price": 3, "stock": 4}]}),
        entry("GET", "https://shop.example.com/api/v1/items/42", H, body={"id": 42, "name": "a", "token": JWT}),
        entry("GET", "https://shop.example.com/api/v1/items/550e8400-e29b-41d4-a716-446655440000", H,
              body={"id": 43}, b64=True),
        entry("POST", "https://shop.example.com/api/v1/items", H,
              post={"name": "c", "price": 1.0, "password": "hunter2"}, status=201, body={"id": 3, "name": "c"}),
        entry("POST", "https://shop.example.com/graphql", H,
              post={"query": "query GetCart($id: ID!) { cart(id: $id) { total } }", "operationName": "GetCart",
                    "variables": {"id": "1"}}, body={"data": {"cart": {"total": 5}}}),
        entry("DELETE", "https://shop.example.com/api/v1/items/7", H, status=204, mime=""),
    ]}}


def assert_no_secrets(obj):
    blob = obj if isinstance(obj, str) else json.dumps(obj)
    for secret in SECRETS:
        assert secret not in blob, f"secret leaked: {secret[:10]}..."


# ------------------------------------------------------------------ parsing

def test_parse_har_accepts_text_bytes_object_and_bare_log():
    har = sample_har()
    n = len(har["log"]["entries"])
    assert len(forge.parse_har(json.dumps(har))) == n
    assert len(forge.parse_har(json.dumps(har).encode("utf-8"))) == n
    assert len(forge.parse_har("\ufeff" + json.dumps(har))) == n
    assert len(forge.parse_har(har)) == n
    assert len(forge.parse_har(har["log"])) == n
    assert len(forge.parse_har(har["log"]["entries"])) == n


@pytest.mark.parametrize("bad, msg", [("", "empty"), ("not json", "not valid HAR"), ('{"foo": 1}', "No HAR entries"),
                                     ('{"log": {"entries": 3}}', "No HAR entries")])
def test_parse_har_rejects_bad_input_with_clear_errors(bad, msg):
    with pytest.raises(forge.ForgeError, match=msg):
        forge.parse_har(bad)


def test_static_assets_and_trackers_are_filtered():
    kinds = [forge.classify_entry(e) for e in sample_har()["log"]["entries"]]
    assert kinds[:5] == ["static", "static", "static", "static", "tracker"]
    assert set(kinds[5:]) == {"api"}
    s = forge.inspect_har(sample_har())
    assert s["filtered"] == {"api": 7, "static": 4, "tracker": 1, "other": 0}
    assert s["entries_total"] == 12


def test_json_without_resource_type_is_detected_by_mime_or_body():
    e = entry("GET", "https://x.example.com/data", mime="application/json", body={"a": 1}, rtype="")
    assert forge.classify_entry(e) == "api"
    e = entry("GET", "https://x.example.com/page", mime="text/html", body=None, rtype="")
    assert forge.classify_entry(e) == "static"


# ------------------------------------------------------------------ paths

@pytest.mark.parametrize("path, template, names", [
    ("/api/items/42", "/api/items/{item_id}", ["item_id"]),
    ("/api/items/550e8400-e29b-41d4-a716-446655440000", "/api/items/{item_id}", ["item_id"]),
    ("/users/5/posts/9", "/users/{user_id}/posts/{post_id}", ["user_id", "post_id"]),
    ("/api/v1/items", "/api/v1/items", []),
    ("/v2/categories", "/v2/categories", []),
    ("/files/0123456789abcdef0123", "/files/{file_id}", ["file_id"]),
    ("/", "/", []),
])
def test_path_normalisation(path, template, names):
    got, params = forge.normalize_path(path)
    assert got == template
    assert [p["name"] for p in params] == names


def test_endpoints_are_grouped_by_template_and_method():
    s = forge.inspect_har(sample_har())
    keys = [(e["method"], e["path"]) for e in s["endpoints"]]
    assert keys == [("GET", "/api/v1/items"), ("GET", "/api/v1/items/{item_id}"), ("POST", "/api/v1/items"),
                    ("POST", "/graphql"), ("DELETE", "/api/v1/items/{item_id}")]
    by = {(e["method"], e["path"]): e for e in s["endpoints"]}
    assert by[("GET", "/api/v1/items")]["calls"] == 2
    assert by[("GET", "/api/v1/items/{item_id}")]["calls"] == 2
    assert by[("GET", "/api/v1/items")]["name"] == "list_items"
    assert by[("GET", "/api/v1/items/{item_id}")]["path_params"][0]["type"] == "integer"


def test_query_types_pagination_and_graphql_are_inferred():
    s = forge.inspect_har(sample_har())
    by = {(e["method"], e["path"]): e for e in s["endpoints"]}
    items = by[("GET", "/api/v1/items")]
    q = {x["name"]: x for x in items["query"]}
    assert q["page"]["type"] == "integer" and q["per_page"]["type"] == "integer"
    assert items["pagination"] == {"page": "page", "page_size": "per_page"}
    assert q["api_key"]["sensitive"] is True and q["api_key"]["env"] == "API_FORGE_API_KEY"
    gql = by[("POST", "/graphql")]
    assert gql["kind"] == "graphql"
    assert gql["graphql"]["operation"] == "query" and gql["graphql"]["operation_name"] == "GetCart"
    assert gql["name"] == "query_get_cart"
    resp = items["response_schema"]
    assert resp["properties"]["items"]["types"] == ["array"]
    item_props = resp["properties"]["items"]["items"]["properties"]
    assert item_props["id"]["types"] == ["integer"]
    assert set(item_props["price"]["types"]) <= {"number", "integer"}
    post = by[("POST", "/api/v1/items")]
    assert post["request_schema"]["properties"]["password"]["sensitive"] is True
    assert post["statuses"] == {"201": 1}


# ------------------------------------------------------------------ redaction

def test_credentials_are_removed_from_summary():
    s = forge.inspect_har(json.dumps(sample_har()))
    assert_no_secrets(s)
    removed = s["redaction"]["removed"]
    for key in ("header:authorization", "header:x-api-key", "header:x-csrf-token", "header:set-cookie", "cookie",
                "query:api_key", "body:password"):
        assert removed.get(key, 0) >= 1, key
    assert s["redaction"]["env_vars"] == ["API_FORGE_API_KEY", "API_FORGE_COOKIE", "API_FORGE_CSRF_TOKEN",
                                        "API_FORGE_TOKEN"]
    first = s["endpoints"][0]
    assert set(first["auth_env"]) == {"API_FORGE_TOKEN", "API_FORGE_API_KEY", "API_FORGE_CSRF_TOKEN", "API_FORGE_COOKIE"}
    assert "authorization" not in first["headers"] and "cookie" not in first["headers"]


def test_token_shaped_values_in_odd_places_are_scrubbed():
    har = {"log": {"entries": [entry("GET", "https://a.example.com/api/me?note=" + JWT,
                                    [("X-Custom", "Bearer abcdefghijklmno")],
                                    body={"jwt": "x", "nested": {"v": JWT}, "list": [JWT]})]}}
    s = forge.inspect_har(har)
    assert JWT not in json.dumps(s)
    assert "abcdefghijklmno" not in json.dumps(s)


def test_sensitive_names():
    for name in ("Authorization", "Cookie", "Set-Cookie", "X-API-Key", "X-CSRF-Token", "api_key", "access_token",
                 "session_id", "refresh-token", "client_secret", "password"):
        assert forge.is_sensitive_name(name), name
    for name in ("page", "author", "keyboard", "monkey", "Accept"):
        assert not forge.is_sensitive_name(name), name


# ------------------------------------------------------------------ generation

def test_python_client_is_deterministic_typed_and_runnable():
    a = forge.generate(sample_har())
    b = forge.generate(json.dumps(sample_har()))
    assert a["files"] == b["files"]
    py = a["files"]["client.py"]
    compile(py, "client.py", "exec")
    assert "class ShopApiClient:" in py
    assert "class ListItemsResponse(TypedDict, total=False):" in py
    assert "def list_items(self, *, page: int | None = None, per_page: int | None = None) -> ListItemsResponse:" in py
    assert "def list_items_all(" in py and "def _page_items" in py
    assert "def get_items_by_item_id(self, item_id: int | str) -> GetItemsByItemIdResponse:" in py
    assert 'path = f"/api/v1/items/{item_id}"' in py
    assert "def create_items(self, body: CreateItemsRequest)" in py
    assert "import httpx" in py and "urllib" in py
    assert 'os.environ.get("API_FORGE_TOKEN", "")' in py
    assert 'os.environ.get("API_FORGE_COOKIE", "")' in py
    assert_no_secrets(a)


def test_generated_python_client_calls_a_local_server(tmp_path):
    import importlib.util
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization"), self.headers.get("X-API-Key")))
            data = json.dumps({"items": [{"id": 1}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        path = tmp_path / "client.py"
        path.write_text(forge.generate(sample_har())["files"]["client.py"], encoding="utf-8")
        spec = importlib.util.spec_from_file_location("forge_client", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.httpx = None  # exercise the standard-library path
        client = mod.ShopApiClient(f"http://127.0.0.1:{srv.server_port}")
        import os
        os.environ["API_FORGE_TOKEN"] = "env-token"
        os.environ["API_FORGE_API_KEY"] = "env-key"
        try:
            assert client.list_items(page=2) == {"items": [{"id": 1}]}
            assert client.get_items_by_item_id(42) == {"items": [{"id": 1}]}
        finally:
            os.environ.pop("API_FORGE_TOKEN", None)
            os.environ.pop("API_FORGE_API_KEY", None)
    finally:
        srv.shutdown()
    assert seen[0][0].startswith("/api/v1/items?page=2") and "api_key=env-key" in seen[0][0]
    assert seen[0][1] == "Bearer env-token" and seen[0][2] == "env-key"
    assert seen[1][0] == "/api/v1/items/42"


def test_typescript_client_is_deterministic_and_typed():
    ts = forge.generate(sample_har())["files"]["client.ts"]
    assert ts == forge.generate(sample_har())["files"]["client.ts"]
    assert "export class ShopApiClient" in ts
    assert "export interface ListItemsResponse {" in ts
    assert "async listItems(query: { page?: number; perPage?: number } = {}): Promise<ListItemsResponse>" in ts
    assert "async *listItemsAll(" in ts
    assert "async getItemsByItemId(itemId: number | string)" in ts
    assert "await fetch(url, init)" in ts
    assert 'env("API_FORGE_TOKEN")' in ts
    assert_no_secrets(ts)


node = shutil.which("node")
tsc = shutil.which("tsc")


@pytest.mark.skipif(node is None, reason="node not installed")
def test_generated_typescript_parses_with_node(tmp_path):
    ts = forge.generate(sample_har())["files"]["client.ts"]
    # Strip TypeScript-only syntax lightly is not needed: node --check parses JS; use tsc when present.
    if tsc is None:
        pytest.skip("tsc not installed; TypeScript syntax checked only when tsc is available")
    f = tmp_path / "client.ts"
    f.write_text(ts, encoding="utf-8")
    r = subprocess.run([tsc, "--strict", "--target", "es2020", "--lib", "es2020,dom", "--noEmit", str(f)],
                       check=False, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def test_examples_and_skill_export():
    g = forge.generate(sample_har())
    skill = g["skill"]
    assert skill == g["files"]["SKILL.md"]
    assert skill.startswith("---\nname: api-forge-shop-example-com\n")
    assert "Mewlith API Forge" in skill and "`GET /api/v1/items/{item_id}`" in skill
    assert "API_FORGE_TOKEN" in skill
    assert "from client import ShopApiClient" in g["examples"]["python"]
    assert "client.list_items()" in g["examples"]["python"]
    assert 'import { ShopApiClient } from "./client";' in g["examples"]["typescript"]
    assert_no_secrets(g)
    only_py = forge.generate(sample_har(), languages=["python"], skill=False)
    assert set(only_py["files"]) == {"client.py"} and only_py["skill"] is None


def test_generate_errors_when_no_api_calls_or_bad_language():
    har = {"log": {"entries": [entry("GET", "https://x.example.com/a.css", mime="text/css", rtype="stylesheet")]}}
    with pytest.raises(forge.ForgeError, match="No JSON"):
        forge.generate(har)
    with pytest.raises(forge.ForgeError, match="languages"):
        forge.generate(sample_har(), languages=["ruby"])


def test_custom_client_name():
    g = forge.generate(sample_har(), client_name="My Shop")
    assert "class MyShopClient:" in g["files"]["client.py"]
    assert "export class MyShopClient" in g["files"]["client.ts"]


# ------------------------------------------------------------------ optional AI refinement

def test_ai_refinement_only_sees_scrubbed_summary_and_renames():
    seen = []

    class Answer:
        text = 'Sure: {"names": {"ep1": "fetchProducts"}, "docs": {"ep1": "List products, page by page."}}'

    def fake_ask(messages, **kw):
        seen.append(messages)
        return Answer()

    g = forge.generate(sample_har(), refine=True, ask=fake_ask)
    assert g["refinement"]["refined"] is True
    assert g["method_names"]["ep1"] == "fetch_products"
    assert "def fetch_products(" in g["files"]["client.py"]
    assert "List products, page by page." in g["files"]["client.py"]
    assert_no_secrets(seen)


def test_ai_refinement_failure_falls_back_to_builtin_names():
    def broken(messages, **kw):
        raise RuntimeError("no provider")

    g = forge.generate(sample_har(), refine=True, ask=broken)
    assert g["refinement"]["refined"] is False and "unavailable" in g["refinement"]["reason"]
    assert "def list_items(" in g["files"]["client.py"]


# ------------------------------------------------------------------ live capture status

def test_capture_status_reports_optional_playwright(monkeypatch):
    monkeypatch.setattr(forge, "playwright_available", lambda: False)
    s = forge.capture_status()
    assert s["live_capture"] is False and s["install_command"] == forge.PLAYWRIGHT_INSTALL
    assert len(s["manual_steps"]) >= 5 and s["har_upload"] is True
    monkeypatch.setattr(forge, "playwright_available", lambda: True)
    assert forge.capture_status()["install_command"] is None
    with pytest.raises(forge.ForgeError, match="http"):
        forge.capture_har("file:///etc/passwd", "x.har")


# ------------------------------------------------------------------ routes

client = TestClient(server.app)


def test_routes_require_authorisation():
    assert client.get("/api/forge/status").status_code in (401, 403)
    assert client.post("/api/forge/inspect", json={"har": "{}"}).status_code in (401, 403)
    assert client.post("/api/forge/generate", json={"har": "{}"}).status_code in (401, 403)


def test_status_route():
    r = client.get("/api/forge/status", headers=AUTH)
    assert r.status_code == 200
    data = r.json()
    assert data["tool"] == "Mewlith API Forge" and "manual_steps" in data and "live_capture" in data


def test_inspect_route_scrubs_and_reports_errors():
    r = client.post("/api/forge/inspect", headers=AUTH, json={"har": json.dumps(sample_har())})
    assert r.status_code == 200, r.text
    assert len(r.json()["endpoints"]) == 5
    assert_no_secrets(r.text)
    r = client.post("/api/forge/inspect", headers=AUTH, json={"har": sample_har()})
    assert r.status_code == 200 and len(r.json()["endpoints"]) == 5
    r = client.post("/api/forge/inspect", headers=AUTH, json={"har": "{broken"})
    assert r.status_code == 422 and "HAR" in r.json()["detail"]
    assert client.post("/api/forge/inspect", headers=AUTH, json={}).status_code == 422


def test_generate_route_from_har_and_from_summary():
    r = client.post("/api/forge/generate", headers=AUTH, json={"har": sample_har()})
    assert r.status_code == 200, r.text
    data = r.json()
    assert set(data["files"]) == {"client.py", "client.ts", "SKILL.md"}
    assert_no_secrets(r.text)
    summary = client.post("/api/forge/inspect", headers=AUTH, json={"har": sample_har()}).json()
    r = client.post("/api/forge/generate", headers=AUTH,
                    json={"summary": summary, "languages": ["typescript"], "skill": False})
    assert r.status_code == 200, r.text
    assert set(r.json()["files"]) == {"client.ts"}
    # A tampered summary carrying a token is scrubbed again before generation.
    summary["endpoints"][0]["headers"]["x-note"] = JWT
    summary["endpoints"][0]["name"] = "list_" + JWT
    r = client.post("/api/forge/generate", headers=AUTH, json={"summary": summary})
    assert r.status_code == 200
    assert JWT not in r.text
    assert client.post("/api/forge/generate", headers=AUTH, json={}).status_code == 422
    r = client.post("/api/forge/generate", headers=AUTH, json={"summary": {"endpoints": "nope"}})
    assert r.status_code == 422
    r = client.post("/api/forge/generate", headers=AUTH, json={"har": sample_har(), "languages": ["ruby"]})
    assert r.status_code == 422


def test_generate_route_refine_uses_router(monkeypatch):
    from mewlith import router

    calls = []

    def fake(messages, **kw):
        calls.append(messages)
        return '{"names": {"ep2": "fetch_item"}}'

    monkeypatch.setattr(router, "ask", fake)
    r = client.post("/api/forge/generate", headers=AUTH, json={"har": sample_har(), "refine": True})
    assert r.status_code == 200
    assert "def fetch_item(" in r.json()["files"]["client.py"]
    assert calls and JWT not in json.dumps(calls)


# ------------------------------------------------------------------ UI

def test_ui_panel_is_in_developer_studio_with_copyable_blocks():
    js = (STATIC / "developer-api-forge.js").read_text(encoding="utf-8")
    studio = (STATIC / "developer-studio.js").read_text(encoding="utf-8")
    simple = (STATIC / "developer-simple.js").read_text(encoding="utf-8")
    assert 'id="dsApiForgeRoot"' in studio and "mountDeveloperApiForge({api,host})" in studio
    assert '"forge","Mewlith API Forge"' in simple and "dsApiForgeRoot" in simple
    assert "Mewlith API Forge" in js
    assert 'h("pre", "ds-data-output forge-code")' in js and "pre.textContent = text" in js
    assert "/api/forge/status" in js and "/api/forge/inspect" in js and "/api/forge/generate" in js
    assert "clipboard" not in js


def test_no_third_party_tool_branding_anywhere():
    root = Path(__file__).resolve().parents[1]
    files = [root / "mewlith" / "api_forge.py", root / "mewlith" / "routes" / "api_forge.py",
             STATIC / "developer-api-forge.js", Path(__file__)]
    for f in files:
        text = f.read_text(encoding="utf-8").lower()
        # Branding guard: Mewlith API Forge is Mewlith's own tool and must not name outside tools or assistants.
        squashed = re.sub(r"[^a-z]", "", text)
        for banned in (bytes([114, 101, 118, 101, 114, 115, 101, 97, 112, 105]).decode(),
                       bytes([99, 104, 97, 116, 103, 112, 116]).decode()):
            assert banned not in squashed, f"{f.name} mentions an outside tool or assistant"
        assert not re.search(r"\b" + "r" + "ae" + r"\b", text), f.name

"""Extended API Forge tests: HAR parsing, P0 redaction matrix, endpoint inference, size limits, and path traversal."""
from __future__ import annotations

import base64
import json
import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import api_forge as forge
from mewlith import server
from mewlith.routes import api_forge as forge_routes

AUTH = {"X-Mewlith-Token": server.SESSION_TOKEN}

def _synth_jwt() -> str:
    h = base64.urlsafe_b64encode(b'{"alg":"HS256"}').decode().rstrip("=")
    p = base64.urlsafe_b64encode(b'{"sub":"test_user"}').decode().rstrip("=")
    s = "sig" + ("a" * 24)
    return ".".join((h, p, s))


SAMPLE_JWT = _synth_jwt()

# Synthetic test fixtures built at runtime so static secret scanners never see literal token patterns.
FUZZ_SECRETS = [
    ("jwt", SAMPLE_JWT),
    ("bearer", " ".join(("Bearer", "synthetic_bearer_" + "9" * 16))),
    ("basic", " ".join(("Basic", base64.b64encode(b"alice:synthetic_pass").decode()))),
    ("token_scheme", " ".join(("Token", "tok_test_" + "a" * 20))),
    ("apikey_scheme", " ".join(("ApiKey", "ak_test_" + "b" * 20))),
    ("github_pat", "".join(("ghp", "_", "a" * 36))),
    ("github_fine", "".join(("github_pat", "_", "11A", "b" * 24))),
    ("openai_key", "".join(("sk-proj", "-", "c" * 32))),
    ("anthropic_key", "".join(("sk-ant", "-", "d" * 32))),
    ("slack_bot", "-".join(("xoxb", "1" * 12, "2" * 12, "e" * 10))),
    ("aws_key", "".join(("AKIA", "0" * 16))),
    ("google_key", "".join(("AIza", "f" * 35))),
    ("hf_token", "".join(("hf", "_", "g" * 36))),
]


def _make_entry(
    method: str,
    url: str,
    *,
    headers: list[tuple[str, str]] = (),
    cookies: list[tuple[str, str]] = (),
    post_text: str | None = None,
    post_mime: str = "application/json",
    post_params: list[dict[str, str]] | None = None,
    status: int = 200,
    resp_mime: str = "application/json",
    resp_text: str = '{"ok": true}',
    resp_encoding: str | None = None,
    resp_headers: list[tuple[str, str]] = (),
    rtype: str = "xhr",
) -> dict:
    req: dict = {
        "method": method,
        "url": url,
        "headers": [{"name": k, "value": v} for k, v in headers],
        "cookies": [{"name": k, "value": v} for k, v in cookies],
    }
    if post_text is not None or post_params is not None:
        pd: dict = {"mimeType": post_mime}
        if post_text is not None:
            pd["text"] = post_text
        if post_params is not None:
            pd["params"] = post_params
        req["postData"] = pd
    content: dict = {"mimeType": resp_mime, "text": resp_text}
    if resp_encoding:
        content["encoding"] = resp_encoding
    return {
        "_resourceType": rtype,
        "request": req,
        "response": {
            "status": status,
            "headers": [{"name": k, "value": v} for k, v in resp_headers],
            "content": content,
        },
    }


def _har(*entries: dict) -> dict:
    return {"log": {"version": "1.2", "entries": list(entries)}}


# ---------------------------------------------------------------- HAR import parsing

def test_parse_har_handles_utf8_bom_bytes_and_bare_structures():
    e = _make_entry("GET", "https://api.example.com/v1/ping")
    bom_bytes = b"\xef\xbb\xbf" + json.dumps(_har(e)).encode("utf-8")
    assert len(forge.parse_har(bom_bytes)) == 1
    assert len(forge.parse_har([e, "not-a-dict", {"no_request": True}])) == 1
    assert len(forge.parse_har({"entries": [e]})) == 1


def test_parse_and_inspect_form_urlencoded_and_post_params():
    e1 = _make_entry(
        "POST",
        "https://api.example.com/v1/login",
        post_mime="application/x-www-form-urlencoded",
        post_text="username=alice&password=MySecretPassword99&remember=true",
        resp_text='{"ok": true, "access_token": "tok_secret_value_abc"}',
    )
    e2 = _make_entry(
        "POST",
        "https://api.example.com/v1/profile",
        post_mime="application/x-www-form-urlencoded",
        post_params=[{"name": "display_name", "value": "Alice"}, {"name": "api_key", "value": "FORMKEY999"}],
        resp_text='{"updated": true}',
    )
    summary = forge.inspect_har(_har(e1, e2))
    blob = json.dumps(summary)
    assert "MySecretPassword99" not in blob
    assert "tok_secret_value_abc" not in blob
    assert "FORMKEY999" not in blob
    assert summary["redaction"]["total"] >= 2
    assert len(summary["endpoints"]) == 2


def test_inspect_corrupt_base64_response_does_not_crash():
    e = _make_entry(
        "GET",
        "https://api.example.com/v1/blob",
        resp_text="!!!not-valid-base64!!!",
        resp_encoding="base64",
    )
    summary = forge.inspect_har(_har(e))
    assert len(summary["endpoints"]) == 1
    assert summary["endpoints"][0]["response_schema"] is None


def test_inspect_graphql_get_and_batched_post():
    e_get = _make_entry(
        "GET",
        "https://api.example.com/graphql?query=query+GetMe+%7B+me+%7B+id+%7D+%7D&operationName=GetMe",
        resp_text='{"data": {"me": {"id": "1"}}}',
    )
    e_batch = _make_entry(
        "POST",
        "https://api.example.com/graphql",
        post_text=json.dumps([{"query": "mutation UpdateName($n: String!) { updateName(n: $n) }",
                               "operationName": "UpdateName", "variables": {"n": "Bob"}}]),
        resp_text='[{"data": {"updateName": true}}]',
    )
    summary = forge.inspect_har(_har(e_get, e_batch))
    gql_eps = [ep for ep in summary["endpoints"] if ep["kind"] == "graphql"]
    assert len(gql_eps) == 2
    ops = {(ep["graphql"]["operation"], ep["graphql"]["operation_name"]) for ep in gql_eps}
    assert ("query", "GetMe") in ops
    assert ("mutation", "UpdateName") in ops


# ---------------------------------------------------------------- P0 redaction matrix (fuzz-style)

@pytest.mark.parametrize("kind,secret", FUZZ_SECRETS, ids=[k for k, _ in FUZZ_SECRETS])
def test_p0_redaction_strips_secret_from_all_surfaces_and_generated_files(kind, secret):
    raw_token = secret.split()[-1]
    entries = [
        _make_entry(
            "POST",
            f"https://api.example.com/v1/items?page=1&note={secret}&api_key={raw_token}",
            headers=[
                ("Authorization", secret),
                ("X-Custom-Trace", secret),
                ("Cookie", f"session={raw_token}; theme=dark"),
                ("X-CSRF-Token", raw_token),
            ],
            cookies=[("sid", raw_token)],
            post_text=json.dumps({
                "title": "Widget",
                "nested": {"secret_field": raw_token, "plain_with_token": secret},
                "items": [{"token": raw_token}],
            }),
            resp_headers=[("Set-Cookie", f"sid={raw_token}; HttpOnly; Secure")],
            resp_text=json.dumps({"id": 1, "echo": secret, "refresh_token": raw_token}),
        )
    ]
    out = forge.generate(_har(*entries), languages=["python", "typescript"], skill=True)
    full_blob = json.dumps(out)
    assert raw_token not in full_blob, f"{kind} raw token leaked into generated output"
    assert secret not in full_blob, f"{kind} secret leaked into generated output"
    assert out["summary"]["redaction"]["total"] >= 4
    for fname in ("client.py", "client.ts", "SKILL.md"):
        assert raw_token not in out["files"][fname]
        assert secret not in out["files"][fname]


@pytest.mark.parametrize(
    "url,leaked",
    [
        ("https://alice:SuperSecretPass99@api.example.com/v1/orders", "SuperSecretPass99"),
        ("https://alice:SuperSecretPass99@api.example.com:8443/v1/orders", "alice"),
        ("https://onlytoken@api.example.com/v1/orders", "onlytoken"),
        ("http://admin:P4ssw0rd!@[::1]:8080/v1/orders", "P4ssw0rd!"),
    ],
)
def test_p0_redaction_strips_url_userinfo_from_origin_and_generated_clients(url, leaked):
    out = forge.generate(_har(_make_entry("GET", url)), languages=["python", "typescript"], skill=True)
    blob = json.dumps(out)
    assert leaked not in blob
    assert "@" not in out["summary"]["origins"][0]
    assert out["summary"]["redaction"]["removed"].get("url:userinfo", 0) >= 1
    assert "API_FORGE_TOKEN" in out["env_vars"]


def test_p0_redaction_strips_secret_and_sensitive_path_param_examples():
    path_val = "".join(("9f8e", "7d6c", "5b4a", "3210", "fedc", "ba"))
    e1 = _make_entry("GET", f"https://api.example.com/v1/tokens/{path_val}")
    e2 = _make_entry("GET", f"https://api.example.com/v1/verify/{SAMPLE_JWT}")
    e3 = _make_entry("GET", "https://api.example.com/v1/sessions/sess_" + "a1" * 6)
    summary = forge.inspect_har(_har(e1, e2, e3))
    blob = json.dumps(summary)
    assert path_val not in blob
    assert SAMPLE_JWT not in blob
    assert ("sess_" + "a1" * 6) not in blob
    # JWT segment must be normalized into a path template parameter, not left literal
    verify_ep = next(ep for ep in summary["endpoints"] if "/verify/" in ep["path"])
    assert "{" in verify_ep["path"] and "}" in verify_ep["path"]
    assert verify_ep["path_params"][0]["example"] == forge.REDACTED


def test_rescrub_route_strips_secrets_injected_in_client_supplied_summary():
    client = TestClient(server.app)
    evil_summary = {
        "origins": ["https://alice:TopSecret99@api.example.com"],
        "endpoints": [
            {
                "id": "ep1",
                "origin": "https://alice:TopSecret99@api.example.com",
                "method": "GET",
                "path": "/v1/items",
                "headers": {"x-note": f"Bearer {SAMPLE_JWT}"},
                "query": [{"name": "api_key", "sensitive": True}],
                "auth_env": ["API_FORGE_TOKEN", "EVIL_INJECTED_ENV"],
            }
        ],
    }
    resp = client.post(
        "/api/forge/generate",
        headers=AUTH,
        json={"summary": evil_summary, "languages": ["python"], "skill": False},
    )
    assert resp.status_code == 200
    body = resp.text
    assert SAMPLE_JWT not in body
    assert "TopSecret99" not in body
    assert "EVIL_INJECTED_ENV" not in body


# ---------------------------------------------------------------- endpoint inference & schema

@pytest.mark.parametrize(
    "seg,expected",
    [
        ("42", True),
        ("550e8400-e29b-41d4-a716-446655440000", True),
        ("01ARZ3NDEKTSV4RRFFQ69G5FAV", True),  # ULID
        ("abcdef1234567890", True),  # 16-char hex with digits
        ("ord_9876543210", True),  # mixed id
        (SAMPLE_JWT, True),  # secret-shaped segment with dots
        ("v1", False),
        ("v2.1", False),
        ("items", False),
        ("my-long-human-readable-article-slug-2026", False),  # > 3 hyphens
        ("", False),
    ],
)
def test_segment_is_id_classification(seg, expected):
    assert forge.segment_is_id(seg) is expected


def test_normalize_path_handles_plurals_and_duplicate_id_names():
    tpl, params = forge.normalize_path("/api/v2/categories/12/boxes/34/classes/56")
    # "class" is a Python keyword so _id_param_name falls back to "id"
    assert tpl == "/api/v2/categories/{category_id}/boxes/{box_id}/classes/{id}"
    assert [p["name"] for p in params] == ["category_id", "box_id", "id"]

    tpl2, params2 = forge.normalize_path("/api/items/1/items/2")
    assert tpl2 == "/api/items/{item_id}/items/{item_id2}"
    assert [p["name"] for p in params2] == ["item_id", "item_id2"]


def test_infer_schema_merges_optional_fields_and_caps_deep_nesting():
    # Deep nesting > 8 levels must terminate cleanly without RecursionError
    deep: dict = {"leaf": 1}
    for _ in range(25):
        deep = {"child": deep}
    schema = forge.infer_schema(deep)
    assert schema["types"] == ["object"]

    e1 = _make_entry("GET", "https://api.example.com/v1/users",
                     resp_text='{"users": [{"id": 1, "name": "A"}]}')
    e2 = _make_entry("GET", "https://api.example.com/v1/users",
                     resp_text='{"users": [{"id": 2, "name": "B", "bio": "hi"}], "next": "c2"}')
    summary = forge.inspect_har(_har(e1, e2))
    rs = summary["endpoints"][0]["response_schema"]
    assert "users" in rs["required"]
    assert "next" not in rs["required"]
    item_schema = rs["properties"]["users"]["items"]
    assert "id" in item_schema["required"]
    assert "bio" not in item_schema["required"]


def test_openapi_schema_includes_api_forge_routes():
    spec = server.app.openapi()
    paths = spec.get("paths", {})
    assert "/api/forge/status" in paths
    assert "/api/forge/inspect" in paths
    assert "/api/forge/generate" in paths
    assert "post" in paths["/api/forge/inspect"]
    assert "post" in paths["/api/forge/generate"]


# ---------------------------------------------------------------- malformed input & error handling

@pytest.mark.parametrize(
    "bad_input,expected_substr",
    [
        (b"\xff\xfe\x00", "UTF-8"),
        ("", "empty"),
        ("   \n\t  ", "empty"),
        ("{bad json", "line 1"),
        ("12345", "No HAR entries"),
        ("null", "No HAR entries"),
        ({"log": "not-a-dict"}, "No HAR entries"),
        ({"log": {"entries": "not-a-list"}}, "No HAR entries"),
    ],
)
def test_parse_har_malformed_inputs_raise_forge_error(bad_input, expected_substr):
    with pytest.raises(forge.ForgeError, match=expected_substr):
        forge.parse_har(bad_input)


def test_inspect_har_tolerates_malformed_entry_fields():
    weird = {
        "request": {
            "method": "POST",
            "url": "https://api.example.com/v1/weird",
            "headers": "not-a-list",
            "cookies": "not-a-list",
            "postData": "not-a-dict",
        },
        "response": "not-a-dict",
    }
    # Should not raise an unhandled TypeError/AttributeError
    summary = forge.inspect_har([weird])
    assert summary["entries_total"] == 1


def test_generate_route_rejects_malformed_summary_with_422():
    client = TestClient(server.app)
    for bad_summary in ({}, {"endpoints": "nope"}, {"endpoints": [{"id": 1}]}):
        r = client.post("/api/forge/generate", headers=AUTH, json={"summary": bad_summary})
        assert r.status_code == 422


# ---------------------------------------------------------------- size limits

def test_parse_har_rejects_oversized_bytes_before_utf8_decode(monkeypatch):
    monkeypatch.setattr(forge, "MAX_HAR_CHARS", 16)
    # Invalid UTF-8 bytes exceeding limit must fail on size check, not UnicodeDecodeError
    oversized_bad_utf8 = b"\xff" * 32
    with pytest.raises(forge.ForgeError, match="too large"):
        forge.parse_har(oversized_bad_utf8)


def test_parse_har_rejects_oversized_str_and_caps_entries(monkeypatch):
    monkeypatch.setattr(forge, "MAX_HAR_CHARS", 32)
    with pytest.raises(forge.ForgeError, match="too large"):
        forge.parse_har("{" + " " * 40 + "}")

    monkeypatch.setattr(forge, "MAX_HAR_CHARS", 60 * 1024 * 1024)
    monkeypatch.setattr(forge, "MAX_ENTRIES", 3)
    entries = [_make_entry("GET", f"https://api.example.com/v1/r{i}") for i in range(10)]
    parsed = forge.parse_har(_har(*entries))
    assert len(parsed) == 3


def test_inspect_har_caps_endpoints_and_response_body_size(monkeypatch):
    monkeypatch.setattr(forge, "MAX_ENDPOINTS", 2)
    entries = [_make_entry("GET", f"https://api.example.com/v1/ep{i}") for i in range(6)]
    summary = forge.inspect_har(_har(*entries))
    assert len(summary["endpoints"]) == 2

    monkeypatch.setattr(forge, "MAX_BODY_CHARS", 20)
    decoded = forge._decode_content({"text": "a" * 200})
    assert len(decoded) == 20


def test_inspect_route_returns_413_when_har_exceeds_limit(monkeypatch):
    monkeypatch.setattr(forge_routes, "MAX_HAR_TEXT", 32)
    client = TestClient(server.app)
    r = client.post("/api/forge/inspect", headers=AUTH, json={"har": "x" * 64})
    assert r.status_code == 413


# ---------------------------------------------------------------- path traversal & URL validation in capture_har

@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "../escape.har",
        "sub/../../etc/passwd.har",
        "..",
        "capture.har\x00.txt",
        "capture.json",
        "/etc/passwd",
    ],
)
def test_capture_har_rejects_path_traversal_and_bad_paths(bad_path):
    with pytest.raises(forge.ForgeError):
        forge.capture_har("https://example.com", bad_path)


@pytest.mark.parametrize("bad_url", ["", "file:///etc/passwd", "javascript:alert(1)", "ftp://example.com/a"])
def test_capture_har_rejects_non_http_urls(bad_url):
    with pytest.raises(forge.ForgeError, match="http:// or https://"):
        forge.capture_har(bad_url, "out.har")


def test_capture_har_enforces_base_dir_containment_including_symlinks(tmp_path):
    allowed = tmp_path / "captures"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()

    # Absolute path outside base_dir must be rejected
    with pytest.raises(forge.ForgeError, match="escapes"):
        forge.capture_har("https://example.com", str(outside / "leak.har"), base_dir=allowed)

    # Symlink inside base_dir pointing outside must also be rejected
    link = allowed / "link.har"
    try:
        link.symlink_to(outside / "target.har")
    except OSError:
        pytest.skip("symlinks unavailable on this platform")
    with pytest.raises(forge.ForgeError, match="escapes"):
        forge.capture_har("https://example.com", str(link), base_dir=allowed)


def test_capture_har_writes_to_validated_path_with_mocked_playwright(tmp_path, monkeypatch):
    recorded: dict = {}

    class _FakePage:
        def goto(self, url, wait_until=None):
            recorded["url"] = url
        def wait_for_timeout(self, ms):
            recorded["wait_ms"] = ms

    class _FakeContext:
        def new_page(self):
            return _FakePage()
        def close(self):
            Path(recorded["har_path"]).write_text('{"log":{"entries":[]}}', encoding="utf-8")

    class _FakeBrowser:
        def new_context(self, record_har_path=None):
            recorded["har_path"] = record_har_path
            return _FakeContext()
        def close(self):
            recorded["closed"] = True

    class _FakePW:
        def __enter__(self):
            return types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda headless=True: _FakeBrowser()))
        def __exit__(self, *a):
            return False

    fake_sync = types.ModuleType("playwright.sync_api")
    fake_sync.sync_playwright = lambda: _FakePW()  # type: ignore[attr-defined]
    fake_pkg = types.ModuleType("playwright")
    fake_pkg.sync_api = fake_sync  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", fake_pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_sync)
    monkeypatch.setattr(forge, "playwright_available", lambda: True)

    out = forge.capture_har("https://example.com", "session.har", wait_ms=999999, base_dir=tmp_path)
    assert Path(out).resolve() == (tmp_path / "session.har").resolve()
    assert Path(out).is_file()
    assert recorded["wait_ms"] == 60000  # clamped
    assert recorded["closed"] is True

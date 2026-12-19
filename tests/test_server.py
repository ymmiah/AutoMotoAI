"""API + agent tests (mocked AI)."""

import base64
import os

import pytest
from fastapi.testclient import TestClient

from mewlith import __version__, agent, desktop, router, server
from mewlith.providers import REGISTRY
from mewlith.routes import _common


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    for p in REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MEWLITH_WORKDIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-g")


@pytest.fixture
def client():
    return TestClient(server.app)


H = {"X-Mewlith-Token": server.SESSION_TOKEN}


def test_index_needs_launch_link_and_never_shows_token(client):
    assert client.get("/").status_code == 401  # locked page without the session cookie
    url = client.post("/api/session/launch", headers=H).json()["url"]
    r = client.get("/?" + url.split("?", 1)[1], follow_redirects=False)
    assert r.status_code == 303 and "httponly" in r.headers["set-cookie"].lower()
    assert "samesite=strict" in r.headers["set-cookie"].lower()
    r = client.get("/")
    assert r.status_code == 200 and __version__ in r.text and server.SESSION_TOKEN not in r.text
    # the launch link is one-time
    assert TestClient(server.app).get("/?" + url.split("?", 1)[1], follow_redirects=False).status_code == 403


def test_api_requires_token(client):
    assert client.get("/api/status").status_code == 403
    assert client.get("/api/status", headers=H).json()["version"] == __version__


def test_chat_returns_provider_and_actions(client, monkeypatch):
    reply = 'Sure!\n```actions\n[{"tool":"create_folder","args":{"path":"demo"},"why":"make it"}]\n```'
    monkeypatch.setattr(_common, "ask", lambda *a, **k: router.Answer(reply, "gemini", "m", "chat", [{"provider": "gemini", "ok": True}]))
    r = client.post("/api/chat", headers=H, json={"messages": [{"role": "user", "content": "make a folder"}]})
    body = r.json()
    assert body["provider"] == "gemini" and body["text"] == "Sure!"
    assert body["actions"][0]["tool"] == "create_folder" and body["actions"][0]["risk"] == "confirm"


def test_actions_need_confirmation(client, tmp_path):
    a = {"tool": "create_folder", "args": {"path": "x"}}
    assert client.post("/api/actions/execute", headers=H, json={"action": a}).json()["needs_confirmation"]
    assert not (tmp_path / "x").exists()
    assert client.post("/api/actions/execute", headers=H, json={"action": a, "confirmed": True}).json()["ok"]
    assert (tmp_path / "x").is_dir()


def test_shell_off_by_default():
    res = desktop.execute({"tool": "run_command", "args": {"command": "echo hi"}}, confirmed=True)
    assert not res["ok"] and "disabled" in res["error"]


def test_create_file_never_overwrites(tmp_path):
    assert desktop.execute({"tool": "create_file", "args": {"path": "a.txt", "content": "1"}}, confirmed=True)["ok"]
    assert not desktop.execute({"tool": "create_file", "args": {"path": "a.txt", "content": "2"}}, confirmed=True)["ok"]
    assert (tmp_path / "a.txt").read_text() == "1"


def test_split_actions_drops_unknown_tools():
    text, acts = agent.split_actions('ok\n```actions\n[{"tool":"rm_rf","args":{}},{"tool":"open_url","args":{"url":"x.com"}}]\n```')
    assert text == "ok" and [a["tool"] for a in acts] == ["open_url"]


def test_mobile_prompt_has_no_desktop_tools():
    assert "open_app" not in agent.system_prompt(client="mobile")


def test_split_actions_accepts_unfenced_block():
    text, acts = agent.split_actions('Done.\nactions [{"tool": "open_url", "args": {"url": "ymmiah.com"}, "why": "x"}]')
    assert text == "Done." and acts[0]["tool"] == "open_url"


def test_oversized_request_body_is_refused_before_buffering(client, monkeypatch):
    # a declared Content-Length above the cap is refused with 413 without the body being read
    r = client.post("/api/files/upload", headers={**H, "Content-Length": str(server.MAX_REQUEST_BODY + 1)},
                    json={"name": "big.bin", "data": "AAAA", "dir": "uploads"})
    assert r.status_code == 413
    # a chunked body (no Content-Length) past the cap is refused the same way;
    # the cap is lowered here so the test stays light. FastAPI turns the aborted
    # read into a 400, but the body is never buffered past the cap, which is the point.
    monkeypatch.setattr(_common, "MAX_REQUEST_BODY", 1024)
    chunks = (b"x" * 600 for _ in range(3))
    r = client.post("/api/chat", headers=H, content=chunks)
    assert r.status_code == 400


def test_small_upload_still_works(client):
    data = base64.b64encode(b"hello").decode()
    r = client.post("/api/files/upload", headers=H,
                    json={"name": "hello.txt", "data": data, "dir": "uploads"})
    assert r.status_code == 200, r.text
    assert r.json()["path"] == "uploads/hello.txt"


def test_upload_name_exhaustion_returns_409_not_overwrite(client):
    from mewlith import sandbox

    uploads = sandbox.default_root() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    original = uploads / "dup.txt"
    original.write_text("original")
    for i in range(2, 1000):
        (uploads / f"dup ({i}).txt").write_text("copy")
    assert server._next_upload_path(original) is None
    assert server._next_upload_path(uploads / "fresh.txt").name == "fresh.txt"
    data = base64.b64encode(b"new content").decode()
    r = client.post("/api/files/upload", headers=H,
                    json={"name": "dup.txt", "data": data, "dir": "uploads"})
    assert r.status_code == 409, r.text
    assert original.read_text() == "original"


def test_files_listing_skips_dangling_symlink(client):
    from mewlith import sandbox

    root = sandbox.default_root()
    (root / "real.txt").write_text("hi")
    os.symlink(root / "missing-target.txt", root / "dangling.txt")
    r = client.get("/api/files", headers=H)
    assert r.status_code == 200, r.text
    names = [item["name"] for item in r.json()["items"]]
    assert "real.txt" in names and "dangling.txt" not in names


def _stream_hi(client):
    conv = client.post("/api/conversations", headers=H, json={"mode": "chat"}).json()
    return client.post("/api/conversations/chat/stream", headers=H,
                       json={"conversation_id": conv["id"], "message": "Hi", "prefer": "local"})


def test_chat_stream_keeps_provider_failure_detail(client, monkeypatch):
    from mewlith import gguf_runtime

    monkeypatch.setattr(gguf_runtime, "ready", lambda: False)

    def fail(*args, **kwargs):
        raise router.AllProvidersFailed([{"provider": "local", "model": "sample", "error": "engine stopped during load"}])

    monkeypatch.setattr(_common, "ask", fail)
    reply = _stream_hi(client)
    assert reply.status_code == 200
    assert "engine stopped during load" in reply.text
    assert '"done": true' not in reply.text


def test_chat_stream_handles_no_provider(client, monkeypatch):
    from mewlith import gguf_runtime

    monkeypatch.setattr(gguf_runtime, "ready", lambda: False)

    def fail(*args, **kwargs):
        raise router.NoProviderError("Choose a downloaded model")

    monkeypatch.setattr(_common, "ask", fail)
    assert "Choose a downloaded model" in _stream_hi(client).text


@pytest.mark.parametrize("tokens, expected", [((), "returned no reply"), (("Hello",), '"done": true')])
def test_chat_stream_requires_nonempty_local_reply(client, monkeypatch, tokens, expected):
    from mewlith import gguf_runtime

    monkeypatch.setattr(gguf_runtime, "ready", lambda: True)
    monkeypatch.setattr(gguf_runtime, "iter_chat", lambda *a, **k: iter(tokens))
    monkeypatch.setattr(gguf_runtime, "generation_cancelled", lambda: False)
    reply = _stream_hi(client)
    assert expected in reply.text
    assert ('"done": true' in reply.text) == bool(tokens)

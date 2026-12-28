"""FreeLLMApi and the one chat box.

The composer used to copy the provider menu into the model menu and never sent a model id,
so a chosen model never reached chat or the assistant. These tests use a fake gateway and
fake providers: no real key and no network.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import freellmapi, providers, router, server, settings
from mewlith.routes._common import ChatConvIn, ChatIn

WEB = Path(__file__).resolve().parents[1] / "mewlith" / "web"
STATIC = WEB / "static"
KEY = "freellmapi-test-key-value"


class FakeKeychain:
    label = "test keychain"

    def __init__(self):
        self.d = {}

    def set_password(self, service, user, value):
        self.d[(service, user)] = value

    def get_password(self, service, user):
        return self.d.get((service, user))

    def delete_password(self, service, user):
        self.d.pop((service, user), None)


@pytest.fixture()
def kc(monkeypatch):
    box = FakeKeychain()
    from mewlith import free_router

    monkeypatch.setattr(free_router, "_backend", lambda: box)
    return box


def test_gateway_key_stays_out_of_settings(kc):
    where = freellmapi.set_key(KEY)
    assert where == "keychain"
    assert freellmapi.get_key() == KEY
    settings.update({"freellmapi": {"url": "http://localhost:3001/v1", "model": "auto", "key": KEY}})
    saved = json.loads(settings.path().read_text(encoding="utf-8"))
    assert saved["freellmapi"] == {"url": "http://localhost:3001/v1", "model": "auto"}
    assert KEY not in settings.path().read_text(encoding="utf-8")
    public = freellmapi.public()
    assert public["configured"] is True and "key" not in public and KEY not in json.dumps(public)
    freellmapi.remove_key()
    assert freellmapi.get_key() is None


def test_bad_gateway_address_is_refused():
    with pytest.raises(settings.SettingsError):
        settings.update({"freellmapi": {"url": "http://169.254.169.254/v1", "model": "auto"}})
    with pytest.raises(settings.SettingsError):
        settings.update({"freellmapi": {"url": "http://localhost:3001/v1", "model": "bad model"}})


def test_chat_and_assistant_use_the_selected_model(kc, monkeypatch):
    freellmapi.set_key(KEY)
    settings.update({"freellmapi": {"url": "http://127.0.0.1:3001/v1", "model": "auto"}, "offline": False})
    seen = []

    def chat(spec, messages, model, key, **_kw):
        seen.append(("chat", spec.id, model, spec.url(), key))
        return "hello"

    def turn(spec, messages, model, key, **kw):
        seen.append(("agent", spec.id, model, bool(kw.get("tools")), kw.get("native")))
        return "done", []

    monkeypatch.setattr(providers, "iter_complete", lambda spec, messages, model, key, **kw: iter(["ok"]))
    ans = router.ask("hello", prefer="freellmapi", model="llama-3.1-8b", transport=chat)
    assert ans.provider == "freellmapi" and ans.model == "llama-3.1-8b"
    assert seen[0][3] == "http://127.0.0.1:3001/v1" and seen[0][4] == KEY
    events = list(router.iter_ask("hello", prefer="freellmapi", model="auto"))
    assert events[-1]["answer"].model == "auto" and events[-1]["answer"].provider == "freellmapi"
    step = router.ask_turn([{"role": "user", "content": "save a note"}], [{"type": "function", "function": {"name": "write_file"}}],
                           known={"write_file"}, prefer="freellmapi", model="auto", transport=turn)
    assert step.provider == "freellmapi" and step.model == "auto"
    assert seen[-1][0] == "agent" and seen[-1][1] == "freellmapi"


def test_a_chat_model_is_used_for_assistant_steps_when_assistant_is_automatic(monkeypatch):
    settings.update({"ai_tasks": {"chat": {"provider": "groq", "model": "llama-3.3-70b-versatile"}}, "offline": False})
    seen = []

    def turn(spec, messages, model, key, **_kw):
        seen.append((spec.id, model))
        return "ok", []

    router.ask_turn([{"role": "user", "content": "hello"}], [], known=set(),
                    keys={"groq": "test-groq"}, transport=turn)
    assert seen[0] == ("groq", "llama-3.3-70b-versatile")


def test_gateway_test_redacts_the_key(monkeypatch):
    calls = []

    def fake_open(url, *, key, data, timeout):
        calls.append((url, key, data))
        if url.endswith("/models"):
            return 200, {"data": [{"id": "auto"}, {"id": "llama-3.1-8b"}]}
        body = json.loads(data)
        assert body["model"] == "auto"
        return 200, {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(freellmapi, "_open", fake_open)
    out = freellmapi.test_connection("http://localhost:3001/v1", "auto", KEY)
    assert out["ok"] is True and "llama-3.1-8b" in out["models"]
    assert KEY not in json.dumps(out)
    assert calls[0][1] == KEY and calls[0][0] == "http://localhost:3001/v1/models"

    def fail_open(url, *, key, data, timeout):
        raise freellmapi.GatewayError(f"the server answered 401: bearer {key}")

    monkeypatch.setattr(freellmapi, "_open", fail_open)
    bad = freellmapi.list_models("http://localhost:3001/v1", KEY)
    assert bad["ok"] is False and KEY not in bad["error"]


def test_settings_api_never_returns_the_key(kc):
    c = TestClient(server.app)
    headers = {"X-Mewlith-Token": server.SESSION_TOKEN}
    r = c.put("/api/freellmapi", json={"url": "http://localhost:3001/v1", "model": "auto", "key": KEY}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["configured"] is True and body["model"] == "auto" and KEY not in r.text
    assert KEY not in settings.path().read_text(encoding="utf-8")
    assert c.get("/api/freellmapi", headers=headers).json()["url"] == "http://localhost:3001/v1"
    gone = c.post("/api/freellmapi/remove", headers=headers)
    assert gone.status_code == 200 and gone.json()["configured"] is False


def test_chat_request_accepts_a_model_and_rejects_a_bad_one():
    assert ChatIn(messages=[{"role": "user", "content": "hi"}], model="auto").model == "auto"
    assert ChatConvIn(conversation_id="c", message="hi", model=None).model is None
    from fastapi import HTTPException

    from mewlith.routes.chat import _model_arg

    assert _model_arg("  llama-3.1-8b ") == "llama-3.1-8b"
    assert _model_arg("  ") is None
    with pytest.raises(HTTPException):
        _model_arg("not a model")


def test_one_chat_box_in_the_shared_screen():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    composer = (STATIC / "app-chat-composer.js").read_text(encoding="utf-8")
    shell = (STATIC / "shell.js").read_text(encoding="utf-8")
    models = (STATIC / "app-settings-models.js").read_text(encoding="utf-8")
    assert html.count('id="composer"') == 0  # the composer is built in app-chat.js
    assert (STATIC / "app-chat.js").read_text(encoding="utf-8").count('id: "composer"') == 1
    assert 'id="modeSeg"' not in html
    assert "data-cmp-mode" not in shell
    assert "Chat only" not in shell
    assert "/api/agent" in composer and "model: picked.model" in composer
    assert "streamLocalChat" not in composer
    assert "FreeLLMApi" in models and "http://localhost:3001/v1" in models and "freellmapi-" in models
    assert "ChatGPT" not in composer and "ChatGPT" not in models and "ChatGPT" not in shell

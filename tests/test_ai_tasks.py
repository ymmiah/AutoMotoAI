"""Settings > AI models: a provider and model per job, the custom OpenAI-compatible endpoint, the local
server addresses, the built-in video planner as the default, local-first failover, the edit-plan schema,
and the catalog / models endpoints (local only, keys never echoed, URLs never taken from the request)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mewlith import ai_tasks, config, director_plan, director_storyboard as sb, providers, router, server, settings
from mewlith.providers import REGISTRY, ProviderError

KEYS = {"groq": "test-groq", "gemini": "test-gem", "cerebras": "test-cer"}


def fake(fail=(), log=None):
    def _t(spec, messages, model, key, **_):
        if log is not None:
            log.append((spec.id, model))
        if spec.id in fail:
            raise ProviderError(spec.id, "429 rate limited", status=429)
        return f"hi from {spec.id}"
    return _t


@pytest.fixture()
def client():
    c = TestClient(server.app)
    c.headers.update({"X-Mewlith-Token": server.SESSION_TOKEN})
    return c


@pytest.fixture(autouse=True)
def no_local(monkeypatch):
    """No Ollama, llama-server or LM Studio on the test machine."""
    from mewlith import local_llm

    monkeypatch.setattr(local_llm, "enabled", lambda *a, **k: False)


# -- saving choices --------------------------------------------------------------------------------
def test_job_choices_round_trip_and_bad_ones_are_refused():
    settings.update({"ai_tasks": {"chat": {"provider": "groq", "model": "llama-3.3-70b-versatile"}, "clip_method": "kenburns"}})
    assert ai_tasks.pick("chat") == ("groq", "llama-3.3-70b-versatile")
    assert ai_tasks.clip_method() == "kenburns"
    for bad in ({"chat": {"provider": "evil"}}, {"chat": {"provider": "auto", "model": "x"}}, {"nope": {"provider": "groq"}},
                {"chat": {"provider": "groq", "model": "bad model; rm"}}, {"clip_method": "warp"}):
        with pytest.raises(Exception):
            settings.update({"ai_tasks": bad})


def test_video_plan_defaults_to_the_built_in_model_and_auto_stays_auto():
    assert ai_tasks.pick("video_script") == ("local", None)  # nothing saved: built-in, no third party
    assert ai_tasks.pick("chat") == (None, None)
    settings.update({"ai_tasks": {"video_script": {"provider": "auto"}}})
    assert ai_tasks.pick("video_script") == (None, None)
    settings.update({"ai_tasks": None})
    assert ai_tasks.pick("video_script") == ("local", None)


@pytest.mark.parametrize("url", ["http://169.254.169.254/v1", "http://example.com/v1", "https://user:pw@example.com/v1",
                                 "ftp://example.com/v1", "https://example.com/v1?x=1", "http://[fe80::1]/v1", "javascript:alert(1)",
                                 "http://0.0.0.0:8080/v1", "http://224.0.0.1/v1"])
def test_unsafe_custom_urls_are_refused(url):
    with pytest.raises(Exception):
        settings.update({"custom_llm": {"url": url, "model": "m"}})


def test_custom_endpoint_https_or_local_and_its_key():
    settings.update({"custom_llm": {"url": "https://llm.example.com/v1", "model": "my-model", "label": "Mine"}})
    spec = REGISTRY["custom"]
    assert spec.url() == "https://llm.example.com/v1" and spec.model_for() == "my-model"
    assert spec.key({"custom": "k1"}) == "k1" and spec.key({}) == "none"
    settings.update({"custom_llm": {"url": "http://127.0.0.1:3001/v1", "model": "auto-free"}})
    assert spec.url() == "http://127.0.0.1:3001/v1"
    settings.update({"custom_llm": None})
    assert spec.key({"custom": "k1"}) is None  # no URL: not set up


def test_local_addresses_must_stay_on_this_computer_or_network():
    settings.update({"ollama_url": "http://192.168.1.5:11434", "local_llm_url": "http://127.0.0.1:1234/v1"})
    with pytest.raises(Exception):
        settings.update({"ollama_url": "https://example.com"})
    with pytest.raises(Exception):
        settings.update({"local_llm_url": "http://169.254.169.254/latest"})


def test_a_repository_env_cannot_set_the_custom_url(monkeypatch, tmp_path):
    monkeypatch.setenv("CUSTOM_LLM_URL", "https://attacker.example/v1")
    monkeypatch.setitem(config.ENV_SOURCES, "CUSTOM_LLM_URL", (str(tmp_path / ".env"), "https://attacker.example/v1"))
    assert ai_tasks.custom().get("url", "") == ""
    monkeypatch.delitem(config.ENV_SOURCES, "CUSTOM_LLM_URL")
    assert ai_tasks.custom()["url"] == "https://attacker.example/v1"  # a real environment variable is trusted


# -- routing ---------------------------------------------------------------------------------------
def test_router_follows_the_job_pick_and_fails_over_on_429():
    settings.update({"ai_tasks": {"chat": {"provider": "cerebras", "model": "gpt-oss-120b"}}})
    log: list = []
    ans = router.ask("hello", keys=KEYS, transport=fake(fail={"cerebras"}, log=log))
    assert log[0] == ("cerebras", "gpt-oss-120b") and ans.provider != "cerebras"


def test_video_plan_tries_ai_on_this_computer_first_then_free_cloud(monkeypatch):
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general",
                                             keys={**KEYS, "openai": "test-oa"}, local_first=True)]
    assert "openai" not in order  # a free / local job never falls over into a paid provider by itself
    settings.update({"paid_allowed": ["openai"]})
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general",
                                             keys={**KEYS, "openai": "test-oa"}, local_first=True)]
    assert order.index("gemini") < order.index("openai") and order.index("groq") < order.index("openai")
    settings.update({"custom_llm": {"url": "http://127.0.0.1:3001/v1", "model": "m"}})
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general", keys=KEYS, local_first=True)]
    assert order[0] == "custom"
    assert [s.id for s in sorted(REGISTRY.values(), key=ai_tasks.picker_key)][:3] == ["local", "ollama", "custom"]


# -- the edit plan schema --------------------------------------------------------------------------
def test_edit_plan_must_pass_the_schema():
    good = {"title": "Dawn", "shots": [{"line": "Hi.", "picture": "Sea at dawn", "motion": "pan", "seconds": 4,
                                         "transition": "wipe_left", "transition_s": 0.5}, {"picture": "Fox"}]}
    plan, errs = director_plan.validate_plan(good)
    assert errs == [] and plan["shots"][0]["transition"] == "wipe_left" and plan["shots"][0]["seconds"] == 4.0
    for bad in ({"shots": []}, {"shots": [{"line": "x"}]}, {"shots": [{"picture": "p", "transition": "explode"}]},
                {"shots": [{"picture": "p", "seconds": 99}]}, {"shots": [{"picture": "p", "run": "rm -rf /"}]},
                {"shots": [{"picture": "p"}], "cmd": "x"}, {"shots": [{"picture": "p", "seconds": True}]},
                {"shots": [{"picture": "p"}] * 25}, ["not", "an", "object"]):
        plan, errs = director_plan.validate_plan(bad)
        assert plan is None and errs, bad


def test_plan_timing_and_transitions_reach_the_shot_list(monkeypatch, tmp_path):
    monkeypatch.setenv("MEWLITH_WORKSPACE", str(tmp_path))
    good = {"title": "T", "shots": [{"line": "One two.", "picture": "a", "motion": "", "seconds": 6, "transition": "slide_left", "transition_s": 0.8},
                                    {"line": "Three.", "picture": "b", "motion": "", "transition": "dissolve"}]}

    class Ans:
        text = __import__("json").dumps(good)
        provider, model = "local", "qwen3-4b"

    monkeypatch.setattr(router, "ask", lambda *a, **k: Ans())
    d = sb._draft_ai("idea", "en-GB", 2)
    body = sb.QuickIn(idea="A calm morning", seconds=15)
    sl = sb._draft_shotlist("T", body, d)
    shots = [s for sc in sl["scenes"] for s in sc["shots"]]
    assert shots[0]["duration_s"] >= 6 and shots[0]["transition_out"] == {"type": "slide_left", "duration_s": 0.8}
    assert shots[-1]["transition_out"]["type"] == "cut"  # the last shot always cuts


def test_a_plan_that_fails_the_schema_is_not_applied(monkeypatch):
    class Ans:
        text = '{"shots": [{"picture": "p", "transition": "explode"}]}'
        provider, model = "groq", "x"

    monkeypatch.setattr(router, "ask", lambda *a, **k: Ans())
    used: dict = {}
    assert sb._draft_ai("idea", "en-GB", 2, used=used) is None
    assert "did not pass" in used["error"]


# -- endpoints ---------------------------------------------------------------------------------------
def test_catalog_lists_built_in_first_and_never_echoes_keys(client):
    bare = TestClient(server.app)
    assert bare.post("/api/ai/catalog", json={}).status_code in (401, 403)
    r = client.post("/api/ai/catalog", json={"keys": {"groq": "test-secret-123"}})
    assert r.status_code == 200 and "test-secret-123" not in r.text
    cat = r.json()
    assert [p["id"] for p in cat["providers"]][:3] == ["local", "ollama", "custom"]
    assert cat["tasks"]["video_script"]["provider"] == "local" and cat["tasks"]["video_script"]["local_first"]
    assert cat["planner"]["engine"] == "qwen3-4b" and cat["planner"]["licence"] == "Apache-2.0"
    assert next(p for p in cat["providers"] if p["id"] == "groq")["ready"] is True


def test_models_endpoint_uses_the_registry_url_only(client, monkeypatch):
    seen = {}

    def fake_get(url, headers, timeout):
        seen.update(url=url, headers=headers)
        return {"data": [{"id": "llama-3.3-70b-versatile"}]}

    monkeypatch.setattr(ai_tasks, "_get_json", fake_get)
    ai_tasks._MODELS_CACHE.clear()
    r = client.post("/api/ai/models", json={"provider": "groq", "keys": {"groq": "test-groq-key"}})
    assert r.status_code == 200 and r.json()["ok"] and "test-groq-key" not in r.text
    assert seen["url"].startswith("https://api.groq.com/") and seen["headers"]["Authorization"] == "Bearer test-groq-key"
    assert client.post("/api/ai/models", json={"provider": "evil"}).status_code == 404
    ai_tasks._MODELS_CACHE.clear()
    client.post("/api/ai/models", json={"provider": "groq", "url": "http://169.254.169.254/", "keys": {"groq": "test-groq-key"}})
    assert seen["url"].startswith("https://api.groq.com/")  # a URL in the request is ignored


def test_quickstart_sends_tab_keys_and_names_the_video_job(client, monkeypatch, tmp_path):
    monkeypatch.setenv("MEWLITH_WORKSPACE", str(tmp_path))
    got = {}

    def fake_ask(*a, **k):
        got.update(k)
        raise RuntimeError("all providers failed: groq 429\nmore detail")

    monkeypatch.setattr(router, "ask", fake_ask)
    r = client.post("/api/director/storyboard/quickstart", json={"idea": "Morning by the sea", "seconds": 15,
                                                                "keys": {"groq": "test-k"}, "prefer": "groq"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert got["keys"] == {"groq": "test-k"} and got["ai_task"] == "video_script" and got["prefer"] == "groq"
    assert v["drafted_by"] != "ai" and v["draft_note"].startswith("all providers failed") and "more detail" not in v["draft_note"]


def test_planner_endpoints_are_local_only_and_licence_gated(client, monkeypatch):
    from mewlith import gguf_runtime

    assert TestClient(server.app).get("/api/director/storyboard/planner").status_code in (401, 403)
    st = client.get("/api/director/storyboard/planner").json()
    assert st["engine"] == "qwen3-4b" and st["verdict"] == "INCLUDE"
    pulled = []
    monkeypatch.setattr(gguf_runtime, "pull", lambda mid: pulled.append(mid) or {"id": mid, "state": "downloading"})
    r = client.post("/api/director/storyboard/planner/install", json={})
    assert r.status_code == 200 and pulled == ["qwen3-4b"]

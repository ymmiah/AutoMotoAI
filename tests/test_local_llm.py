"""Offline / local AI: Ollama + llama.cpp providers, model picker, Offline mode. No network needed."""

import pytest
from fastapi.testclient import TestClient

from mewlith import local_llm, planner, router, server, settings, tools
from mewlith.providers import REGISTRY

DEAD = "127.0.0.1:9"  # nothing listens here: "Ollama isn't running"


@pytest.fixture(autouse=True)
def no_cloud_keys(monkeypatch):
    for p in REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OLLAMA_HOST", DEAD)


def hw(ram, vram=None, kind=None):
    return {"ram_gb": ram, "gpu": ({"name": "GPU", "vram_gb": vram, "kind": kind or "nvidia"} if (vram or kind) else None)}


@pytest.mark.parametrize("h,best", [
    (hw(2), "qwen2.5:0.5b"), (hw(4), "qwen2.5:1.5b"), (hw(7.6), "qwen2.5:3b"), (hw(15.5), "qwen3.5:4b"),
    (hw(32), "qwen3.5:9b"), (hw(16, 4), "qwen2.5:3b"), (hw(16, 8), "qwen3:8b"), (hw(32, 12), "qwen3.5:9b"),
    (hw(64, 24), "qwen3.5:27b"), (hw(16, None, "apple"), "qwen3.5:9b"), (hw(8, None, "apple"), "qwen2.5:3b"),
])
def test_recommend_fits_the_computer(h, best):
    r = local_llm.recommend(h)
    assert r["best"] == best
    assert any(m["name"] == best and m["recommended"] and m["tools"] for m in r["models"])  # picks can use tools
    assert "GB" in r["why"]
    assert r["tier"] == local_llm.quality_tier(best)
    assert r["tier"] in r["why"] or best in r["why"]


def test_weak_computer_is_told_the_limit_and_a_strong_one_is_not():
    weak = local_llm.recommend(hw(4))
    assert weak["tier"] == "limited"
    assert "not as reliable as a cloud assistant" in weak["why"]
    assert weak["upgrade"] is None
    strong = local_llm.recommend(hw(32, 24))
    assert strong["tier"] == "strong" and strong["best"] == "qwen3.5:27b"
    assert "closest this computer can get to a cloud assistant" in strong["why"]
    everyday = local_llm.recommend(hw(15.5))
    assert everyday["tier"] == "everyday" and everyday["upgrade"]["name"]
    assert everyday["upgrade"]["slow"] is True and "slower on this CPU" in everyday["why"]


def test_context_grows_on_strong_hardware_and_stays_inside_the_model(monkeypatch):
    monkeypatch.setattr(local_llm, "model_info", lambda name: {"context_length": 32768})
    assert local_llm.context_size("qwen2.5:3b", {"ram_gb": 8, "gpu": None}) == 8192
    assert local_llm.context_size("qwen3:8b", {"ram_gb": 16, "gpu": {"vram_gb": 8, "kind": "nvidia"}}) == 16384
    assert local_llm.context_size("qwen3.5:9b", {"ram_gb": 32, "gpu": None}) == 16384
    assert local_llm.context_size("qwen3.5:9b", {"ram_gb": 16, "gpu": {"vram_gb": None, "kind": "apple"}}) == 16384
    monkeypatch.setenv("LOCAL_AI_CONTEXT", "4096")
    assert local_llm.context_size("qwen3:8b", {"ram_gb": 64, "gpu": {"vram_gb": 24}}) == 4096
    monkeypatch.setenv("LOCAL_AI_CONTEXT", "100000")
    assert local_llm.context_size("qwen3:8b", {"ram_gb": 64}) == 32768


def test_tool_turns_use_a_low_temperature():
    assert local_llm.tool_temperature(0.4) == 0.2
    assert local_llm.tool_temperature(0.1) == 0.1


def test_a_weaker_substitute_is_reported(monkeypatch):
    monkeypatch.setattr(local_llm, "installed_models", lambda max_age=5.0: ["qwen2.5:0.5b"])
    settings.update({"local_model": "qwen3.5:4b"})
    choice = local_llm.runtime_choice()
    assert choice["model"] == "qwen2.5:0.5b" and choice["substituted"] and choice["weaker"]
    assert "weaker" in choice["message"] and "qwen3.5:4b" in choice["message"]
    same = local_llm.runtime_choice(["qwen3.5:4b"])
    assert same["substituted"] is False and same["model"] == "qwen3.5:4b"


def test_catalogue_has_the_current_free_families():
    names = {m.name for m in local_llm.CATALOG}
    assert {"qwen3.5:4b", "qwen3.5:9b", "gemma4:e4b", "gpt-oss:20b", "deepseek-r1:8b", "llama3.2:3b"} <= names
    assert len(names) == len(local_llm.CATALOG) and all(local_llm.valid_model_name(n) for n in names)
    gemma3 = {m.name: m.tools for m in local_llm.CATALOG if m.name.startswith("gemma3")}
    assert gemma3 and not any(gemma3.values())  # Ollama lists no tool calling for Gemma 3


def test_small_computer_is_not_offered_big_models():
    names = {m["name"] for m in local_llm.recommend(hw(4))["models"]}
    assert "qwen2.5:7b" not in names and "qwen2.5:1.5b" in names


def test_hardware_detects_ram():
    h = local_llm.hardware()
    assert h["ram_gb"] is None or h["ram_gb"] > 0.5


def test_local_providers_off_until_turned_on(monkeypatch):
    # An existing install with Offline off (a fresh install starts offline, which turns Ollama on).
    settings.update({"offline": False})
    assert REGISTRY["ollama"].key() is None and REGISTRY["local"].key() is None
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:3b")
    o = REGISTRY["ollama"]
    assert o.key() == "local" and o.model_for() == "llama3.2:3b" and o.all_models("agent")[0] == "llama3.2:3b"
    assert o.url() == "http://127.0.0.1:9/v1" and o.public()["local"] is True


@pytest.mark.parametrize("models", [[], [{"name": "qwen2.5:3b"}]])
def test_offline_status_only_advertises_ollama_when_it_has_a_model(monkeypatch, models):
    monkeypatch.setenv("MEWLITH_OFFLINE", "1")
    monkeypatch.setattr(local_llm, "ollama_status", lambda: {"running": True, "models": models})
    rows = router.status()["providers"]
    assert next(row["configured"] for row in rows if row["id"] == "ollama") is bool(models)


def test_settings_model_turns_ollama_on():
    settings.update({"local_model": "qwen2.5:3b"})
    assert REGISTRY["ollama"].key() == "local" and REGISTRY["ollama"].model_for() == "qwen2.5:3b"


def test_local_urls_must_stay_on_this_computer_or_lan(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://8.8.8.8:11434")
    assert local_llm.ollama_url() == local_llm.DEFAULT_OLLAMA
    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0:11434")
    assert local_llm.ollama_url() == "http://127.0.0.1:11434"
    monkeypatch.setenv("LOCAL_LLM_URL", "https://api.example.com/v1")
    assert local_llm.local_server_url() is None and REGISTRY["local"].key() is None
    monkeypatch.setenv("LOCAL_LLM_URL", "http://192.168.1.20:8080")
    assert local_llm.local_server_url() == "http://192.168.1.20:8080/v1" and REGISTRY["local"].key() == "local"


def test_offline_mode_uses_only_local_ai(monkeypatch):
    settings.update({"offline": False})  # existing install, online: cloud routing applies until the env var is set
    monkeypatch.setenv("GEMINI_API_KEY", "test-g")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:3b")
    # no saved order: the recommended one, AI on this computer first, the cloud provider next
    online = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general")]
    assert online[0] == "ollama" and "gemini" in online
    settings.update({"provider_order": ["gemini", "ollama"]})  # a saved order always wins
    assert [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general")][0] == "gemini"
    settings.update({"provider_order": []})
    monkeypatch.setenv("MEWLITH_OFFLINE", "1")
    assert [p.id for p in router.plan_order(need_vision=False, prefer="gemini", task="general")] == ["ollama"]
    seen = []

    def fake(spec, messages, model, key, **_):
        seen.append((spec.id, model))
        return "local answer", []

    turn = router.ask_turn([{"role": "user", "content": "hi"}], [], known=set(), transport=fake)
    assert turn.provider == "ollama"
    assert seen == [("ollama", "qwen2.5:3b")]


def test_offline_without_local_model_explains_what_to_do(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-g")
    settings.update({"offline": True})
    assert local_llm.offline() and REGISTRY["ollama"].key() == "local"  # offline turns Ollama on
    monkeypatch.setenv("MEWLITH_OLLAMA", "0")
    monkeypatch.setattr(local_llm, "enabled", lambda pid: False)
    with pytest.raises(router.NoProviderError, match="Offline mode is on"):
        router.ask_turn([{"role": "user", "content": "hi"}], [], known=set(), transport=lambda *a, **k: ("x", []))


def test_offline_mode_removes_internet_tools(monkeypatch):
    settings.update({"offline": False})  # existing install, online: web tools are present until the env var is set
    on = tools.build()
    assert {"web_search", "fetch_url", "download_file"} <= set(on)
    monkeypatch.setenv("MEWLITH_OFFLINE", "true")
    off = tools.build(extra=[tools.Tool("mcp__notion__search", "x", {"type": "object", "properties": {}}, "risky",
                                        lambda ctx, **k: "", "mcp:notion")])
    assert not (local_llm.ONLINE_TOOLS & set(off)) and "mcp__notion__search" not in off
    assert {"read_file", "write_file", "run_python"} & set(off)
    p = planner.plan("search the web for the latest news about solar panels", off)
    assert not {"web_search", "fetch_url"} & set(p.tools)
    assert "Offline mode" in planner.prompt_block(p)


def test_settings_validation():
    with pytest.raises(settings.SettingsError):
        settings.update({"offline": "yes"})
    with pytest.raises(settings.SettingsError):
        settings.update({"local_model": "qwen; rm -rf /"})
    assert settings.update({"offline": True, "local_model": "hf.co/bartowski/Qwen2.5-3B-GGUF:Q4_K_M"})["offline"] is True


def test_strip_thinking():
    assert local_llm.strip_thinking("<think>hmm\nok</think>\n\nHello!") == "Hello!"
    assert local_llm.strip_thinking("plain") == "plain"
    assert local_llm.strip_thinking("Answer first. <think>still going") == "Answer first."
    assert local_llm.strip_thinking("reasoning</think>\n\nHello") == "Hello"
    assert local_llm.claims_unverified_work("I've created the report.")
    assert local_llm.claims_unverified_work("Your file has been saved.")
    assert not local_llm.claims_unverified_work("I can create that report if you want.")
    assert not local_llm.claims_unverified_work("Hello")


def test_pull_reports_when_ollama_is_not_running():
    with pytest.raises(ValueError):
        local_llm.pull("../etc/passwd")
    st = local_llm.pull("qwen2.5:0.5b", wait=True)
    assert st["state"] == "error" and "Ollama isn't running" in st["error"]
    assert local_llm.ollama_status()["running"] is False


def test_api_local_panel_is_local_only():
    c = TestClient(server.app)
    H = {"X-Mewlith-Token": server.SESSION_TOKEN}
    d = c.get("/api/local", headers=H).json()
    # conftest gives every test an existing install with Offline off.
    assert d["recommend"]["best"] and d["ollama"]["running"] is False and d["offline"] is False
    assert c.post("/api/local/pull", headers=H, json={"model": "bad name!"}).status_code == 400
    assert c.get("/api/local").status_code in (401, 403)

def test_builtin_offline_model_does_not_try_implicit_ollama_first(monkeypatch):
    from mewlith import gguf_runtime

    monkeypatch.setattr(gguf_runtime, "ready", lambda: True)
    monkeypatch.setattr(local_llm, "ollama_requested", lambda: False)
    monkeypatch.setattr(local_llm, "offline", lambda: True)
    args = {"need_vision": False, "task": "general"}
    assert [p.id for p in router.plan_order(prefer=None, **args)] == ["local"]
    assert [p.id for p in router.plan_order(prefer="ollama", **args)][:2] == ["ollama", "local"]


def test_local_requests_ignore_the_system_proxy(monkeypatch):
    # Issue 10: a local request picked up the system proxy and failed. The
    # opener for local servers must carry an empty proxy map.
    import urllib.request

    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"version": "0.0-test"}'

    def fake_build_opener(*handlers):
        seen["handlers"] = handlers

        class _Opener:
            def open(self, target, timeout=None):
                seen["target"] = target
                return _Resp()

        return _Opener()

    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setattr(urllib.request, "build_opener", fake_build_opener)
    assert local_llm._get("/api/version") == {"version": "0.0-test"}
    proxies = [h for h in seen["handlers"] if isinstance(h, urllib.request.ProxyHandler)]
    assert proxies and proxies[0].proxies == {}


def test_implicit_ollama_is_not_tried_when_it_is_not_running(monkeypatch):
    # Offline on, no built-in model, Ollama never chosen and not running:
    # it must not be treated as configured (issue 10).
    monkeypatch.setenv("MEWLITH_OFFLINE", "1")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.setattr(local_llm, "ollama_requested", lambda: False)
    monkeypatch.setattr(local_llm, "ollama_status",
                        lambda: {"running": False, "models": []})
    assert router.plan_order(need_vision=False, prefer=None, task="general") == []
    with pytest.raises(router.NoProviderError, match="no model is ready"):
        router.ask_turn([{"role": "user", "content": "hi"}], [], known=set(),
                        transport=lambda *a, **k: ("x", []))
    # Running with a downloaded model: implicit Ollama is appropriate.
    monkeypatch.setattr(local_llm, "ollama_status",
                        lambda: {"running": True, "models": [{"name": "qwen2.5:3b"}]})
    assert [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general")] == ["ollama"]
    # Explicitly asking for Ollama still tries it (the user chose it).
    monkeypatch.setattr(local_llm, "ollama_status",
                        lambda: {"running": False, "models": []})
    assert [p.id for p in router.plan_order(need_vision=False, prefer="ollama", task="general")] == ["ollama"]


def test_ollama_pull_retries_a_busy_registry(monkeypatch):
    import io
    import urllib.error

    calls, waits = [], []

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests",
                                         {"Retry-After": "3"}, None)
        return io.BytesIO(b'{"status": "success", "total": 10, "completed": 10}\n')

    monkeypatch.setattr(local_llm, "_local_open", fake_open)
    monkeypatch.setattr(local_llm, "_sleep", waits.append)
    st = local_llm.pull("qwen2.5:0.5b", wait=True)
    assert st["state"] == "done" and st["percent"] == 100
    assert len(calls) == 2 and waits == [3.0]  # Retry-After honoured


def test_ollama_pull_429_is_not_reported_as_not_running(monkeypatch):
    import urllib.error

    def fake_open(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(local_llm, "_local_open", fake_open)
    monkeypatch.setattr(local_llm, "_sleep", lambda s: None)
    st = local_llm.pull("qwen2.5:0.5b", wait=True)
    assert st["state"] == "error"
    assert "429" in st["error"] and "isn't running" not in st["error"]
    assert "No API key" in st["error"]

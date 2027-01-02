"""Keyless public LLM providers and automatic failover.

All HTTP is mocked: no network and no API keys.
"""
from __future__ import annotations

import json

import pytest

from mewlith import keyless, providers, router, settings
from mewlith.providers import REGISTRY, ProviderError


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    keyless.clear_cooldowns()
    for p in REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AI_PROVIDER", "auto")
    settings.update({"offline": False, "free_public_ai": True})  # these tests are about using them
    yield
    keyless.clear_cooldowns()


def transport(fail=None, log=None, text="ok"):
    fail = fail or {}

    def _t(spec, messages, model, key, **_kw):
        if log is not None:
            log.append((spec.id, model, key))
        if spec.id in fail:
            status = fail[spec.id]
            if isinstance(status, dict):
                status = status.get(model, None)
                if status is None:
                    return f"{text} from {spec.id}/{model}"
            raise ProviderError(spec.id, f"status {status}", status=status)
        return f"{text} from {spec.id}/{model}"

    return _t


def test_keyless_providers_are_registered_in_priority_order():
    assert keyless.KEYLESS_ORDER == (
        "kilo", "ovh", "llm7", "aihorde",
        "freeai", "pollinations", "apisfreellm", "flm", "blockrun", "mlvoca",
    )
    assert REGISTRY["kilo"].base_url == "https://ai-gateway.kilo.ai/api/v1"
    assert REGISTRY["ovh"].base_url == "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1"
    assert REGISTRY["llm7"].base_url == "https://api.llm7.io/v1"
    assert REGISTRY["aihorde"].base_url == "https://oai.aihorde.net/v1"
    assert REGISTRY["freeai"].base_url == "https://api.free.ai/v1"
    assert REGISTRY["pollinations"].base_url == "https://text.pollinations.ai/openai"
    assert REGISTRY["apisfreellm"].base_url == "https://api.apisfreellm.com/v1"
    assert REGISTRY["flm"].base_url == "https://flm.stonech.at/v1"
    assert REGISTRY["blockrun"].base_url == "https://blockrun.ai/api/v1"
    assert REGISTRY["mlvoca"].base_url == "https://mlvoca.com/api/generate"
    assert REGISTRY["mlvoca"].kind == "ollama_generate"
    assert "://ch.at" not in " ".join(p.base_url or "" for p in REGISTRY.values())
    assert [REGISTRY[i].priority for i in keyless.KEYLESS_ORDER] == sorted(REGISTRY[i].priority for i in keyless.KEYLESS_ORDER)
    for pid in keyless.KEYLESS_ORDER:
        assert REGISTRY[pid].key() == keyless.placeholder_key(pid)
        assert REGISTRY[pid].free_tier and not REGISTRY[pid].local


def test_no_key_chat_answers_from_kilo_first():
    log = []
    ans = router.ask("hello", transport=transport(log=log))
    assert ans.provider == "kilo" and ans.model == "kilo-auto/free"
    assert log[0][2] == "unused"


def test_failover_chain_on_429_and_5xx_and_timeout():
    log = []
    ans = router.ask("hello", transport=transport(fail={"kilo": 429, "ovh": 503}, log=log))
    assert ans.provider == "llm7"
    order = list(dict.fromkeys(x[0] for x in log))
    assert order == ["kilo", "ovh", "llm7"]

    keyless.clear_cooldowns()
    ans = router.ask("hello", transport=transport(fail={"kilo": 500, "ovh": 502, "llm7": 429}))
    assert ans.provider == "aihorde"


def test_network_error_fails_over():
    def _t(spec, messages, model, key, **_kw):
        if spec.id == "kilo":
            raise ProviderError("kilo", "ConnectError: connection refused", status=None)
        return "ok"

    assert router.ask("hello", transport=_t).provider == "ovh"


def test_ovh_rotates_models_on_429_before_leaving_ovh():
    log = []
    first = REGISTRY["ovh"].all_models("text")[0]
    ans = router.ask("hello", prefer="ovh", transport=transport(fail={"ovh": {first: 429}}, log=log))
    assert ans.provider == "ovh" and ans.model != first
    assert [x[0] for x in log] == ["ovh", "ovh"]


def test_rate_limited_provider_cools_down_for_later_turns():
    router.ask("hello", transport=transport(fail={"kilo": 429}))
    assert keyless.provider_cooling("kilo")
    log = []
    ans = router.ask("hello again", transport=transport(log=log))
    assert ans.provider == "ovh"
    assert "kilo" not in [x[0] for x in log]


def test_streaming_failover_and_horde_last(monkeypatch):
    calls = []

    def stream(spec, messages, model, key, **_kw):
        calls.append(spec.id)
        if spec.id in ("kilo", "ovh", "llm7"):
            raise ProviderError(spec.id, "busy", status=503)
        yield "hel"
        yield "lo"

    monkeypatch.setattr(router._prov, "iter_complete", stream)
    events = list(router.iter_ask("hello"))
    assert events[-1]["answer"].provider == "aihorde"
    assert "".join(e["token"] for e in events if e["type"] == "token") == "hello"
    assert list(dict.fromkeys(calls)) == ["kilo", "ovh", "llm7", "aihorde"]


def test_tool_turn_fails_over_across_keyless_providers():
    seen = []

    def turn(spec, messages, model, key, **kw):
        seen.append((spec.id, model, bool(kw.get("tools"))))
        if spec.id == "kilo":
            raise ProviderError("kilo", "rate", status=429)
        return "", [{"id": "1", "name": "write_file", "arguments": {"path": "a.txt"}}]

    step = router.ask_turn([{"role": "user", "content": "save a note"}],
                           [{"type": "function", "function": {"name": "write_file"}}],
                           known={"write_file"}, transport=turn)
    assert step.provider == "ovh"
    assert step.tool_calls and step.tool_calls[0]["name"] == "write_file"


def test_offline_only_never_uses_keyless_providers():
    settings.update({"offline": True})
    with pytest.raises(router.NoProviderError):
        router.ask("hello", transport=transport())


def test_byok_provider_stays_ahead_of_keyless(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")
    log = []
    ans = router.ask("hello", transport=transport(log=log))
    assert ans.provider == "groq"
    ans = router.ask("hello", transport=transport(fail={"groq": 429}, log=log))
    assert ans.provider == "kilo"


def test_free_keyless_choice_goes_first_even_with_byok(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")
    ans = router.ask("hello", prefer="keyless", transport=transport())
    assert ans.provider == "kilo"
    settings.update({"preferred_provider": "keyless"})
    assert settings.get("preferred_provider") == "keyless"


def test_choosing_one_keyless_provider_pins_it():
    ans = router.ask("hello", prefer="llm7", transport=transport())
    assert ans.provider == "llm7"


def test_kilo_offers_only_free_models_and_ovh_excludes_translate(monkeypatch):
    payloads = {
        "kilo": {"data": [{"id": "kilo-auto/free"}, {"id": "openai/gpt-5"}, {"id": "liquid/lfm-3-1.7b:free"},
                          {"id": "~recursive/flint-latest:free"}]},
        "ovh": {"data": [{"id": "gpt-oss-20b"}, {"id": "Olala-v1.0-translate"}, {"id": "whisper-large-v3"}]},
        "llm7": {"data": [{"id": "gpt-oss:20b", "tier": "turbo"}, {"id": "anthropic/claude-opus-5", "tier": "pro"}]},
        "aihorde": {"data": [{"id": "koboldcpp/Qwen3-8B"}, {"id": "Qwen/Qwen3.8-Flash-Next"}]},
    }

    class Resp:
        def __init__(self, body):
            self.body = body

        def read(self, _n=-1):
            return json.dumps(self.body).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen_headers = []

    def fake_urlopen(req, timeout=0):
        seen_headers.append((req.full_url, dict(req.header_items())))
        for pid, spec in REGISTRY.items():
            if pid in payloads and req.full_url.startswith(spec.base_url):
                return Resp(payloads[pid])
        raise AssertionError(req.full_url)

    monkeypatch.setattr(keyless.urllib.request, "urlopen", fake_urlopen)
    assert keyless.discover("kilo", force=True) == ("kilo-auto/free", "liquid/lfm-3-1.7b:free")
    assert keyless.discover("ovh", force=True) == ("gpt-oss-20b",)
    assert keyless.discover("llm7", force=True) == ("gpt-oss:20b",)
    assert keyless.discover("aihorde", force=True)[0] == "Qwen/Qwen3.8-Flash-Next"
    kilo_headers = [h for url, h in seen_headers if "kilo.ai" in url][0]
    assert not any(k.lower() == "authorization" for k in kilo_headers)
    llm7_headers = [h for url, h in seen_headers if "llm7.io" in url][0]
    assert any(k.lower() == "authorization" and v == "Bearer unused" for k, v in llm7_headers.items())


def test_kilo_and_ovh_requests_carry_no_authorization_header():
    import httpx

    for pid in ("kilo", "ovh"):
        client = providers._pooled_http(REGISTRY[pid], REGISTRY[pid].base_url, 10)
        hooks = client.event_hooks.get("request") or []
        assert hooks, pid
        req = httpx.Request("POST", REGISTRY[pid].base_url + "/chat/completions",
                            headers={"Authorization": "Bearer unused"})
        for hook in hooks:
            hook(req)
        assert "authorization" not in req.headers
    for pid in ("llm7", "aihorde"):
        client = providers._pooled_http(REGISTRY[pid], REGISTRY[pid].base_url, 10)
        assert not (client.event_hooks.get("request") or [])


def test_horde_sse_comment_lines_are_ignored():
    """AI Horde sends ': horde queue_position=...' comments while a request waits in the queue."""
    import httpx
    from openai import OpenAI

    body = (
        ": horde queue_position=2 wait_time=30\n\n"
        ": horde queue_position=0 wait_time=0\n\n"
        'data: {"id":"c","object":"chat.completion.chunk","created":1,"model":"koboldcpp/Qwen3-8B",'
        '"choices":[{"index":0,"delta":{"content":"OK"},"finish_reason":null}]}\n\n'
        "data: [DONE]\n\n"
    )

    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())

    client = OpenAI(api_key="0000000000", base_url="https://oai.aihorde.net/v1",
                    http_client=httpx.Client(transport=httpx.MockTransport(handler)), max_retries=0)
    chunks = list(client.chat.completions.create(model="koboldcpp/Qwen3-8B",
                                                 messages=[{"role": "user", "content": "hi"}], stream=True))
    assert "".join(c.choices[0].delta.content or "" for c in chunks if c.choices) == "OK"


def test_settings_and_picker_show_keyless_providers():
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "mewlith" / "web" / "static"
    shell = (static / "shell.js").read_text(encoding="utf-8")
    models = (static / "app-settings-models.js").read_text(encoding="utf-8")
    assert "Free Keyless" in shell and '"keyless"' in shell
    assert "may log prompts" in shell
    assert "Free public AI" in models and "may keep what you send" in models
    assert 'id: "freeAiToggle"' in models and "askFreeAIOnce" in models


# ---------------------------------------------------------------- ask first: free public AI needs a yes
def test_not_asked_yet_means_public_services_are_never_used():
    settings.update({"free_public_ai": None})
    with pytest.raises(router.NoProviderError) as err:
        router.ask("hi", transport=transport())
    assert "Free public AI" in str(err.value)
    rows = {r["id"]: r for r in router.status()["providers"]}
    assert not any(rows[i]["configured"] for i in keyless.KEYLESS_ORDER)
    assert router.status()["free_public_ai"] is False


def test_said_no_keeps_them_off_even_as_a_fallback(monkeypatch):
    settings.update({"free_public_ai": False})
    monkeypatch.setenv("GROQ_API_KEY", "fake")  # synthetic, mocked transport; not a credential
    log = []
    with pytest.raises(router.AllProvidersFailed):
        router.ask("hi", transport=transport(fail={"groq": 503}, log=log))
    assert log and all(pid == "groq" for pid, _m, _k in log)  # never re-sent to a public service


def test_picking_free_keyless_yourself_still_works():
    settings.update({"free_public_ai": None})
    answer = router.ask("hi", transport=transport(), prefer=keyless.AUTO_ID)
    assert answer.provider in keyless.KEYLESS_ORDER


def test_no_discovery_calls_before_they_are_allowed(monkeypatch):
    settings.update({"free_public_ai": None})
    calls = []
    monkeypatch.setattr(keyless, "_refresh_async", lambda pid: calls.append(pid))
    keyless._discovered.clear()
    assert keyless.models_for("ovh")
    assert calls == []


def test_free_public_ai_setting_validates():
    for bad in ("yes", 1, "true"):
        with pytest.raises(settings.SettingsError):
            settings.update({"free_public_ai": bad})
    assert settings.update({"free_public_ai": None})["free_public_ai"] is None


def test_pollinations_402_triggers_cooldown_and_failover():
    log = []
    ans = router.ask(
        "hello",
        prefer="pollinations",
        transport=transport(fail={"pollinations": 402}, log=log),
    )
    assert ans.provider != "pollinations"
    assert keyless.provider_cooling("pollinations") is True


def test_mlvoca_ollama_generate_strips_think_tags(monkeypatch):
    import io
    import urllib.request

    class FakeResp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResp(json.dumps({"response": "<think>working...</think>42"}).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    out = providers.complete(
        REGISTRY["mlvoca"],
        [{"role": "user", "content": "What is 6*7?"}],
        "deepseek-r1:1.5b",
        "unused",
    )
    assert out == "42"
    assert captured["url"] == "https://mlvoca.com/api/generate"
    assert captured["body"]["model"] == "deepseek-r1:1.5b"
    assert captured["body"]["stream"] is False


def test_doctor_skips_keyless_when_free_public_ai_is_off():
    from mewlith import doctor

    settings.update({"offline": False, "free_public_ai": False})
    called = []

    def fake_transport(spec, *a, **kw):
        called.append(spec.id)
        return "ok"

    rep = doctor.run(only="kilo", transport=fake_transport)
    assert rep["providers"] == []
    assert called == []


@pytest.mark.parametrize("offline_env,offline_setting,public", [
    ("1", False, True), (None, True, True), ("0", False, False),
])
def test_direct_discovery_refuses_network_when_disabled(monkeypatch, offline_env, offline_setting, public):
    settings.update({"offline": offline_setting, "free_public_ai": public})
    if offline_env is None:
        monkeypatch.delenv("MEWLITH_OFFLINE", raising=False)
    else:
        monkeypatch.setenv("MEWLITH_OFFLINE", offline_env)
    def denied(*args, **kwargs):
        pytest.fail("Disabled public provider attempted network discovery")
    monkeypatch.setattr(keyless.urllib.request, "urlopen", denied)
    assert not keyless.allowed()
    assert keyless.discover("llm7", force=True) == keyless.VERIFIED_MODELS["llm7"]

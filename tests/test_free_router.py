"""The Mewlith free router: the verified catalogue, keys in the OS keychain (never echoed), consent once then
automatic failover mid-task with the conversation kept, the paid guard, 'No' pauses, limits, and the local /v1."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mewlith import free_router, providers, router, server, settings
from mewlith.providers import ProviderError


class FakeKeychain:
    label = "test keychain"

    def __init__(self):
        self.d = {}

    def set_password(self, s, u, p):
        self.d[(s, u)] = p

    def get_password(self, s, u):
        return self.d.get((s, u))

    def delete_password(self, s, u):
        self.d.pop((s, u), None)


@pytest.fixture()
def kc(monkeypatch):
    k = FakeKeychain()
    monkeypatch.setattr(free_router, "_backend", lambda: k)
    return k


@pytest.fixture(autouse=True)
def no_env_keys(monkeypatch):
    from mewlith import local_llm

    monkeypatch.setattr(local_llm, "enabled", lambda *a, **k: False)
    for p in providers.REGISTRY.values():
        for name in p.env_keys:
            monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def client():
    c = TestClient(server.app)
    c.headers.update({"X-Mewlith-Token": server.SESSION_TOKEN})
    return c


def transport(fail=None, seen=None):
    """fail: {provider: status}. seen collects (provider, messages) so we can check the context is kept."""
    def _t(spec, messages, model, key, **_):
        if seen is not None:
            seen.append((spec.id, [m["content"] for m in messages], key))
        st = (fail or {}).get(spec.id)
        if st:
            raise ProviderError(spec.id, f"{st} error", status=st)
        return f"hi from {spec.id}"
    return _t


# -- catalogue --------------------------------------------------------------------------------------
def test_catalogue_is_sourced_and_never_invents_limits():
    c = free_router.catalog()
    assert c["checked"] == "2026-12-11"
    ids = {p["id"]: p for p in c["providers"]}
    for p in c["providers"]:
        assert p["source"].startswith("https://") or p["tier"] == "retired"
        assert p["commercial"] in ("yes", "no", "restricted", "unverified")
        lim = p["limits"]
        if not lim["verified"]:
            assert not any(lim[k] for k in ("rpm", "rpd", "tpm", "tpd"))
    assert ids["github"]["tier"] == "retired" and ids["cerebras"]["tier"] == "trial"
    assert ids["mistral"]["tier"] == "paid" and ids["huggingface"]["tier"] == "paid"
    assert ids["gemini"]["commercial"] == "restricted" and "United Kingdom" in ids["gemini"]["commercial_note"].replace("UK", "United Kingdom")
    assert ids["groq"]["limits"] == {**ids["groq"]["limits"], "rpm": 30, "rpd": 1000, "tpm": 8000, "tpd": 200000}
    assert ids["openrouter"]["limits"]["rpd"] == 50 and ids["sambanova"]["limits"]["rpd"] == 20
    routable = {p["id"] for p in c["providers"] if free_router.routable(p)}
    assert routable == set(providers._FREE_ROUTER_IDS)
    assert all(pid in providers.REGISTRY for pid in routable)


# -- keys ------------------------------------------------------------------------------------------
def test_keys_live_in_the_keychain_and_feed_the_provider(kc):
    assert providers.REGISTRY["groq"].key() is None
    assert free_router.set_key("groq", "gsk_test_1234567890") == "keychain"
    assert kc.d[(free_router.KEYRING_SERVICE, "groq")] == "gsk_test_1234567890"
    assert providers.REGISTRY["groq"].key() == "gsk_test_1234567890" and free_router.added() == ["groq"]
    free_router.remove_key("groq")
    assert providers.REGISTRY["groq"].key() is None
    for bad in ("short", "has space in it 123", "x" * 301):
        with pytest.raises(free_router.FreeError):
            free_router.set_key("groq", bad)
    with pytest.raises(free_router.FreeError):
        free_router.set_key("mistral", "paid_provider_key_123")  # not free: not added here


def test_no_keychain_needs_session_only():
    with pytest.raises(free_router.FreeError, match="session only"):
        free_router.set_key("groq", "gsk_test_1234567890")
    assert free_router.set_key("groq", "gsk_test_1234567890", session_only=True) == "session"
    assert free_router.get_key("groq") == "gsk_test_1234567890"


def test_key_endpoints_never_echo_the_key(client, kc, caplog):
    secret = "gsk_secret_value_987654321"
    r = client.post("/api/free/key", json={"provider": "groq", "key": secret})
    assert r.status_code == 200 and secret not in r.text
    cat = client.post("/api/free/catalog")
    assert cat.status_code == 200 and secret not in cat.text
    row = next(p for p in cat.json()["providers"] if p["id"] == "groq")
    assert row["added"] and row["routable"]
    assert secret not in caplog.text
    assert client.post("/api/free/key/remove", json={"provider": "groq"}).json() == {"ok": True}
    assert TestClient(server.app).post("/api/free/catalog").status_code in (401, 403)


# -- ordering and the paid guard -------------------------------------------------------------------
def test_order_free_router_then_others_and_no_paid_crossing(kc):
    free_router.set_key("groq", "gsk_test_1234567890")
    keys = {"openai": "sk-test-openai", "gemini": "test-gemini-key"}
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general", keys=keys)]
    assert order[0] == "groq" and "openai" not in order  # free first; a free job never falls into paid
    settings.update({"paid_allowed": ["openai"]})
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general", keys=keys)]
    assert order[0] == "groq" and "openai" in order
    order = [p.id for p in router.plan_order(need_vision=False, prefer="openai", task="general", keys=keys)]
    assert order[0] == "openai"  # a provider you picked yourself stays first


def test_a_provider_at_its_daily_limit_is_skipped(kc):
    free_router.set_key("sambanova", "samba_test_123456")
    free_router.set_key("groq", "gsk_test_1234567890")
    for _ in range(20):  # SambaNova free tier: 20 requests a day (verified)
        free_router.record("sambanova", True)
    assert not free_router.headroom("sambanova") and free_router.headroom("groq")
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general")]
    assert order.index("groq") < order.index("sambanova")


# -- consent and mid-task failover -----------------------------------------------------------------
def test_mid_task_failover_keeps_the_conversation_and_logs_the_switch(kc):
    free_router.set_key("gemini", "gem_test_1234567890")
    free_router.set_key("groq", "gsk_test_1234567890")
    convo = [{"role": "user", "content": "Write a haiku about rain"}, {"role": "assistant", "content": "Drops fall..."},
             {"role": "user", "content": "Now make it about snow"}]
    seen = []
    ans = router.ask(convo, prefer="gemini", ai_task=None, transport=transport({"gemini": 429}, seen))
    assert ans.provider == "groq" and ans.text == "hi from groq"
    gem = [s for s in seen if s[0] == "gemini"]
    grq = [s for s in seen if s[0] == "groq"]
    assert gem and grq and grq[0][1][-3:] == gem[0][1][-3:]  # the same request, context intact
    assert grq[0][2] == "gsk_test_1234567890"  # each provider only gets its own key
    note = ans.tried[-1]["switch"]
    assert note == "Switched to Groq (Google Gemini limit reached)"
    assert free_router.events()[0]["message"] == note
    u = free_router.usage()["providers"]
    assert u["gemini"]["limited"] == 1 and u["groq"]["requests"] == 1


@pytest.mark.parametrize("status,reason", [(503, "is having problems"), (None, "did not answer")])
def test_5xx_and_timeouts_fail_over_too(kc, status, reason):
    free_router.set_key("gemini", "gem_test_1234567890")
    free_router.set_key("groq", "gsk_test_1234567890")

    def t(spec, messages, model, key, **_):
        if spec.id == "gemini":
            raise ProviderError("gemini", "boom", status=status)
        return "ok"
    ans = router.ask("hello", prefer="gemini", ai_task=None, transport=t)
    assert ans.provider == "groq" and ans.tried[-1]["switch"] == f"Switched to Groq (Google Gemini {reason})"


def test_saying_no_pauses_and_asks(kc):
    free_router.set_key("gemini", "gem_test_1234567890")
    free_router.set_key("groq", "gsk_test_1234567890")
    settings.update({"auto_failover": False})
    seen = []
    with pytest.raises(router.FailoverPaused) as e:
        router.ask("hello", prefer="gemini", ai_task=None, transport=transport({"gemini": 429}, seen))
    assert e.value.frm == "gemini" and e.value.to == "groq" and "Press Retry" in str(e.value)
    assert {s[0] for s in seen} == {"gemini"}  # nothing was sent to the next provider
    assert isinstance(e.value, router.AllProvidersFailed)  # existing error handling shows it


def test_agent_turns_fail_over_mid_task(kc):
    free_router.set_key("gemini", "gem_test_1234567890")
    free_router.set_key("groq", "gsk_test_1234567890")

    def t(spec, messages, model, key, tools=None, native=True, **_):
        if spec.id == "gemini":
            raise ProviderError("gemini", "quota", status=429)
        return "done", []
    turn = router.ask_turn([{"role": "user", "content": "step 3 of a task"}], [], known=set(), prefer="gemini", transport=t)
    assert turn.provider == "groq" and turn.tried[-1]["switch"].startswith("Switched to Groq")


def test_consent_is_saved_once(client):
    assert settings.get("auto_failover") is True and settings.get("auto_failover_asked") is False
    r = client.post("/api/free/settings", json={"auto_failover": False})
    assert r.status_code == 200 and settings.get("auto_failover") is False and settings.get("auto_failover_asked") is True
    assert client.post("/api/free/settings", json={"paid_allowed": ["nope"]}).status_code == 422


# -- the local OpenAI-compatible endpoint -----------------------------------------------------------
def test_v1_needs_the_router_token_and_answers_openai_style(kc, monkeypatch):
    free_router.set_key("groq", "gsk_test_1234567890")
    monkeypatch.setitem(providers.TRANSPORTS, "openai_compat", lambda spec, messages, model, key, **_: f"hi from {spec.id}")
    c = TestClient(server.app)
    body = {"model": "mewlith-free", "messages": [{"role": "user", "content": "hi"}]}
    assert c.post("/v1/chat/completions", json=body).status_code == 401
    assert c.post("/v1/chat/completions", json=body, headers={"Authorization": "Bearer wrong"}).status_code == 401
    tok = free_router.router_token()
    h = {"Authorization": f"Bearer {tok}"}
    assert c.get("/v1/models", headers=h).json()["data"][0]["id"] == "mewlith-free"
    assert c.post("/v1/chat/completions", json={**body, "model": "gpt-4"}, headers=h).status_code == 404
    r = c.post("/v1/chat/completions", json=body, headers=h)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["object"] == "chat.completion" and j["choices"][0]["message"]["content"] == "hi from groq"
    assert "gsk_test" not in r.text
    import os
    import stat

    f = free_router._usage_file().with_name("free_router_token")
    if os.name == "posix":
        assert stat.S_IMODE(f.stat().st_mode) == 0o600


def test_offline_mode_uses_only_ai_on_this_computer(kc, monkeypatch):
    """Offline: free keys are ignored and nothing leaves the computer; online: the free providers come back."""
    from mewlith import local_llm

    free_router.set_key("groq", "gsk_test_1234567890")
    monkeypatch.setattr(local_llm, "enabled", lambda pid=None, *a, **k: pid == "local")
    settings.update({"offline": True})
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general")]
    assert order and all(providers.REGISTRY[p].local for p in order)
    settings.update({"offline": False})
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general", local_first=True)]
    assert order[0] == "local" and "groq" in order


def test_default_order_puts_online_ahead_of_local_when_online(kc, monkeypatch):
    """When Offline mode is off and online providers are configured, online comes first so chat never stalls on local."""
    from mewlith import local_llm

    monkeypatch.setattr(local_llm, "enabled", lambda pid=None, *a, **k: pid == "local")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_1234567890")
    settings.update({"offline": False, "provider_order": []})
    order = [p.id for p in router.plan_order(need_vision=False, prefer=None, task="general")]
    assert order[0] == "groq" and "local" in order

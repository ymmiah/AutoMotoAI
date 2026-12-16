"""Every provider adapter (NIM, Gemini, Groq, OpenRouter, OpenAI, Claude, Z.ai, Kimi, Ollama, Offline AI) sends a
well-formed request to its own endpoint and returns the text, with the network replaced by fakes. Also the
per-provider Test button (``/api/doctor`` with ``only``) and journal lines without a model's <think> text."""
from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest

from mewlith import doctor
from mewlith import providers as prov
from mewlith.memory import Memory, strip_thinking

EXPECTED = {"nim", "gemini", "groq", "openrouter", "openai", "claude", "zai", "kimi", "ollama", "local"}


@pytest.fixture
def fakes(monkeypatch):
    calls: list[dict] = []

    class FakeOpenAI:
        def __init__(self, **kw):
            calls.append({"sdk": "openai", **kw})
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kw):
            calls[-1]["request"] = kw
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])

    class FakeAnthropic:
        def __init__(self, **kw):
            calls.append({"sdk": "anthropic", **kw})
            self.messages = SimpleNamespace(create=self._create)

        def _create(self, **kw):
            calls[-1]["request"] = kw
            return SimpleNamespace(content=[SimpleNamespace(text="ok")])

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=FakeAnthropic))

    def ollama_post(spec, body, timeout, started=False):
        calls.append({"sdk": "ollama", "request": body})
        return {"message": {"content": "ok"}}

    monkeypatch.setattr(prov, "_ollama_post", ollama_post)
    return calls


def test_the_registry_has_every_provider_the_app_offers():
    assert EXPECTED <= set(prov.REGISTRY)


@pytest.mark.parametrize("pid", sorted(EXPECTED))
def test_each_adapter_answers_through_its_own_endpoint(pid, fakes, monkeypatch):
    if pid == "local":
        monkeypatch.setenv("LOCAL_LLM_URL", "http://127.0.0.1:8080/v1")
    spec = prov.REGISTRY[pid]
    model = spec.all_models("text")[0] if spec.all_models("text") else (spec.text_model or "m")
    text = prov.complete(spec, doctor.PING, model, "test-key", temperature=0, max_tokens=1, timeout=5)
    assert text == "ok"
    call = fakes[-1]
    if spec.kind == "openai_compat":
        assert call["sdk"] == "openai" and call["request"]["model"] == model
        if pid == "openai":
            assert call["base_url"] in (None, "https://api.openai.com/v1")   # the SDK's own default endpoint
        elif spec.local:
            assert call["base_url"] == "http://127.0.0.1:8080/v1"
            assert call["http_client"].trust_env is False
            assert call["http_client"].follow_redirects is False
        else:
            assert call["base_url"] and call["base_url"].startswith("https://"), call["base_url"]
    elif spec.kind == "anthropic":
        assert call["sdk"] == "anthropic" and call["request"]["model"] == model
    else:
        assert call["sdk"] == "ollama" and call["request"]["model"] == model


def test_zai_defaults_to_the_free_flash_model_on_the_zai_endpoint(fakes, monkeypatch):
    for name in ("ZAI_MODEL", "ZAI_STRONG_MODEL", "ZAI_VISION_MODEL", "ZAI_AGENT_MODEL"):
        monkeypatch.delenv(name, raising=False)
    spec = prov.REGISTRY["zai"]
    # glm-4.6 is token-metered on Z.ai's pricing page; the defaults must be the
    # models listed Free there (checked 2026-12-15), with a copyable key link.
    assert spec.free_tier is True
    assert spec.signup_url == "https://z.ai/manage-apikey/apikey-list"
    text = prov.complete(spec, doctor.PING, spec.model_for(), "test-key", temperature=0, max_tokens=1, timeout=5)
    assert text == "ok"
    assert fakes[-1]["base_url"] == "https://api.z.ai/api/paas/v4"
    assert fakes[-1]["request"]["model"] == "glm-4.7-flash"
    assert spec.model_for(vision=True) == "glm-4.6v-flash"
    assert "glm-4.6" not in spec.all_models("agent") + spec.all_models("strong")


def test_doctor_only_tests_the_provider_asked_for(monkeypatch):
    seen = []
    monkeypatch.setattr(doctor, "check_provider", lambda spec, key, **kw: seen.append(spec.id) or
                        {"id": spec.id, "label": spec.label, "key_ok": True, "signup_url": "", "env_key": "",
                         "models": [], "working": ["m"], "suggest": {}})
    for spec in prov.REGISTRY.values():
        for name in spec.env_keys:
            monkeypatch.delenv(name, raising=False)
    rep = doctor.run({"gemini": "test-gemini-key-0001", "groq": "test-groq-key-0001"}, only="groq")
    assert seen == ["groq"] and rep["configured"] == 1


def test_journal_keeps_the_answer_not_the_thinking(tmp_path):
    assert strip_thinking("<think>let me see</think>Done.") == "Done."
    assert strip_thinking("Answer <think>unfinished") == "Answer"
    m = Memory(tmp_path / "m.db")
    m.log("chat", "<think>The user wants a summary.</think>Summarised PR #166.")
    assert m.journal(1)[0]["text"] == "Summarised PR #166."


def test_a_missing_offline_base_never_uses_the_sdk_cloud_default(fakes, monkeypatch):
    monkeypatch.setattr(prov.ProviderSpec, "url", lambda self: None)
    with pytest.raises(prov.ProviderError, match="No offline engine address"):
        prov.complete(prov.REGISTRY["local"], doctor.PING, "example", "local")
    assert not fakes

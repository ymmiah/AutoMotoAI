"""Regression tests for F-03: NIM/Groq defaults, 404/410 failover + Doctor surfacing, and tool-capable routing."""

from __future__ import annotations

import pytest

from mewlith import doctor, keyless, offline_doctor, providers, router
from mewlith.providers import ProviderError


def test_nim_and_groq_defaults_have_no_retired_models():
    nim = providers.REGISTRY["nim"]
    assert nim.text_model == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert nim.vision_model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert nim.agent_model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    all_nim = {nim.text_model, nim.vision_model, nim.agent_model, nim.review_model,
               *(m for v in nim.fallbacks.values() for m in v)}
    for retired in ("meta/llama-3.3-70b-instruct", "meta/llama-3.2-11b-vision-instruct",
                    "meta/llama-3.1-8b-instruct", "nvidia/llama-3.1-nemotron-70b-instruct"):
        assert retired not in all_nim

    groq = providers.REGISTRY["groq"]
    assert "meta-llama/llama-4-scout-17b-16e-instruct" not in groq.all_models("vision")


def test_410_and_404_mark_model_dead_fail_over_and_surface_in_doctor(monkeypatch):
    providers.clear_unavailable()
    monkeypatch.setenv("MEWLITH_OFFLINE", "0")
    for k in ("NVIDIA_API_KEY", "NIM_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    calls: list[tuple[str, str]] = []

    def fake_transport(spec, msgs, model, key, **kw):
        calls.append((spec.id, model))
        if spec.id == "nim":
            # First model returns 410 Gone, remaining NIM models return 404 Not Found
            status = 410 if len(calls) == 1 else 404
            raise ProviderError(spec.id, f"model {model} gone", status=status)
        if spec.id == "groq":
            return "groq answered cleanly"
        raise ProviderError(spec.id, "unexpected", status=500)

    res = router.ask(
        [{"role": "user", "content": "hello"}],
        prefer="nim",
        keys={"nim": "nvapi-fake", "groq": "gsk-fake"},
        transport=fake_transport,
    )
    assert res.provider == "groq"
    assert res.text == "groq answered cleanly"
    assert any(p == "nim" for p, _ in calls)
    # All failed NIM models must be marked unavailable
    unavail = dict(providers.unavailable_models())
    assert "nim" in unavail

    # Doctor must surface unavailable models in both doctor.run() and offline_doctor.full_scan()
    doc_rep = doctor.run(keys={"groq": "gsk-fake"}, transport=lambda *a, **kw: "ok")
    assert any(d["provider"] == "nim" for d in doc_rep["unavailable_models"])
    assert any("404/410" in h for h in doc_rep["hints"])

    scan = offline_doctor.full_scan(quick=True)
    assert any(i["code"] == "online_model_unavailable" for i in scan["issues"])

    # Clearing cooldowns clears unavailable models too
    providers.clear_unavailable()
    assert providers.unavailable_models() == []


def test_agent_tool_runs_route_only_to_tool_capable_providers(monkeypatch):
    """aihorde, apisfreellm, mlvoca (supports_tools=False) must be excluded from tool runs,
    while plain chat can still use all 10 keyless providers."""
    monkeypatch.setenv("MEWLITH_OFFLINE", "0")
    for k in ("NVIDIA_API_KEY", "NIM_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(keyless, "allowed", lambda: True)
    non_tool_keyless = {"aihorde", "apisfreellm", "mlvoca"}
    for pid in non_tool_keyless:
        assert providers.REGISTRY[pid].supports_tools is False

    # Plain chat order (need_tools=False) includes all 10 keyless providers
    chat_order = router.plan_order(need_vision=False, prefer=None, task="chat", keys={})
    chat_ids = [p.id for p in chat_order]
    for pid in non_tool_keyless:
        assert pid in chat_ids

    # Tool-calling order (need_tools=True) excludes every supports_tools=False provider
    tool_order = router.plan_order(need_vision=False, prefer=None, task="chat", keys={}, need_tools=True)
    tool_ids = [p.id for p in tool_order]
    assert tool_ids, "Expected tool-capable keyless providers in tool_order"
    for p in tool_order:
        assert p.supports_tools is True, f"{p.id} does not support tools"
    for pid in non_tool_keyless:
        assert pid not in tool_ids

    # ask_turn with tools must never invoke a non-tool provider even if preferred
    seen: list[str] = []

    def fake_turn(spec, messages, model, key, *, tools, native, **kw):
        seen.append(spec.id)
        return "done", []

    turn = router.ask_turn(
        [{"role": "user", "content": "list files"}],
        tools=[{"type": "function", "function": {"name": "list_dir", "parameters": {"type": "object", "properties": {}}}}],
        known={"list_dir"},
        prefer="aihorde",
        keys={},
        transport=fake_turn,
    )
    assert turn.provider not in non_tool_keyless
    assert all(providers.REGISTRY[pid].supports_tools for pid in seen)


def test_ask_turn_raises_clear_error_when_only_non_tool_provider_configured(monkeypatch):
    monkeypatch.setenv("MEWLITH_OFFLINE", "0")
    for k in ("NVIDIA_API_KEY", "NIM_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(keyless, "allowed", lambda: False)
    with pytest.raises(router.NoProviderError, match="tool-capable"):
        router.ask_turn(
            [{"role": "user", "content": "run tool"}],
            tools=[{"type": "function", "function": {"name": "list_dir", "parameters": {"type": "object", "properties": {}}}}],
            known={"list_dir"},
            keys={"openrouter": "sk-or-fake"},
            transport=lambda *a, **kw: ("ok", []),
        )

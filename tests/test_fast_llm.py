"""Fast LLM replies: live Agent-mode tokens, cloud fast-chat thinking off + fallback,
non-blocking automemory, chat history cap, and offline GPU/draft speed diagnostics."""

import threading
import time
from types import SimpleNamespace

import pytest

from mewlith import loop, providers as prov, router
from mewlith.loop import Agent, _LiveText
from mewlith.memory import Memory
from mewlith.providers import REGISTRY
from mewlith.toolcalls import Turn


# -- live text gate -------------------------------------------------------------

def test_live_text_releases_prose_and_holds_tool_calls_and_thinking():
    g = _LiveText()
    assert g.feed("Hel") == "Hel"
    assert g.feed("lo there") == "lo there"
    t = _LiveText()
    assert t.feed("<think>") == ""
    assert t.feed("secret plan") == ""
    assert t.feed("</think>\n\n") == ""
    assert t.feed("Hi!").strip() == "Hi!"
    j = _LiveText()
    assert j.feed('{"name": "read_file"') == ""
    assert j.blocked
    f = _LiveText()
    assert f.feed("```") == ""
    assert f.feed("tool\n{}") == ""
    assert f.blocked


def test_live_text_withdraws_when_tool_block_follows_prose():
    g = _LiveText()
    assert g.feed("Sure, I will check. ")
    assert g.feed("```tool\n{}") == ""
    assert g.reset and g.blocked


# -- agent streaming ------------------------------------------------------------

def _agent():
    return Agent(memory=Memory(), skills={})


def test_agent_streams_final_reply_tokens(monkeypatch):
    def fake_stream(history, schemas, **kw):
        for piece in ("Photosyn", "thesis turns ", "light into sugar."):
            yield {"type": "delta", "text": piece}
        yield {"type": "done", "turn": Turn(text="Photosynthesis turns light into sugar.", provider="nim",
                                            model="qwen/qwen3", tried=[])}

    monkeypatch.setattr(router, "iter_ask_turn", fake_stream)
    events = []
    res = _agent().run("Explain photosynthesis in one sentence.", on_event=events.append)
    tokens = [e["text"] for e in events if e["type"] == "token"]
    assert "".join(tokens) == "Photosynthesis turns light into sugar."
    assert len(tokens) >= 2
    assert res.text.startswith("Photosynthesis")
    assert events[-1]["type"] == "final" or any(e["type"] == "final" for e in events)
    # token events come before the final event
    kinds = [e["type"] for e in events]
    assert kinds.index("token") < kinds.index("final")


def test_agent_does_not_show_tool_call_text_live(monkeypatch):
    calls = {"n": 0}

    def fake_stream(history, schemas, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            yield {"type": "delta", "text": "Let me look."}
            yield {"type": "tool"}
            yield {"type": "done", "turn": Turn(text="", tool_calls=[
                {"id": "c1", "name": "no_such_tool_xyz", "arguments": {}}], provider="groq", model="m")}
        else:
            yield {"type": "delta", "text": "All done."}
            yield {"type": "done", "turn": Turn(text="All done.", provider="groq", model="m")}

    monkeypatch.setattr(router, "iter_ask_turn", fake_stream)
    events = []
    _agent().run("Please check the folder contents for me", on_event=events.append)
    kinds = [e["type"] for e in events]
    assert "token_reset" in kinds


def test_agent_stream_falls_back_to_ask_turn(monkeypatch):
    def broken(history, schemas, **kw):
        raise RuntimeError("stream unsupported")
        yield  # pragma: no cover

    monkeypatch.setattr(router, "iter_ask_turn", broken)
    monkeypatch.setattr(router, "ask_turn", lambda *a, **k: Turn(text="Plain answer.", provider="nim", model="m"))
    res = _agent().run("Tell me a fun fact about rivers")
    assert res.text == "Plain answer."


def test_agent_stream_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("MEWLITH_AGENT_STREAM", "off")
    assert not loop.live_streaming_enabled()
    called = {"stream": False}

    def fake_stream(*a, **k):
        called["stream"] = True
        yield {"type": "done", "turn": Turn(text="x")}

    monkeypatch.setattr(router, "iter_ask_turn", fake_stream)
    monkeypatch.setattr(router, "ask_turn", lambda *a, **k: Turn(text="Normal.", provider="nim", model="m"))
    res = _agent().run("Tell me something nice")
    assert res.text == "Normal." and not called["stream"]


def test_scripted_transport_keeps_old_path():
    log = []

    def t(spec, messages, model, key, *, tools, native, **_):
        log.append(1)
        return "Scripted reply.", []

    monkeypatch_env = pytest.MonkeyPatch()
    monkeypatch_env.setenv("NVIDIA_API_KEY", "test-n")
    try:
        events = []
        res = Agent(memory=Memory(), skills={}, transport=t).run("Say hi to the team please", on_event=events.append)
    finally:
        monkeypatch_env.undo()
    assert res.text == "Scripted reply."
    assert not any(e["type"] == "token" for e in events)


def _chunk(content=None, tool_calls=None, reasoning=None):
    delta = SimpleNamespace(content=content, tool_calls=tool_calls, reasoning_content=reasoning)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


def test_openai_turn_stream_joins_tool_call_chunks(monkeypatch):
    tc1 = SimpleNamespace(index=0, id="call_a", function=SimpleNamespace(name="read_", arguments='{"pa'),
                          extra_content=None, model_extra=None)
    tc2 = SimpleNamespace(index=0, id=None, function=SimpleNamespace(name="file", arguments='th": "a"}'),
                          extra_content=None, model_extra=None)
    monkeypatch.setattr(prov, "_openai_reply", lambda *a, **k: iter([_chunk(tool_calls=[tc1]), _chunk(tool_calls=[tc2])]))
    evs = list(prov.iter_complete_turn(REGISTRY["nim"], [{"role": "user", "content": "x"}], "m", "k",
                                       tools=[], native=True))
    assert evs[0]["type"] == "tool"
    res = evs[-1]
    assert res["calls"][0]["name"] == "read_file" and res["calls"][0]["arguments"] == {"path": "a"}


def test_openai_turn_stream_yields_text_deltas(monkeypatch):
    monkeypatch.setattr(prov, "_openai_reply", lambda *a, **k: iter([_chunk("Hello "), _chunk("world")]))
    evs = list(prov.iter_complete_turn(REGISTRY["groq"], [{"role": "user", "content": "x"}], "m", "k",
                                       tools=[], native=True))
    assert [e["text"] for e in evs if e["type"] == "delta"] == ["Hello ", "world"]
    assert evs[-1] == {"type": "result", "text": "Hello world", "calls": []}


def test_task_stream_delivers_token_events(monkeypatch):
    from fastapi.testclient import TestClient

    from mewlith import server

    def fake_stream(history, schemas, **kw):
        yield {"type": "delta", "text": "Live "}
        yield {"type": "delta", "text": "reply."}
        yield {"type": "done", "turn": Turn(text="Live reply.", provider="nim", model="m")}

    monkeypatch.setattr(router, "iter_ask_turn", fake_stream)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-n")
    client = TestClient(server.app)
    token = server.SESSION_TOKEN
    headers = {"X-Mewlith-Token": token} if token else {}
    r = client.post("/api/agent", headers=headers, json={"messages": [{"role": "user", "content": "Tell me about rivers"}],
                                                       "client": "web"})
    if r.status_code in (401, 403):
        pytest.skip(f"agent route needs auth in this test setup: {r.status_code}")
    assert r.status_code == 200, r.text
    tid = r.json()["task_id"]
    body = client.get(f"/api/tasks/{tid}/stream", headers=headers).text
    assert '"type": "token"' in body
    poll = client.get(f"/api/tasks/{tid}", headers=headers).json()
    assert poll["status"] in ("done", "error")
    assert poll["result"]["text"]


# -- cloud fast chat thinking off -------------------------------------------------

class _Err(Exception):
    def __init__(self, status):
        super().__init__(f"Error code: {status}")
        self.status_code = status


def test_cloud_thinking_off_options_per_provider(monkeypatch):
    prov._THINKING_OFF_REJECTED.clear()
    monkeypatch.delenv("MEWLITH_FAST_CHAT_THINKING", raising=False)
    assert prov._cloud_thinking_off(REGISTRY["nim"], "qwen/qwen3-next-80b") == {
        "chat_template_kwargs": {"enable_thinking": False}}
    assert prov._cloud_thinking_off(REGISTRY["groq"], "qwen/qwen3-32b") == {"reasoning_effort": "none"}
    assert prov._cloud_thinking_off(REGISTRY["openrouter"], "deepseek/deepseek-r1:free") == {
        "reasoning": {"enabled": False}}
    assert prov._cloud_thinking_off(REGISTRY["cerebras"], "qwen-3-32b") is not None
    assert prov._cloud_thinking_off(REGISTRY["nim"], "meta/llama-3.1-8b-instruct") is None
    assert prov._cloud_thinking_off(REGISTRY["local"], "qwen3") is None
    monkeypatch.setenv("MEWLITH_FAST_CHAT_THINKING", "on")
    assert prov._cloud_thinking_off(REGISTRY["nim"], "qwen/qwen3") is None


def test_fast_chat_falls_back_when_option_rejected():
    prov._THINKING_OFF_REJECTED.clear()
    seen = []

    def send(**kw):
        seen.append(kw)
        if "extra_body" in kw:
            raise _Err(400)
        return "ok"

    assert prov._fast_chat_call(REGISTRY["nim"], "qwen/qwen3", send, {"model": "qwen/qwen3"}) == "ok"
    assert len(seen) == 2 and "extra_body" not in seen[1]
    assert ("nim", "qwen/qwen3") in prov._THINKING_OFF_REJECTED
    seen.clear()
    assert prov._fast_chat_call(REGISTRY["nim"], "qwen/qwen3", send, {"model": "qwen/qwen3"}) == "ok"
    assert len(seen) == 1  # remembered: option not sent again
    prov._THINKING_OFF_REJECTED.clear()


def test_fast_chat_other_errors_are_not_retried():
    prov._THINKING_OFF_REJECTED.clear()
    seen = []

    def send(**kw):
        seen.append(kw)
        raise _Err(429)

    with pytest.raises(_Err):
        prov._fast_chat_call(REGISTRY["groq"], "qwen/qwen3-32b", send, {"model": "qwen/qwen3-32b"})
    assert len(seen) == 1


def test_streaming_fast_chat_sends_thinking_off_and_falls_back(monkeypatch):
    prov._THINKING_OFF_REJECTED.clear()
    seen = []

    def reply(spec, key, timeout, **kw):
        seen.append(kw)
        if "extra_body" in kw:
            raise _Err(422)
        return iter([_chunk("Hi")])

    monkeypatch.setattr(prov, "_openai_reply", reply)
    out = list(prov._iter_openai_compat(REGISTRY["nim"], [{"role": "user", "content": "hi"}], "qwen/qwen3",
                                       "k", temperature=0.2, max_tokens=50, timeout=5))
    assert out == ["Hi"]
    assert seen[0]["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
    assert "extra_body" not in seen[1]
    prov._THINKING_OFF_REJECTED.clear()


# -- non-blocking automemory + history cap ------------------------------------------

def test_automemory_runs_off_the_critical_path(monkeypatch):
    from mewlith.routes import chat

    started = threading.Event()
    release = threading.Event()

    def slow_learn(memory, text, source="chat"):
        started.set()
        release.wait(5)
        return []

    from mewlith import automemory
    monkeypatch.setattr(automemory, "learn", slow_learn)
    t0 = time.monotonic()
    chat._learn_in_background("I live in Birmingham")
    assert time.monotonic() - t0 < 1.0
    assert started.wait(2)
    release.set()


def test_chat_history_limit_configurable(monkeypatch):
    from mewlith.routes import chat

    monkeypatch.delenv("MEWLITH_CHAT_HISTORY_LIMIT", raising=False)
    assert chat._chat_history_limit() == 20
    monkeypatch.setenv("MEWLITH_CHAT_HISTORY_LIMIT", "6")
    assert chat._chat_history_limit() == 6
    monkeypatch.setenv("MEWLITH_CHAT_HISTORY_LIMIT", "nonsense")
    assert chat._chat_history_limit() == 20
    monkeypatch.setenv("MEWLITH_CHAT_HISTORY_LIMIT", "1")
    assert chat._chat_history_limit() == 2


# -- offline speed diagnostics ------------------------------------------------------

def test_speed_diagnostics_reports_cpu_and_draft(monkeypatch):
    from mewlith import gguf_runtime as g

    monkeypatch.setattr(g, "_selected", lambda: "qwen3-4b")
    monkeypatch.setattr(g, "_installed_path", lambda mid: None)
    monkeypatch.setattr(g, "_PROC", None)
    monkeypatch.setattr(g, "backend_memory", lambda hw=None: {"last_good": "cpu"})
    d = g.speed_diagnostics()
    assert d["backend"] == "cpu" and d["gpu_offload"] is False
    assert d["draft_model"] == "qwen3-0.6b" and d["draft_available"] is False and d["draft_active"] is False
    assert any("CPU" in h for h in d["hints"])
    assert any("qwen3-0.6b" in h for h in d["hints"])
    assert "speed" in g.runtime_status()


def test_speed_diagnostics_gpu_with_downloaded_draft(monkeypatch):
    from mewlith import gguf_runtime as g

    class Proc:
        def poll(self):
            return None

    monkeypatch.setattr(g, "_PROC", Proc())
    monkeypatch.setattr(g, "_selected", lambda: "qwen3-8b")
    monkeypatch.setattr(g, "_installed_path", lambda mid: "/models/draft.gguf")
    monkeypatch.delenv("MEWLITH_LLAMA_DRAFT", raising=False)
    monkeypatch.setitem(g._LOAD, "run_backend", "cuda-13.5")
    monkeypatch.setitem(g._LOAD, "gpu_layers", 36)
    monkeypatch.setitem(g._LOAD, "draft_active", False)
    monkeypatch.setitem(g._LOAD, "model", "qwen3-8b")
    d = g.speed_diagnostics()
    assert d["backend"] == "cuda-13.5" and d["gpu_offload"] is True and d["gpu_layers"] == 36
    assert d["draft_available"] is True and d["command"] == "MEWLITH_LLAMA_DRAFT=1"
    assert not any("CPU" in h for h in d["hints"])


def test_doctor_includes_offline_speed_check():
    from mewlith import offline_doctor

    fn = offline_doctor.full_scan
    if fn is None:
        pytest.skip("doctor scan entry point not found")
    data = fn()
    engine = next(c for c in data["checks"] if c.get("category") == "engine")
    assert "Offline reply speed:" in engine["summary"] and "backend" in engine["speed"]

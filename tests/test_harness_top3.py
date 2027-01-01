"""Harness top 3: MewCrew delegation, Run Rewind checkpoints, MewTrim compaction.

Scripted fake provider (no network, no keys), same pattern as test_agent_loop.py.
"""

import hashlib
import json
import time

import pytest

from mewlith import mewtrim, rewind, router, sandbox
from mewlith.loop import Agent
from mewlith.memory import Memory
from mewlith.providers import REGISTRY


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    for p in REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AI_PROVIDER", "auto")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-n")


def scripted(*replies, log=None):
    seq = list(replies)

    def t(spec, messages, model, key, *, tools, native, **_):
        if log is not None:
            log.append({"provider": spec.id, "messages": messages})
        r = seq.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    return t


def call(name, **args):
    return {"id": f"c_{name}", "name": name, "arguments": args}


def agent(transport, **kw):
    return Agent(memory=Memory(), skills={}, transport=transport, **kw)


# ---------------------------------------------------------------- MewCrew

def test_delegate_completes_with_scripted_model():
    t = scripted(
        ("", [call("delegate", task="note that the user likes tea", tools="remember")]),
        ("", [call("remember", fact="likes tea")]),          # helper step 1
        ("Noted the fact.", []),                              # helper final
        ("The helper noted it.", []),                         # parent final
    )
    res = agent(t).run("please delegate this sub-task: remember a fact")
    assert res.text == "The helper noted it." and res.stopped == "done"
    tool_msgs = [e for e in res.events if e["type"] == "tool_result" and e["name"] == "delegate"]
    assert tool_msgs and tool_msgs[0]["ok"] and "Noted the fact." in tool_msgs[0]["output"]


def test_delegate_step_cap_is_enforced(monkeypatch):
    monkeypatch.setattr(router, "ask", lambda *a, **k: router.Answer("helper summary", "nim", "m", "chat"))
    log = []
    replies = [("", [call("delegate", task="keep recalling", tools="recall", max_steps=2, timeout_s=30)])]
    replies += [("", [call("recall", query="x")]) for _ in range(6)]  # helper would loop forever
    replies += [("parent final", [])]
    res = agent(scripted(*replies, log=log)).run("delegate this sub-task")
    assert res.text == "parent final"
    # the helper (whose history carries the sub-task text) made exactly max_steps model turns
    helper_turns = sum(1 for e in log if any(m.get("content") == "keep recalling" for m in e["messages"]))
    assert helper_turns == 2
    out = next(e for e in res.events if e["type"] == "tool_result" and e["name"] == "delegate")
    assert "helper summary" in out["output"]


def test_delegate_approval_still_asked():
    asked = []

    def approver(c, d):
        asked.append((c["name"], d.level))
        return True

    t = scripted(
        ("", [call("delegate", task="run echo for me", tools="run_shell")]),
        ("", [call("run_shell", command="echo helper-hi")]),  # helper risky call
        ("ran it", []),
        ("done", []),
    )
    res = agent(t).run("delegate this sub-task", approver=approver)
    assert res.text == "done"
    # the helper's run_shell went through the same approval path (asked, risky)
    assert ("run_shell", "risky") in asked
    out = next(e for e in res.events if e["type"] == "tool_result" and e["name"] == "delegate")
    assert out["ok"] and "ran it" in out["output"]  # the helper's final answer came back


def test_delegate_depth_over_one_refused():
    t = scripted(
        ("", [call("delegate", task="delegate again", tools="read_file")]),
        ("ok", []),
    )
    res = agent(t, depth=1).run("delegate this sub-task")
    out = next(e for e in res.events if e["type"] == "tool_result" and e["name"] == "delegate")
    assert not out["ok"] and "depth" in out["output"]


def test_delegate_unknown_tool_refused():
    t = scripted(
        ("", [call("delegate", task="do something", tools="no_such_tool")]),
        ("ok", []),
    )
    res = agent(t).run("delegate this sub-task")
    out = next(e for e in res.events if e["type"] == "tool_result" and e["name"] == "delegate")
    assert not out["ok"] and "unknown tool" in out["output"]


# ---------------------------------------------------------------- Run Rewind

def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_rewind_undo_restores_modify_create_delete(tmp_path):
    store = rewind.Checkpoints(root=tmp_path / "ck")
    root = tmp_path / "ws"
    root.mkdir()
    mod, gone = root / "mod.txt", root / "gone.txt"
    mod.write_text("before")
    gone.write_text("keep me")
    store.snapshot("run1", mod)
    store.snapshot("run1", gone)
    new = root / "new.txt"
    store.snapshot("run1", new)  # did not exist pre-run
    mod.write_text("after - changed by the run")
    gone.unlink()
    new.write_text("created by the run")
    report = store.undo("run1")
    assert report["problems"] == []
    assert mod.read_text() == "before" and _sha(mod) == hashlib.sha256(b"before").hexdigest()
    assert gone.read_text() == "keep me"
    assert not new.exists()
    assert str(new) in report["removed"] and str(mod) in report["restored"]


def test_rewind_undo_without_checkpoint_refuses_cleanly(tmp_path):
    out = rewind.undo("nope", root=tmp_path / "empty")
    assert out["ok"] is False and "no checkpoint" in out["error"]
    out2 = rewind.undo(None, root=tmp_path / "empty")
    assert out2["ok"] is False


def test_agent_run_rewind_undoes_risky_writes():
    target = sandbox.root() / "notes.txt"
    target.write_text("original", encoding="utf-8")
    before = _sha(target)
    t = scripted(
        ("", [call("write_file", path="notes.txt", content="changed by run")]),
        ("", [call("write_file", path="fresh.txt", content="brand new")]),
        ("wrote both", []),
    )
    a = agent(t)
    res = a.run("write the files", approver=lambda c, d: True)
    assert res.stopped == "done"
    assert target.read_text(encoding="utf-8") == "changed by run"
    assert any(e["type"] == "checkpoint" for e in res.events)
    report = a.undo_run()
    assert report["ok"] and report["problems"] == []
    assert _sha(target) == before
    assert not (sandbox.root() / "fresh.txt").exists()


# ---------------------------------------------------------------- MewTrim

def _turn(user, assistant, size=400):
    return [{"role": "user", "content": user + " u" * size},
            {"role": "assistant", "content": assistant + " a" * size}]


def test_trim_over_budget_trims_and_receipt_is_exact():
    history = [{"role": "system", "content": "SYS"}]
    for i in range(3):
        history += _turn(f"question {i}", f"answer {i}")
    history.append({"role": "user", "content": "current question"})
    before = mewtrim.size_of(history)
    journaled = []
    out, receipt = mewtrim.maybe_trim(history, budget=1500, journal=journaled.append)
    assert receipt is not None
    assert receipt["chars_before"] == before
    assert receipt["chars_after"] == mewtrim.size_of(out)
    assert receipt["chars_saved"] == before - receipt["chars_after"] > 0
    assert receipt["turns_trimmed"] >= 1
    assert out[0]["content"] == "SYS"                       # system preserved
    assert out[-1]["content"] == "current question"         # current turn preserved
    assert any("MewTrim" in str(m.get("content", "")) for m in out)
    assert journaled and "MewTrim" in journaled[0]


def test_trim_under_budget_untouched():
    history = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "hi"}]
    out, receipt = mewtrim.maybe_trim(history, budget=100_000)
    assert receipt is None and out == history


def test_trim_never_trims_system_or_current_turn():
    history = [{"role": "system", "content": "SYS"},
               {"role": "user", "content": "one huge current turn " + "x" * 5000}]
    out, receipt = mewtrim.maybe_trim(history, budget=100)
    assert receipt is None and out == history


def test_agent_emits_trim_event(monkeypatch):
    monkeypatch.setenv("MEWLITH_TRIM_BUDGET_CHARS", "1200")
    t = scripted(("final answer", []))
    messages = (_turn("old question", "old answer") + _turn("older question", "older answer")
                + [{"role": "user", "content": "what is the answer now?"}])
    res = agent(t).run(messages)
    assert res.text == "final answer"
    trims = [e for e in res.events if e["type"] == "trim"]
    assert trims and trims[0]["chars_saved"] > 0 and trims[0]["turns_trimmed"] >= 1


# ---------------------------------------------------------------- run clock

def test_run_wall_clock_budget_stops_run():
    def slow(spec, messages, model, key, *, tools, native, **_):
        time.sleep(0.2)
        return ("", [call("recall", query="x")])

    res = agent(slow).run("keep going", max_steps=10, max_seconds=0.05)
    assert res.stopped == "timeout" and res.steps == 1
    assert any(e["type"] == "timeout" for e in res.events)


def test_run_wall_clock_budget_starts_at_step_loop_not_setup():
    """Pre-loop setup (planning, memory, system prompt) must not consume the
    wall-clock budget before step 1 can even begin."""
    calls = 0

    def slow(spec, messages, model, key, *, tools, native, **_):
        nonlocal calls
        calls += 1
        time.sleep(0.05)
        return ("", [call("recall", query="x")])

    res = agent(slow).run("keep going", max_steps=10, max_seconds=0.001)
    assert calls == 1
    assert res.stopped == "timeout" and res.steps == 1
    assert any(e["type"] == "timeout" and e["step"] == 2 for e in res.events)

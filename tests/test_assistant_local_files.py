"""Assistant local-data proof (issue 4): the agent reads a real local file,
creates a new file through the normal approval flow, then reopens it and
verifies the contents - all offline, with a scripted local model.

Path handling is Windows-safe: files are seeded with ``Path`` joins and the
tool calls use forward-slash relative paths inside the sandbox workspace,
which Windows accepts. No network, no cloud key, no real model download.
"""

import pytest

from mewlith import sandbox
from mewlith.loop import Agent
from mewlith.memory import Memory
from mewlith.providers import REGISTRY

SOURCE_TEXT = "Local notes: the offline model must read this exact line.\nSecond line stays too.\n"
COPY_TEXT = "Copy made by the Assistant.\n" + SOURCE_TEXT


@pytest.fixture(autouse=True)
def offline_local(monkeypatch):
    for p in REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MEWLITH_OFFLINE", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:3b")
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:9")


def scripted(*replies, log=None):
    seq = list(replies)

    def transport(spec, messages, model, key, *, tools, native, **_):
        if log is not None:
            # Snapshot: the agent reuses one history list across steps.
            log.append({"provider": spec.id, "model": model,
                        "messages": [dict(m) for m in messages]})
        return seq.pop(0)

    return transport


def call(name, **args):
    return {"id": f"c_{name}", "name": name, "arguments": args}


def _seed_source():
    source = sandbox.root() / "notes" / "source.txt"
    source.parent.mkdir(parents=True, exist_ok=True)
    # newline="" keeps the exact bytes on Windows too (no CRLF translation),
    # so the read-back comparison below is identical on every platform.
    source.write_text(SOURCE_TEXT, encoding="utf-8", newline="")
    return source


def test_assistant_reads_local_file_creates_via_approval_and_reopens_it():
    _seed_source()
    log, approvals = [], []

    def approver(call_, decision):
        approvals.append((call_["name"], dict(call_["args"]), decision.action))
        return True

    transport = scripted(
        ("", [call("read_file", path="notes/source.txt")]),
        ("", [call("write_file", path="notes/assistant-copy.txt", content=COPY_TEXT)]),
        ("", [call("read_file", path="notes/assistant-copy.txt")]),
        ("I read notes/source.txt, created notes/assistant-copy.txt with your approval, "
         "and reopened it to check the contents match.", []),
        log=log,
    )
    agent = Agent(memory=Memory(), skills={}, client="web", transport=transport)
    res = agent.run("Read notes/source.txt, save a copy as notes/assistant-copy.txt, "
                    "then reopen the copy and check it.", approver=approver)

    assert res.stopped == "done"
    # Stayed on the local model the whole run; no cloud provider was touched.
    assert {entry["provider"] for entry in log} == {"ollama"}
    # The source contents really reached the model as a tool result.
    # Normalise CRLF: a Windows checkout/tool result may carry \r\n even
    # though SOURCE_TEXT is \n-joined; the exact lines must still match.
    tool_texts = [(m.get("content") or "").replace("\r\n", "\n")
                  for entry in log for m in entry["messages"]
                  if m.get("role") == "tool"]
    assert any(SOURCE_TEXT.strip() in text for text in tool_texts)
    # Creating the file went through the normal approval flow, exactly once,
    # for the exact call the user was shown.
    assert len(approvals) == 1
    name, args, action = approvals[0]
    assert name == "write_file" and action == "ask"
    assert args["path"] == "notes/assistant-copy.txt" and args["content"] == COPY_TEXT
    assert any(e["type"] == "approval_needed" and e["name"] == "write_file" for e in res.events)
    assert any(e["type"] == "approval" and e["approved"] for e in res.events)
    # Every tool step succeeded, in order: read, write, reopen.
    results = [(e["name"], e["ok"]) for e in res.events if e["type"] == "tool_result"]
    assert results == [("read_file", True), ("write_file", True), ("read_file", True)]
    # Reopen from disk and verify the exact contents.
    created = sandbox.root() / "notes" / "assistant-copy.txt"
    assert created.is_file()
    assert created.read_text(encoding="utf-8") == COPY_TEXT
    # The run reports the created file as a verified artifact.
    artifacts = {a["name"]: a for a in res.artifacts}
    assert "assistant-copy.txt" in artifacts
    assert artifacts["assistant-copy.txt"]["verified"]


def test_assistant_creates_nothing_when_approval_is_denied():
    _seed_source()
    approvals = []

    def approver(call_, decision):
        approvals.append(call_["name"])
        return False

    transport = scripted(
        ("", [call("read_file", path="notes/source.txt")]),
        ("", [call("write_file", path="notes/assistant-copy.txt", content=COPY_TEXT)]),
        ("You declined the file creation, so I did not create notes/assistant-copy.txt.", []),
        # The artifact guard may send an unverified-sounding answer back once;
        # the honest answer is the same either way.
        ("You declined the file creation, so I did not create notes/assistant-copy.txt.", []),
        ("You declined the file creation, so I did not create notes/assistant-copy.txt.", []),
    )
    agent = Agent(memory=Memory(), skills={}, client="web", transport=transport)
    res = agent.run("Read notes/source.txt and save a copy as notes/assistant-copy.txt.",
                    approver=approver)

    assert approvals == ["write_file"]  # approval was asked through the normal flow
    assert not (sandbox.root() / "notes" / "assistant-copy.txt").exists()
    assert "did not create" in res.text
    assert not any(a["name"] == "assistant-copy.txt" for a in res.artifacts)

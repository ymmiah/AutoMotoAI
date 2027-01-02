from pathlib import Path
import pytest

from mewlith import sandbox, tools, office_tools
from mewlith.artifact_catalog import ArtifactCatalog, CatalogError
from mewlith.artifact_producers import ArtifactEmitter, _open_output


def fixture():
    events = []
    catalog = ArtifactCatalog()
    sink = ArtifactEmitter(catalog, "chat", "task", events.append)
    return catalog, events, sink, tools.ToolContext(artifact_emitter=sink)


def test_live_trusted_results_and_edit_revision():
    catalog, events, _, ctx = fixture()
    path = "artifacts/demo.txt"
    tools.write_file(ctx, path, "first")
    assert [e["type"] for e in events] == ["artifact.created", "artifact.ready"]
    aid = events[-1]["artifact"]["artifact_id"]
    assert events[-1]["artifact"]["revision"]["number"] == 1
    tools.edit_file(ctx, path, "first", "second")
    assert events[-1]["type"] == "artifact.revised"
    assert events[-1]["artifact"]["artifact_id"] == aid
    assert events[-1]["artifact"]["revision"]["number"] == 2
    with catalog.open_verified("chat", aid, revision=1) as fh:
        assert fh.read() == b"first"
    with catalog.open_verified("chat", aid, revision=2) as fh:
        assert fh.read() == b"second"


def test_real_office_creator_emits_exact_output():
    catalog, events, _, ctx = fixture()
    office_tools.create_pptx(ctx, "artifacts/demo.pptx", {"slides": [{"layout": "title", "title": "Artifact control"}]})
    assert [e["type"] for e in events] == ["artifact.created", "artifact.ready"]
    result = events[-1]["artifact"]
    assert result["name"] == "demo.pptx"
    with catalog.open_verified("chat", result["artifact_id"], revision=1) as fh:
        assert fh.read() == (sandbox.default_root() / "artifacts/demo.pptx").read_bytes()
    assert result["revision"]["format_verified"] is False


def test_outside_workspace_is_never_copied(tmp_path):
    catalog, events, sink, _ = fixture()
    f = tmp_path / "external.txt"
    with sink.capture("fixture", f):
        f.write_text("not copied")
    assert events == [] and catalog.list_scope("chat")["items"] == []


def test_failed_producer_never_ready():
    catalog, events, sink, _ = fixture()
    target = sandbox.default_root() / "artifacts" / "broken.txt"
    with pytest.raises(RuntimeError):
        with sink.capture("fixture", target):
            raise RuntimeError("test error")
    assert [e["type"] for e in events] == ["artifact.created", "artifact.failed"]
    assert catalog.list_scope("chat")["items"][0]["state"] == "failed"
    assert not list(catalog.blobs.iterdir())


def test_symlink_and_hardlink_output_refused(tmp_path):
    root = sandbox.default_root()
    external = tmp_path / "external.txt"
    external.write_text("private")
    link = root / "artifacts/link.txt"
    try:
        link.symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(CatalogError):
        with _open_output(root, Path("artifacts/link.txt")):
            pass
    import os
    hard = root / "artifacts/hard.txt"
    try:
        os.link(external, hard)
    except (OSError, NotImplementedError):
        pytest.skip("hardlinks unavailable")
    with pytest.raises(CatalogError):
        with _open_output(root, Path("artifacts/hard.txt")):
            pass


def test_default_tool_has_no_catalog_side_effect():
    ctx = tools.ToolContext()
    tools.write_file(ctx, "artifacts/plain.txt", "plain")
    from mewlith import home
    assert not (home.home() / "artifact-catalog").exists()


@pytest.mark.parametrize("flag,local_apps,allowed,expect", [
    ("1", True, True, True), ("0", True, True, False),
    ("1", False, True, False), ("1", True, False, False),
])
def test_task_stream_opt_in_and_local_scope(monkeypatch, flag, local_apps, allowed, expect):
    import time
    from mewlith import tasks, home, local_llm
    from mewlith.loop import Agent
    from mewlith.memory import Memory
    from mewlith.conversations import Conversations
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL", flag)
    monkeypatch.setenv("MEWLITH_OFFLINE", "1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:3b")
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:9")
    # The model transport is mocked; its capability/discovery calls must be
    # deterministic too, not dependent on Windows TCP refusal and retry timing.
    monkeypatch.setattr(local_llm, "installed_models", lambda *a, **k: ["qwen2.5:3b"])
    monkeypatch.setattr(local_llm, "model_info", lambda *a, **k: {"capabilities": ["tools"]})
    monkeypatch.setattr(local_llm, "ollama_status", lambda *a, **k: {
        "running": True, "models": [{"name": "qwen2.5:3b"}],
    })
    replies = iter([
        ("", [{"id": "fixture-call", "name": "write_file", "arguments": {
            "path": "artifacts/actual.txt", "content": "real output",
        }}]),
        ("I made actual.txt.", []),
    ])
    def transport(*args, **kwargs):
        return next(replies)
    def factory(**kwargs):
        return Agent(memory=Memory(), skills={}, client="web", transport=transport)
    cid = Conversations().create("test")["id"]
    manager = tasks.TaskManager(factory)
    t = manager.start(
        [{"role": "user", "content": "Make a text file in artifacts."}],
        agent_kwargs={"local_apps": local_apps}, conversation_id=cid,
        artifact_capture_allowed=allowed, prefer="ollama",
    )
    cutoff = time.monotonic() + 20
    try:
        while t.status not in tasks.TERMINAL_STATUSES and time.monotonic() < cutoff:
            pending = t.pending
            if pending:
                manager.approve(t.id, pending["id"], True)
            time.sleep(.01)
        assert t.finished and t.status == "done", (t.status, t.result, [e["type"] for e in t.events])
    finally:
        if t.status not in tasks.TERMINAL_STATUSES:
            manager.cancel(t.id)
            with t._ev_cv:
                t._ev_cv.wait_for(lambda: t.status in tasks.TERMINAL_STATUSES, timeout=10)
    assert (sandbox.default_root() / "artifacts/actual.txt").read_text() == "real output"
    captured = [ev for ev in t.events if ev["type"] in ("artifact.created", "artifact.ready")]
    if expect:
        assert [ev["type"] for ev in captured] == ["artifact.created", "artifact.ready"]
        assert all(ev["artifact"]["task_id"] == t.id for ev in captured)
        # Card event precedes the tool result and final answer, not a late filesystem scan.
        ready_index = t.events.index(captured[-1])
        assert ready_index < next(i for i, ev in enumerate(t.events) if ev["type"] == "tool_result")
        assert ArtifactCatalog().list_scope(cid)["items"][0]["state"] == "ready"
    else:
        assert captured == [] and not (home.home() / "artifact-catalog").exists()

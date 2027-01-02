"""Tests for F-06: SQLite persistence for TaskManager and studio_queue."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from mewlith import policy, redaction, server, studio_queue, tasks
from mewlith.task_store import SCHEMA_VERSION, TaskStore


@dataclass
class _FakeResult:
    text: str
    stopped: str = "done"

    def as_dict(self) -> dict[str, Any]:
        return {"text": self.text, "stopped": self.stopped}


class _SimpleAgent:
    def __init__(self, *, reply: str = "ok", events: list[dict[str, Any]] | None = None, delay: float = 0.0):
        self.reply = reply
        self.events = events or [{"type": "model", "step": 1}]
        self.delay = delay

    def run(self, messages, *, approver=None, on_event=None, keys=None, **kw):
        if self.delay:
            time.sleep(self.delay)
        for ev in self.events:
            if on_event:
                on_event(dict(ev))
        return _FakeResult(text=self.reply)


class _ApprovalAgent:
    def __init__(self, *, entered: threading.Event, call_id: str = "call-1", tool_name: str = "shell",
                 args: dict[str, Any] | None = None):
        self.entered = entered
        self.call_id = call_id
        self.tool_name = tool_name
        self.args = args or {"command": "echo hi"}

    def run(self, messages, *, approver=None, on_event=None, keys=None, **kw):
        if on_event:
            on_event({"type": "model", "step": 1})
        self.entered.set()
        dec = policy.Decision(policy.ASK, "risky", "Needs confirmation")
        ok = approver({"id": self.call_id, "name": self.tool_name, "args": self.args}, dec)
        if on_event:
            on_event({"type": "tool_result", "id": self.call_id, "ok": bool(ok)})
        return _FakeResult(text="approved" if ok else "denied", stopped="done" if ok else "cancelled")


def test_store_wal_mode_schema_version_and_pragmas(tmp_path):
    db = tmp_path / "tasks.db"
    store = TaskStore(db)
    assert store.schema_version() == SCHEMA_VERSION
    con = sqlite3.connect(str(db))
    try:
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
        ver = con.execute("PRAGMA user_version").fetchone()[0]
        meta = con.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]
    finally:
        con.close()
    assert str(mode).lower() == "wal"
    assert int(ver) == SCHEMA_VERSION
    assert meta == str(SCHEMA_VERSION)


def test_task_history_and_events_survive_restart(tmp_path):
    db = tmp_path / "tasks.db"
    ev_list = [
        {"type": "model", "step": 1},
        {"type": "tool_call", "id": "c1", "name": "read_file", "label": "Read README"},
        {"type": "tool_result", "id": "c1", "ok": True, "output": "hello"},
    ]
    mgr1 = tasks.TaskManager(lambda: _SimpleAgent(reply="all done", events=ev_list), db_path=db)
    t = mgr1.start(
        [{"role": "user", "content": "Summarise README"}],
        title="Summarise README",
        source="web",
        conversation_id="conv-123",
        owner="alice",
    )
    done = mgr1.wait(t.id, timeout=5)
    assert done is not None and done.status == "done"

    # Simulate a server restart with a brand-new TaskManager instance on the same DB.
    mgr2 = tasks.TaskManager(lambda: _SimpleAgent(), db_path=db)
    reloaded = mgr2.get(t.id, owner="alice")
    assert reloaded is not None
    assert reloaded.status == "done"
    assert reloaded.title == "Summarise README"
    assert reloaded.conversation_id == "conv-123"
    assert reloaded.owner == "alice"
    assert reloaded.result == {"text": "all done", "stopped": "done"}
    assert [e["type"] for e in reloaded.events] == ["model", "tool_call", "tool_result"]
    assert mgr2.get(t.id, owner="bob") is None
    listed = mgr2.list(owner="alice")
    assert len(listed) == 1 and listed[0]["id"] == t.id and listed[0]["steps"] == 1


def test_running_and_queued_tasks_marked_interrupted_on_restart(tmp_path):
    db = tmp_path / "tasks.db"
    store = TaskStore(db)
    now = time.time()
    store.upsert_task(
        task_id="run001", title="Build project", source="web", status="running", created=now - 10,
    )
    store.append_event("run001", 0, {"type": "model", "step": 1})
    store.upsert_task(
        task_id="que002", title="Queued task", source="routine", status="queued", created=now - 5,
    )

    mgr = tasks.TaskManager(lambda: _SimpleAgent(), db_path=db)
    r1 = mgr.get("run001")
    r2 = mgr.get("que002")
    assert r1 is not None and r1.status == "interrupted"
    assert r1.finished is not None
    assert r1.result and r1.result.get("stopped") == "interrupted"
    assert any(e.get("type") == "interrupted" for e in r1.events)
    assert r2 is not None and r2.status == "interrupted"
    # wait() must treat interrupted as terminal and return immediately.
    assert mgr.wait("run001", timeout=1) is r1


def test_pending_approval_restored_and_resolvable_after_restart(tmp_path):
    db = tmp_path / "tasks.db"
    store = TaskStore(db)
    now = time.time()
    for tid, cid in (("ap-approve", "call-a"), ("ap-deny", "call-d"), ("ap-cancel", "call-c")):
        pending = {"id": cid, "name": "shell", "args": {"command": "ls"}, "reason": "Run shell", "level": "risky"}
        store.upsert_task(
            task_id=tid, title=f"Task {tid}", source="web", status="waiting_approval",
            created=now - 30, pending=pending,
        )
        store.record_approval(
            tid, cid, tool_name="shell", args={"command": "ls"},
            reason="Run shell", level="risky", created=now - 20,
        )

    mgr = tasks.TaskManager(lambda: _SimpleAgent(), db_path=db, approval_timeout_s=600)
    assert mgr.get("ap-approve").status == "waiting_approval"
    assert mgr.get("ap-approve").pending["id"] == "call-a"

    # Approve restored task: records approval, marks interrupted with clear explanation.
    assert mgr.approve("ap-approve", "call-a", True) is True
    t_ap = mgr.get("ap-approve")
    assert t_ap.status == "interrupted"
    assert t_ap.pending is None
    assert t_ap.result and t_ap.result.get("approved_call") == "call-a"
    ap_rows = store.list_approvals("ap-approve")
    assert ap_rows[0]["status"] == "approved"
    assert "restart" in ap_rows[0]["resolution_reason"].lower()

    # Deny restored task: marks cancelled and resolves approval as denied.
    assert mgr.approve("ap-deny", "call-d", False) is True
    t_dn = mgr.get("ap-deny")
    assert t_dn.status == "cancelled"
    assert t_dn.pending is None
    assert store.list_approvals("ap-deny")[0]["status"] == "denied"

    # Cancel restored waiting_approval task.
    assert mgr.cancel("ap-cancel") is True
    t_cn = mgr.get("ap-cancel")
    assert t_cn.status == "cancelled"
    assert t_cn.pending is None
    assert store.list_approvals("ap-cancel")[0]["status"] == "denied"

    # Subsequent restart keeps resolved statuses.
    mgr2 = tasks.TaskManager(lambda: _SimpleAgent(), db_path=db)
    assert mgr2.get("ap-approve").status == "interrupted"
    assert mgr2.get("ap-deny").status == "cancelled"
    assert mgr2.get("ap-cancel").status == "cancelled"


def test_expired_pending_approval_marked_expired_on_restart(tmp_path):
    db = tmp_path / "tasks.db"
    store = TaskStore(db)
    old = time.time() - 3600
    pending = {"id": "call-old", "name": "shell", "args": {"command": "rm -rf /tmp/x"},
               "reason": "Delete temp", "level": "risky"}
    store.upsert_task(
        task_id="ap-expired", title="Old approval", source="web", status="waiting_approval",
        created=old, pending=pending,
    )
    store.record_approval(
        "ap-expired", "call-old", tool_name="shell", args=pending["args"],
        reason=pending["reason"], level="risky", created=old,
    )

    mgr = tasks.TaskManager(lambda: _SimpleAgent(), db_path=db, approval_timeout_s=600)
    t = mgr.get("ap-expired")
    assert t is not None
    assert t.status == "interrupted"
    assert t.pending is None
    assert t.result and "expired" in t.result["text"].lower()
    assert any(e.get("type") == "approval_expired" for e in t.events)
    ap_rows = store.list_approvals("ap-expired")
    assert ap_rows[0]["status"] == "expired"
    assert "offline" in ap_rows[0]["resolution_reason"].lower()


def test_live_approval_persists_and_resolves(tmp_path):
    db = tmp_path / "tasks.db"
    entered = threading.Event()
    mgr = tasks.TaskManager(lambda: _ApprovalAgent(entered=entered, call_id="live-1"), db_path=db)
    t = mgr.start([{"role": "user", "content": "Run a tool"}])
    assert entered.wait(timeout=5)
    # Wait briefly until waiting_approval is set.
    deadline = time.time() + 3
    while time.time() < deadline and t.status != "waiting_approval":
        time.sleep(0.01)
    assert t.status == "waiting_approval"

    store = TaskStore(db)
    assert store.list_approvals(t.id)[0]["status"] == "pending"

    assert mgr.approve(t.id, "live-1", True) is True
    done = mgr.wait(t.id, timeout=5)
    assert done is not None and done.status == "done"
    assert store.list_approvals(t.id)[0]["status"] == "approved"


def test_pruning_by_count_and_age_preserves_active(tmp_path):
    db = tmp_path / "tasks.db"
    store = TaskStore(db, max_tasks=5, retention_days=7)
    now = time.time()

    # 2 very old terminal tasks (should be pruned by age)
    for i in range(2):
        tid = f"old-{i}"
        store.upsert_task(task_id=tid, title=tid, source="web", status="done",
                          created=now - 20 * 86400, finished=now - 20 * 86400)
        store.append_event(tid, 0, {"type": "model"})

    # 6 recent terminal tasks + 1 active waiting_approval task
    for i in range(6):
        tid = f"rec-{i}"
        store.upsert_task(task_id=tid, title=tid, source="web", status="done",
                          created=now - 100 + i, finished=now - 90 + i)
    store.upsert_task(task_id="active-1", title="active", source="web", status="waiting_approval",
                      created=now - 500, pending={"id": "c-act", "name": "shell", "args": {}, "reason": "r", "level": "risky"})

    deleted = store.prune_tasks(now=now)
    assert deleted == 4  # 2 old + 2 oldest recent so total == 5 (4 recent + 1 active)

    con = sqlite3.connect(str(db))
    try:
        ids = {r[0] for r in con.execute("SELECT id FROM tasks").fetchall()}
        ev_count = con.execute("SELECT COUNT(*) FROM task_events WHERE task_id LIKE 'old-%'").fetchone()[0]
    finally:
        con.close()
    assert "active-1" in ids
    assert len(ids) == 5
    assert ev_count == 0  # cascade deleted


def test_secrets_are_redacted_before_writing_to_sqlite(tmp_path):
    db = tmp_path / "tasks.db"
    # Construct synthetic secret-shaped values dynamically so no secret-shaped literal appears in source.
    tok_gh = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8"
    tok_api = "sk-" + "M1n2O3p4Q5r6S7t8U9v0W1x2Y3z4"
    tok_custom = "custom-runtime-secret-" + "9876543210abcdef"
    redaction.register(tok_custom)
    try:
        ev = [
            {"type": "model", "text": f"saw {tok_gh} and {tok_custom}"},
            {"type": "tool_call", "id": "c1", "name": "http",
             "args": {"api_key": "my-raw-key-value", "authorization": "Bearer raw-bearer-val", "ok": "safe"}},
            {"type": "tool_result", "id": "c1", "ok": True, "output": f"resp {tok_api}"},
        ]
        mgr = tasks.TaskManager(lambda: _SimpleAgent(reply=f"done {tok_gh}", events=ev), db_path=db)
        t = mgr.start(
            [{"role": "user", "content": f"Check {tok_gh}"}],
            title=f"Title with {tok_api}",
            keys={"openai": tok_api},
        )
        assert mgr.wait(t.id, timeout=5).status == "done"

        # Also test studio_queue redaction.
        job = studio_queue.enqueue("documents", f"Export using {tok_gh}")
        studio_queue.update(job["id"], f"Using {tok_custom}")

        # Inspect raw SQLite bytes for both DBs.
        for candidate in (db, Path(studio_queue._db_path())):
            for suffix in ("", "-wal"):
                p = candidate.with_name(candidate.name + suffix)
                if p.exists():
                    raw = p.read_bytes()
                    for secret in (tok_gh, tok_api, tok_custom, "my-raw-key-value", "raw-bearer-val"):
                        assert secret.encode("utf-8") not in raw, f"secret leaked into {p.name}"
    finally:
        redaction.forget(tok_custom)


def test_studio_queue_restart_recovery_and_legacy_migration(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_DATA_DIR", str(tmp_path))
    studio_queue.reset_for_tests()

    # Create a legacy studio-queue.json and ensure it migrates into SQLite.
    legacy = tmp_path / "studio-queue.json"
    legacy.write_text(json.dumps([
        {"id": "leg-1", "studio": "documents", "title": "Legacy doc", "status": "running",
         "progress": "Working", "created": time.time() - 50},
        {"id": "leg-2", "studio": "research", "title": "Queued research", "status": "queued",
         "progress": "Waiting", "created": time.time() - 40},
    ]), encoding="utf-8")

    # Simulate server startup via init(): migrates legacy JSON, marks running -> interrupted, keeps queued.
    studio_queue.init()
    rows = studio_queue.jobs()
    assert [r["id"] for r in rows] == ["leg-1", "leg-2"]
    assert rows[0]["status"] == "interrupted"
    assert "restart" in rows[0]["progress"].lower()
    assert rows[1]["status"] == "queued"
    assert not legacy.exists()

    # Studio queue pruning keeps active jobs and drops excess terminal ones.
    for i in range(8):
        j = studio_queue.enqueue("visual", f"Job {i}")
        if j["status"] == "running":
            studio_queue.finish(j["id"], ok=True, progress="Done")
    pruned = studio_queue.prune(max_jobs=4, retention_days=30)
    assert pruned > 0
    remaining = studio_queue.jobs()
    assert any(r["status"] in ("queued", "running") for r in remaining)


def test_corruption_recovery_backs_up_and_recreates(tmp_path):
    db = tmp_path / "tasks.db"
    db.write_bytes(b"not a valid sqlite database at all!!!" * 20)

    # Must not raise on startup.
    mgr = tasks.TaskManager(lambda: _SimpleAgent(reply="fresh"), db_path=db)
    assert mgr.list() == []
    backups = list(tmp_path.glob("tasks.db.corrupt-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes().startswith(b"not a valid sqlite")

    # New writes work cleanly on the recreated database.
    t = mgr.start([{"role": "user", "content": "After recovery"}])
    done = mgr.wait(t.id, timeout=5)
    assert done is not None and done.status == "done"

    mgr2 = tasks.TaskManager(lambda: _SimpleAgent(), db_path=db)
    assert mgr2.get(t.id) is not None and mgr2.get(t.id).status == "done"


def test_concurrent_tasks_and_studio_queue_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_DATA_DIR", str(tmp_path))
    studio_queue.reset_for_tests()
    db = tmp_path / "tasks.db"
    mgr = tasks.TaskManager(
        lambda: _SimpleAgent(events=[{"type": "model", "step": 1}, {"type": "model", "step": 2}]),
        db_path=db,
    )

    errors: list[BaseException] = []
    started_ids: list[str] = []
    lock = threading.Lock()

    def task_worker(idx: int) -> None:
        try:
            t = mgr.start([{"role": "user", "content": f"concurrent {idx}"}], title=f"c-{idx}")
            with lock:
                started_ids.append(t.id)
            done = mgr.wait(t.id, timeout=10)
            assert done is not None and done.status == "done"
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    def queue_worker(idx: int) -> None:
        try:
            j = studio_queue.enqueue("developer", f"q-{idx}")
            studio_queue.update(j["id"], f"step {idx}")
            studio_queue.finish(j["id"], ok=True, progress="Done")
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=task_worker, args=(i,)) for i in range(12)]
    threads += [threading.Thread(target=queue_worker, args=(i,)) for i in range(12)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=15)
    assert not errors
    assert len(started_ids) == 12

    mgr2 = tasks.TaskManager(lambda: _SimpleAgent(), db_path=db)
    for tid in started_ids:
        reloaded = mgr2.get(tid)
        assert reloaded is not None and reloaded.status == "done"
        assert len(reloaded.events) == 2


def test_task_throughput_not_noticeably_slowed(tmp_path):
    db = tmp_path / "tasks.db"
    events = [{"type": "model", "step": i} for i in range(5)]
    mgr = tasks.TaskManager(lambda: _SimpleAgent(events=events), db_path=db)
    t0 = time.perf_counter()
    ids = [mgr.start([{"role": "user", "content": f"bench {i}"}]).id for i in range(30)]
    for tid in ids:
        done = mgr.wait(tid, timeout=10)
        assert done is not None and done.status == "done"
    elapsed = time.perf_counter() - t0
    # 30 tasks x 5 events (150 event writes + 90 task upserts) should complete well under 10s even on slow CI.
    assert elapsed < 10.0, f"throughput too slow: {elapsed:.2f}s for 30 tasks"


def test_lifespan_initialises_tasks_and_studio_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_DATA_DIR", str(tmp_path))
    studio_queue.reset_for_tests()
    store = TaskStore(tmp_path / "tasks.db")
    store.upsert_task(task_id="boot-run", title="Was running", source="web", status="running", created=time.time() - 5)
    store.enqueue_studio_job("sq-boot", "documents", "Was running in studio")

    auth = {"X-Mewlith-Token": server.SESSION_TOKEN}
    with TestClient(server.app) as client:
        r_tasks = client.get("/api/tasks", headers=auth)
        assert r_tasks.status_code == 200
        by_id = {row["id"]: row for row in r_tasks.json()["tasks"]}
        assert by_id["boot-run"]["status"] == "interrupted"

        r_sq = client.get("/api/studio-queue", headers=auth)
        assert r_sq.status_code == 200
        sq_by_id = {row["id"]: row for row in r_sq.json()["jobs"]}
        assert sq_by_id["sq-boot"]["status"] == "interrupted"


def test_managed_retention_respects_recovered_task_states(tmp_path):
    db = tmp_path / "tasks.db"
    store = TaskStore(db)
    now = time.time()
    store.upsert_task(
        task_id="run-retention", title="Interrupted work", source="web", status="running",
        created=now - 10, conversation_id="interrupted-scope",
    )
    pending = {"id": "review", "name": "write_file", "args": {}, "reason": "Review", "level": "risky"}
    store.upsert_task(
        task_id="pending-retention", title="Waiting for review", source="web", status="waiting_approval",
        created=now - 10, conversation_id="pending-scope", pending=pending,
    )
    store.record_approval(
        "pending-retention", "review", tool_name="write_file", args={}, reason="Review",
        level="risky", created=now - 5,
    )
    mgr = tasks.TaskManager(lambda: _SimpleAgent(), db_path=db)
    assert not mgr.active_for_conversation("interrupted-scope")
    assert mgr.active_for_conversation("pending-scope")
    assert not mgr.active_for_conversation("another-scope")
    assert mgr.cancel("pending-retention")
    assert not mgr.active_for_conversation("pending-scope")


def test_waiting_status_not_exposed_before_approval_record(tmp_path, monkeypatch):
    db = tmp_path / "tasks.db"
    entered = threading.Event()
    recording = threading.Event()
    release = threading.Event()
    original = TaskStore.record_approval

    def delayed_record(self, *args, **kwargs):
        recording.set()
        assert release.wait(timeout=5)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(TaskStore, "record_approval", delayed_record)
    mgr = tasks.TaskManager(lambda: _ApprovalAgent(entered=entered), db_path=db)
    t = mgr.start([{"role": "user", "content": "Run a tool"}])
    try:
        assert entered.wait(timeout=5)
        assert recording.wait(timeout=5)
        assert t.status == "running"
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while t.status != "waiting_approval" and time.monotonic() < deadline:
        time.sleep(0.01)
    try:
        assert t.status == "waiting_approval"
        assert TaskStore(db).list_approvals(t.id)[0]["status"] == "pending"
        assert mgr.approve(t.id, "call-1", True)
        assert mgr.wait(t.id, timeout=5).status == "done"
    finally:
        if t.status not in tasks.TERMINAL_STATUSES:
            mgr.cancel(t.id)
            mgr.wait(t.id, timeout=5)

"""Background agent tasks: each run happens in its own thread so the chat stays responsive.

A task streams events (thinking, tool calls, results, approvals, final). When a risky
tool needs approval the task pauses in ``waiting_approval`` until someone calls
``approve(task_id, call_id, yes)`` (web UI card) or the approval times out (= denied).

Task metadata, event logs and pending approvals are persisted to SQLite (``tasks.db``)
so history survives server restarts, in-flight runs are marked ``interrupted`` on boot,
and recent pending approvals are restored (or expired with a clear reason).

BYOK keys passed to ``start`` live only on the running thread's stack and are dropped
when the run ends; they are never stored in the task record, its events or SQLite.
"""

from __future__ import annotations

import contextvars
import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
import threading
import time
from typing import Any, Callable
import uuid

from mewlith import home, policy
from mewlith.task_store import DEFAULT_RETENTION_DAYS, TERMINAL_TASK_STATUSES, TaskStore

APPROVAL_TIMEOUT_S = 600
MAX_TASKS = 100
TERMINAL_STATUSES = TERMINAL_TASK_STATUSES


@dataclass
class Task:
    id: str
    title: str
    source: str  # web | cli | routine
    status: str = "queued"  # queued | running | waiting_approval | done | error | cancelled | limited | interrupted
    created: float = field(default_factory=time.time)
    finished: float | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] | None = None
    pending: dict[str, Any] | None = None
    conversation_id: str | None = None
    owner: str | None = None  # hosted mode: the user id that started it
    coding_budget: Any = None  # V52 task-scoped limits shared with the agent
    cancel: threading.Event = field(default_factory=threading.Event)
    _answers: dict[str, bool] = field(default_factory=dict)
    _cv: threading.Condition = field(default_factory=threading.Condition)
    _ev_cv: threading.Condition = field(default_factory=threading.Condition)
    _on_event: Callable[[Task, int, dict[str, Any]], None] | None = field(default=None, repr=False)
    _restored: bool = field(default=False, repr=False)
    _coding_budget_snapshot: dict[str, Any] | None = field(default=None, repr=False)

    def push_event(self, ev: dict[str, Any]) -> None:
        with self._ev_cv:
            seq = len(self.events)
            self.events.append(ev)
            self._ev_cv.notify_all()
        cb = self._on_event
        if cb is not None:
            try:
                cb(self, seq, ev)
            except Exception:
                pass

    def notify_status(self) -> None:
        with self._ev_cv:
            self._ev_cv.notify_all()

    def budget_snapshot(self) -> dict[str, Any] | None:
        if self.coding_budget is not None:
            return self.coding_budget.snapshot()
        return self._coding_budget_snapshot

    def summary(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "source": self.source, "status": self.status,
                "created": self.created, "finished": self.finished, "pending": self.pending,
                "steps": sum(1 for e in self.events if e.get("type") == "model"),
                "conversation_id": self.conversation_id,
                "result": self.result,
                "coding_budget": self.budget_snapshot()}


class TaskManager:
    def __init__(
        self,
        agent_factory: Callable[..., Any],
        *,
        db_path: str | Path | None = None,
        persist: bool = True,
        max_tasks: int = MAX_TASKS,
        retention_days: float = DEFAULT_RETENTION_DAYS,
        approval_timeout_s: float = APPROVAL_TIMEOUT_S,
    ):
        self.agent_factory = agent_factory
        self.tasks: dict[str, Task] = {}
        self._lock = threading.Lock()
        self._explicit_db_path = Path(db_path) if db_path is not None else None
        self._persist = bool(persist)
        self._max_tasks = max(1, int(max_tasks))
        self._retention_days = max(0.0, float(retention_days))
        self._approval_timeout_s = float(approval_timeout_s)
        self._store: TaskStore | None = None
        self._loaded_path: Path | None = None
        self._loaded_ids: set[str] = set()
        if self._persist and self._explicit_db_path is not None:
            self.init()

    def _target_db_path(self) -> Path:
        if self._explicit_db_path is not None:
            return self._explicit_db_path
        return home.base() / "tasks.db"

    def _ensure_loaded(self, *, force_reload: bool = False, now: float | None = None) -> TaskStore | None:
        if not self._persist:
            return None
        target = self._target_db_path()
        with self._lock:
            if not force_reload and self._store is not None and self._loaded_path == target:
                return self._store
            store = TaskStore(
                target,
                max_tasks=self._max_tasks,
                retention_days=self._retention_days,
            )
            rows = store.load_tasks_for_startup(approval_timeout_s=self._approval_timeout_s, now=now)
            for old_id in list(self._loaded_ids):
                self.tasks.pop(old_id, None)
            self._loaded_ids.clear()
            for row in rows:
                t = Task(
                    id=row["id"],
                    title=row["title"],
                    source=row["source"],
                    status=row["status"],
                    created=row["created"],
                    finished=row["finished"],
                    events=list(row["events"]),
                    result=row["result"],
                    pending=row["pending"],
                    conversation_id=row["conversation_id"],
                    owner=row["owner"],
                    _on_event=self._persist_event,
                    _restored=True,
                    _coding_budget_snapshot=row["coding_budget"],
                )
                self.tasks[t.id] = t
                self._loaded_ids.add(t.id)
            self._store = store
            self._loaded_path = target
            return store

    def init(self, *, now: float | None = None) -> None:
        """Load persisted tasks from SQLite and recover interrupted runs / approvals."""
        self._ensure_loaded(force_reload=True, now=now)

    def _persist_task(self, task: Task, store: TaskStore | None = None, *, status: str | None = None) -> None:
        st = store if store is not None else self._store
        if st is None:
            return
        try:
            st.upsert_task(
                task_id=task.id,
                title=task.title,
                source=task.source,
                status=task.status if status is None else status,
                created=task.created,
                finished=task.finished,
                result=task.result,
                pending=task.pending,
                conversation_id=task.conversation_id,
                owner=task.owner,
                coding_budget=task.budget_snapshot(),
            )
        except Exception:
            pass

    def _persist_event(self, task: Task, seq: int, ev: dict[str, Any]) -> None:
        st = self._store
        if st is None:
            return
        try:
            st.append_event(task.id, seq, ev)
        except Exception:
            pass

    def start(self, messages: list[dict[str, Any]], *, title: str = "", source: str = "web",
              keys: dict[str, str] | None = None, prefer: str | None = None, model: str | None = None,
              max_steps: int | None = None,
              agent_kwargs: dict[str, Any] | None = None, auto_deny: bool = False,
              conversation_id: str | None = None, on_done: Callable[[Task], None] | None = None,
              owner: str | None = None, coding_budget: Any = None,
              artifact_capture_allowed: bool = False) -> Task:
        store = self._ensure_loaded()
        last = next((m.get("content") for m in reversed(messages) if m.get("role") == "user"), "")
        text = last if isinstance(last, str) else " ".join(p.get("text", "") for p in last if isinstance(p, dict))
        task = Task(id=uuid.uuid4().hex[:10], title=(title or text or "task")[:120], source=source,
                    conversation_id=conversation_id, owner=owner, coding_budget=coding_budget,
                    _on_event=self._persist_event if store is not None else None)
        with self._lock:
            self.tasks[task.id] = task
            self._loaded_ids.add(task.id)
            if len(self.tasks) > self._max_tasks:
                for old in sorted(self.tasks.values(), key=lambda t: t.created)[: len(self.tasks) - self._max_tasks]:
                    if old.status in TERMINAL_STATUSES:
                        self.tasks.pop(old.id, None)
        self._persist_task(task, store)
        if store is not None and len(self.tasks) >= self._max_tasks:
            try:
                store.prune_tasks(max_tasks=self._max_tasks, retention_days=self._retention_days)
            except Exception:
                pass

        def approver(call: dict[str, Any], decision: policy.Decision) -> bool:
            if auto_deny:
                return False
            from mewlith.loop import mask_args

            masked_args = mask_args(call["args"])
            with task._cv:
                # Store the masked args only: a raw password here would leak
                # through Task.summary() to the API.
                task.pending = {"id": call["id"], "name": call["name"], "args": masked_args,
                                "reason": decision.reason, "level": decision.level}
                if store is not None:
                    try:
                        store.record_approval(
                            task.id, call["id"],
                            tool_name=call["name"], args=masked_args,
                            reason=decision.reason, level=decision.level,
                        )
                    except Exception:
                        pass
                    self._persist_task(task, store, status="waiting_approval")
                # Publish the status only after the pending approval is recorded.
                task.status = "waiting_approval"
                task.notify_status()
                timeout = min(self._approval_timeout_s, coding_budget.remaining()) if coding_budget else self._approval_timeout_s
                ok = task._cv.wait_for(lambda: call["id"] in task._answers or task.cancel.is_set(),
                                       timeout=timeout)
                cancelled = task.cancel.is_set()
                raw_answer = task._answers.pop(call["id"], False) if ok else False
                answer = bool(ok) and bool(raw_answer) and not cancelled
                task.pending = None
                task.status = "running"
                if store is not None:
                    ap_status = "approved" if answer else ("expired" if not ok and not cancelled else "denied")
                    ap_reason = ("Approved by user." if answer else
                                 ("Cancelled by user." if cancelled else
                                  ("Approval timed out." if not ok else "Denied by user.")))
                    try:
                        store.resolve_approval(task.id, call["id"], status=ap_status, resolution_reason=ap_reason)
                    except Exception:
                        pass
                    self._persist_task(task, store)
                return answer

        def run(keys=keys) -> None:
            task.status = "running"
            self._persist_task(task, store)
            if coding_budget is not None:
                coding_budget.start()
            final_status = "error"
            final_result: dict[str, Any] | None = None
            try:
                agent = self.agent_factory(**(agent_kwargs or {}))
                # WP02 experimental trusted-producer capture. Off by default;
                # never enabled by a model, hosted tenant or paired LAN device.
                if (os.environ.get("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL") == "1"
                        and artifact_capture_allowed is True
                        and conversation_id and (agent_kwargs or {}).get("local_apps") is True):
                    from mewlith import tenancy
                    from mewlith.artifact_catalog import ArtifactCatalog, CatalogError
                    from mewlith.artifact_producers import ArtifactEmitter
                    from mewlith.loop import Agent
                    if not tenancy.multiuser() and tenancy.current() is None and isinstance(agent, Agent):
                        try:
                            agent.ctx.artifact_emitter = ArtifactEmitter(
                                ArtifactCatalog(), conversation_id, task.id, task.push_event,
                            )
                        except (CatalogError, OSError, sqlite3.Error):
                            task.push_event({"type": "artifact.unavailable", "reason": "Managed file catalog unavailable."})
                res = agent.run(messages, approver=approver, on_event=task.push_event, keys=keys,
                                prefer=prefer, model=model, max_steps=max_steps, cancel=task.cancel)
                final_result = res.as_dict()
                final_status = "cancelled" if res.stopped == "cancelled" else (
                    "limited" if res.stopped == "limited" else (
                    "error" if res.stopped == "error" else "done"))
            except Exception as exc:  # pragma: no cover - defensive
                final_result = {"text": f"✗ {exc.__class__.__name__}: {exc}"}
                final_status = "error"
            finally:
                keys = None  # noqa: F841 - drop BYOK keys as soon as the run ends
                task.result = final_result
                task.finished = time.time()
                # Persist the terminal state BEFORE exposing it on task.status so wait()/API
                # callers never observe a finished task whose SQLite row is still "running".
                self._persist_task(task, store, status=final_status)
                task.status = final_status
                if on_done:
                    try:
                        on_done(task)
                    except Exception:
                        pass
                task.notify_status()

        # the run keeps the caller's context (hosted mode: the user's tenant -> their own sandbox and memory)
        ctx = contextvars.copy_context()
        threading.Thread(target=ctx.run, args=(run,), name=f"mewlith-task-{task.id}", daemon=True).start()
        return task

    def get(self, task_id: str, owner: str | None = None) -> Task | None:
        self._ensure_loaded()
        t = self.tasks.get(task_id)
        if t is not None and owner is not None and t.owner != owner:
            return None
        return t

    def list(self, owner: str | None = None) -> list[dict[str, Any]]:
        self._ensure_loaded()
        with self._lock:
            items = list(self.tasks.values())
        return [t.summary() for t in sorted(items, key=lambda t: -t.created)
                if owner is None or t.owner == owner]

    def active_for_conversation(self, scope: str) -> bool:
        # Include recovered approvals before authorising managed-copy retention.
        # Interrupted runs are terminal and cannot resume following a restart.
        self._ensure_loaded()
        with self._lock:
            return any(t.conversation_id == scope and t.status not in TERMINAL_STATUSES
                       for t in self.tasks.values())

    def running(self, owner: str) -> int:
        self._ensure_loaded()
        with self._lock:
            items = list(self.tasks.values())
        return sum(1 for t in items if t.owner == owner and t.status in ("queued", "running",
                                                                         "waiting_approval"))

    def approve(self, task_id: str, call_id: str, yes: bool, owner: str | None = None) -> bool:
        store = self._ensure_loaded()
        task = self.get(task_id, owner)
        if not task or not task.pending or task.pending.get("id") != call_id:
            return False
        if task._restored:
            now = time.time()
            with task._cv:
                if not task.pending or task.pending.get("id") != call_id:
                    return False
                task.pending = None
                task.finished = now
                if yes:
                    reason = "Approved after server restart; original run cannot resume automatically."
                    task.status = "interrupted"
                    task.result = {
                        "text": "Approval recorded, but the original run ended when the server restarted. Send the request again to run it.",
                        "stopped": "interrupted",
                        "approved_call": call_id,
                    }
                    ap_status = "approved"
                else:
                    reason = "Denied by user after server restart."
                    task.status = "cancelled"
                    task.result = {"text": "Approval denied.", "stopped": "cancelled"}
                    ap_status = "denied"
            if store is not None:
                try:
                    store.resolve_approval(task.id, call_id, status=ap_status, resolution_reason=reason, resolved_at=now)
                except Exception:
                    pass
            task.push_event({"type": "approval_resolved", "call_id": call_id, "approved": bool(yes),
                             "restored": True, "reason": reason})
            self._persist_task(task, store)
            task.notify_status()
            return True
        with task._cv:
            task._answers[call_id] = bool(yes)
            task._cv.notify_all()
        return True

    def cancel(self, task_id: str, owner: str | None = None) -> bool:
        store = self._ensure_loaded()
        task = self.get(task_id, owner)
        if not task:
            return False
        if task._restored and task.status == "waiting_approval":
            now = time.time()
            call_id = (task.pending or {}).get("id")
            with task._cv:
                task.pending = None
                task.status = "cancelled"
                task.finished = now
                task.result = {"text": "Cancelled.", "stopped": "cancelled"}
            if store is not None and call_id:
                try:
                    store.resolve_approval(task.id, str(call_id), status="denied",
                                           resolution_reason="Cancelled by user.", resolved_at=now)
                except Exception:
                    pass
            self._persist_task(task, store)
            task.notify_status()
            return True
        task.cancel.set()
        with task._cv:
            task._cv.notify_all()
        return True

    def prune(self, *, max_tasks: int | None = None, retention_days: float | None = None,
              now: float | None = None) -> int:
        """Enforce retention limits in SQLite and in memory."""
        store = self._ensure_loaded()
        if store is None:
            return 0
        deleted = store.prune_tasks(max_tasks=max_tasks, retention_days=retention_days, now=now)
        if deleted:
            with self._lock:
                # Reload kept ids from store to stay in sync.
                rows = store._run_tx(lambda c: [r["id"] for r in c.execute("SELECT id FROM tasks").fetchall()])
                kept = set(rows)
                for tid in list(self.tasks):
                    if tid not in kept and self.tasks[tid].status in TERMINAL_STATUSES:
                        self.tasks.pop(tid, None)
        return deleted

    def wait(self, task_id: str, timeout: float = 30) -> Task | None:
        self._ensure_loaded()
        end = time.time() + timeout
        while time.time() < end:
            t = self.tasks.get(task_id)
            if t and t.status in TERMINAL_STATUSES:
                return t
            time.sleep(0.02)
        return self.tasks.get(task_id)

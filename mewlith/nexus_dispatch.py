"""Nexus external-agent failover core.

Provider adapters must classify failures using authoritative provider responses.
A LimitReached/Unavailable exception means the external attempt is confirmed
stopped (or was rejected before starting). An ambiguous outcome is never retried.
This core is process-local; durable task storage and provider adapters are separate.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol


@dataclass(frozen=True)
class Task:
    id: str
    instruction: str
    capability: str
    checkpoint: str = ""


@dataclass(frozen=True)
class Result:
    agent: str
    output: str
    attempted: tuple[str, ...]


class AgentStopped(Exception):
    """An adapter confirms no execution remains active; safe to hand over."""

    def __init__(self, *, retry_after: float | None = None,
                 checkpoint: str | None = None):
        super().__init__(type(self).__name__)
        self.retry_after = retry_after
        self.checkpoint = checkpoint


class LimitReached(AgentStopped):
    """Confirmed rate limit, credit exhaustion, or other provider usage cap."""


class Unavailable(AgentStopped):
    """Confirmed pre-execution rejection or stopped attempt."""


class NeedsReconciliation(RuntimeError):
    """An attempt may still be active. Reconcile before another agent runs."""


class NoAvailableAgent(RuntimeError):
    def __init__(self, attempted: tuple[str, ...], checkpoint: str):
        super().__init__("No eligible agent currently available")
        self.attempted = attempted
        self.checkpoint = checkpoint


class Adapter(Protocol):
    def run(self, task: Task) -> str:
        """Return completed output; raise a classified error otherwise."""
        ...


@dataclass
class Worker:
    id: str
    adapter: Adapter
    capabilities: frozenset[str]
    priority: int = 100
    cooldown_until: float = field(default=0.0, init=False)
    reason: str = field(default="", init=False)
    busy: bool = field(default=False, init=False)


class Dispatcher:
    """Select eligible workers and transfer confirmed-stopped attempts.

    A single instance coordinates concurrent calls in one process. Do not share
    it across tenants or credentials. It never retries an uncertain attempt.
    """

    def __init__(self, workers: list[Worker], *,
                 clock: Callable[[], float] = time.monotonic):
        if len({w.id for w in workers}) != len(workers):
            raise ValueError("Worker IDs must be unique")
        self._workers = sorted(workers, key=lambda w: (w.priority, w.id))
        self._clock = clock
        self._lock = threading.Lock()
        self._active: set[str] = set()
        self._uncertain: set[str] = set()
        self._completed: dict[str, tuple[Task, Result]] = {}

    def status(self) -> dict[str, dict]:
        with self._lock:
            now = self._clock()
            return {
                w.id: {
                    "state": ("busy" if w.busy else w.reason
                              if w.cooldown_until > now else "ready"),
                    "retry_in_seconds": max(0.0, w.cooldown_until - now),
                }
                for w in self._workers
            }

    def _reserve(self, capability: str, attempted: list[str]) -> Worker | None:
        with self._lock:
            now = self._clock()
            for worker in self._workers:
                if (worker.id not in attempted and not worker.busy
                        and worker.cooldown_until <= now
                        and capability in worker.capabilities):
                    worker.busy = True
                    return worker
        return None

    def _cooldown(self, worker: Worker, error: AgentStopped) -> None:
        default = 3600.0 if isinstance(error, LimitReached) else 60.0
        delay = error.retry_after
        if delay is None or not math.isfinite(delay) or delay < 0:
            delay = default
        # Respect provider reset times; never shorten a supplied delay.
        with self._lock:
            worker.cooldown_until = self._clock() + max(1.0, delay)
            worker.reason = ("limited" if isinstance(error, LimitReached)
                             else "unavailable")

    def run(self, task: Task) -> Result:
        if not task.id or not task.capability:
            raise ValueError("Task ID and capability are required")
        with self._lock:
            if task.id in self._active or task.id in self._uncertain:
                raise NeedsReconciliation("Task is active or requires reconciliation")
            previous = self._completed.get(task.id)
            if previous:
                if previous[0] != task:
                    raise ValueError("Task ID already used for another task")
                return previous[1]
            self._active.add(task.id)
        attempted: list[str] = []
        current = task
        try:
            while (worker := self._reserve(current.capability, attempted)) is not None:
                attempted.append(worker.id)
                try:
                    output = worker.adapter.run(current)
                    if not isinstance(output, str) or not output.strip():
                        raise NeedsReconciliation("Agent returned no verified output")
                    result = Result(worker.id, output, tuple(attempted))
                    with self._lock:
                        self._completed[task.id] = (task, result)
                    return result
                except AgentStopped as exc:
                    self._cooldown(worker, exc)
                    if exc.checkpoint is not None:
                        current = Task(task.id, task.instruction,
                                       task.capability, exc.checkpoint)
                except Exception:
                    with self._lock:
                        self._uncertain.add(task.id)
                    raise NeedsReconciliation(
                        "Agent outcome unknown; verify before retrying"
                    ) from None
                finally:
                    with self._lock:
                        worker.busy = False
            raise NoAvailableAgent(tuple(attempted), current.checkpoint)
        finally:
            with self._lock:
                self._active.discard(task.id)

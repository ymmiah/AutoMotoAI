"""One studio task queue for Documents, Research, Spreadsheets, Visual and Developer.

A new task waits while another is running, then starts on its own. The queue is
persisted in SQLite (``tasks.db`` under this user's data folder), so leaving a studio
or restarting the server never silently drops queue state.
"""

from __future__ import annotations

from pathlib import Path
import secrets
import threading
from typing import Any

from mewlith import home
from mewlith.task_store import TaskStore

STUDIOS = frozenset({"documents", "research", "spreadsheets", "visual", "developer"})
_LOCK = threading.Lock()
_STORES: dict[str, TaskStore] = {}


def _db_path() -> Path:
    return home.home() / "tasks.db"


def _legacy_file() -> Path:
    return home.home() / "studio-queue.json"


def _store() -> TaskStore:
    path = _db_path()
    key = str(path)
    store = _STORES.get(key)
    if store is None:
        store = TaskStore(path)
        store.migrate_legacy_studio_queue(_legacy_file(), STUDIOS)
        _STORES[key] = store
    return store


def init(*, now: float | None = None) -> None:
    """Initialise the studio queue on server startup and mark stale running jobs interrupted."""
    with _LOCK:
        _store().recover_studio_queue(now=now)


def reset_for_tests() -> None:
    """Drop the cached store handle so the next read comes fresh from SQLite."""
    with _LOCK:
        _STORES.pop(str(_db_path()), None)


def _clean(title: str) -> str:
    text = " ".join(str(title or "").split())
    return (text or "Studio task")[:180]


def enqueue(studio: str, title: str) -> dict[str, Any]:
    if studio not in STUDIOS:
        raise ValueError("That studio is not in the queue.")
    with _LOCK:
        return _store().enqueue_studio_job(secrets.token_hex(8), studio, _clean(title))


def jobs() -> list[dict[str, Any]]:
    with _LOCK:
        return _store().list_studio_jobs()


def cancel(job_id: str) -> list[dict[str, Any]]:
    with _LOCK:
        return _store().cancel_studio_job(job_id)


def reorder(job_id: str, direction: str) -> list[dict[str, Any]]:
    if direction not in {"up", "down"}:
        raise ValueError("Reorder up or down.")
    with _LOCK:
        return _store().reorder_studio_job(job_id, direction)


def update(job_id: str, progress: str) -> dict[str, Any] | None:
    text = " ".join(str(progress or "").split())[:240]
    with _LOCK:
        return _store().update_studio_job(job_id, text)


def finish(job_id: str, *, ok: bool, progress: str = "") -> list[dict[str, Any]]:
    text = " ".join(str(progress or "").split())[:240]
    with _LOCK:
        return _store().finish_studio_job(job_id, ok=ok, progress=text)


def prune(*, max_jobs: int | None = None, retention_days: float | None = None, now: float | None = None) -> int:
    """Prune completed studio queue jobs according to retention limits."""
    with _LOCK:
        return _store().prune_studio_jobs(max_jobs=max_jobs, retention_days=retention_days, now=now)

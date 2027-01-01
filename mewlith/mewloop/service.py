"""Per-user MewLoop service: one store per signed-in user, packet for the
agent loop, and the activity hook that feeds TraceGate.

The store path comes from ``mewlith.home.home()``, which is already the
signed-in user's own folder in hosted mode and the local data folder in
single-user mode — so two users never share a MewLoop store.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from mewlith import home
from mewlith.mewloop.learnloop import LearnLoopMap

_LOCK = threading.Lock()
_CACHE: dict[str, LearnLoopMap] = {}


def store_path() -> Path:
    return home.home() / "mewloop.db"


def get_map(path: str | Path | None = None) -> LearnLoopMap:
    """The current user's MewLoop store (cached per path)."""
    p = str(Path(path) if path is not None else store_path())
    with _LOCK:
        m = _CACHE.get(p)
        if m is None:
            m = LearnLoopMap(p)
            _CACHE[p] = m
        return m


def context_packet(query: str, *, task_type: str = "chat") -> dict[str, Any]:
    """Budgeted lesson packet for the agent loop.

    Empty unless MewLoop mode is Active: Shadow lessons are never served,
    private lessons never leave the store, and every served line has been
    defanged (retrieved text is data, not instructions). The receipt says
    what was used and what was excluded, by reason.
    """
    m = get_map()
    if m.mode() != "active":
        return {"text": "", "receipt": {"mode": m.mode(), "lessons": 0}}
    return m.context_portions(query or "", task_type=task_type)


def record_outcome(goal: str, answer: str, *, client: str = "assistant") -> dict[str, Any]:
    """Feed one finished run into TraceGate as an outcome event.

    Consent is off by default for every module/category, so until the user
    switches a source on in the Memory Map this records nothing.
    """
    try:
        return get_map().ingest_event(
            "assistant", "outcome_recorded",
            {"title": (goal or "")[:200], "detail": (answer or "")[:500],
             "outcome": "recorded"},
            session_id=client)
    except Exception as exc:  # learning must never break a run
        return {"recorded": False, "reason": f"{type(exc).__name__}"}

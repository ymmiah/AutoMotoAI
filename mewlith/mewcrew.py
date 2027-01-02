"""MewCrew: bounded delegation from one agent run to a helper run.

The ``delegate`` tool hands a bounded sub-task (task text, an allowed-tools
subset, a step cap and a timeout) to a background task (``tasks.TaskManager``)
running its own ``loop.Agent``. The helper's result comes back as the tool
result.

Safety, deliberately unchanged by delegation:

* every tool call the helper makes goes through the same ``policy.decide``
  path inside its own loop - delegation never approves anything by itself;
* when the helper needs approval, the *parent run's* approver is asked (in the
  web UI that is the same approval card flow, via the parent task);
* delegation depth is at most 1: a helper run has no ``delegate`` tool and a
  second-level call is refused outright;
* the parent run's cancel also cancels the helper.
"""

from __future__ import annotations

import time
from typing import Any

MAX_DELEGATE_STEPS = 12
MAX_TIMEOUT_S = 300


def delegate(ctx: Any, task: str, tools: str = "", max_steps: int = 6, timeout_s: int = 120) -> str:
    """Run ``task`` in a helper agent and return its final answer as text."""
    from mewlith.tools import ToolFailed

    task = str(task or "").strip()
    if not task:
        raise ToolFailed("delegate needs a task")
    info = getattr(ctx, "delegate_ctx", None)
    if not info:
        raise ToolFailed("delegation is not available in this run")
    if int(info.get("depth", 0)) >= 1:
        raise ToolFailed("delegation depth is 1: a helper run cannot delegate further")
    parent_tools: dict[str, Any] = info["tools"]
    names = [n.strip() for n in str(tools or "").split(",") if n.strip()]
    unknown = [n for n in names if n not in parent_tools]
    if unknown:
        raise ToolFailed(f"unknown tool(s) for the helper: {', '.join(unknown)}")
    if names:
        subset = {n: parent_tools[n] for n in names if n != "delegate"}
    else:
        subset = {n: t for n, t in parent_tools.items() if n != "delegate"}
    if not subset:
        raise ToolFailed("the helper would have no tools - name at least one allowed tool")
    steps = max(1, min(int(max_steps or 6), MAX_DELEGATE_STEPS))
    timeout = max(5, min(int(timeout_s or 120), MAX_TIMEOUT_S))

    from mewlith.loop import Agent
    from mewlith.tasks import TaskManager

    helper = Agent(tools=subset, memory=info.get("memory"), skills=info.get("skills") or {},
                   transport=info.get("transport"), client="delegate",
                   workspace=info.get("workspace"), depth=int(info.get("depth", 0)) + 1)
    manager = TaskManager(agent_factory=lambda **_kw: helper, persist=False)
    sub = manager.start([{"role": "user", "content": task}], title=f"delegate: {task[:60]}",
                        source="delegate", keys=info.get("keys"), prefer=info.get("prefer"),
                        model=info.get("model"), max_steps=steps)
    approver = info.get("approver")
    parent_cancel = info.get("cancel")
    bridged: set[str] = set()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if parent_cancel is not None and parent_cancel.is_set():
            manager.cancel(sub.id)
            return "delegation cancelled: the parent run was cancelled"
        current = manager.get(sub.id)
        if current is None:
            return "delegation failed: helper task disappeared"
        if current.status in ("done", "error", "cancelled", "limited", "interrupted"):
            break
        pending = current.pending
        if pending and pending.get("id") not in bridged:
            bridged.add(pending["id"])
            yes = False
            if approver is not None:
                from mewlith import policy

                decision = policy.Decision(policy.ASK, pending.get("level", "risky"),
                                           pending.get("reason", "helper run approval"))
                try:
                    yes = bool(approver({"id": pending["id"], "name": pending.get("name", ""),
                                         "args": pending.get("args", {})}, decision))
                except Exception:
                    yes = False
            manager.approve(sub.id, pending["id"], yes)
        time.sleep(0.02)
    else:
        manager.cancel(sub.id)
        return f"delegation timed out after {timeout}s and the helper was stopped"
    result = current.result or {}
    text = str(result.get("text") or "(the helper returned no text)")
    status = current.status
    return (f"[helper run {status}]\n{text}" if status == "done"
            else f"[helper run {status}] {text}")

"""Learn a reusable skill from a finished task, with the person's review.

When a task ends well, the Tasks page offers *Save as skill*. This module turns the task's own
record (the request and the steps that succeeded) into a ``SKILL.md`` draft. Nothing is saved
here: the draft opens in the skill editor, the person edits or cancels it, and only *Save skill*
writes it (``PUT /api/skills/{name}``). Saved skills are listed on the Skills page, can be
deleted there, and the agent loads them by itself when a later request matches.

Deterministic, no model call: it works offline and costs nothing. Step labels are the masked,
plain-language ones the chat already shows. Secrets are redacted, and lines that look like
passwords, keys, card numbers or contact details are left out.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from automoto import automemory, redaction, skills

MAX_STEPS = 12
MIN_STEPS = 1
_STOP = {"a", "an", "the", "and", "or", "to", "for", "of", "in", "on", "with", "my", "me", "please", "can", "you",
         "could", "would", "i", "it", "this", "that", "make", "do", "some", "about", "from", "into", "is", "be"}
# Tools that only look around: they don't make a useful step on their own in a playbook.
_QUIET = {"load_skill", "list_skills", "remember", "recall", "phone_status"}


class DraftError(ValueError):
    """The task can't become a skill (not finished, or nothing reusable happened)."""


def _clean(text: str, limit: int) -> str:
    text = redaction.redact(re.sub(r"\s+", " ", str(text or "")).strip())
    if automemory.SECRETISH.search(text):
        return ""
    return text[:limit]


def slug(title: str, taken: set[str] | None = None) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if w not in _STOP][:5]
    base = "-".join(words)[:50].strip("-") or "my-task"
    if not base[0].isalnum():
        base = "task-" + base
    name, n = base, 2
    while taken and name in taken:
        name = f"{base}-{n}"[:60]
        n += 1
    assert skills.NAME_RE.match(name)
    return name


def steps(events: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """Plain-language steps whose tool call succeeded, in order, plus the tools they used."""
    calls: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for ev in events:
        if ev.get("type") == "tool_call" and ev.get("id"):
            calls[ev["id"]] = ev
            order.append(ev["id"])
        elif ev.get("type") == "tool_result" and ev.get("id") in calls:
            calls[ev["id"]]["_ok"] = bool(ev.get("ok"))
    out: list[str] = []
    tools: list[str] = []
    for cid in order:
        ev = calls[cid]
        name = str(ev.get("name") or "")
        if not ev.get("_ok") or name in _QUIET:
            continue
        label = _clean(ev.get("label") or name.replace("_", " "), 160)
        if not label:
            continue
        line = f"{label} (`{name}`)"
        if not out or out[-1] != line:
            out.append(line)
        if name not in tools:
            tools.append(name)
    return out[:MAX_STEPS], tools


def draft(task: Any, *, taken: set[str] | None = None) -> dict[str, str]:
    """A ``{name, description, body}`` skill draft from a finished task."""
    if getattr(task, "status", "") != "done":
        raise DraftError("Only a task that finished can become a skill.")
    lines, tools = steps(list(getattr(task, "events", []) or []))
    if len(lines) < MIN_STEPS:
        raise DraftError("This task didn't use any tools, so there are no steps to reuse.")
    request = _clean(getattr(task, "title", ""), 120) or "a task like this one"
    taken = set(skills.discover()) if taken is None else taken
    name = slug(request, taken)
    description = f"Do a task like: {request}"[:200]
    numbered = "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1))
    body = (
        f"---\nname: {name}\ndescription: {description}\ntools: {', '.join(tools)}\nstatus: untested\n"
        f"learned: from a finished task on {date.today().isoformat()}\n---\n"
        f"# {request}\n\n"
        "Learned from a task you approved. Edit the steps so they fit next time, then save.\n\n"
        f"When the person asks for something like \"{request}\", follow these steps:\n\n{numbered}\n\n"
        "Check the result before you finish, and ask before any risky step, as usual.\n"
    )
    return {"name": name, "description": description, "body": body}

"""MewTrim: deterministic context compaction for the agent loop.

Before each loop turn the history is measured. When it is over budget, the
oldest complete turns are replaced by one deterministic summary block (built
from the turns themselves - no model call) and the summary is journaled, with a
receipt saying how many turns were trimmed and how many characters were saved.

Never trimmed: the system prompt, and the current turn (everything from the
last user message on). The budget is configurable with
``MEWLITH_TRIM_BUDGET_CHARS`` (default 48000 characters, roughly 12000 tokens);
0 or negative turns MewTrim off.
"""

from __future__ import annotations

from typing import Any, Callable

from mewlith import config

DEFAULT_BUDGET_CHARS = 48_000
_SNIPPET = 140


def budget_chars() -> int:
    try:
        return int(config.env("MEWLITH_TRIM_BUDGET_CHARS", str(DEFAULT_BUDGET_CHARS)) or DEFAULT_BUDGET_CHARS)
    except ValueError:
        return DEFAULT_BUDGET_CHARS


def size_of(messages: list[dict[str, Any]]) -> int:
    """Total characters of message content (the loop's own size estimate)."""
    total = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            total += len(c)
        elif c is not None:
            total += len(str(c))
        for call in m.get("tool_calls") or []:
            total += len(str(call))
    return total


def _snippet(text: Any) -> str:
    t = " ".join(str(text or "").split())
    return t[:_SNIPPET] + ("…" if len(t) > _SNIPPET else "")


def summarise_turn(turn: list[dict[str, Any]]) -> str:
    """One deterministic line-set describing a trimmed turn."""
    lines: list[str] = []
    tools: list[str] = []
    last_text = ""
    for m in turn:
        role = m.get("role")
        if role == "user":
            lines.append(f"- asked: {_snippet(m.get('content'))}")
        elif role == "assistant":
            for call in m.get("tool_calls") or []:
                if call.get("name"):
                    tools.append(str(call["name"]))
            if isinstance(m.get("content"), str) and m["content"].strip():
                last_text = m["content"]
        elif role == "tool" and m.get("name"):
            tools.append(str(m["name"]))
    if tools:
        lines.append(f"- tools used: {', '.join(dict.fromkeys(tools))}")
    if last_text:
        lines.append(f"- replied: {_snippet(last_text)}")
    return "\n".join(lines) or "- (no readable content)"


def _turns(messages: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split a message run into turns, each starting at a user message."""
    turns: list[list[dict[str, Any]]] = []
    for m in messages:
        if m.get("role") == "user" or not turns:
            turns.append([m])
        else:
            turns[-1].append(m)
    return turns


def maybe_trim(history: list[dict[str, Any]], budget: int | None = None,
               journal: Callable[[str], None] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Trim ``history`` to ``budget`` characters if needed.

    Returns ``(history, receipt)``; receipt is None when nothing was trimmed
    (under budget, or nothing trimmable). The receipt counts are exact:
    ``turns_trimmed`` and ``chars_saved`` describe this call only.
    """
    budget = budget_chars() if budget is None else budget
    if budget <= 0:
        return history, None
    before = size_of(history)
    if before <= budget:
        return history, None
    # Split off the protected parts: the system prompt and the current turn.
    head = 1 if history and history[0].get("role") == "system" else 0
    last_user = max((i for i, m in enumerate(history) if m.get("role") == "user"), default=-1)
    if last_user <= head:
        return history, None  # only the current turn (plus system): nothing trimmable
    middle = _turns(history[head:last_user])
    keep_from = 0  # how many of the oldest middle turns to drop
    trimmed: list[list[dict[str, Any]]] = []
    size = before
    while keep_from < len(middle) and size > budget:
        turn = middle[keep_from]
        keep_from += 1
        trimmed.append(turn)
        size -= size_of(turn)
    if not trimmed:
        return history, None
    summary = ("[MewTrim: earlier conversation was compacted to save context. "
               "Deterministic summary of the trimmed turns:]\n"
               + "\n".join(summarise_turn(t) for t in trimmed))
    rest = [m for turn in middle[keep_from:] for m in turn] + history[last_user:]
    out = history[:head] + [{"role": "user", "content": summary}] + rest
    after = size_of(out)
    receipt = {"turns_trimmed": len(trimmed), "chars_before": before, "chars_after": after,
               "chars_saved": before - after}
    if journal is not None:
        try:
            journal(f"MewTrim compacted {receipt['turns_trimmed']} turn(s), "
                    f"saved {receipt['chars_saved']} chars ({before} -> {after})")
        except Exception:
            pass
    return out, receipt

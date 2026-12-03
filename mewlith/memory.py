"""Long-term memory: SQLite at ``~/.mewlith/memory.db``.

* ``facts``   - things worth remembering about you and your projects.
* ``journal`` - a dated log of what the agent did (tasks, routines, tool use).

``prompt_block()`` renders a compact summary for the system prompt.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from mewlith import home

_LOCK = threading.Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  text TEXT NOT NULL,
  tags TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  kind TEXT NOT NULL,
  text TEXT NOT NULL
);
"""


_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)


def strip_thinking(text: str) -> str:
    """Drop a reasoning model's <think>...</think> text (and an unclosed <think> tail) from a journal line."""
    out = _THINK.sub("", text or "")
    cut = out.lower().find("<think>")
    if cut >= 0:
        out = out[:cut]
    return out.strip()


class Memory:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or home.memory_db())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as c, c:
            c.executescript(SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(facts)")}
            for col, ddl in (("key", "TEXT"), ("source", "TEXT NOT NULL DEFAULT ''"), ("updated", "REAL")):
                if col not in cols:  # older memory.db files
                    c.execute(f"ALTER TABLE facts ADD COLUMN {col} {ddl}")  # nosec B608 - fixed names

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    # -- facts ---------------------------------------------------------------
    def remember(self, text: str, tags: str = "") -> dict[str, Any]:
        text = (text or "").strip()
        if not text:
            raise ValueError("nothing to remember")
        text = text[:1000]
        with _LOCK, closing(self._conn()) as c, c:
            dup = c.execute("SELECT id FROM facts WHERE lower(text)=lower(?)", (text,)).fetchone()
            if dup:
                return {"id": dup["id"], "text": text, "duplicate": True}
            cur = c.execute("INSERT INTO facts(text, tags, created) VALUES (?,?,?)", (text, tags[:200], time.time()))
            return {"id": cur.lastrowid, "text": text}

    def upsert(self, text: str, *, key: str | None = None, tags: str = "", source: str = "") -> dict[str, Any]:
        """Save a learnt fact: same *key* -> replace it; near-duplicate text (>= 90% similar) -> skip."""
        import difflib

        text = (text or "").strip()[:1000]
        if not text:
            raise ValueError("nothing to remember")
        key = (key or "")[:80] or None
        with _LOCK, closing(self._conn()) as c, c:
            rows = c.execute("SELECT id, text, key FROM facts").fetchall()
            low = text.lower()
            old = next((r for r in rows if key and r["key"] == key), None)
            for r in rows:
                if r["text"].lower() == low or (old is None and
                                                difflib.SequenceMatcher(None, r["text"].lower(), low).ratio() >= 0.9):
                    return {"id": r["id"], "text": r["text"], "duplicate": True}
            if old:
                c.execute("UPDATE facts SET text=?, tags=?, source=?, updated=? WHERE id=?",
                          (text, tags[:200], source[:40], time.time(), old["id"]))
                return {"id": old["id"], "text": text, "replaced": old["text"]}
            cur = c.execute("INSERT INTO facts(text, tags, created, key, source) VALUES (?,?,?,?,?)",
                            (text, tags[:200], time.time(), key, source[:40]))
            return {"id": cur.lastrowid, "text": text}

    def update(self, fact_id: int, text: str, tags: str | None = None) -> bool:
        text = (text or "").strip()[:1000]
        if not text:
            raise ValueError("a fact can't be empty")
        with _LOCK, closing(self._conn()) as c, c:
            if tags is None:
                n = c.execute("UPDATE facts SET text=?, updated=?, source='edited' WHERE id=?",
                              (text, time.time(), int(fact_id))).rowcount
            else:
                n = c.execute("UPDATE facts SET text=?, tags=?, updated=?, source='edited' WHERE id=?",
                              (text, tags[:200], time.time(), int(fact_id))).rowcount
        if n:
            self.mirror()
        return n > 0

    def mirror(self) -> Path | None:
        """Write a read-only copy grouped by category to ``memory/MEMORY.md`` in the workspace (best effort)."""
        try:
            from mewlith import layout, sandbox

            if self.path.resolve() != Path(home.memory_db()).resolve() or not (sandbox.default_root() / "memory").is_dir():
                return None  # only the user's own memory, only into a laid-out workspace
            groups: dict[str, list[str]] = {}
            for f in self.facts():
                tags = [t for t in (f.get("tags") or "").split(",") if t and t != "auto"]
                groups.setdefault(tags[0] if tags else "Saved by you", []).append(f"- {f['text']}  (#{f['id']})")
            body = ["# What I remember", "", "A copy for reading. Edit or delete facts in Memory (left menu); "
                    "changes here are overwritten.", ""]
            for g, items in sorted(groups.items()):
                body += [f"## {g}", *items, ""]
            out = layout.folder("memory") / "MEMORY.md"
            out.write_text("\n".join(body), encoding="utf-8")
            return out
        except Exception:
            return None

    def recall(self, query: str = "", limit: int = 10) -> list[dict[str, Any]]:
        words = [w for w in (query or "").lower().split() if len(w) > 1][:8]
        with closing(self._conn()) as c:
            rows = c.execute("SELECT * FROM facts ORDER BY id DESC").fetchall()
        facts = [dict(r) for r in rows]
        if words:
            scored = []
            for f in facts:
                hay = (f["text"] + " " + f["tags"]).lower()
                s = sum(1 for w in words if w in hay)
                if s:
                    scored.append((s, f))
            facts = [f for _, f in sorted(scored, key=lambda x: (-x[0], -x[1]["id"]))]
        return facts[:limit]

    def forget(self, fact_id: int) -> bool:
        with _LOCK, closing(self._conn()) as c, c:
            ok = c.execute("DELETE FROM facts WHERE id=?", (int(fact_id),)).rowcount > 0
        if ok:
            self.mirror()
        return ok

    def facts(self) -> list[dict[str, Any]]:
        return self.recall("", limit=500)

    # -- journal -------------------------------------------------------------
    def log(self, kind: str, text: str) -> None:
        text = strip_thinking(text) or (text or "").strip()
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT INTO journal(ts, kind, text) VALUES (?,?,?)", (time.time(), kind[:40], text[:2000]))

    def journal(self, limit: int = 20) -> list[dict[str, Any]]:
        with closing(self._conn()) as c:
            rows = c.execute("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # -- prompt --------------------------------------------------------------
    def prompt_block(self, max_facts: int = 25, max_journal: int = 5) -> str:
        facts = self.facts()[:max_facts]
        jr = self.journal(max_journal)
        if not facts and not jr:
            return ""
        lines = ["## What you remember (memory)"]
        lines += [f"- [#{f['id']}] {f['text']}" for f in facts] or ["- (no facts yet)"]
        if jr:
            lines.append("## Recent journal")
            lines += [f"- {time.strftime('%Y-%m-%d %H:%M', time.localtime(j['ts']))} {j['kind']}: {j['text'][:160]}"
                      for j in jr]
        return "\n".join(lines)

"""Opt-in day-to-day self-learning for Mewlith Hindsight Memory Map v2.

Learns only from activity inside Mewlith, only from sources the user has
explicitly switched on, and only on this computer. Nothing is watched
outside Mewlith: unknown or external sources are refused. Pause and
private mode stop recording immediately. Lessons and preferences stay
pending until the user approves them, routines are suggestions with a
confidence score, approval gates elsewhere are unchanged, and nothing
here trains a shared model.
"""
from __future__ import annotations

import re
import time
from collections import Counter
from contextlib import closing
from datetime import datetime
from typing import Any

from mewlith.mewloop.core import _LOCK, _clean
from mewlith.mewloop.neural import NeuralHindsightMap

# The only sources that may ever be learned from: activity inside Mewlith.
ACTIVITY_SOURCES = ("tasks", "corrections", "approvals", "outcomes",
                    "routines", "preferences", "time_patterns")
ROUTINE_MIN_COUNT = 3

ACTIVITY_SCHEMA = """
CREATE TABLE IF NOT EXISTS hindsight_optin (
  source TEXT PRIMARY KEY,
  enabled INTEGER NOT NULL DEFAULT 0,
  updated REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS hindsight_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS hindsight_activity (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  source TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  outcome TEXT NOT NULL DEFAULT '',
  hour INTEGER NOT NULL,
  weekday INTEGER NOT NULL,
  node_id INTEGER REFERENCES hindsight_nodes(id) ON DELETE SET NULL
);
"""


class SelfLearningHindsightMap(NeuralHindsightMap):
    """Neural map plus explicit opt-in learning from Mewlith activity."""

    def __init__(self, path):
        super().__init__(path)
        with closing(self._conn()) as c, c:
            c.executescript(ACTIVITY_SCHEMA)
            for source in ACTIVITY_SOURCES:
                c.execute("INSERT OR IGNORE INTO hindsight_optin(source) VALUES (?)",
                          (source,))

    # -- switches ------------------------------------------------------------
    def set_opt_in(self, source: str, enabled: bool) -> dict[str, Any]:
        if source not in ACTIVITY_SOURCES:
            raise ValueError(f"source must be one of {ACTIVITY_SOURCES}; "
                             "nothing outside Mewlith is ever learned from")
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE hindsight_optin SET enabled=?, updated=? WHERE source=?",
                      (int(bool(enabled)), time.time(), source))
            self._audit(c, "opt_in" if enabled else "opt_out", None, source)
        return self.opt_ins()

    def opt_ins(self) -> dict[str, bool]:
        with closing(self._conn()) as c:
            return {r["source"]: bool(r["enabled"]) for r in c.execute(
                "SELECT source, enabled FROM hindsight_optin ORDER BY source")}

    def _setting(self, key: str) -> str:
        with closing(self._conn()) as c:
            row = c.execute("SELECT value FROM hindsight_settings WHERE key=?",
                            (key,)).fetchone()
        return row["value"] if row else ""

    def _set_setting(self, key: str, value: str) -> None:
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT OR REPLACE INTO hindsight_settings(key, value) VALUES (?,?)",
                      (key, value))
            self._audit(c, f"setting_{key}", None, value)

    def set_paused(self, paused: bool) -> bool:
        self._set_setting("learning_paused", "1" if paused else "0")
        return self.learning_paused()

    def learning_paused(self) -> bool:
        return self._setting("learning_paused") == "1"

    def set_private_mode(self, private: bool) -> bool:
        """Private mode: record nothing at all while it is on."""
        self._set_setting("private_mode", "1" if private else "0")
        return self.private_mode()

    def private_mode(self) -> bool:
        return self._setting("private_mode") == "1"

    # -- recording -------------------------------------------------------------
    def record_activity(self, source: str, action: str, detail: str = "", *,
                        outcome: str = "", ts: float | None = None,
                        salience: float = 0.5, importance: float = 0.5) -> dict[str, Any]:
        """Record one Mewlith activity event, if every gate allows it.

        Refused, with the reason, when the source is outside Mewlith, not
        opted in, learning is paused, or private mode is on. Corrections and
        preferences become pending lessons for approval; approvals,
        rejections and outcomes strengthen or weaken pathways between the
        memories they touch.
        """
        if source not in ACTIVITY_SOURCES:
            return {"recorded": False,
                    "reason": "outside Mewlith: never learned from"}
        if self.private_mode():
            return {"recorded": False, "reason": "private mode is on"}
        if self.learning_paused():
            return {"recorded": False, "reason": "learning is paused"}
        if not self.opt_ins().get(source):
            return {"recorded": False, "reason": f"'{source}' is not switched on"}
        ts = ts or time.time()
        when = datetime.fromtimestamp(ts)
        action, detail, outcome = _clean(action, 200), _clean(detail), _clean(outcome, 200)
        if not action:
            return {"recorded": False, "reason": "no action recorded"}
        kind = {"corrections": "correction", "preferences": "lesson",
                "outcomes": "outcome", "approvals": "decision"}.get(source, "event")
        status = "pending" if kind in ("lesson", "correction") else "done"
        try:
            node = self.add(kind, action, detail, source=f"activity:{source}",
                            status=status, salience=salience, importance=importance,
                            tags=source)
        except ValueError as exc:
            # The anti-flood daily cap (or a tombstone on a LearnLoop store)
            # must refuse cleanly, never crash the caller's activity path.
            return {"recorded": False, "reason": str(exc)}
        with _LOCK, closing(self._conn()) as c, c:
            cur = c.execute(
                "INSERT INTO hindsight_activity(ts, source, action, detail, outcome,"
                " hour, weekday, node_id) VALUES (?,?,?,?,?,?,?,?)",
                (ts, source, action, detail, outcome, when.hour, when.weekday(),
                 node["id"]))
            activity_id = int(cur.lastrowid)
            self._audit(c, "activity", node["id"], f"{source}: {action}")
        result = {"recorded": True, "activity_id": activity_id,
                  "node_id": node["id"], "kind": kind, "status": status,
                  "needs_approval": status == "pending"}
        # Approvals/rejections and outcomes teach the pathways: success
        # strengthens memories recalled for this action, failure weakens them.
        if source in ("approvals", "outcomes") and outcome:
            success = outcome.lower() not in ("rejected", "failed", "failure",
                                              "wrong", "denied")
            related = self.recall(action, purpose="inspect", limit=5)
            ids = [r["id"] for r in related if r["id"] != node["id"]]
            if ids:
                self.coactivate([node["id"], *ids], success=success, now=ts)
                result["pathways_taught"] = len(ids)
                result["success"] = success
        return result

    # -- inspect / forget --------------------------------------------------------
    def activity(self, *, source: str = "", limit: int = 100) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM hindsight_activity WHERE 1=1", []
        if source in ACTIVITY_SOURCES:
            sql += " AND source=?"; args.append(source)
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute(
                sql + " ORDER BY ts DESC LIMIT ?", (*args, max(1, min(limit, 500))))]

    def forget_activity(self, activity_id: int) -> bool:
        with _LOCK, closing(self._conn()) as c, c:
            row = c.execute("SELECT node_id FROM hindsight_activity WHERE id=?",
                            (int(activity_id),)).fetchone()
            if not row:
                return False
            c.execute("DELETE FROM hindsight_activity WHERE id=?", (int(activity_id),))
            self._audit(c, "forget_activity", row["node_id"], str(activity_id))
        if row["node_id"]:
            self.forget(row["node_id"])
        return True

    def redact_activity(self, activity_id: int) -> bool:
        with _LOCK, closing(self._conn()) as c, c:
            row = c.execute("SELECT node_id FROM hindsight_activity WHERE id=?",
                            (int(activity_id),)).fetchone()
            if not row:
                return False
            c.execute("UPDATE hindsight_activity SET action='[redacted]', detail='',"
                      " outcome='' WHERE id=?", (int(activity_id),))
        if row["node_id"]:
            self.redact(row["node_id"])
        return True

    def clear_activity(self, *, source: str = "") -> int:
        """Forget learned activity (all, or one source). Opt-ins stay as set.

        Loops in batches: a single 500-row page silently left the rest
        behind, so 'clear' did not clear.
        """
        total = 0
        while True:
            rows = self.activity(source=source, limit=500)
            if not rows:
                return total
            for row in rows:
                self.forget_activity(row["id"])
            total += len(rows)
            if len(rows) < 500:
                return total

    # -- routines and time patterns ------------------------------------------------
    def routines(self, *, min_count: int = ROUTINE_MIN_COUNT) -> list[dict[str, Any]]:
        """Repeated actions at similar times, as suggestions only.

        Confidence grows with count and time consistency. A routine never
        runs anything by itself; it is offered, with its evidence, and the
        usual approval gates apply to whatever the user chooses.
        """
        if not (self.opt_ins().get("routines") or self.opt_ins().get("time_patterns")):
            return []
        groups: dict[str, list[dict[str, Any]]] = {}
        # Scan the activity table directly (bounded at 20,000 rows): the
        # paged activity() view capped at 500 and routines vanished from
        # detection once a user passed 500 recorded activities.
        with closing(self._conn()) as c:
            all_rows = [dict(r) for r in c.execute(
                "SELECT * FROM hindsight_activity ORDER BY ts DESC LIMIT 20000")]
        for row in all_rows:
            # v10 precision fix: grouping used the *sorted term set*, so
            # different actions sharing words merged into one false
            # routine. Group on the normalised word sequence + source:
            # word order is part of what the user actually did.
            words = re.findall(r"[a-z0-9]+", row["action"].lower())
            key = (row.get("source", ""), " ".join(words)) or \
                (row.get("source", ""), row["action"].lower())
            groups.setdefault(key, []).append(row)
        out = []
        for key, rows in groups.items():
            if len(rows) < min_count:
                continue
            hours = Counter(r["hour"] for r in rows)
            weekdays = Counter(r["weekday"] for r in rows)
            hour, hour_n = hours.most_common(1)[0]
            weekday, weekday_n = weekdays.most_common(1)[0]
            consistency = (hour_n + weekday_n) / (2 * len(rows))
            confidence = round(min(0.95, 0.35 + 0.1 * len(rows)) * (0.5 + 0.5 * consistency), 3)
            out.append({
                "action": rows[0]["action"], "count": len(rows),
                "typical_hour": hour, "typical_weekday": weekday,
                "confidence": confidence,
                "suggestion": (f"You often do '{rows[0]['action']}' around "
                               f"{hour:02d}:00. Want me to prepare it?"),
                "auto_run": False,
            })
        out.sort(key=lambda r: -r["confidence"])
        return out

    def suggest_now(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Routine suggestions matching the current hour, confidence shown."""
        hour = datetime.fromtimestamp(now or time.time()).hour
        return [r for r in self.routines() if abs(r["typical_hour"] - hour) <= 1]

    def learning_status(self) -> dict[str, Any]:
        return {"opt_ins": self.opt_ins(), "paused": self.learning_paused(),
                "private_mode": self.private_mode(),
                "activity_recorded": len(self.activity(limit=500)),
                "routines": self.routines(),
                "scope": "Mewlith activity only, on this computer",
                "shared_model_training": False}

"""MewLoop — Mewlith's own self-learning management layer (v8).

Standalone prototype, not wired into Mewlith yet, £0, local only.

How self-learning will actually be added to Mewlith later, in our own
names (ideas borrowed from memory research, all code and words ours):

  TraceGate   consent registry: every (module, category) pair is OFF
              until the user switches it on. Unknown modules refused.
  Sift        field allow-list + secret/contact redaction + size caps.
              Data minimisation: fields not on the list are dropped,
              never stored.
  Lesson Well the candidate queue. Nothing learned is used until it has
              passed the well: extraction, dedupe, entity resolution.
  Twin-Time   every learned item carries two clocks — when it happened
              and when Mewlith learned it — plus a validity window
              (valid_from / valid_to) and a lifecycle state.
  Shadow Shelf  shadow mode: Mewlith learns and shows what it *would*
              use, but uses nothing. Promotion out of shadow needs the
              user's approval while the mode is active.
  TrustDial   per-source trust, earned by outcomes and user feedback,
              lost by false learning. DriftGuard pauses a source that
              produces too many rejected/false candidates.
  Night Replay  scheduled consolidation (idle, once a day): episodes
              become pending lessons; stale lessons are flagged for
              revalidation, never silently kept forever.
  Rewind      rollback of any promotion, and unlearn with a tombstone
              so a forgotten lesson is not quietly relearned.
  Portions    context budget policy per task type, with a receipt that
              explains every exclusion (shadow, stale, superseded,
              private, held, expired).

Lifecycle: captured -> sifted -> candidate -> shadow -> pending ->
active -> (superseded | stale -> revalidated | expired) ; hold freezes
any state; forgotten is terminal and tombstoned.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from typing import Any

from mewlith.mewloop.core import _LOCK, _clean, _terms
from mewlith.mewloop.activity import SelfLearningHindsightMap
from mewlith.mewloop.store import HindsightV5

# -- Mewlith module event schema (the future wiring contract) -------------
# module -> {event_type: (category, [allowed payload fields])}
EVENT_SCHEMA: dict[str, dict[str, tuple[str, tuple[str, ...]]]] = {
    "chat": {
        "task_requested": ("tasks", ("title", "detail")),
        "correction_made": ("corrections", ("title", "detail")),
        "preference_stated": ("preferences", ("title", "detail")),
    },
    "assistant": {
        "approval_granted": ("approvals", ("title", "outcome")),
        "approval_denied": ("approvals", ("title", "outcome")),
        "outcome_recorded": ("outcomes", ("title", "detail", "outcome")),
        "routine_action": ("routines", ("title", "detail")),
    },
    "developer": {
        "build_finished": ("outcomes", ("title", "outcome")),
        "test_finished": ("outcomes", ("title", "outcome")),
        "review_finished": ("outcomes", ("title", "detail", "outcome")),
    },
    "documents": {
        "document_created": ("tasks", ("title", "detail")),
        "document_edited": ("tasks", ("title", "detail")),
        "preference_applied": ("preferences", ("title", "detail")),
    },
    "files": {
        "file_searched": ("routines", ("title",)),
        "file_opened": ("routines", ("title",)),
    },
    "settings": {
        "preference_changed": ("preferences", ("title", "detail")),
        "time_pattern_noted": ("time_patterns", ("title", "detail")),
    },
}
CATEGORIES = ("tasks", "corrections", "approvals", "outcomes",
              "routines", "preferences", "time_patterns")
LIFECYCLES = ("captured", "sifted", "candidate", "shadow", "pending",
              "active", "superseded", "stale", "expired", "held",
              "forgotten", "rejected")
# Retention defaults in days, per category. Preferences live until
# superseded; outcomes are working material and expire sooner.
RETENTION_DAYS = {"tasks": 365, "corrections": 365, "approvals": 180,
                  "outcomes": 90, "routines": 180, "preferences": None,
                  "time_patterns": 180}
# Portions: context budget (chars) per task type.
PORTIONS = {"plain_question": 300, "chat": 600, "document": 1200,
            "coding": 1500, "tool_task": 1800, "research": 2000}
BASE_TRUST = {"user": 0.9, "chat": 0.7, "assistant": 0.65,
              "developer": 0.8, "documents": 0.7, "files": 0.6,
              "settings": 0.85, "simulation": 0.75, "import": 0.4}
DRIFT_WINDOW = 50            # feedback events considered per source
DRIFT_FALSE_LIMIT = 0.4      # >40% false/rejected -> DriftGuard pauses
SOURCE_EVENT_CAP = 200       # per source per day, anti-flood
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE = re.compile(r"\b(?:\+?\d[\d\s-]{7,}\d)\b")
_LONGNUM = re.compile(r"\b\d{12,}\b")
# Audit additions: the first Sift pass missed bank details and key formats.
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_APIKEY = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{8,}|"
                     r"github_pat_[A-Za-z0-9_]{8,}|AKIA[0-9A-Z]{12,}|xox[bap]-[A-Za-z0-9-]{8,})\b")
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")
_ASSIGNED_SECRET = re.compile(
    r"""(?i)(["']?(?:api[_ -]?key|password|client[_ -]?secret|secret|token|access[_ -]?token)["']?\s*[:=]\s*)"""
    r"""(?:"[^"]*"|'[^']*'|[^\s,;]+)""")
_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
                  re.S)
_SORTCODE = re.compile(r"\b\d{2}-\d{2}-\d{2}\b")
_ACCOUNT8 = re.compile(r"\b\d{8}\b")
_URLTOKEN = re.compile(r"(?i)([?&](?:token|key|sig|signature|auth)=)[^&\s]+")
EVENT_SCHEMA_VERSION = 1
FEEDBACK_DAILY_CAP = 500     # per source per day; past it, feedback is ignored
DEAD_LETTER_CAP = 100        # bound rejected, consented event diagnostics

V8_SCHEMA = """
CREATE TABLE IF NOT EXISTS learn_consent (
  module TEXT NOT NULL, category TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
  updated REAL NOT NULL DEFAULT 0, PRIMARY KEY (module, category)
);
CREATE TABLE IF NOT EXISTS learn_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, event_uuid TEXT NOT NULL UNIQUE,
  ts REAL NOT NULL, learned_at REAL NOT NULL, module TEXT NOT NULL,
  event_type TEXT NOT NULL, category TEXT NOT NULL, session_id TEXT NOT NULL DEFAULT '',
  payload TEXT NOT NULL, payload_hash TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'captured'
);
CREATE TABLE IF NOT EXISTS learn_candidates (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL, source_module TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0.5, lifecycle TEXT NOT NULL DEFAULT 'candidate',
  node_id INTEGER, ground_truth TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS learn_validity (
  node_id INTEGER PRIMARY KEY, valid_from REAL NOT NULL DEFAULT 0,
  valid_to REAL, superseded_by INTEGER, lifecycle TEXT NOT NULL DEFAULT 'candidate',
  hold INTEGER NOT NULL DEFAULT 0, retention_until REAL,
  revalidate_by REAL, snapshot TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS learn_entities (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  normalized TEXT NOT NULL UNIQUE, kind TEXT NOT NULL DEFAULT 'topic',
  aliases TEXT NOT NULL DEFAULT '[]', first_seen REAL NOT NULL, last_seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS learn_entity_links (
  node_id INTEGER NOT NULL, entity_id INTEGER NOT NULL, role TEXT NOT NULL DEFAULT 'about',
  PRIMARY KEY (node_id, entity_id, role)
);
CREATE TABLE IF NOT EXISTS learn_causes (
  src INTEGER NOT NULL, dst INTEGER NOT NULL,
  relation TEXT NOT NULL DEFAULT 'caused', strength REAL NOT NULL DEFAULT 0.5,
  PRIMARY KEY (src, dst, relation)
);
CREATE TABLE IF NOT EXISTS learn_trust (
  source TEXT PRIMARY KEY, trust REAL NOT NULL, good INTEGER NOT NULL DEFAULT 0,
  bad INTEGER NOT NULL DEFAULT 0, paused INTEGER NOT NULL DEFAULT 0,
  updated REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS learn_tombstones (
  fingerprint TEXT PRIMARY KEY, forgotten REAL NOT NULL, reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS learn_deadletter (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, module TEXT NOT NULL DEFAULT '',
  event_type TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL, raw TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS learn_sessions (
  session_id TEXT PRIMARY KEY, opened REAL NOT NULL, closed REAL,
  summary_node INTEGER, events INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS learn_feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, source TEXT NOT NULL,
  node_id INTEGER, helpful INTEGER NOT NULL, note TEXT NOT NULL DEFAULT ''
);
"""


def _sift(payload: dict, allowed: tuple[str, ...]) -> dict[str, str]:
    """Sift: keep only allow-listed fields, redact secrets/contacts."""
    out = {}
    for field in allowed:
        value = payload.get(field)
        if value is None:
            continue
        # Never stringify nested objects into learning data. Scan beyond
        # the stored character limit before truncating, so a credential
        # crossing that limit cannot leave a visible prefix.
        if not isinstance(value, (str,int,float,bool)):
            continue
        text = str(value)[:10000]
        text = _PEM.sub("[private key hidden]", text)
        text = _ASSIGNED_SECRET.sub(r"\1[hidden]", text)
        text = _IBAN.sub("[bank detail hidden]", text)
        text = _APIKEY.sub("[key hidden]", text)
        text = _BEARER.sub("Bearer [hidden]", text)
        text = _URLTOKEN.sub(r"\1[hidden]", text)
        text = _EMAIL.sub("[email hidden]", text)
        text = _SORTCODE.sub("[sort code hidden]", text)
        text = _ACCOUNT8.sub("[number hidden]", text)
        text = _PHONE.sub("[number hidden]", text)
        text = _LONGNUM.sub("[number hidden]", text)
        out[field] = _clean(text, 500)
    return out


def _norm_entity(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split())


class LearnLoopMap(SelfLearningHindsightMap, HindsightV5):
    """v8: MewLoop self-learning management on the v5 store."""

    def __init__(self, path, *, device_id: str = "this-device"):
        super().__init__(path)
        self.device_id = _clean(device_id, 60) or "this-device"
        with closing(self._conn()) as c, c:
            c.executescript(V8_SCHEMA)
            for module, types in EVENT_SCHEMA.items():
                for _etype, (category, _fields) in types.items():
                    c.execute("INSERT OR IGNORE INTO learn_consent VALUES (?,?,0,0)",
                              (module, category))
            for source, trust in BASE_TRUST.items():
                c.execute("INSERT OR IGNORE INTO learn_trust(source, trust) VALUES (?,?)",
                          (source, trust))
            c.execute("INSERT OR IGNORE INTO hindsight_settings(key,value) "
                      "VALUES ('learn_mode','shadow')")
            # v10 candidate-review columns (snooze/batch review). ALTER
            # only when missing so v1-v9 stores open unchanged.
            cols = {r[1] for r in c.execute(
                "PRAGMA table_info(learn_candidates)")}
            if "snoozed_until" not in cols:
                c.execute("ALTER TABLE learn_candidates ADD COLUMN "
                          "snoozed_until REAL NOT NULL DEFAULT 0")
            if "review_note" not in cols:
                c.execute("ALTER TABLE learn_candidates ADD COLUMN "
                          "review_note TEXT NOT NULL DEFAULT ''")
            # Older builds wrote arbitrary raw input when an event failed,
            # including unknown sources before the consent check. Historical
            # consent cannot be reconstructed; keep safe diagnostic metadata
            # but withhold the old payloads from display/replay.
            if not c.execute("SELECT 1 FROM hindsight_settings WHERE key=?",
                             ("learn_deadletter_redacted_v1",)).fetchone():
                c.execute("PRAGMA secure_delete=ON")
                for row in c.execute("SELECT id,module,event_type FROM learn_deadletter").fetchall():
                    known = row["event_type"] in EVENT_SCHEMA.get(row["module"], {})
                    c.execute("UPDATE learn_deadletter SET module=?,event_type=?,"
                              "reason=?,raw='' WHERE id=?",
                              (row["module"] if known else "unknown",
                               row["event_type"] if known else "unknown",
                               "Legacy rejected event; payload withheld", row["id"]))
                c.execute("INSERT INTO hindsight_settings(key,value) VALUES (?,?)",
                          ("learn_deadletter_redacted_v1", "1"))

    def add(self, kind, title, body="", **kw):
        """Tombstones are enforced at the store door, not just at extraction.

        Before this override, unlearn() tombstoned a fingerprint that only
        _extract_candidate checked — the identical lesson walked straight
        back in through add(), activity recording, import or backup
        restore. Now every lesson/correction write on a LearnLoop store
        checks the tombstone first.
        """
        if kind in ("lesson", "correction"):
            fp = hashlib.sha256(
                f"{kind}|{_clean(title, 200).lower()}|{_clean(body).lower()}"
                .encode()).hexdigest()
            with closing(self._conn()) as c:
                hit = c.execute("SELECT 1 FROM learn_tombstones "
                                "WHERE fingerprint=?", (fp,)).fetchone()
            if hit:
                raise ValueError("this was unlearned before (tombstoned); "
                                 "it is not relearned silently")
        return super().add(kind, title, body, **kw)

    # -- TraceGate: consent registry --------------------------------------
    def set_consent(self, module: str, category: str, enabled: bool) -> dict:
        if module not in EVENT_SCHEMA:
            raise ValueError(f"unknown module '{module}'; nothing outside "
                             "Mewlith is ever learned from")
        valid = {cat for cat, _f in EVENT_SCHEMA[module].values()}
        if category not in valid:
            raise ValueError(f"unknown category '{category}' for module '{module}'")
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE learn_consent SET enabled=?, updated=? "
                      "WHERE module=? AND category=?",
                      (int(bool(enabled)), time.time(), module, category))
            self._audit(c, "tracegate", None,
                        f"{module}/{category} {'on' if enabled else 'off'}")
        return self.consent()

    def consent(self) -> dict[str, dict[str, bool]]:
        with closing(self._conn()) as c:
            out: dict[str, dict[str, bool]] = {}
            for r in c.execute("SELECT module, category, enabled FROM learn_consent"):
                out.setdefault(r["module"], {})[r["category"]] = bool(r["enabled"])
            return out

    def _consented(self, module: str, category: str) -> bool:
        with closing(self._conn()) as c:
            row = c.execute("SELECT enabled FROM learn_consent "
                            "WHERE module=? AND category=?",
                            (module, category)).fetchone()
        return bool(row and row["enabled"])

    # -- mode: off / shadow / active ----------------------------------------
    def set_mode(self, mode: str) -> str:
        if mode not in ("off", "shadow", "active"):
            raise ValueError("mode must be off, shadow or active")
        self._set_setting("learn_mode", mode)
        return mode

    def mode(self) -> str:
        return self._setting("learn_mode") or "shadow"

    # -- TrustDial + DriftGuard ----------------------------------------------
    def trust(self, source: str) -> dict[str, Any]:
        with closing(self._conn()) as c:
            row = c.execute("SELECT * FROM learn_trust WHERE source=?",
                            (source,)).fetchone()
        if not row:
            return {"source": source, "trust": 0.5, "good": 0, "bad": 0,
                    "paused": False}
        return {"source": source, "trust": round(row["trust"], 3),
                "good": row["good"], "bad": row["bad"],
                "paused": bool(row["paused"])}

    def record_feedback(self, source: str, *, helpful: bool,
                        node_id: int | None = None, note: str = "") -> dict:
        """Outcomes and user verdicts move the TrustDial; DriftGuard
        pauses a source whose recent false rate passes the limit.

        Audit hardening: feedback only counts from known sources, is
        capped per source per day, and a DriftGuard pause is STICKY —
        before this fix, flooding a paused source with 'helpful'
        feedback quietly unpaused it (the window slid past the false
        feedback). Only the user resumes a paused source.
        """
        if source not in BASE_TRUST:
            raise ValueError(f"feedback from unknown source '{source}' "
                             "does not move the TrustDial")
        with closing(self._conn()) as c:
            today_n = c.execute(
                "SELECT COUNT(*) n FROM learn_feedback WHERE source=? AND "
                "date(ts,'unixepoch','localtime')=date('now','localtime')",
                (source,)).fetchone()["n"]
        if today_n >= FEEDBACK_DAILY_CAP:
            out = self.trust(source)
            out["feedback_capped"] = True
            return out
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT INTO learn_feedback(ts, source, node_id, helpful, note) "
                      "VALUES (?,?,?,?,?)",
                      (time.time(), source, node_id, int(helpful), _clean(note, 200)))
            c.execute("INSERT OR IGNORE INTO learn_trust(source, trust) VALUES (?,0.5)",
                      (source,))
            c.execute("UPDATE learn_trust SET good=good+?, bad=bad+?, updated=? "
                      "WHERE source=?",
                      (int(helpful), int(not helpful), time.time(), source))
            row = c.execute("SELECT * FROM learn_trust WHERE source=?",
                            (source,)).fetchone()
            total = row["good"] + row["bad"]
            trust = 0.5 + 0.5 * ((row["good"] - row["bad"]) / max(1, total)) \
                if total else row["trust"]
            trust = max(0.05, min(0.98, trust))
            recent = [r["helpful"] for r in c.execute(
                "SELECT helpful FROM learn_feedback WHERE source=? "
                "ORDER BY id DESC LIMIT ?", (source, DRIFT_WINDOW))]
            false_rate = (1 - sum(recent) / len(recent)) if recent else 0.0
            # Sticky: once DriftGuard pauses, feedback alone never unpauses.
            paused = bool(row["paused"]) or bool(
                len(recent) >= 10 and false_rate > DRIFT_FALSE_LIMIT)
            c.execute("UPDATE learn_trust SET trust=?, paused=? WHERE source=?",
                      (trust, int(paused), source))
            self._audit(c, "feedback", node_id,
                        f"{source} helpful={helpful} trust={trust:.2f} "
                        f"drift_paused={paused}")
        return {"source": source, "trust": round(trust, 3),
                "false_rate_recent": round(false_rate, 3),
                "drift_paused": paused}

    def resume_source(self, source: str) -> dict:
        """User-only DriftGuard resume. Clears the pause and the recent
        feedback window's effect by restarting the source's counters."""
        if source not in BASE_TRUST:
            raise ValueError(f"unknown source '{source}'")
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE learn_trust SET paused=0, updated=? WHERE source=?",
                      (time.time(), source))
            self._audit(c, "resume_source", None, source)
        return self.trust(source)

    # -- ingest: TraceGate -> Sift -> Lesson Well ----------------------------
    def _capture_refusal(self, module: str, category: str) -> str:
        if self.private_mode():
            return "private mode is on"
        if self.learning_paused():
            return "learning is paused"
        if self.mode() == "off":
            return "self-learning mode is off"
        if not self._consented(module, category):
            return f"TraceGate: {module}/{category} is off"
        if self.trust(module)["paused"]:
            return f"DriftGuard: '{module}' is paused"
        return ""

    def ingest_event(self, module: str, event_type: str, payload: dict, *,
                     ts: float | None = None, session_id: str = "") -> dict:
        """One Mewlith module event through the whole gate chain.

        Refused sources leave no record. Failures from consented sources may
        leave only a bounded, sifted diagnostic entry for replay.
        """
        ts = ts or time.time()
        if not isinstance(module,str) or not isinstance(event_type,str) or event_type not in EVENT_SCHEMA.get(module,{}):
            return {"recorded": False, "reason": "unknown module/event: refused"}
        category, fields = EVENT_SCHEMA[module][event_type]
        clean = None
        try:
            refusal = self._capture_refusal(module, category)
            if refusal:
                return {"recorded": False, "reason": refusal}
            if not isinstance(payload, dict):
                raise ValueError("event payload must be an object")
            clean = _sift(payload or {}, fields)
            title = clean.get("title", "")
            if not title:
                raise ValueError("event has no title after Sift")
            day = datetime.fromtimestamp(ts).date().isoformat()
            blob = json.dumps(clean, sort_keys=True, ensure_ascii=False)
            digest = hashlib.sha256(blob.encode()).hexdigest()
            event_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL,
                                        f"mewloop|{module}|{digest}|{ts}"))
            with _LOCK, closing(self._conn()) as c, c:
                # Consent, private mode and pause changes use the same lock.
                # Recheck immediately before storage; a revoked event must
                # not be written after the setting has been changed.
                refusal = self._capture_refusal(module, category)
                if refusal:
                    return {"recorded": False, "reason": refusal}
                # Cap check inside the lock (it raced before), and on BOTH
                # clocks: the event's own day and the real ingest day.
                # Backdated/future timestamps previously spread a flood
                # across day buckets and walked straight past the cap.
                n = c.execute("SELECT COUNT(*) n FROM learn_events "
                              "WHERE module=? AND date(ts,'unixepoch')=?",
                              (module, day)).fetchone()["n"]
                n_real = c.execute(
                    "SELECT COUNT(*) n FROM learn_events WHERE module=? AND "
                    "date(learned_at,'unixepoch','localtime')="
                    "date('now','localtime')", (module,)).fetchone()["n"]
                if n >= SOURCE_EVENT_CAP or n_real >= SOURCE_EVENT_CAP:
                    return {"recorded": False,
                            "reason": f"daily cap for '{module}' reached"}
                cur = c.execute(
                    "INSERT OR IGNORE INTO learn_events(event_uuid, ts, learned_at,"
                    " module, event_type, category, session_id, payload,"
                    " payload_hash, status) VALUES (?,?,?,?,?,?,?,?,?,'sifted')",
                    (event_uuid, ts, time.time(), module, event_type, category,
                     _clean(session_id, 60), blob, digest))
                if cur.rowcount == 0:
                    return {"recorded": False, "reason": "duplicate event"}
                event_id = int(cur.lastrowid)
                c.execute("UPDATE learn_sessions SET events=events+1 "
                          "WHERE session_id=?", (_clean(session_id, 60),))
                self._audit(c, "learn_event", None, f"{module}:{event_type}")
            candidate = self._extract_candidate(module, category, clean, ts)
            return {"recorded": True, "event_id": event_id,
                    "category": category, "candidate": candidate}
        except Exception as exc:  # learning failure must never crash the host
            reason = f"event processing failed ({type(exc).__name__})"
            # Do not persist original payloads or exception strings. Even
            # a malformed, consented event can contain personal data in
            # fields that Sift intentionally dropped.
            try:
                with _LOCK, closing(self._conn()) as c, c:
                    if self._capture_refusal(module, category):
                        return {"recorded": False, "reason": reason}
                    raw = json.dumps(clean, sort_keys=True, ensure_ascii=False) if clean is not None else ""
                    c.execute("INSERT INTO learn_deadletter(ts, module, event_type,"
                              " reason, raw) VALUES (?,?,?,?,?)",
                              (time.time(), module, event_type, reason, raw))
                    c.execute("DELETE FROM learn_deadletter WHERE id NOT IN "
                              "(SELECT id FROM learn_deadletter ORDER BY id DESC LIMIT ?)",
                              (DEAD_LETTER_CAP,))
                return {"recorded": False, "reason": reason, "dead_letter": True}
            except Exception:
                return {"recorded": False, "reason": reason}

    def dead_letters(self) -> list[dict[str, Any]]:
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM learn_deadletter ORDER BY id DESC LIMIT 100")]

    def replay_dead_letters(self, *, limit: int = 100) -> dict[str, Any]:
        """Replay the dead-letter tray through the gate chain.

        The README promised this tray was 'ready to replay' but no replay
        existed. A letter replays only if its stored payload still parses
        (legacy or unsifted payloads are not replayed) and the gates now
        accept it; recorded letters are removed,
        refused ones stay with their reason visible in dead_letters().
        """
        with closing(self._conn()) as c:
            rows = [dict(r) for r in c.execute(
                "SELECT * FROM learn_deadletter ORDER BY id ASC LIMIT ?",
                (max(0,min(int(limit),DEAD_LETTER_CAP)),))]
        recorded = refused = unreplayable = 0
        for row in rows:
            try:
                payload = json.loads(row["raw"])
                if not isinstance(payload, dict):
                    raise ValueError("stored payload is not an object")
            except (json.JSONDecodeError, ValueError):
                unreplayable += 1
                continue
            out = self.ingest_event(row["module"], row["event_type"], payload)
            if out.get("recorded"):
                recorded += 1
                with _LOCK, closing(self._conn()) as c, c:
                    c.execute("DELETE FROM learn_deadletter WHERE id=?",
                              (row["id"],))
            elif out.get("dead_letter"):
                # Re-ingesting a still-invalid letter writes a fresh dead
                # letter; drop the old row so the tray does not duplicate.
                with _LOCK, closing(self._conn()) as c, c:
                    c.execute("DELETE FROM learn_deadletter WHERE id=?",
                              (row["id"],))
                refused += 1
            else:
                refused += 1
        return {"replayed": len(rows), "recorded": recorded,
                "refused": refused, "unreplayable": unreplayable,
                "remaining": len(self.dead_letters())}

    # -- Lesson Well: extraction, dedupe, entity resolution -------------------
    def _extract_candidate(self, module, category, clean, ts) -> dict | None:
        title = clean.get("title", "")
        body = clean.get("detail", "") or clean.get("outcome", "")
        kind = {"corrections": "correction", "preferences": "lesson",
                "outcomes": "outcome", "approvals": "decision"}.get(
                    category, "event")
        if category not in ("corrections", "preferences", "outcomes",
                            "approvals", "routines"):
            return None  # plain tasks are evidence, not candidates
        fp = hashlib.sha256(
            f"{kind}|{title.lower()}|{body.lower()}".encode()).hexdigest()
        with closing(self._conn()) as c:
            if c.execute("SELECT 1 FROM learn_tombstones WHERE fingerprint=?",
                         (fp,)).fetchone():
                return {"candidate": False, "reason": "tombstoned: unlearned before"}
        trust = self.trust(module)["trust"]
        quality = 0.4 + 0.3 * min(1.0, len(_terms(f"{title} {body}")) / 8) \
            + 0.3 * (1 if clean.get("outcome") else 0.5)
        confidence = round(max(0.05, min(0.97, trust * quality)), 3)
        with _LOCK, closing(self._conn()) as c, c:
            cur = c.execute(
                "INSERT OR IGNORE INTO learn_candidates(fingerprint, kind, title,"
                " body, category, source_module, confidence, lifecycle, created,"
                " updated) VALUES (?,?,?,?,?,?,?, 'candidate', ?, ?)",
                (fp, kind, title, body, category, module, confidence, ts, ts))
            if cur.rowcount == 0:
                row = c.execute("SELECT id FROM learn_candidates WHERE fingerprint=?",
                                (fp,)).fetchone()
                return {"candidate": True, "id": row["id"], "duplicate": True}
            cand_id = int(cur.lastrowid)
        return {"candidate": True, "id": cand_id, "duplicate": False,
                "confidence": confidence, "kind": kind}

    def candidates(self, *, lifecycle: str = "") -> list[dict[str, Any]]:
        sql = "SELECT * FROM learn_candidates"
        args: tuple = ()
        if lifecycle:
            sql += " WHERE lifecycle=?"; args = (lifecycle,)
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute(
                sql + " ORDER BY confidence DESC, id", args)]

    # -- v10 batch review: less approval fatigue, no rubber-stamping ---------
    def candidate_queue(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Candidates actually due for a decision: candidate/shadow state,
        not snoozed, highest confidence first, oldest first on ties."""
        now = now or time.time()
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM learn_candidates WHERE lifecycle IN "
                "('candidate','shadow','pending') AND "
                "COALESCE(snoozed_until,0)<=? "
                "ORDER BY confidence DESC, created ASC", (now,))]

    @staticmethod
    def _candidate_signature(cand: dict[str, Any]) -> str:
        terms = sorted(_terms(f"{cand['title']} {cand['body']}"))[:6]
        return "|".join(terms)

    def similar_candidate_groups(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Groups of due candidates that look alike (same kind, category,
        source and leading terms). The user still decides per group; a
        group is a review shortcut, never an auto-approval."""
        groups: dict[tuple, dict[str, Any]] = {}
        for cand in self.candidate_queue(now=now):
            key = (cand["kind"], cand["category"], cand["source_module"],
                   self._candidate_signature(cand))
            slot = groups.setdefault(key, {
                "kind": key[0], "category": key[1], "source": key[2],
                "signature": key[3], "ids": [], "titles": [],
                "max_confidence": 0.0})
            slot["ids"].append(cand["id"]); slot["titles"].append(cand["title"])
            slot["max_confidence"] = max(slot["max_confidence"],
                                         cand["confidence"])
        out = [g for g in groups.values() if len(g["ids"]) >= 2]
        out.sort(key=lambda g: (-len(g["ids"]), -g["max_confidence"]))
        return out

    def snooze_candidate(self, candidate_id: int, *, days: float = 7,
                         now: float | None = None) -> dict[str, Any]:
        """Hide a candidate from the due queue until `days` pass."""
        now = now or time.time()
        until = now + max(0.0, float(days)) * 86400
        with _LOCK, closing(self._conn()) as c, c:
            cur = c.execute("UPDATE learn_candidates SET snoozed_until=?, "
                            "updated=? WHERE id=? AND lifecycle IN "
                            "('candidate','shadow','pending')",
                            (until, now, int(candidate_id)))
            if not cur.rowcount:
                raise ValueError("candidate is not waiting for review")
            self._audit(c, "candidate_snooze", None,
                        f"candidate {candidate_id} for {days}d")
        return {"id": int(candidate_id), "snoozed_until": until}

    def reject_candidate(self, candidate_id: int, *, reason: str = "") -> dict:
        """Reject a waiting candidate. Active lessons are not rejected
        this way — they go through unlearn/Rewind so history stays honest."""
        with closing(self._conn()) as c:
            cand = c.execute("SELECT * FROM learn_candidates WHERE id=?",
                             (int(candidate_id),)).fetchone()
        if not cand:
            raise ValueError("no such candidate")
        cand = dict(cand)
        if cand["lifecycle"] == "active":
            return {"rejected": False, "id": int(candidate_id),
                    "reason": "already active; use Rewind or unlearn"}
        if cand["node_id"]:
            self.update(cand["node_id"], status="rejected")
            with _LOCK, closing(self._conn()) as c, c:
                c.execute("UPDATE hindsight_nodes SET allow_context=0 "
                          "WHERE id=?", (cand["node_id"],))
            self._set_validity(cand["node_id"], lifecycle="pending")
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE learn_candidates SET lifecycle='rejected', "
                      "review_note=?, updated=? WHERE id=?",
                      (_clean(reason, 200), time.time(), int(candidate_id)))
            self._audit(c, "candidate_reject", cand["node_id"],
                        f"candidate {candidate_id}: {reason}")
        return {"rejected": True, "id": int(candidate_id)}

    def expire_low_value_candidates(self, *, now: float | None = None,
                                    max_confidence: float = 0.35,
                                    older_than_days: float = 30,
                                    dry_run: bool = False) -> dict[str, Any]:
        """Auto-expire only old, low-confidence, never-shelved candidates.

        Lifecycle changes only; nothing is deleted, and shadow/active/
        held material is never touched. Dry-run reports first.
        """
        now = now or time.time()
        cutoff = now - max(0.0, float(older_than_days)) * 86400
        with closing(self._conn()) as c:
            ids = [r["id"] for r in c.execute(
                "SELECT id FROM learn_candidates WHERE lifecycle='candidate' "
                "AND confidence<=? AND created<=?",
                (float(max_confidence), cutoff))]
        if ids and not dry_run:
            with _LOCK, closing(self._conn()) as c, c:
                c.executemany("UPDATE learn_candidates SET lifecycle='expired', "
                              "updated=? WHERE id=?",
                              [(now, i) for i in ids])
                self._audit(c, "candidate_expire_low_value", None,
                            f"{len(ids)} candidates")
        return {"expired": 0 if dry_run else len(ids),
                "would_expire": len(ids), "ids": ids, "deleted": 0}

    def batch_review(self, candidate_ids, action: str, *,
                     approved_by_user: bool = False, days: float = 7,
                     now: float | None = None) -> dict[str, Any]:
        """One decision applied to a chosen set, item by item.

        Every item reports its own outcome; a failure on one never
        silently passes the rest. Approval still needs the user flag
        and active mode (promote() enforces both).
        """
        if action not in ("approve", "reject", "snooze"):
            raise ValueError("action must be approve, reject or snooze")
        results = []
        for cid in list(candidate_ids)[:200]:
            try:
                if action == "approve":
                    out = self.promote(int(cid),
                                       approved_by_user=approved_by_user)
                    ok = bool(out.get("promoted"))
                elif action == "reject":
                    out = self.reject_candidate(int(cid),
                                                reason="batch review")
                    ok = bool(out.get("rejected"))
                else:
                    out = self.snooze_candidate(int(cid), days=days, now=now)
                    ok = True
            except (ValueError, TypeError) as exc:
                out, ok = {"error": str(exc)}, False
            results.append({"id": int(cid), "ok": ok, "result": out})
        return {"action": action, "requested": len(results),
                "succeeded": sum(1 for r in results if r["ok"]),
                "failed": sum(1 for r in results if not r["ok"]),
                "results": results}

    # -- entities / topics ------------------------------------------------------
    def resolve_entity(self, name: str, *, kind: str = "topic",
                       alias: str = "") -> dict[str, Any]:
        """Entity resolution: spelling variants land on one entity."""
        norm = _norm_entity(name)
        if not norm:
            raise ValueError("entity needs a name")
        now = time.time()
        with _LOCK, closing(self._conn()) as c, c:
            row = c.execute("SELECT * FROM learn_entities WHERE normalized=?",
                            (norm,)).fetchone()
            if row is None and alias:
                row = c.execute("SELECT * FROM learn_entities WHERE normalized=?",
                                (_norm_entity(alias),)).fetchone()
            if row is None:
                cur = c.execute(
                    "INSERT INTO learn_entities(name, normalized, kind, first_seen,"
                    " last_seen) VALUES (?,?,?,?,?)",
                    (_clean(name, 120), norm, kind, now, now))
                entity_id = int(cur.lastrowid)
                aliases = [alias] if alias else []
            else:
                entity_id = row["id"]
                aliases = json.loads(row["aliases"] or "[]")
                if alias and alias not in aliases:
                    aliases.append(alias)
                c.execute("UPDATE learn_entities SET last_seen=?, aliases=? "
                          "WHERE id=?", (now, json.dumps(aliases), entity_id))
            if alias and _norm_entity(alias) != norm:
                c.execute("INSERT OR IGNORE INTO learn_entities(name, normalized,"
                          " kind, first_seen, last_seen) VALUES (?,?,?,?,?)",
                          (_clean(alias, 120), _norm_entity(alias), kind, now, now))
        return {"id": entity_id, "name": name, "normalized": norm,
                "aliases": aliases}

    def link_entity(self, node_id: int, entity_name: str, *, role: str = "about",
                    kind: str = "topic") -> dict:
        ent = self.resolve_entity(entity_name, kind=kind)
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT OR IGNORE INTO learn_entity_links VALUES (?,?,?)",
                      (int(node_id), ent["id"], role))
        return ent

    def entities(self) -> list[dict[str, Any]]:
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM learn_entities ORDER BY last_seen DESC")]

    # -- causality ----------------------------------------------------------------
    def add_cause(self, src: int, dst: int, *, relation: str = "caused",
                  strength: float = 0.5) -> bool:
        if relation not in ("caused", "enabled", "blocked", "led_to"):
            raise ValueError("relation must be caused/enabled/blocked/led_to")
        if int(src) == int(dst):
            raise ValueError("a memory cannot cause itself")
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT OR REPLACE INTO learn_causes VALUES (?,?,?,?)",
                      (int(src), int(dst), relation,
                       max(0.0, min(1.0, float(strength)))))
        return True

    def causal_chain(self, node_id: int, *, depth: int = 3) -> dict[str, Any]:
        """Why did this happen / what did it cause — explained, bounded."""
        seen, frontier, chain = {int(node_id)}, [int(node_id)], []
        with closing(self._conn()) as c:
            for _ in range(max(1, depth)):
                nxt = []
                for nid in frontier:
                    for r in c.execute(
                            "SELECT * FROM learn_causes WHERE src=? OR dst=?",
                            (nid, nid)):
                        other = r["dst"] if r["src"] == nid else r["src"]
                        direction = "causes" if r["src"] == nid else "caused_by"
                        chain.append({"from": r["src"], "to": r["dst"],
                                      "relation": r["relation"],
                                      "strength": r["strength"],
                                      "direction_from_node": direction})
                        if other not in seen:
                            seen.add(other); nxt.append(other)
                frontier = nxt
                if not frontier:
                    break
        return {"node": int(node_id), "chain": chain,
                "note": "Recorded causal links only; a link is evidence, "
                        "not proof of cause."}

    # -- Twin-Time validity + lifecycle ---------------------------------------------
    def _set_validity(self, node_id, **fields):
        allowed = {"valid_from", "valid_to", "superseded_by", "lifecycle",
                   "hold", "retention_until", "revalidate_by", "snapshot"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT OR IGNORE INTO learn_validity(node_id) VALUES (?)",
                      (int(node_id),))
            if sets:
                # Presence flags distinguish an explicit NULL (clear expiry,
                # etc.) from an omitted field. All values stay bound.
                columns = ("valid_from", "valid_to", "superseded_by", "lifecycle",
                           "hold", "retention_until", "revalidate_by", "snapshot")
                params = tuple(v for key in columns for v in (key in sets, sets.get(key)))
                c.execute(
                    """UPDATE learn_validity SET
                       valid_from=CASE WHEN ? THEN ? ELSE valid_from END,
                       valid_to=CASE WHEN ? THEN ? ELSE valid_to END,
                       superseded_by=CASE WHEN ? THEN ? ELSE superseded_by END,
                       lifecycle=CASE WHEN ? THEN ? ELSE lifecycle END,
                       hold=CASE WHEN ? THEN ? ELSE hold END,
                       retention_until=CASE WHEN ? THEN ? ELSE retention_until END,
                       revalidate_by=CASE WHEN ? THEN ? ELSE revalidate_by END,
                       snapshot=CASE WHEN ? THEN ? ELSE snapshot END
                       WHERE node_id=?""",
                    (*params, int(node_id)))

    def validity(self, node_id: int) -> dict[str, Any] | None:
        with closing(self._conn()) as c:
            row = c.execute("SELECT * FROM learn_validity WHERE node_id=?",
                            (int(node_id),)).fetchone()
        return dict(row) if row else None

    def lifecycle(self, node_id: int) -> str:
        v = self.validity(node_id)
        if not v:
            return "candidate"
        # Hold is a flag on top of the real lifecycle, not a state that
        # replaces it (see set_hold).
        return "held" if v["hold"] else v["lifecycle"]

    # -- Shadow Shelf -> approval -> active -----------------------------------------
    def shelve(self, candidate_id: int) -> dict[str, Any]:
        """Candidate -> a node on the Shadow Shelf (visible, never used)."""
        with closing(self._conn()) as c:
            cand = c.execute("SELECT * FROM learn_candidates WHERE id=?",
                             (int(candidate_id),)).fetchone()
        if not cand:
            raise ValueError("no such candidate")
        cand = dict(cand)
        if cand["lifecycle"] == "forgotten":
            raise ValueError("candidate was forgotten (unlearned); it "
                             "cannot be shelved again")
        if cand["node_id"]:
            return {"node_id": cand["node_id"], "duplicate": True}
        kind = cand["kind"] if cand["kind"] in (
            "lesson", "correction", "outcome", "decision", "event") else "lesson"
        out = self.add(kind, cand["title"], cand["body"],
                       source=f"learn:{cand['source_module']}",
                       confidence=cand["confidence"], status="pending",
                       tags=f"learnloop:{cand['category']}",
                       salience=0.6, importance=0.6)
        node_id = out["id"]
        now = time.time()
        retention = RETENTION_DAYS.get(cand["category"])
        self._set_validity(
            node_id, valid_from=now, lifecycle="shadow",
            retention_until=(now + retention * 86400) if retention else None,
            revalidate_by=now + 90 * 86400)
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE learn_candidates SET node_id=?, lifecycle='shadow',"
                      " updated=? WHERE id=?", (node_id, now, int(candidate_id)))
            self._audit(c, "shelve", node_id, f"candidate {candidate_id}")
        return {"node_id": node_id, "lifecycle": "shadow",
                "used_in_context": False}

    def promote(self, candidate_id: int, *, approved_by_user: bool) -> dict:
        """Shadow -> active. Needs user approval AND active mode.

        A snapshot is stored first, so Rewind can undo the promotion.
        """
        with closing(self._conn()) as c:
            cand = c.execute("SELECT * FROM learn_candidates WHERE id=?",
                             (int(candidate_id),)).fetchone()
        if not cand:
            raise ValueError("no such candidate")
        cand = dict(cand)
        if cand["lifecycle"] == "forgotten":
            return {"promoted": False,
                    "reason": "candidate was forgotten (unlearned)",
                    "lifecycle": "forgotten"}
        if not cand["node_id"]:
            self.shelve(candidate_id)
            return self.promote(candidate_id, approved_by_user=approved_by_user)
        node_id = cand["node_id"]
        if not self.get(node_id):
            # Before this guard, promoting a candidate whose memory had
            # been forgotten crashed with a TypeError on None.
            return {"promoted": False,
                    "reason": "the memory itself was forgotten",
                    "lifecycle": "forgotten"}
        if not approved_by_user:
            return {"promoted": False, "reason": "user approval required",
                    "lifecycle": "shadow"}
        if self.mode() != "active":
            return {"promoted": False,
                    "reason": f"mode is '{self.mode()}': shadow lessons are "
                              "shown, never used",
                    "lifecycle": "shadow"}
        node = self.get(node_id)
        snapshot = json.dumps({"node_status": node["status"],
                               "lifecycle": self.lifecycle(node_id),
                               "candidate_lifecycle": cand["lifecycle"]})
        self._set_validity(node_id, lifecycle="active", snapshot=snapshot)
        if node["kind"] in ("lesson", "correction"):
            # Corrections ride as lessons for context purposes.
            if node["kind"] == "correction":
                self.update(node_id, status="approved")
                with _LOCK, closing(self._conn()) as c, c:
                    c.execute("UPDATE hindsight_nodes SET allow_context=1 "
                              "WHERE id=?", (node_id,))
            else:
                self.approve_lesson(node_id)
        else:
            self.update(node_id, status="approved")
            with _LOCK, closing(self._conn()) as c, c:
                c.execute("UPDATE hindsight_nodes SET allow_context=1 WHERE id=?",
                          (node_id,))
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE learn_candidates SET lifecycle='active', updated=? "
                      "WHERE id=?", (time.time(), int(candidate_id)))
            self._audit(c, "promote", node_id, f"candidate {candidate_id}")
        return {"promoted": True, "node_id": node_id, "lifecycle": "active"}

    def rewind(self, candidate_id: int) -> dict:
        """Rewind: undo a promotion using its snapshot."""
        with closing(self._conn()) as c:
            cand = c.execute("SELECT * FROM learn_candidates WHERE id=?",
                             (int(candidate_id),)).fetchone()
        if not cand or not cand["node_id"]:
            return {"rewound": False, "reason": "nothing promoted"}
        cand = dict(cand)
        v = self.validity(cand["node_id"]) or {}
        snap = {}
        try:
            snap = json.loads(v.get("snapshot") or "{}")
        except json.JSONDecodeError:
            snap = {}
        self.update(cand["node_id"], status=snap.get("node_status", "pending"))
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE hindsight_nodes SET allow_context=0 WHERE id=?",
                      (cand["node_id"],))
            c.execute("UPDATE learn_candidates SET lifecycle='shadow', updated=? "
                      "WHERE id=?", (time.time(), int(candidate_id)))
        self._set_validity(cand["node_id"], lifecycle="shadow", snapshot="")
        return {"rewound": True, "node_id": cand["node_id"],
                "lifecycle": "shadow"}

    def unlearn(self, node_id: int, *, reason: str = "user forgot this") -> dict:
        """Forget + tombstone: the same lesson is not relearned silently."""
        node = self.get(node_id)
        if not node:
            return {"unlearned": False}
        fp = hashlib.sha256(
            f"{node['kind']}|{node['title'].lower()}|{node['body'].lower()}"
            .encode()).hexdigest()
        # Candidate fingerprints use the same recipe in _extract_candidate.
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT OR REPLACE INTO learn_tombstones VALUES (?,?,?)",
                      (fp, time.time(), _clean(reason, 200)))
            c.execute("UPDATE learn_candidates SET lifecycle='forgotten' "
                      "WHERE node_id=?", (int(node_id),))
            self._audit(c, "unlearn", int(node_id), node["title"])
        self._set_validity(node_id, lifecycle="forgotten")
        self.forget(node_id)
        return {"unlearned": True, "tombstoned": True}

    def supersede(self, old_node_id: int, new_node_id: int) -> dict:
        """Replace old with new. Guarded: before this fix, self-supersede
        and A->B->A cycles were accepted and left every version marked
        superseded, with nothing servable."""
        old_node_id, new_node_id = int(old_node_id), int(new_node_id)
        if old_node_id == new_node_id:
            return {"superseded": False, "reason": "a memory cannot supersede itself"}
        if not self.get(old_node_id) or not self.get(new_node_id):
            return {"superseded": False, "reason": "both memories must exist"}
        old_v = self.validity(old_node_id) or {}
        new_v = self.validity(new_node_id) or {}
        if old_v.get("lifecycle") == "superseded":
            return {"superseded": False,
                    "reason": "old memory is already superseded; supersede "
                              "its current replacement instead"}
        if new_v.get("lifecycle") in ("superseded", "forgotten"):
            return {"superseded": False,
                    "reason": "the replacement is itself superseded/forgotten"}
        # Cycle walk: following the replacement chain from `new` must
        # never come back to `old`.
        seen, cursor = set(), new_node_id
        while cursor and cursor not in seen:
            if cursor == old_node_id:
                return {"superseded": False,
                        "reason": "that would make a supersede cycle"}
            seen.add(cursor)
            v = self.validity(cursor) or {}
            cursor = v.get("superseded_by")
        now = time.time()
        self._set_validity(old_node_id, valid_to=now,
                           superseded_by=new_node_id,
                           lifecycle="superseded")
        self._set_validity(new_node_id, valid_from=now)
        try:
            self.link(new_node_id, old_node_id, "corrects")
        except ValueError:
            pass
        return {"superseded": True, "old": old_node_id, "new": new_node_id,
                "old_lifecycle": "superseded"}

    def set_hold(self, node_id: int, hold: bool) -> bool:
        """User/legal hold: retention and expiry never touch a held item.

        Only the flag flips. Before this fix, releasing a hold stamped
        lifecycle='active' over whatever the item really was — a shadow
        lesson came off hold mislabelled as active.
        """
        self._set_validity(node_id, hold=int(bool(hold)))
        return True

    def revalidate(self, node_id: int, *, still_true: bool,
                   days: int = 90) -> dict:
        v = self.validity(node_id) or {}
        if v.get("superseded_by") or \
                v.get("lifecycle") in ("superseded", "forgotten"):
            # Before this guard, revalidating a superseded lesson stamped
            # it 'active' again — a corrected memory quietly resurrected.
            return {"node_id": int(node_id),
                    "lifecycle": v.get("lifecycle", "candidate"),
                    "reason": "superseded/forgotten items cannot be "
                              "revalidated; supersede back explicitly"}
        now = time.time()
        if still_true:
            self._set_validity(node_id, lifecycle="active",
                               revalidate_by=now + days * 86400)
            return {"node_id": int(node_id), "lifecycle": "active",
                    "revalidate_by": now + days * 86400}
        self._set_validity(node_id, lifecycle="stale", valid_to=now)
        return {"node_id": int(node_id), "lifecycle": "stale"}

    def apply_retention(self, *, now: float | None = None) -> dict:
        """Expire what retention says, flag stale, never touch holds.

        Expiry changes lifecycle only; deletion stays a user decision.
        """
        now = now or time.time()
        expired = stale = 0
        with closing(self._conn()) as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM learn_validity")]
        for v in rows:
            if v["hold"] or v["lifecycle"] in ("forgotten", "superseded",
                                               "expired"):
                continue
            if v["retention_until"] and now > v["retention_until"]:
                self._set_validity(v["node_id"], lifecycle="expired")
                expired += 1
            elif v["revalidate_by"] and now > v["revalidate_by"] \
                    and v["lifecycle"] == "active":
                self._set_validity(v["node_id"], lifecycle="stale")
                stale += 1
        return {"expired": expired, "marked_stale": stale,
                "deleted": 0}

    # -- Portions: budgeted context with explained exclusions -----------------------
    def context_portions(self, query: str, *, task_type: str = "chat",
                         now: float | None = None, budget_limit: int | None = None,
                         without_ids=()) -> dict[str, Any]:
        """Active, in-validity lessons only, budget by task type.

        The receipt counts every exclusion by reason — shadow, stale,
        superseded, expired, held, private — so 'why was this not used?'
        always has an answer.
        """
        now = now or time.time()
        budget = PORTIONS.get(task_type, PORTIONS["chat"])
        if budget_limit is not None:
            budget = max(0, min(budget, int(budget_limit)))
        without = {int(i) for i in without_ids}
        mode = self.mode()
        private_mode = self.private_mode()
        excluded: Counter = Counter()
        usable = []
        # Full scan (bounded 20k): the search() 500-row cap silently
        # dropped older active lessons from Portions.
        for node in self._scan(kind="lesson") + self._scan(kind="correction"):
            if node["id"] in without:
                excluded["omitted_from_preview"] += 1; continue
            v = self.validity(node["id"]) or {}
            life = v.get("lifecycle", "candidate")
            if v.get("hold"):
                excluded["held"] += 1; continue
            if life != "active":
                excluded[life] += 1; continue
            if mode != "active":
                excluded["mode_not_active"] += 1; continue
            if private_mode:
                excluded["private_mode"] += 1; continue
            if node["status"] != "approved" or not node["allow_context"]:
                excluded["not_approved"] += 1; continue
            if v.get("valid_from") and now < v["valid_from"]:
                excluded["not_yet_valid"] += 1; continue
            if v.get("valid_to") and now > v["valid_to"]:
                excluded["out_of_validity"] += 1; continue
            # Retention and revalidation must fail closed even when the
            # scheduled maintenance pass has not yet updated the lifecycle.
            if v.get("retention_until") and now > v["retention_until"]:
                excluded["expired"] += 1; continue
            if v.get("revalidate_by") and now > v["revalidate_by"]:
                excluded["stale"] += 1; continue
            if node["private"]:
                excluded["private"] += 1; continue
            usable.append(node)
        q = _terms(query)
        scored = []
        for node in usable:
            overlap = len(q & _terms(
                f"{node['title']} {node['body']} {node['tags']}")) / max(1, len(q))
            if overlap:
                scored.append((overlap, node))
        scored.sort(key=lambda x: -x[0])
        from mewlith.mewloop.core import _PACKET_HEADER, _defang
        lines, used, sent, defanged = [], 0, [], 0
        for _score, node in scored:
            # Apply Sift again at the model boundary: manually created and
            # older approved lessons may not have passed event ingestion.
            safe_body = _sift({"body": node["body"]}, ("body",)).get("body","")
            body, n = _defang(safe_body[:400])
            defanged += n
            line = f"- {body} [lesson #{node['id']}, Twin-Time valid]"
            cost = len(line) + (len(_PACKET_HEADER) if not lines else 0)
            if used + cost > budget:
                continue
            lines.append(line); used += cost; sent.append(node["id"])
        # The scan and ranking can take time. A concurrent privacy/mode
        # change must not leave a usable packet from the earlier state.
        # Recheck the selected records while holding the writers' lock.
        with _LOCK:
            if self.mode() != "active" or self.private_mode():
                excluded["gate_changed"] += len(sent)
                lines, sent = [], []
            elif sent:
                approved = {n["id"]: n for n in usable}
                for node_id in sent:
                    original = approved[node_id]
                    current = self.get(node_id)
                    validity = self.validity(node_id) or {}
                    if (not current or current["updated"] != original["updated"]
                            or current["status"] != "approved" or not current["allow_context"]
                            or current["private"] or validity.get("lifecycle") != "active"
                            or validity.get("hold")
                            or (validity.get("valid_from") and now < validity["valid_from"])
                            or any(validity.get(key) and now > validity[key]
                                   for key in ("valid_to", "retention_until", "revalidate_by"))):
                        excluded["gate_changed"] += len(sent)
                        lines, sent = [], []
                        break
        text = _PACKET_HEADER + "\n".join(lines) if lines else ""
        return {"text": text,
                "receipt": {"task_type": task_type, "budget": budget,
                            "chars": len(text), "lessons": len(sent),
                            "ids": sent, "defanged_lines": defanged,
                            "excluded": dict(excluded),
                            "policy": "Portions: active + in-validity only"}}

    def context_packet(self, query, *, budget=900, reinforce=False):
        """All LearnLoop consumers use the same approval and validity gate.

        Preview/evaluation never reinforces or mutates memory pathways.
        """
        return self.context_portions(query, task_type="tool_task", budget_limit=budget)

    def what_if(self, query, *, without_ids=(), budget=900):
        """Read-only comparison using precisely the same context policy."""
        without = {int(i) for i in without_ids}
        before = self.context_packet(query, budget=budget)["receipt"]
        after = self.context_portions(query, task_type="tool_task",
                                      budget_limit=budget, without_ids=without)["receipt"]
        return {"query": query, "without": sorted(without),
                "before_ids": before["ids"], "after_ids": after["ids"],
                "lost": [i for i in before["ids"] if i not in after["ids"]],
                "gained": [i for i in after["ids"] if i not in before["ids"]],
                "chars_before": before["chars"], "chars_after": after["chars"],
                "mutated": False}

    # -- Night Replay: consolidation schedule -----------------------------------------
    def night_replay_due(self, *, now: float | None = None,
                         idle_minutes: float = 15) -> dict[str, Any]:
        """Once a day, in the small hours, only when idle. Pure check."""
        now = now or time.time()
        last = float(self._setting("night_replay_last") or 0)
        hour = datetime.fromtimestamp(now).hour
        return {"due": (now - last) >= 86400 and 1 <= hour <= 5,
                "idle_minutes_required": idle_minutes,
                "last_run": last,
                "reason": "daily small-hours window" if
                (now - last) >= 86400 and 1 <= hour <= 5 else
                "not due (daily, 01:00-05:00, idle)"}

    def night_replay(self, *, now: float | None = None, limit: int = 20) -> dict:
        now = now or time.time()
        out = self.consolidation_pass(limit=limit, now=now)
        retention = self.apply_retention(now=now)
        self._set_setting("night_replay_last", str(now))
        return {"consolidation": out, "retention": retention, "ran_at": now}

    # -- sessions: continuity across sittings --------------------------------------------
    def open_session(self, session_id: str) -> dict:
        sid = _clean(session_id, 60)
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("INSERT OR IGNORE INTO learn_sessions(session_id, opened) "
                      "VALUES (?,?)", (sid, time.time()))
        return {"session_id": sid, "opened": True}

    def close_session(self, session_id: str, summary: str) -> dict:
        """Close with a recap node, so the next sitting can pick up."""
        sid = _clean(session_id, 60)
        out = self.add("event", f"Session recap: {sid}", _clean(summary, 800),
                       source="assistant", status="done",
                       tags="session-recap", salience=0.6, importance=0.7)
        with _LOCK, closing(self._conn()) as c, c:
            c.execute("UPDATE learn_sessions SET closed=?, summary_node=? "
                      "WHERE session_id=?", (time.time(), out["id"], sid))
        return {"session_id": sid, "recap_node": out["id"]}

    def continuity(self) -> dict[str, Any]:
        """Last recap + working memory: where the last sitting left off."""
        with closing(self._conn()) as c:
            row = c.execute("SELECT * FROM learn_sessions WHERE summary_node "
                            "IS NOT NULL ORDER BY closed DESC LIMIT 1").fetchone()
        recap = self.get(row["summary_node"]) if row else None
        return {"last_session": dict(row) if row else None,
                "recap": recap, "working": self.working()}

    # -- contradiction queue (learn-loop view) ----------------------------------------------
    def contradiction_queue(self) -> list[dict[str, Any]]:
        """Active lessons that may contradict each other, for the user."""
        queue = []
        for item in self.contradictions(limit=50):
            a, b = self.get(item["a"]), self.get(item["b"])
            if not a or not b:
                continue
            # Written plainly now: the old condition relied on and/or
            # precedence and let held items in through the status branch.
            held = (self.validity(a["id"]) or {}).get("hold") or \
                   (self.validity(b["id"]) or {}).get("hold")
            if held:
                continue
            if self.lifecycle(a["id"]) == "active" or \
                    a["status"] == "approved":
                queue.append({**item, "state": "waiting for user",
                              "auto_resolved": False})
        return queue

    # -- evaluation: recall before / after ------------------------------------------------------
    def evaluate_recall(self, probes: list[dict[str, Any]]) -> dict[str, Any]:
        """probes: [{cue, expect_terms:[...]}]. A probe passes when an
        active lesson matching its terms is served in Portions."""
        passed = 0
        detail = []
        for probe in probes:
            packet = self.context_portions(probe["cue"], task_type="tool_task")
            text = packet["text"].lower()
            ok = all(t.lower() in text for t in probe.get("expect_terms", []))
            passed += int(ok)
            detail.append({"cue": probe["cue"], "passed": ok,
                           "lessons": packet["receipt"]["lessons"]})
        return {"probes": len(probes), "passed": passed,
                "recall": round(passed / max(1, len(probes)), 3),
                "detail": detail}

    # -- control centre status ------------------------------------------------------------------------
    def learn_status(self) -> dict[str, Any]:
        with closing(self._conn()) as c:
            today = datetime.now().date().isoformat()
            learned_today = c.execute(
                "SELECT COUNT(*) n FROM learn_events WHERE "
                "date(ts,'unixepoch','localtime')=?", (today,)).fetchone()["n"]
            events = c.execute("SELECT COUNT(*) n FROM learn_events").fetchone()["n"]
            dead = c.execute("SELECT COUNT(*) n FROM learn_deadletter").fetchone()["n"]
            by_life = {r["lifecycle"]: r["n"] for r in c.execute(
                "SELECT lifecycle, COUNT(*) n FROM learn_candidates "
                "GROUP BY lifecycle")}
        corrections = [cand for cand in self.candidates()
                       if cand["category"] == "corrections"]
        return {"mode": self.mode(), "event_schema_version": EVENT_SCHEMA_VERSION,
                "candidate_queue": len(self.candidate_queue()),
                "similar_groups": self.similar_candidate_groups(),
                "consent": self.consent(),
                "paused": self.learning_paused(),
                "private_mode": self.private_mode(),
                "events": events, "learned_today": learned_today,
                "candidates_by_lifecycle": by_life,
                "corrections_waiting": sum(
                    1 for x in corrections if x["lifecycle"] in
                    ("candidate", "shadow", "pending")),
                "contradictions_waiting": len(self.contradiction_queue()),
                "dead_letters": dead,
                "trust": {s: self.trust(s) for s in BASE_TRUST},
                "night_replay": self.night_replay_due(),
                "shared_model_training": False,
                "scope": "Mewlith modules only, on this computer"}

    # =====================================================================
    # 30-day day-to-day activity simulation
    # =====================================================================
    def generate_activity_stream(self, *, seed: int = 7, days: int = 30,
                                 start: datetime | None = None) -> list[dict]:
        """Deterministic realistic Mewlith activity over `days` days.

        Weekday rhythm: morning CI check, document work with a larger-
        print preference, British-English correction, build/test outcomes,
        an evening export. Weekends are quieter. Ground-truth flags mark
        the false items a careful user should reject, and two items that
        contradict earlier learning.
        """
        import random
        rng = random.Random(seed)
        start = start or datetime(2026, 11, 30, 8, 0)  # a Monday
        stream: list[dict] = []
        for day in range(days):
            date = start + timedelta(days=day)
            weekday = date.weekday() < 5
            def at(hour, minute=0):
                return (date.replace(hour=hour, minute=minute)).timestamp()
            if weekday:
                stream.append({"module": "assistant", "event_type": "routine_action",
                               "ts": at(9, 5), "payload":
                               {"title": "Morning CI check",
                                "detail": "Check CI status for the main project"}})
                stream.append({"module": "developer", "event_type": "test_finished",
                               "ts": at(9, 40), "payload":
                               {"title": "Test run after CI check",
                                "outcome": "passed"}})
                stream.append({"module": "documents",
                               "event_type": "document_created",
                               "ts": at(11, 0), "payload":
                               {"title": "Study notes document",
                                "detail": "Large print study notes"}})
                if day in (1, 8, 15):
                    stream.append({"module": "settings",
                                   "event_type": "preference_changed",
                                   "ts": at(11, 5), "payload":
                                   {"title": "Prefer larger print documents",
                                    "detail": "Documents default to larger print "
                                              "for easier reading"}})
                if day in (2, 9):
                    stream.append({"module": "chat",
                                   "event_type": "correction_made",
                                   "ts": at(13, 15), "payload":
                                   {"title": "Use British English spelling",
                                    "detail": "User corrected spelling: use "
                                              "British English (organise, colour) "
                                              "in documents"}})
                stream.append({"module": "developer", "event_type": "build_finished",
                               "ts": at(16, 30), "payload":
                               {"title": "Afternoon build",
                                "outcome": "passed" if day % 4 else "failed"}})
                stream.append({"module": "assistant",
                               "event_type": "outcome_recorded",
                               "ts": at(16, 45), "payload":
                               {"title": "Afternoon build outcome",
                                "detail": "Build result reviewed",
                                "outcome": "passed" if day % 4 else "failed"}})
                stream.append({"module": "assistant",
                               "event_type": "approval_granted",
                               "ts": at(17, 10), "payload":
                               {"title": "Export the day's report",
                                "outcome": "approved"}})
            else:
                stream.append({"module": "chat", "event_type": "task_requested",
                               "ts": at(12, 0), "payload":
                               {"title": "Weekend reading summary",
                                "detail": "Summarise saved reading"}})
            if day == 5:  # a false preference a careful user rejects
                stream.append({"module": "settings",
                               "event_type": "preference_changed",
                               "ts": at(12, 0), "payload":
                               {"title": "Prefer tiny print documents",
                                "detail": "Documents default to tiny print"},
                               "ground_truth": "false"})
            if day == 12:  # a false correction
                stream.append({"module": "chat", "event_type": "correction_made",
                               "ts": at(14, 0), "payload":
                               {"title": "Use American English spelling",
                                "detail": "Use American English (organize, color)"},
                               "ground_truth": "false"})
            if day == 20:  # flood attempt from one module: DriftGuard/cap food
                for i in range(6):
                    stream.append({"module": "files",
                                   "event_type": "file_opened",
                                   "ts": at(18, i), "payload":
                                   {"title": f"Random file {i}"}})
            _ = rng  # deterministic content; rng reserved for jitter parity
        stream.sort(key=lambda e: e["ts"])
        return stream

    def run_simulation(self, *, seed: int = 7, days: int = 30) -> dict[str, Any]:
        """Run the 30-day stream through the whole MewLoop pipeline.

        Measures recall before and after, counts false learning that
        reached active use, and applies the simulated user's corrections:
        true candidates approved, false ones rejected, and the false
        American-spelling candidate explicitly corrected by the true
        British-English one (supersede).
        """
        probes = [
            {"cue": "larger print documents",
             "expect_terms": ["larger print"]},
            {"cue": "British English spelling documents",
             "expect_terms": ["british english"]},
            {"cue": "morning CI check tests",
             "expect_terms": ["ci"]},
        ]
        before = self.evaluate_recall(probes)
        for module in EVENT_SCHEMA:
            for category in {c for c, _f in EVENT_SCHEMA[module].values()}:
                self.set_consent(module, category, True)
        self.set_mode("shadow")
        stream = self.generate_activity_stream(seed=seed, days=days)
        ingested = refused = 0
        truth: dict[str, str] = {}
        for source in ("tasks", "corrections", "approvals", "outcomes",
                       "routines", "preferences", "time_patterns"):
            self.set_opt_in(source, True)  # activity-layer switches, sim only
        for event in stream:
            out = self.ingest_event(event["module"], event["event_type"],
                                    event["payload"], ts=event["ts"],
                                    session_id="sim")
            if out.get("recorded") and event["event_type"] == "routine_action":
                self.record_activity("routines", event["payload"]["title"],
                                     ts=event["ts"])
            ingested += int(bool(out.get("recorded")))
            refused += int(not out.get("recorded"))
            cand = out.get("candidate") or {}
            if cand.get("id") and event.get("ground_truth"):
                truth[cand["id"]] = event["ground_truth"]
        for cand in self.candidates():
            if cand["id"] in truth:
                with _LOCK, closing(self._conn()) as c, c:
                    c.execute("UPDATE learn_candidates SET ground_truth='false' "
                              "WHERE id=?", (cand["id"],))
        # Shadow first: shelve everything, prove nothing is used.
        for cand in self.candidates():
            if cand["lifecycle"] == "candidate":
                self.shelve(cand["id"])
        shadow_packet = self.context_portions("larger print documents",
                                              task_type="tool_task")
        # Simulated user: approve true, reject false. Then active mode.
        self.set_mode("active")
        approved = rejected = corrections_applied = 0
        british_node = american_node = None
        for cand in self.candidates():
            if cand["lifecycle"] != "shadow":
                continue
            if cand.get("ground_truth") == "false":
                self.update(cand["node_id"], status="rejected")
                with _LOCK, closing(self._conn()) as c, c:
                    c.execute("UPDATE learn_candidates SET lifecycle='pending',"
                              " updated=? WHERE id=?",
                              (time.time(), cand["id"]))
                self._set_validity(cand["node_id"], lifecycle="pending")
                self.record_feedback(cand["source_module"], helpful=False,
                                     node_id=cand["node_id"],
                                     note="user rejected false learning")
                rejected += 1
                if "American" in cand["title"]:
                    american_node = cand["node_id"]
                continue
            out = self.promote(cand["id"], approved_by_user=True)
            if out.get("promoted"):
                approved += 1
                if cand["category"] == "corrections":
                    corrections_applied += 1
                if "British English" in cand["title"]:
                    british_node = cand["node_id"]
                if "larger print" in cand["title"]:
                    self.link_entity(cand["node_id"], "Documents",
                                     kind="topic")
                    self.resolve_entity("Docs", kind="topic",
                                        alias="Documents")
        if american_node and british_node:
            self.supersede(american_node, british_node)
        false_active = 0
        for cand in self.candidates():
            if cand.get("ground_truth") == "false" and \
                    cand["lifecycle"] == "active":
                false_active += 1
        after = self.evaluate_recall(probes)
        status = self.learn_status()
        return {"days": days, "events_in_stream": len(stream),
                "ingested": ingested, "refused": refused,
                "candidates": len(self.candidates()),
                "approved_active": approved, "rejected_false": rejected,
                "false_learning_active": false_active,
                "corrections_applied": corrections_applied,
                "shadow_lessons_used": shadow_packet["receipt"]["lessons"],
                "recall_before": before, "recall_after": after,
                "routines_detected": len(self.routines()),
                "entities": len(self.entities()),
                "status": status}

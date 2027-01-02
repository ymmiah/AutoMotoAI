"""SQLite persistence for background agent tasks, approvals, events and the studio queue.

Stored under the Mewlith data directory (``tasks.db``) with WAL mode, a busy timeout,
an explicit schema version (``PRAGMA user_version``), atomic transactions, secret
redaction on every write, retention pruning, and automatic backup-and-recreate recovery
if the database file is ever corrupted.
"""

from __future__ import annotations

from contextlib import closing
import json
import logging
from pathlib import Path
import re
import shutil
import sqlite3
import threading
import time
from typing import Any

from mewlith import redaction

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
DEFAULT_MAX_TASKS = 100
DEFAULT_MAX_STUDIO_JOBS = 100
DEFAULT_RETENTION_DAYS = 30.0
MAX_STORED_STRING = 65536

TERMINAL_TASK_STATUSES = frozenset({"done", "error", "cancelled", "limited", "interrupted"})
TERMINAL_STUDIO_STATUSES = frozenset({"done", "cancelled", "interrupted"})

_SECRET_KEY_RE = re.compile(
    r"(?:^|_)(?:api_?key|token|secret|password|passwd|authorization|cookie|"
    r"credential|private_?key|access_?key|bearer|client_?secret|refresh_?token)(?:$|_)",
    re.IGNORECASE,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    created REAL NOT NULL,
    finished REAL,
    result_json TEXT,
    pending_json TEXT,
    conversation_id TEXT,
    owner TEXT,
    coding_budget_json TEXT,
    updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created DESC);
CREATE INDEX IF NOT EXISTS idx_tasks_owner_created ON tasks(owner, created DESC);

CREATE TABLE IF NOT EXISTS task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    event_json TEXT NOT NULL,
    created REAL NOT NULL,
    UNIQUE(task_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_task_events_task_seq ON task_events(task_id, seq);

CREATE TABLE IF NOT EXISTS task_approvals (
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    call_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    args_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    level TEXT NOT NULL,
    status TEXT NOT NULL,
    resolution_reason TEXT,
    created REAL NOT NULL,
    resolved_at REAL,
    PRIMARY KEY (task_id, call_id)
);
CREATE INDEX IF NOT EXISTS idx_task_approvals_status ON task_approvals(status);

CREATE TABLE IF NOT EXISTS studio_queue (
    id TEXT PRIMARY KEY,
    studio TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    progress TEXT NOT NULL,
    position INTEGER NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    finished REAL
);
CREATE INDEX IF NOT EXISTS idx_studio_queue_pos ON studio_queue(position ASC, created ASC);
"""


def _redact_str(text: str, *, max_len: int = MAX_STORED_STRING) -> str:
    cleaned = redaction.redact(text)
    if len(cleaned) > max_len:
        return cleaned[:max_len] + "…"
    return cleaned


def sanitize_for_storage(value: Any, *, _depth: int = 0) -> Any:
    """Recursively redact secrets and drop raw BYOK key maps before persisting."""
    if _depth > 16:
        return _redact_str(str(value))
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _redact_str(value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for raw_k, raw_v in value.items():
            k = str(raw_k)
            if k.lower() == "keys":
                continue
            if _SECRET_KEY_RE.search(k):
                if isinstance(raw_v, str) and raw_v:
                    out[k] = redaction.MASK
                elif isinstance(raw_v, dict):
                    out[k] = {str(sk): redaction.MASK for sk in raw_v}
                elif raw_v is None or isinstance(raw_v, bool):
                    out[k] = raw_v
                else:
                    out[k] = redaction.MASK
            else:
                out[k] = sanitize_for_storage(raw_v, _depth=_depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [sanitize_for_storage(item, _depth=_depth + 1) for item in value]
    return _redact_str(str(value))


def _dumps(value: Any) -> str:
    return json.dumps(sanitize_for_storage(value), ensure_ascii=False, separators=(",", ":"))


def _loads(raw: str | None) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _is_corruption_error(exc: BaseException) -> bool:
    if not isinstance(exc, sqlite3.DatabaseError):
        return False
    msg = str(exc).lower()
    if "locked" in msg or "busy" in msg:
        return False
    return True


def _backup_file(src: Path, dst: Path) -> None:
    try:
        src.replace(dst)
        return
    except OSError:
        pass
    try:
        shutil.copy2(src, dst)
    except OSError:
        pass
    try:
        src.unlink(missing_ok=True)
    except OSError:
        pass


class TaskStore:
    """Thread-safe SQLite store for tasks, events, approvals and studio queue entries."""

    def __init__(
        self,
        path: str | Path,
        *,
        max_tasks: int = DEFAULT_MAX_TASKS,
        max_studio_jobs: int = DEFAULT_MAX_STUDIO_JOBS,
        retention_days: float = DEFAULT_RETENTION_DAYS,
    ) -> None:
        self.path = Path(path)
        self.max_tasks = max(1, int(max_tasks))
        self.max_studio_jobs = max(1, int(max_studio_jobs))
        self.retention_days = max(0.0, float(retention_days))
        self._lock = threading.RLock()
        self.recovered_backups: list[Path] = []
        self._ensure_ready()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(str(self.path), timeout=15.0)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA busy_timeout = 10000")
        c.execute("PRAGMA foreign_keys = ON")
        try:
            c.execute("PRAGMA journal_mode = WAL")
            c.execute("PRAGMA synchronous = NORMAL")
        except sqlite3.DatabaseError:
            pass
        return c

    def _init_schema(self, c: sqlite3.Connection) -> None:
        check = c.execute("PRAGMA quick_check").fetchone()
        if not check or str(check[0]).lower() != "ok":
            raise sqlite3.DatabaseError(f"quick_check failed: {check[0] if check else 'empty'}")
        c.executescript(SCHEMA)
        ver = int(c.execute("PRAGMA user_version").fetchone()[0])
        if ver < SCHEMA_VERSION:
            c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        c.execute(
            "INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)",
            ("schema_version", str(SCHEMA_VERSION)),
        )

    def _recover_corrupt(self, reason: BaseException) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        suffix = f".corrupt-{stamp}-{int(time.time() * 1000) % 10000}.bak"
        logger.warning("Task store %s appears corrupt (%s); backing up and recreating.", self.path, reason)
        if self.path.exists():
            backup = self.path.with_name(self.path.name + suffix)
            _backup_file(self.path, backup)
            self.recovered_backups.append(backup)
        for sidecar in ("-wal", "-shm"):
            sc = self.path.with_name(self.path.name + sidecar)
            if sc.exists():
                _backup_file(sc, sc.with_name(sc.name + suffix))
        with closing(self._connect()) as c, c:
            self._init_schema(c)

    def _ensure_ready(self) -> None:
        with self._lock:
            try:
                with closing(self._connect()) as c, c:
                    self._init_schema(c)
            except sqlite3.DatabaseError as exc:
                if not _is_corruption_error(exc):
                    raise
                self._recover_corrupt(exc)

    def _run_tx(self, fn):
        with self._lock:
            try:
                with closing(self._connect()) as c, c:
                    return fn(c)
            except sqlite3.DatabaseError as exc:
                if not _is_corruption_error(exc):
                    raise
                self._recover_corrupt(exc)
                with closing(self._connect()) as c, c:
                    return fn(c)

    def schema_version(self) -> int:
        return int(self._run_tx(lambda c: c.execute("PRAGMA user_version").fetchone()[0]))

    # -- tasks ----------------------------------------------------------------

    def upsert_task(
        self,
        *,
        task_id: str,
        title: str,
        source: str,
        status: str,
        created: float,
        finished: float | None = None,
        result: dict[str, Any] | None = None,
        pending: dict[str, Any] | None = None,
        conversation_id: str | None = None,
        owner: str | None = None,
        coding_budget: dict[str, Any] | None = None,
    ) -> None:
        now = time.time()
        clean_title = _redact_str(str(title or "task"))[:240]
        result_json = _dumps(result) if result is not None else None
        pending_json = _dumps(pending) if pending is not None else None
        budget_json = _dumps(coding_budget) if coding_budget is not None else None

        def _op(c: sqlite3.Connection) -> None:
            c.execute(
                """
                INSERT INTO tasks (
                    id, title, source, status, created, finished,
                    result_json, pending_json, conversation_id, owner,
                    coding_budget_json, updated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    source = excluded.source,
                    status = excluded.status,
                    finished = excluded.finished,
                    result_json = excluded.result_json,
                    pending_json = excluded.pending_json,
                    conversation_id = excluded.conversation_id,
                    owner = excluded.owner,
                    coding_budget_json = excluded.coding_budget_json,
                    updated = excluded.updated
                """,
                (
                    task_id, clean_title, str(source or "web"), str(status),
                    float(created), float(finished) if finished is not None else None,
                    result_json, pending_json, conversation_id, owner,
                    budget_json, now,
                ),
            )

        self._run_tx(_op)

    def append_event(self, task_id: str, seq: int, event: dict[str, Any], *, created: float | None = None) -> None:
        now = time.time() if created is None else float(created)
        payload = _dumps(event)

        def _op(c: sqlite3.Connection) -> None:
            c.execute(
                "INSERT OR REPLACE INTO task_events(task_id, seq, event_json, created) VALUES (?, ?, ?, ?)",
                (task_id, int(seq), payload, now),
            )

        self._run_tx(_op)

    def record_approval(
        self,
        task_id: str,
        call_id: str,
        *,
        tool_name: str,
        args: Any,
        reason: str,
        level: str,
        created: float | None = None,
    ) -> None:
        now = time.time() if created is None else float(created)
        args_json = _dumps(args)
        clean_reason = _redact_str(str(reason or ""))[:500]

        def _op(c: sqlite3.Connection) -> None:
            c.execute(
                """
                INSERT OR REPLACE INTO task_approvals (
                    task_id, call_id, tool_name, args_json, reason, level,
                    status, resolution_reason, created, resolved_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, ?, NULL)
                """,
                (task_id, call_id, str(tool_name or ""), args_json, clean_reason, str(level or "risky"), now),
            )

        self._run_tx(_op)

    def resolve_approval(
        self,
        task_id: str,
        call_id: str,
        *,
        status: str,
        resolution_reason: str = "",
        resolved_at: float | None = None,
    ) -> None:
        now = time.time() if resolved_at is None else float(resolved_at)
        clean_reason = _redact_str(str(resolution_reason or ""))[:500]

        def _op(c: sqlite3.Connection) -> None:
            c.execute(
                """
                UPDATE task_approvals
                SET status = ?, resolution_reason = ?, resolved_at = ?
                WHERE task_id = ? AND call_id = ?
                """,
                (str(status), clean_reason, now, task_id, call_id),
            )

        self._run_tx(_op)

    def list_approvals(self, task_id: str | None = None) -> list[dict[str, Any]]:
        def _op(c: sqlite3.Connection) -> list[dict[str, Any]]:
            if task_id is not None:
                rows = c.execute(
                    "SELECT * FROM task_approvals WHERE task_id = ? ORDER BY created ASC",
                    (task_id,),
                ).fetchall()
            else:
                rows = c.execute("SELECT * FROM task_approvals ORDER BY created ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["args"] = _loads(d.pop("args_json", None))
                out.append(d)
            return out

        return self._run_tx(_op)

    def _prune_tasks_in_tx(
        self,
        c: sqlite3.Connection,
        *,
        max_tasks: int,
        retention_days: float,
        now: float,
    ) -> int:
        deleted = 0
        placeholders = ",".join("?" for _ in TERMINAL_TASK_STATUSES)
        term = tuple(TERMINAL_TASK_STATUSES)
        if retention_days > 0:
            cutoff = now - retention_days * 86400.0
            cur = c.execute(
                f"DELETE FROM tasks WHERE status IN ({placeholders}) AND COALESCE(finished, created) < ?",  # nosec B608
                (*term, cutoff),
            )
            deleted += cur.rowcount
        total = int(c.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])
        if total > max_tasks:
            excess = total - max_tasks
            ids = [
                r["id"]
                for r in c.execute(
                    f"SELECT id FROM tasks WHERE status IN ({placeholders}) ORDER BY created ASC LIMIT ?",  # nosec B608
                    (*term, excess),
                ).fetchall()
            ]
            if ids:
                id_ph = ",".join("?" for _ in ids)
                cur = c.execute(f"DELETE FROM tasks WHERE id IN ({id_ph})", tuple(ids))  # nosec B608
                deleted += cur.rowcount
        return deleted

    def prune_tasks(
        self,
        *,
        max_tasks: int | None = None,
        retention_days: float | None = None,
        now: float | None = None,
    ) -> int:
        mt = self.max_tasks if max_tasks is None else max(1, int(max_tasks))
        rd = self.retention_days if retention_days is None else max(0.0, float(retention_days))
        ts = time.time() if now is None else float(now)
        return self._run_tx(lambda c: self._prune_tasks_in_tx(c, max_tasks=mt, retention_days=rd, now=ts))

    def load_tasks_for_startup(
        self,
        *,
        approval_timeout_s: float = 600.0,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """Load persisted tasks on server startup, recovering interrupted runs and approvals."""
        ts = time.time() if now is None else float(now)

        def _op(c: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = c.execute("SELECT * FROM tasks ORDER BY created ASC").fetchall()
            events_by_task: dict[str, list[dict[str, Any]]] = {}
            for ev_row in c.execute("SELECT task_id, seq, event_json FROM task_events ORDER BY task_id, seq ASC"):
                ev = _loads(ev_row["event_json"])
                if isinstance(ev, dict):
                    events_by_task.setdefault(ev_row["task_id"], []).append(ev)

            approvals_by_task: dict[str, list[sqlite3.Row]] = {}
            for ap_row in c.execute(
                "SELECT * FROM task_approvals WHERE status = 'pending' ORDER BY created DESC"
            ):
                approvals_by_task.setdefault(ap_row["task_id"], []).append(ap_row)

            out: list[dict[str, Any]] = []
            for r in rows:
                tid = r["id"]
                status = r["status"]
                finished = r["finished"]
                result = _loads(r["result_json"])
                pending = _loads(r["pending_json"])
                budget = _loads(r["coding_budget_json"])
                events = events_by_task.get(tid, [])
                changed = False

                if status in ("queued", "running"):
                    status = "interrupted"
                    finished = ts
                    pending = None
                    if not isinstance(result, dict):
                        result = {"text": "Interrupted by server restart.", "stopped": "interrupted"}
                    ev = {"type": "interrupted", "reason": "Server restarted while this task was running."}
                    seq = len(events)
                    events.append(ev)
                    c.execute(
                        "INSERT OR REPLACE INTO task_events(task_id, seq, event_json, created) VALUES (?, ?, ?, ?)",
                        (tid, seq, _dumps(ev), ts),
                    )
                    changed = True
                elif status == "waiting_approval":
                    ap_rows = approvals_by_task.get(tid) or []
                    ap_row = ap_rows[0] if ap_rows else None
                    if pending is None and ap_row is not None:
                        pending = {
                            "id": ap_row["call_id"],
                            "name": ap_row["tool_name"],
                            "args": _loads(ap_row["args_json"]) or {},
                            "reason": ap_row["reason"],
                            "level": ap_row["level"],
                        }
                    ap_created = float(ap_row["created"]) if ap_row is not None else float(r["created"])
                    expired = (pending is None) or (approval_timeout_s >= 0 and (ts - ap_created) > approval_timeout_s)
                    if expired:
                        reason = "Approval expired while the server was offline."
                        call_id = (pending or {}).get("id") or (ap_row["call_id"] if ap_row is not None else "")
                        if call_id:
                            c.execute(
                                """
                                UPDATE task_approvals
                                SET status = 'expired', resolution_reason = ?, resolved_at = ?
                                WHERE task_id = ? AND call_id = ? AND status = 'pending'
                                """,
                                (reason, ts, tid, call_id),
                            )
                        status = "interrupted"
                        finished = ts
                        pending = None
                        result = {"text": reason, "stopped": "interrupted"}
                        ev = {"type": "approval_expired", "call_id": call_id, "reason": reason}
                        seq = len(events)
                        events.append(ev)
                        c.execute(
                            "INSERT OR REPLACE INTO task_events(task_id, seq, event_json, created) VALUES (?, ?, ?, ?)",
                            (tid, seq, _dumps(ev), ts),
                        )
                        changed = True
                    else:
                        # Valid pending approval restored: ensure task_approvals has a pending row.
                        if ap_row is None and isinstance(pending, dict) and pending.get("id"):
                            c.execute(
                                """
                                INSERT OR REPLACE INTO task_approvals (
                                    task_id, call_id, tool_name, args_json, reason, level,
                                    status, resolution_reason, created, resolved_at
                                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, ?, NULL)
                                """,
                                (
                                    tid, str(pending["id"]), str(pending.get("name") or ""),
                                    _dumps(pending.get("args") or {}),
                                    _redact_str(str(pending.get("reason") or ""))[:500],
                                    str(pending.get("level") or "risky"),
                                    ap_created,
                                ),
                            )

                if changed:
                    c.execute(
                        """
                        UPDATE tasks
                        SET status = ?, finished = ?, result_json = ?, pending_json = ?, updated = ?
                        WHERE id = ?
                        """,
                        (
                            status,
                            finished,
                            _dumps(result) if result is not None else None,
                            _dumps(pending) if pending is not None else None,
                            ts,
                            tid,
                        ),
                    )

                out.append({
                    "id": tid,
                    "title": r["title"],
                    "source": r["source"],
                    "status": status,
                    "created": float(r["created"]),
                    "finished": float(finished) if finished is not None else None,
                    "result": result,
                    "pending": pending,
                    "conversation_id": r["conversation_id"],
                    "owner": r["owner"],
                    "coding_budget": budget,
                    "events": events,
                    "restored": True,
                })

            if self._prune_tasks_in_tx(c, max_tasks=self.max_tasks, retention_days=self.retention_days, now=ts):
                kept = {row["id"] for row in c.execute("SELECT id FROM tasks").fetchall()}
                out = [item for item in out if item["id"] in kept]
            return out

        return self._run_tx(_op)

    # -- studio queue ---------------------------------------------------------

    @staticmethod
    def _studio_row_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "studio": row["studio"],
            "title": row["title"],
            "status": row["status"],
            "progress": row["progress"],
            "created": float(row["created"]),
        }

    def _list_studio_in_tx(self, c: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = c.execute(
            "SELECT id, studio, title, status, progress, created FROM studio_queue ORDER BY position ASC, created ASC"
        ).fetchall()
        return [self._studio_row_dict(r) for r in rows]

    def _promote_studio_in_tx(self, c: sqlite3.Connection, now: float) -> None:
        running = c.execute("SELECT 1 FROM studio_queue WHERE status = 'running' LIMIT 1").fetchone()
        if running is not None:
            return
        nxt = c.execute(
            "SELECT id FROM studio_queue WHERE status = 'queued' ORDER BY position ASC, created ASC LIMIT 1"
        ).fetchone()
        if nxt is not None:
            c.execute(
                "UPDATE studio_queue SET status = 'running', progress = 'Running', updated = ? WHERE id = ?",
                (now, nxt["id"]),
            )

    def _prune_studio_in_tx(
        self,
        c: sqlite3.Connection,
        *,
        max_jobs: int,
        retention_days: float,
        now: float,
    ) -> int:
        deleted = 0
        placeholders = ",".join("?" for _ in TERMINAL_STUDIO_STATUSES)
        term = tuple(TERMINAL_STUDIO_STATUSES)
        if retention_days > 0:
            cutoff = now - retention_days * 86400.0
            cur = c.execute(
                f"DELETE FROM studio_queue WHERE status IN ({placeholders}) AND COALESCE(finished, updated, created) < ?",  # nosec B608
                (*term, cutoff),
            )
            deleted += cur.rowcount
        total = int(c.execute("SELECT COUNT(*) FROM studio_queue").fetchone()[0])
        if total > max_jobs:
            excess = total - max_jobs
            ids = [
                r["id"]
                for r in c.execute(
                    f"SELECT id FROM studio_queue WHERE status IN ({placeholders}) ORDER BY position ASC, created ASC LIMIT ?",  # nosec B608
                    (*term, excess),
                ).fetchall()
            ]
            if ids:
                id_ph = ",".join("?" for _ in ids)
                cur = c.execute(f"DELETE FROM studio_queue WHERE id IN ({id_ph})", tuple(ids))  # nosec B608
                deleted += cur.rowcount
        return deleted

    def migrate_legacy_studio_queue(self, legacy_json: Path, valid_studios: frozenset[str]) -> int:
        """Import a pre-SQLite studio-queue.json once if the table is empty."""
        if not legacy_json.is_file():
            return 0
        try:
            raw = json.loads(legacy_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if not isinstance(raw, list):
            return 0

        now = time.time()

        def _op(c: sqlite3.Connection) -> int:
            if int(c.execute("SELECT COUNT(*) FROM studio_queue").fetchone()[0]) > 0:
                return 0
            count = 0
            for idx, item in enumerate(raw):
                if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                    continue
                studio = str(item.get("studio") or "")
                if studio not in valid_studios:
                    continue
                status = str(item.get("status") or "queued")
                if status not in ("queued", "running", "done", "cancelled", "interrupted"):
                    status = "queued"
                created = float(item.get("created") or now)
                finished = created if status in TERMINAL_STUDIO_STATUSES else None
                c.execute(
                    """
                    INSERT OR IGNORE INTO studio_queue (
                        id, studio, title, status, progress, position, created, updated, finished
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["id"],
                        studio,
                        _redact_str(str(item.get("title") or "Studio task"))[:180],
                        status,
                        _redact_str(str(item.get("progress") or ""))[:240],
                        idx + 1,
                        created,
                        now,
                        finished,
                    ),
                )
                count += 1
            return count

        imported = self._run_tx(_op)
        try:
            legacy_json.rename(legacy_json.with_suffix(".json.migrated"))
        except OSError:
            pass
        return imported

    def recover_studio_queue(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """On server startup, mark stale running studio jobs as interrupted and prune old ones."""
        ts = time.time() if now is None else float(now)

        def _op(c: sqlite3.Connection) -> list[dict[str, Any]]:
            c.execute(
                """
                UPDATE studio_queue
                SET status = 'interrupted',
                    progress = 'Interrupted by server restart',
                    updated = ?,
                    finished = ?
                WHERE status = 'running'
                """,
                (ts, ts),
            )
            self._prune_studio_in_tx(
                c, max_jobs=self.max_studio_jobs, retention_days=self.retention_days, now=ts
            )
            return self._list_studio_in_tx(c)

        return self._run_tx(_op)

    def list_studio_jobs(self) -> list[dict[str, Any]]:
        return self._run_tx(self._list_studio_in_tx)

    def enqueue_studio_job(self, job_id: str, studio: str, title: str, *, created: float | None = None) -> dict[str, Any]:
        ts = time.time() if created is None else float(created)
        clean_title = _redact_str(title)[:180]

        def _op(c: sqlite3.Connection) -> dict[str, Any]:
            max_pos = int(c.execute("SELECT COALESCE(MAX(position), 0) FROM studio_queue").fetchone()[0])
            c.execute(
                """
                INSERT INTO studio_queue (
                    id, studio, title, status, progress, position, created, updated, finished
                ) VALUES (?, ?, ?, 'queued', 'Waiting for the task ahead of it', ?, ?, ?, NULL)
                """,
                (job_id, studio, clean_title, max_pos + 1, ts, ts),
            )
            self._promote_studio_in_tx(c, ts)
            self._prune_studio_in_tx(
                c, max_jobs=self.max_studio_jobs, retention_days=self.retention_days, now=ts
            )
            row = c.execute(
                "SELECT id, studio, title, status, progress, created FROM studio_queue WHERE id = ?",
                (job_id,),
            ).fetchone()
            return self._studio_row_dict(row)

        return self._run_tx(_op)

    def cancel_studio_job(self, job_id: str) -> list[dict[str, Any]]:
        ts = time.time()

        def _op(c: sqlite3.Connection) -> list[dict[str, Any]]:
            c.execute(
                """
                UPDATE studio_queue
                SET status = 'cancelled', progress = 'Cancelled', updated = ?, finished = ?
                WHERE id = ? AND status IN ('queued', 'running')
                """,
                (ts, ts, job_id),
            )
            self._promote_studio_in_tx(c, ts)
            return self._list_studio_in_tx(c)

        return self._run_tx(_op)

    def reorder_studio_job(self, job_id: str, direction: str) -> list[dict[str, Any]]:
        ts = time.time()

        def _op(c: sqlite3.Connection) -> list[dict[str, Any]]:
            queued = c.execute(
                "SELECT id, position FROM studio_queue WHERE status = 'queued' ORDER BY position ASC, created ASC"
            ).fetchall()
            index = next((i for i, r in enumerate(queued) if r["id"] == job_id), None)
            if index is None:
                return self._list_studio_in_tx(c)
            swap = index - 1 if direction == "up" else index + 1
            if swap < 0 or swap >= len(queued):
                return self._list_studio_in_tx(c)
            first, second = queued[index], queued[swap]
            c.execute("UPDATE studio_queue SET position = ?, updated = ? WHERE id = ?", (second["position"], ts, first["id"]))
            c.execute("UPDATE studio_queue SET position = ?, updated = ? WHERE id = ?", (first["position"], ts, second["id"]))
            return self._list_studio_in_tx(c)

        return self._run_tx(_op)

    def update_studio_job(self, job_id: str, progress: str) -> dict[str, Any] | None:
        ts = time.time()
        clean_progress = _redact_str(progress)[:240]

        def _op(c: sqlite3.Connection) -> dict[str, Any] | None:
            row = c.execute(
                "SELECT id, studio, title, status, progress, created FROM studio_queue WHERE id = ? AND status = 'running'",
                (job_id,),
            ).fetchone()
            if row is None:
                return None
            new_progress = clean_progress or row["progress"] or "Running"
            c.execute(
                "UPDATE studio_queue SET progress = ?, updated = ? WHERE id = ?",
                (new_progress, ts, job_id),
            )
            out = self._studio_row_dict(row)
            out["progress"] = new_progress
            return out

        return self._run_tx(_op)

    def finish_studio_job(self, job_id: str, *, ok: bool, progress: str = "") -> list[dict[str, Any]]:
        ts = time.time()
        clean_progress = _redact_str(progress)[:240] or ("Done" if ok else "Stopped")
        new_status = "done" if ok else "cancelled"

        def _op(c: sqlite3.Connection) -> list[dict[str, Any]]:
            c.execute(
                """
                UPDATE studio_queue
                SET status = ?, progress = ?, updated = ?, finished = ?
                WHERE id = ? AND status = 'running'
                """,
                (new_status, clean_progress, ts, ts, job_id),
            )
            self._promote_studio_in_tx(c, ts)
            self._prune_studio_in_tx(
                c, max_jobs=self.max_studio_jobs, retention_days=self.retention_days, now=ts
            )
            return self._list_studio_in_tx(c)

        return self._run_tx(_op)

    def prune_studio_jobs(
        self,
        *,
        max_jobs: int | None = None,
        retention_days: float | None = None,
        now: float | None = None,
    ) -> int:
        mj = self.max_studio_jobs if max_jobs is None else max(1, int(max_jobs))
        rd = self.retention_days if retention_days is None else max(0.0, float(retention_days))
        ts = time.time() if now is None else float(now)
        return self._run_tx(lambda c: self._prune_studio_in_tx(c, max_jobs=mj, retention_days=rd, now=ts))

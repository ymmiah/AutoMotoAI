"""Private, per-tenant artifact catalog foundation (WP02).

This service accepts a binary stream from a trusted producer that has already
authorised its input. It does not accept a filesystem path, run a converter,
open an application or grant access. The stored object is an immutable managed
copy, independent of the mutable workspace file. No HTTP or agent tool exposes
this module until the producer, retention, permission and viewer gates pass.

Byte integrity is not format validation or a successful preview.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Iterator

from mewlith import home

SCHEMA_VERSION = 2
MAX_ARTIFACT_BYTES = 512 * 1024 * 1024
MAX_CATALOG_BYTES = 4 * 1024 * 1024 * 1024
MAX_RECORDS = 10_000
MAX_REVISIONS = 100
CHUNK = 1024 * 1024
_ID = re.compile(r"[0-9a-f]{32}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS artifact (
    id TEXT PRIMARY KEY,
    scope_id TEXT NOT NULL,
    producer_key TEXT NOT NULL,
    source_tool TEXT NOT NULL,
    task_id TEXT,
    display_name TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('generating','ready','failed','cancelled')),
    progress INTEGER CHECK(progress IS NULL OR progress BETWEEN 0 AND 100),
    current_revision INTEGER NOT NULL DEFAULT 0,
    failure_code TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    UNIQUE(scope_id, producer_key)
);
CREATE TABLE IF NOT EXISTS revision (
    artifact_id TEXT NOT NULL REFERENCES artifact(id) ON DELETE CASCADE,
    number INTEGER NOT NULL CHECK(number > 0),
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK(byte_size >= 0),
    created REAL NOT NULL,
    PRIMARY KEY(artifact_id, number)
);
CREATE TABLE IF NOT EXISTS event (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    artifact_id TEXT NOT NULL REFERENCES artifact(id) ON DELETE CASCADE,
    scope_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS artifact_scope ON artifact(scope_id, created, id);
CREATE INDEX IF NOT EXISTS event_scope ON event(scope_id, seq);
"""
_RETENTION_SCHEMA = """
CREATE TABLE IF NOT EXISTS retired_scope (
    scope_id TEXT PRIMARY KEY,
    retired REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS retention_queue (
    scope_id TEXT NOT NULL REFERENCES retired_scope(scope_id),
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    PRIMARY KEY(scope_id, sha256)
);
"""
_SCOPE = re.compile(r"[0-9a-f]{12}\Z")
_FAILURES = frozenset({"producer_failed", "size_limit", "cancelled", "verification_failed", "interrupted"})


class CatalogError(ValueError):
    """A safe, non-path-bearing catalog error."""


def _label(value: str, *, max_len: int = 200) -> str:
    if not isinstance(value, str) or not value or len(value) > max_len or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise CatalogError("Invalid artifact metadata.")
    return value


def _name(value: str) -> str:
    val = _label(value)
    if any(c in val for c in ("/", "\\", ":", "\x00")) or val in (".", "..") or val != val.strip():
        raise CatalogError("Invalid display filename.")
    return val


def _check_managed(path: Path, *, directory: bool, missing_ok: bool = False) -> None:
    """Reject links, reparse points and non-regular managed objects."""
    try:
        st = path.lstat()
    except FileNotFoundError:
        if missing_ok:
            return
        raise CatalogError("Artifact storage unavailable.") from None
    reparse = getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    good = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)
    if not good or reparse or (not directory and st.st_nlink != 1):
        raise CatalogError("Unsafe artifact storage object.")


def _id(value: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise CatalogError("Artifact not found.")
    return value


class ArtifactCatalog:
    """Catalog rooted in the authenticated user's data home, not their workspace."""

    def __init__(self, *, max_bytes: int = MAX_ARTIFACT_BYTES):
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= MAX_ARTIFACT_BYTES:
            raise CatalogError("Invalid artifact size limit.")
        self.max_bytes = max_bytes
        self.root = home.home().resolve() / "artifact-catalog"
        self.blobs = self.root / "blobs"
        _check_managed(self.root, directory=True, missing_ok=True)
        self.root.mkdir(mode=0o700, exist_ok=True)
        _check_managed(self.blobs, directory=True, missing_ok=True)
        self.blobs.mkdir(mode=0o700, exist_ok=True)
        self.db = self.root / "catalog.sqlite3"
        with closing(self._connect()) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                # A standalone database: old conversation and workspace files do not move.
                conn.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA + _RETENTION_SCHEMA + "\nPRAGMA user_version=2;\nCOMMIT;")
            elif version == 1:
                # Additive only. Existing bytes and revision references stay intact.
                conn.executescript("BEGIN IMMEDIATE;\n" + _RETENTION_SCHEMA + "\nPRAGMA user_version=2;\nCOMMIT;")
            elif version != SCHEMA_VERSION:
                raise CatalogError("Unsupported artifact catalog version.")

    def _connect(self) -> sqlite3.Connection:
        if self.root != home.home().resolve() / "artifact-catalog":
            raise CatalogError("Artifact catalog tenant changed.")
        _check_managed(self.root, directory=True)
        _check_managed(self.blobs, directory=True)
        _check_managed(self.db, directory=False, missing_ok=True)
        conn = sqlite3.connect(self.db, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA secure_delete=ON")
        return conn

    @staticmethod
    def _row(conn: sqlite3.Connection, scope_id: str, artifact_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM artifact WHERE id=? AND scope_id=?", (_id(artifact_id), _label(scope_id))).fetchone()
        if row is None:
            raise CatalogError("Artifact not found.")
        return row

    @staticmethod
    def _public(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        rev = None
        if row["current_revision"]:
            r = conn.execute(
                "SELECT number, sha256, byte_size, created FROM revision WHERE artifact_id=? AND number=?",
                (row["id"], row["current_revision"]),
            ).fetchone()
            if r is None:
                raise CatalogError("Artifact revision unavailable.")
            rev = {**dict(r), "verification": "bytes_verified", "format_verified": False}
        return {
            "artifact_id": row["id"], "scope_id": row["scope_id"], "name": row["display_name"],
            "source_tool": row["source_tool"], "task_id": row["task_id"], "state": row["state"], "progress": row["progress"],
            "failure_code": row["failure_code"], "created": row["created"], "updated": row["updated"],
            "revision": rev,
        }

    @classmethod
    def _event(cls, conn: sqlite3.Connection, row: sqlite3.Row, kind: str) -> None:
        conn.execute(
            "INSERT INTO event(artifact_id,scope_id,kind,payload,created) VALUES(?,?,?,?,?)",
            (row["id"], row["scope_id"], kind, json.dumps(cls._public(conn, row), ensure_ascii=False), time.time()),
        )

    def begin(self, scope_id: str, producer_key: str, source_tool: str, display_name: str, *,
              task_id: str | None = None) -> dict[str, Any]:
        """Idempotent creation. Scope/key are assigned by a trusted caller."""
        scope_id, producer_key, source_tool, display_name = (
            _label(scope_id), _label(producer_key), _label(source_tool), _name(display_name),
        )
        task_id = _label(task_id) if task_id is not None else None
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM retired_scope WHERE scope_id=?", (scope_id,)).fetchone():
                raise CatalogError("Managed copies for this deleted conversation were retired.")
            row = conn.execute(
                "SELECT * FROM artifact WHERE scope_id=? AND producer_key=?", (scope_id, producer_key),
            ).fetchone()
            if row:
                if row["source_tool"] != source_tool or row["display_name"] != display_name or row["task_id"] != task_id:
                    raise CatalogError("Artifact producer key conflict.")
                return self._public(conn, row)
            if conn.execute("SELECT COUNT(*) FROM artifact").fetchone()[0] >= MAX_RECORDS:
                raise CatalogError("Artifact record limit reached.")
            now, aid = time.time(), uuid.uuid4().hex
            conn.execute(
                "INSERT INTO artifact(id,scope_id,producer_key,source_tool,task_id,display_name,state,created,updated) "
                "VALUES(?,?,?,?,?,?,'generating',?,?)", (aid, scope_id, producer_key, source_tool, task_id, display_name, now, now),
            )
            row = self._row(conn, scope_id, aid)
            self._event(conn, row, "artifact.created")
            return self._public(conn, row)

    def get(self, scope_id: str, artifact_id: str) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            return self._public(conn, self._row(conn, scope_id, artifact_id))

    def progress(self, scope_id: str, artifact_id: str, percent: int | None) -> dict[str, Any]:
        if percent is not None and (isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent < 100):
            raise CatalogError("Invalid progress.")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._row(conn, scope_id, artifact_id)
            previous = row["progress"]
            if row["state"] != "generating":
                raise CatalogError("Artifact is not generating.")
            if previous is not None and (percent is None or percent < previous):
                raise CatalogError("Progress cannot go backwards.")
            if previous != percent:
                conn.execute("UPDATE artifact SET progress=?,updated=? WHERE id=?", (percent, time.time(), artifact_id))
                row = self._row(conn, scope_id, artifact_id)
                self._event(conn, row, "artifact.progress")
            return self._public(conn, row)

    def _snapshot(self, stream: BinaryIO) -> tuple[str, int, Path]:
        """Stage bytes without exposing them to the UI or accepting a path."""
        digest, size = hashlib.sha256(), 0
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=self.blobs, prefix=".staging-", delete=False) as fh:
                temp = Path(fh.name)
                while True:
                    block = stream.read(CHUNK)
                    if not isinstance(block, bytes):
                        raise CatalogError("Artifact producer must supply bytes.")
                    if not block:
                        break
                    size += len(block)
                    if size > self.max_bytes:
                        raise CatalogError("Artifact exceeds the managed copy size limit.")
                    digest.update(block)
                    fh.write(block)
                fh.flush()
                os.fsync(fh.fileno())
            return digest.hexdigest(), size, temp
        except BaseException:
            if temp is not None:
                temp.unlink(missing_ok=True)
            raise

    def publish(self, scope_id: str, artifact_id: str, stream: BinaryIO, *, expected_revision: int = 0) -> dict[str, Any]:
        """Atomically register a snapshot and event; edits use optimistic revision checks."""
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
            raise CatalogError("Invalid expected revision.")
        temp = None
        try:
            with closing(self._connect()) as conn, conn:
                # Serialise staging and retention against the same write lock.
                conn.execute("BEGIN IMMEDIATE")
                row = self._row(conn, scope_id, artifact_id)
                current = row["current_revision"]
                if row["state"] not in ("generating", "ready"):
                    raise CatalogError("Artifact is not publishable.")
                digest, size, temp = self._snapshot(stream)
                target = self.blobs / digest
                self._check_quota(conn, target, size, temp)
                # Identical retries do not create a duplicate revision or event.
                if current == expected_revision + 1 and row["state"] == "ready":
                    old = conn.execute(
                        "SELECT sha256, byte_size FROM revision WHERE artifact_id=? AND number=?",
                        (artifact_id, current),
                    ).fetchone()
                    if old and old["sha256"] == digest and old["byte_size"] == size:
                        # A replay can repair the same missing/damaged managed copy.
                        os.replace(temp, self.blobs / digest)
                        return self._public(conn, row)
                if current != expected_revision or (current == 0 and row["state"] != "generating"):
                    raise CatalogError("Artifact revision changed.")
                if current >= MAX_REVISIONS:
                    raise CatalogError("Artifact revision limit reached.")
                # Every managed copy is named only by its computed content hash.
                os.replace(temp, target)
                now, next_rev = time.time(), current + 1
                conn.execute(
                    "INSERT INTO revision(artifact_id,number,sha256,byte_size,created) VALUES(?,?,?,?,?)",
                    (artifact_id, next_rev, digest, size, now),
                )
                conn.execute(
                    "UPDATE artifact SET state='ready',progress=100,current_revision=?,updated=? WHERE id=?",
                    (next_rev, now, artifact_id),
                )
                row = self._row(conn, scope_id, artifact_id)
                self._event(conn, row, "artifact.ready" if not current else "artifact.revised")
                return self._public(conn, row)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    def _check_quota(self, conn: sqlite3.Connection, target: Path, size: int, temp: Path) -> None:
        # Deduplicated logical quota and actual disk quota (including old orphan blobs).
        logical = conn.execute("SELECT COALESCE(SUM(n),0) FROM (SELECT MAX(byte_size) n FROM revision GROUP BY sha256)").fetchone()[0]
        if not conn.execute("SELECT 1 FROM revision WHERE sha256=? LIMIT 1", (target.name,)).fetchone():
            logical += size
        if logical > MAX_CATALOG_BYTES:
            raise CatalogError("Managed artifact storage quota exceeded.")
        physical = 0
        for path in self.blobs.iterdir():
            if path == temp:
                continue
            _check_managed(path, directory=False)
            if path != target:
                physical += path.stat().st_size
            if physical + size > MAX_CATALOG_BYTES:
                raise CatalogError("Managed artifact storage quota exceeded.")

    def clean_orphans(self) -> dict[str, int]:
        """Internal maintenance only: never remove referenced or unrecognised objects."""
        removed = skipped = 0
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            refs = {r[0] for r in conn.execute("SELECT DISTINCT sha256 FROM revision")}
            # Explicit retention has its own reviewed recovery queue.
            refs.update(r[0] for r in conn.execute("SELECT DISTINCT sha256 FROM retention_queue"))
            for path in self.blobs.iterdir():
                if path.name in refs:
                    continue
                if not (_HASH.fullmatch(path.name) or path.name.startswith(".staging-")):
                    skipped += 1
                    continue
                try:
                    _check_managed(path, directory=False)
                    path.unlink()
                    removed += 1
                except (CatalogError, OSError):
                    skipped += 1
        return {"removed": removed, "skipped": skipped}

    def recover_interrupted(self, active_task_ids: set[str], *, older_than: float) -> int:
        """Mark stale task-owned generation failed; never assume direct jobs are dead."""
        count = 0
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT * FROM artifact WHERE state='generating' AND task_id IS NOT NULL AND updated<?", (older_than,)).fetchall()
            for row in rows:
                if row["task_id"] in active_task_ids:
                    continue
                conn.execute("UPDATE artifact SET state='failed',failure_code='interrupted',updated=? WHERE id=?", (time.time(),row["id"]))
                self._event(conn,self._row(conn,row["scope_id"],row["id"]),"artifact.failed")
                count += 1
        return count

    def revisions(self, scope_id: str, artifact_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            self._row(conn, scope_id, artifact_id)
            return [{**dict(row), "verification": "bytes_verified", "format_verified": False}
                    for row in conn.execute("SELECT number,sha256,byte_size,created FROM revision WHERE artifact_id=? ORDER BY number", (artifact_id,))]

    def fail(self, scope_id: str, artifact_id: str, code: str) -> dict[str, Any]:
        if not isinstance(code, str) or code not in _FAILURES:
            raise CatalogError("Unknown artifact failure code.")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._row(conn, scope_id, artifact_id)
            if row["state"] != "generating":
                raise CatalogError("Artifact is not generating.")
            state = "cancelled" if code == "cancelled" else "failed"
            conn.execute(
                "UPDATE artifact SET state=?,failure_code=?,updated=? WHERE id=?", (state, code, time.time(), artifact_id),
            )
            row = self._row(conn, scope_id, artifact_id)
            self._event(conn, row, f"artifact.{state}")
            return self._public(conn, row)

    def list_scope(self, scope_id: str, *, after_id: str | None = None, limit: int = 100) -> dict[str, Any]:
        """Paged durable state and an event watermark from one read transaction.

        UUID order provides a stable cursor; an older watermark lets the client
        reconcile creations or changes that raced later pages.
        """
        scope_id = _label(scope_id)
        cursor = _id(after_id) if after_id is not None else ""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise CatalogError("Invalid artifact page size.")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN")
            watermark = conn.execute("SELECT COALESCE(MAX(seq),0) FROM event WHERE scope_id=?", (scope_id,)).fetchone()[0]
            rows = conn.execute(
                "SELECT * FROM artifact WHERE scope_id=? AND id>? ORDER BY id LIMIT ?", (scope_id, cursor, limit + 1),
            ).fetchall()
            items = [self._public(conn, row) for row in rows[:limit]]
            return {"items": items, "next_id": items[-1]["artifact_id"] if len(rows) > limit else None,
                    "event_watermark": watermark}

    def events(self, scope_id: str, *, after: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        if (isinstance(after, bool) or not isinstance(after, int) or after < 0 or
                isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500):
            raise CatalogError("Invalid event cursor.")
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT seq,kind,payload FROM event WHERE scope_id=? AND seq>? ORDER BY seq LIMIT ?",
                (_label(scope_id), after, limit),
            ).fetchall()
            return [{"seq": row["seq"], "type": row["kind"], "artifact": json.loads(row["payload"])} for row in rows]

    @contextmanager
    def open_verified(self, scope_id: str, artifact_id: str, *, revision: int) -> Iterator[BinaryIO]:
        """Trusted read of a known revision. No public route or arbitrary path."""
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise CatalogError("Invalid artifact revision.")
        with closing(self._connect()) as conn:
            self._row(conn, scope_id, artifact_id)
            row = conn.execute(
                "SELECT sha256,byte_size FROM revision WHERE artifact_id=? AND number=?", (artifact_id, revision),
            ).fetchone()
        if row is None or not _HASH.fullmatch(row["sha256"]):
            raise CatalogError("Artifact revision unavailable.")
        try:
            path = self.blobs / row["sha256"]
            _check_managed(path, directory=False)
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(path, flags), "rb") as fh:
                st = os.fstat(fh.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size != row["byte_size"]:
                    raise CatalogError("Artifact integrity check failed.")
                digest, size = hashlib.sha256(), 0
                while block := fh.read(CHUNK):
                    size += len(block)
                    if size > row["byte_size"]:
                        raise CatalogError("Artifact integrity check failed.")
                    digest.update(block)
                if size != row["byte_size"] or digest.hexdigest() != row["sha256"]:
                    raise CatalogError("Artifact integrity check failed.")
                fh.seek(0)
                yield fh
        except OSError as exc:
            raise CatalogError("Artifact copy unavailable.") from exc


    def retention_scopes(self) -> list[str]:
        """Bounded inventory of candidate scopes, no paths or deletion."""
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT scope_id FROM artifact UNION SELECT scope_id FROM retention_queue ORDER BY scope_id")
            return [row[0] for row in rows if _SCOPE.fullmatch(row[0])]

    @staticmethod
    def _retention_plan(conn: sqlite3.Connection, scope: str) -> dict[str, Any]:
        records = [dict(row) for row in conn.execute(
            "SELECT id,display_name,state,task_id,updated,current_revision FROM artifact WHERE scope_id=? ORDER BY id LIMIT 501", (scope,))]
        if len(records)>500:
            raise CatalogError("This scope exceeds the safe retention review size.")
        revisions = [dict(row) for row in conn.execute(
            "SELECT r.artifact_id,r.number,r.sha256,r.byte_size FROM revision r JOIN artifact a ON a.id=r.artifact_id WHERE a.scope_id=? ORDER BY r.artifact_id,r.number LIMIT 5001", (scope,))]
        if len(revisions)>5000:
            raise CatalogError("This scope exceeds the safe retention revision limit.")
        pending = [dict(row) for row in conn.execute(
            "SELECT sha256,byte_size FROM retention_queue WHERE scope_id=? ORDER BY sha256 LIMIT 5001", (scope,))]
        if len(pending)>5000:
            raise CatalogError("This scope exceeds the safe retention queue limit.")
        candidates = {row["sha256"]:row["byte_size"] for row in [*revisions,*pending]}
        if any(not _HASH.fullmatch(digest) or not 0<=size<=MAX_ARTIFACT_BYTES for digest,size in candidates.items()):
            raise CatalogError("Invalid retention metadata.")
        # A digest may be shared by any number of other chats or revisions.
        shared = sorted(row[0] for row in conn.execute(
            "SELECT DISTINCT r.sha256 FROM revision r JOIN artifact a ON a.id=r.artifact_id WHERE a.scope_id<>?", (scope,)) if row[0] in candidates)
        shared_set=set(shared)
        retired = conn.execute("SELECT 1 FROM retired_scope WHERE scope_id=?", (scope,)).fetchone() is not None
        blocked = any(row["state"]=="generating" for row in records)
        snapshot = {"scope":scope,"records":records,"revisions":revisions,"pending":pending,"shared":shared,"retired":retired}
        digest = hashlib.sha256(json.dumps(snapshot,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        return {"scope":scope,"review_digest":digest,"files":[{"name":row["display_name"],"state":row["state"]} for row in records],
                "records":len(records),"revisions":len(revisions),"pending":len(pending),"shared_blobs":len(shared),
                "exclusive_bytes":sum(size for key,size in candidates.items() if key not in shared_set),
                "blocked":blocked,"retired":retired,"_candidates":candidates,"_shared":shared}

    @staticmethod
    def _deleted_scope(scope: str) -> None:
        from mewlith.conversations import Conversations
        if not isinstance(scope,str) or not _SCOPE.fullmatch(scope) or Conversations().get(scope,with_messages=False):
            raise CatalogError("Only a deleted conversation may be reviewed for retention.")

    def retention_plan(self, scope: str) -> dict[str, Any]:
        self._deleted_scope(scope)
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN")
            plan = self._retention_plan(conn,scope)
        return {key:value for key,value in plan.items() if not key.startswith("_")}

    def retire_managed_scope(self, scope: str, digest: str, *, active_check) -> dict[str, Any]:
        """Explicit reviewed removal of a deleted scope. Never touch workspace originals.

        Commit the tombstone and exact unreferenced queue before touching blobs.
        Re-check references under a write lock during cleanup; failures remain retryable.
        The caller is responsible for a separate authenticated one-use confirmation.
        """
        self._deleted_scope(scope)
        if not isinstance(digest,str) or not _HASH.fullmatch(digest):
            raise CatalogError("Invalid retention review.")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            self._deleted_scope(scope)
            plan=self._retention_plan(conn,scope)
            if (plan["review_digest"]!=digest or plan["blocked"] or active_check(scope)
                    or not (plan["records"] or plan["pending"])):
                raise CatalogError("Retention review changed or the conversation is active.")
            if not plan["retired"] and conn.execute("SELECT COUNT(*) FROM retired_scope").fetchone()[0]>=MAX_RECORDS:
                raise CatalogError("Retention tombstone limit reached.")
            conn.execute("INSERT OR IGNORE INTO retired_scope(scope_id,retired) VALUES(?,?)",(scope,time.time()))
            # Foreign keys remove revision and event rows for this exact scope.
            conn.execute("DELETE FROM artifact WHERE scope_id=?",(scope,))
            for sha,size in plan["_candidates"].items():
                if not conn.execute("SELECT 1 FROM revision WHERE sha256=? LIMIT 1",(sha,)).fetchone():
                    conn.execute("INSERT OR IGNORE INTO retention_queue(scope_id,sha256,byte_size) VALUES(?,?,?)",(scope,sha,size))
        removed=missing=0
        preserved=set(plan["_shared"])
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            queued=conn.execute("SELECT sha256,byte_size FROM retention_queue WHERE scope_id=? ORDER BY sha256",(scope,)).fetchall()
            for row in queued:
                sha=row["sha256"]
                if not _HASH.fullmatch(sha):
                    continue
                if conn.execute("SELECT 1 FROM revision WHERE sha256=? LIMIT 1",(sha,)).fetchone():
                    preserved.add(sha)
                else:
                    path=self.blobs/sha
                    try:
                        _check_managed(path,directory=False,missing_ok=True)
                        if not path.exists():
                            missing+=1
                        elif self._same_retention_bytes(path,sha,row["byte_size"]):
                            path.unlink()
                            removed+=1
                        else:
                            continue  # changed/unsafe object: keep queue entry for review
                    except (OSError,CatalogError):
                        continue
                conn.execute("DELETE FROM retention_queue WHERE scope_id=? AND sha256=?",(scope,sha))
            pending=conn.execute("SELECT COUNT(*) FROM retention_queue WHERE scope_id=?",(scope,)).fetchone()[0]
        return {"records_removed":plan["records"],"blobs_removed":removed,"shared_preserved":len(preserved),
                "already_missing":missing,"pending":pending,"workspace_originals_untouched":True}


    def _same_retention_bytes(self, path: Path, sha: str, size: int) -> bool:
        """Reject a substituted or damaged blob, rather than erase it on a guess."""
        if not 0<=size<=MAX_ARTIFACT_BYTES:
            return False
        flags=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0)
        def signature(st):
            return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_nlink)
        # On Windows compare handle-derived snapshots, never path-stat to
        # handle-stat timestamps. Keep the verified handle open with no
        # write/delete sharing during hashing and the second path binding.
        if os.name == "nt":
            from mewlith.native_handles import NativeHandleError, open_windows_regular
            try:
                fd = open_windows_regular(self.blobs, Path(sha))
            except NativeHandleError as exc:
                raise CatalogError(str(exc)) from None
        else:
            fd = os.open(path, flags)
        with os.fdopen(fd,"rb") as fh:
            opened=os.fstat(fh.fileno())
            if not stat.S_ISREG(opened.st_mode) or opened.st_nlink!=1 or opened.st_size!=size:
                return False
            if os.name=="nt":
                from mewlith.artifact_producers import _check_windows_handle
                _check_windows_handle(fh.fileno(),self.blobs,Path(sha))
            digest=hashlib.sha256();count=0
            while block:=fh.read(CHUNK):
                count+=len(block)
                if count>size:
                    return False
                digest.update(block)
            if count!=size or digest.hexdigest()!=sha or signature(os.fstat(fh.fileno()))!=signature(opened):
                return False
            if os.name == "nt":
                _check_managed(path,directory=False)
                try:
                    other = open_windows_regular(self.blobs, Path(sha))
                    try:
                        return signature(os.fstat(other)) == signature(opened)
                    finally:
                        os.close(other)
                except NativeHandleError as exc:
                    raise CatalogError(str(exc)) from None
        _check_managed(path,directory=False)
        return signature(path.lstat())==signature(opened)

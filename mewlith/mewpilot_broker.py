"""MewPilot experimental local permission broker; no native or network execution.

The host retains ConsentPort and DispatchPort. The planner gets only PilotBroker.
This is an in-process API contract, not an OS sandbox or an IPC authenticator.
No HTTP route, model tool, shell runner, or OS input adapter is registered here.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Protocol

MAX_SESSION_SECONDS = 900
MAX_ACTIONS = 100
MAX_PENDING = 64
MAX_SESSIONS = 4
MAX_INFLIGHT = 4
APPROVAL_SECONDS = 120
MAX_AUDIT_EVENTS = 2000
MAX_AUDIT_BYTES = 2 * 1024 * 1024
_ID = re.compile(r"[a-zA-Z0-9_-]{1,64}\Z")
_SECRET = re.compile(
    r"(?i)(^\.|^id_(rsa|dsa|ecdsa|ed25519)$|^credentials?([._-]|$)|"
    r"^secrets?([._-]|$)|^login data$|^cookies([._-]|$)|^keychain|"
    r"\.(pem|key|p12|pfx|jks|kdbx)$)"
)
_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)")
FILE_KINDS = frozenset({"list_directory", "read_file", "git_status"})
WINDOW_KINDS = frozenset({"inspect_window", "capture_window", "focus_window", "click_element"})
KINDS = FILE_KINDS | WINDOW_KINDS


class PilotDenied(RuntimeError):
    """A fixed, non-sensitive reason; no raw path, screen text or command."""


class AuditSink(Protocol):
    def append(self, record: dict) -> None: ...


class MemoryAudit:
    """Bounded test/preview audit. Production requires a durable trusted sink."""
    def __init__(self):
        self.records: list[dict] = []

    def append(self, record: dict) -> None:
        if len(self.records) >= MAX_AUDIT_EVENTS:
            raise OSError("audit limit reached")
        self.records.append(dict(record))


class LocalAudit:
    """Append-only bounded JSONL in a directory chosen by the trusted host.

    The chain is evidence of consistency, not independently signed or tamperproof.
    Open a fresh log per process. Existing logs are never overwritten.
    """
    def __init__(self, directory: Path):
        directory = Path(directory)
        if not directory.is_absolute() or directory != directory.resolve(strict=True):
            raise PilotDenied("Audit directory must be a nonlinked local path.")
        for parent in (directory, *directory.parents):
            _plain(parent, directory=True)
        path = directory / ("pilot-audit-" + secrets.token_hex(12) + ".jsonl")
        self._fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND |
                           getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
        self.path = path
        self._size = 0
        self._lock = threading.Lock()

    def append(self, record: dict) -> None:
        raw = _canonical(record) + b"\n"
        with self._lock:
            if self._size + len(raw) > MAX_AUDIT_BYTES:
                raise OSError("audit limit reached")
            info = os.fstat(self._fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != self._size:
                raise OSError("audit changed")
            # os.write can be partial; no success until every byte is durable.
            offset = 0
            while offset < len(raw):
                written = os.write(self._fd, raw[offset:])
                if written <= 0:
                    raise OSError("audit write failed")
                offset += written
            os.fsync(self._fd)
            self._size += len(raw)

    def close(self) -> None:
        with self._lock:
            if self._fd >= 0:
                os.close(self._fd)
                self._fd = -1


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _digest(value) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _opaque(value: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise PilotDenied("Invalid resource identifier.")
    return value


def _plain(path: Path, *, directory: bool | None = None):
    try:
        st = path.lstat()
    except OSError:
        raise PilotDenied("Resource unavailable.") from None
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise PilotDenied("Linked resources are not permitted.")
    if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
        raise PilotDenied("Special resources are not permitted.")
    if directory is True and not stat.S_ISDIR(st.st_mode):
        raise PilotDenied("Expected directory.")
    if directory is False and not stat.S_ISREG(st.st_mode):
        raise PilotDenied("Expected file.")
    if stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
        raise PilotDenied("Hardlinked files are not permitted.")
    if os.name == "nt" and stat.S_ISREG(st.st_mode):
        # Path metadata is useful for rejecting links, but Windows path-stat and
        # handle-stat timestamps are not reliably comparable (CPython #157671).
        # Use the same kernel-handle snapshot at approval and execution.
        from mewlith.native_handles import NativeHandleError, open_windows_regular
        try:
            fd = open_windows_regular(path.parent, Path(path.name))
            try:
                st = os.fstat(fd)
            finally:
                os.close(fd)
        except (OSError, NativeHandleError, ValueError):
            raise PilotDenied("Cannot verify resource identity.") from None
    if not st.st_ino:
        raise PilotDenied("Resource identity unavailable.")
    return st


def _identity(st, *, root: bool = False) -> tuple:
    if root:
        return st.st_dev, st.st_ino
    return st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _relative(value: str) -> tuple[str, ...]:
    if not isinstance(value, str) or not value or len(value) > 512 or any(unicodedata.category(c) in {"Cc", "Cf"} for c in value):
        raise PilotDenied("Invalid relative resource.")
    if value == ".":
        return ()
    if value.startswith("/") or any(c in value for c in '\\:<>"|?*') or "//" in value:
        raise PilotDenied("Absolute or ambiguous resource refused.")
    parts = value.split("/")
    if len(parts) > 32 or any(not p or p in {".", ".."} or p != p.strip() or p.endswith(".") or
                              _SECRET.search(p) or _RESERVED.search(p) for p in parts):
        raise PilotDenied("Sensitive or ambiguous resource refused.")
    if PurePosixPath(value).is_absolute():
        raise PilotDenied("Absolute resource refused.")
    return tuple(parts)


@dataclass(frozen=True)
class Action:
    kind: str
    root_id: str | None = None
    relative_path: str | None = None
    window_id: str | None = None
    element_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.kind, str) or self.kind not in KINDS:
            raise PilotDenied("Unsupported action.")
        if self.kind in FILE_KINDS:
            if self.window_id is not None or self.element_id is not None:
                raise PilotDenied("Unexpected action arguments.")
            _opaque(self.root_id)
            parts = _relative(self.relative_path)
            if self.kind == "read_file" and not parts:
                raise PilotDenied("A file must be selected.")
            if self.kind == "git_status" and parts:
                raise PilotDenied("Git status is restricted to the selected project root.")
        else:
            if self.root_id is not None or self.relative_path is not None:
                raise PilotDenied("Unexpected action arguments.")
            _opaque(self.window_id)
            if self.kind == "click_element":
                _opaque(self.element_id)
            elif self.element_id is not None:
                raise PilotDenied("Unexpected action arguments.")

    def review(self) -> dict:
        return {"kind": self.kind, "root_id": self.root_id, "relative_path": self.relative_path,
                "window_id": self.window_id, "element_id": self.element_id}


@dataclass(frozen=True)
class SessionPlan:
    actions: tuple[str, ...]
    roots: tuple[str, ...] = ()
    windows: tuple[str, ...] = ()
    duration: int = 300
    max_actions: int = 20

    def __post_init__(self):
        if any(not isinstance(x, tuple) for x in (self.actions, self.roots, self.windows)):
            raise PilotDenied("Immutable session scope required.")
        if not self.actions or len(self.actions) > len(KINDS) or any(not isinstance(a, str) or a not in KINDS for a in self.actions) or len(set(self.actions)) != len(self.actions):
            raise PilotDenied("Unsupported session scope.")
        for item in (*self.roots, *self.windows):
            _opaque(item)
        if len(self.roots) > 8 or len(self.windows) > 8 or len(set(self.roots)) != len(self.roots) or len(set(self.windows)) != len(self.windows):
            raise PilotDenied("Resource scope limit exceeded.")
        if any(a in FILE_KINDS for a in self.actions) != bool(self.roots) or any(a in WINDOW_KINDS for a in self.actions) != bool(self.windows):
            raise PilotDenied("Each action family needs explicit matching resources.")
        if type(self.duration) is not int or not 1 <= self.duration <= MAX_SESSION_SECONDS:
            raise PilotDenied("Invalid session duration.")
        if type(self.max_actions) is not int or not 1 <= self.max_actions <= MAX_ACTIONS:
            raise PilotDenied("Invalid session action limit.")

    def review(self) -> dict:
        return {"actions": list(self.actions), "roots": list(self.roots), "windows": list(self.windows),
                "duration": self.duration, "max_actions": self.max_actions}


@dataclass(frozen=True)
class Review:
    id: str
    digest: str
    expires_at: float


@dataclass
class _Pending:
    review: Review
    plan: SessionPlan | None = None
    action: Action | None = None
    session: str | None = None
    identity: tuple | None = None
    approved: bool = False


@dataclass
class _Session:
    plan: SessionPlan
    deadline: float
    remaining: int
    revoked: bool = False


@dataclass
class _Root:
    path: Path
    identity: tuple


class PilotBroker:
    """Planner-facing session proposals and stop only. No native dispatch API."""
    def __init__(self, roots: dict[str, Path], windows: tuple[str, ...], audit: AuditSink,
                 clock: Callable[[], float] = time.monotonic, window_identity=None, git_identity=None):
        self._git_identity=git_identity
        self._window_identity=window_identity
        self._enabled = os.environ.get("MEWLITH_PILOT_EXPERIMENTAL") == "1"
        self._clock = clock
        self._audit = audit
        self._lock = threading.RLock()
        self._stopped = False
        self._sequence = 0
        self._head = "0" * 64
        self._roots = {}
        for key, supplied in roots.items():
            _opaque(key)
            path = Path(supplied)
            if not path.is_absolute() or path != path.resolve(strict=True) or path == Path(path.anchor):
                raise PilotDenied("Root must be an explicit, nonlinked project.")
            if any(_SECRET.search(part) or _RESERVED.search(part) or any(unicodedata.category(c) in {"Cc","Cf"} for c in part) for part in path.parts[1:]):
                raise PilotDenied("Sensitive resource root refused.")
            # Refuse link/reparse parents rather than trusting a resolved path.
            for component in (path, *path.parents):
                _plain(component, directory=True)
            self._roots[key] = _Root(path, _identity(_plain(path, directory=True), root=True))
        self._windows = frozenset(_opaque(w) for w in windows)
        self._pending: dict[str, _Pending] = {}
        self._sessions: dict[str, _Session] = {}
        self._inflight: dict[str, Lease] = {}
        self._native_key = object()
        self._dispatch_key = object()

    def _halt(self):
        self._stopped = True
        self._pending.clear()
        for s in self._sessions.values():
            s.revoked = True
        for lease in self._inflight.values():
            lease._cancel.set()

    def _log(self, event: str, *, subject: str = "", kind: str = ""):
        record = {"sequence": self._sequence + 1, "event": event, "subject": subject,
                  "kind": kind, "previous": self._head, "utc_unix": int(time.time())}
        record["hash"] = _digest(record)
        try:
            self._audit.append(record)
        except Exception:
            self._halt()
            raise PilotDenied("Audit unavailable; pilot stopped.") from None
        self._sequence += 1
        self._head = record["hash"]

    def _check(self):
        if not self._enabled or os.environ.get("MEWLITH_PILOT_EXPERIMENTAL") != "1" or self._stopped:
            self._halt()
            raise PilotDenied("Pilot is disabled or stopped.")
        now = self._clock()
        for sid, session in list(self._sessions.items()):
            if now >= session.deadline:
                self._revoke(sid, "session_expired")
        self._pending = {k:p for k,p in self._pending.items() if now < p.review.expires_at}
        # Cancellation is not proof that a native operation has finished.
        # Keep its bounded dispatch slot until the trusted worker acknowledges
        # completion; otherwise a cancelled click could overlap a new click.
        for lease in self._inflight.values():
            if now >= lease.deadline:
                lease._cancel.set()
        self._sessions = {k:s for k,s in self._sessions.items() if not s.revoked}

    def _revoke(self, sid: str, event: str):
        s = self._sessions.get(sid)
        if s is None or s.revoked:
            return
        s.revoked = True
        self._pending = {k:p for k,p in self._pending.items() if p.session != sid}
        for lease in self._inflight.values():
            if lease.session == sid:
                lease._cancel.set()
        self._log(event, subject=sid)

    def stop(self):
        """Any caller may deny future use; only process restart can clear stop."""
        with self._lock:
            self._halt()
            self._log("emergency_stop")

    def revoke(self, session: str):
        with self._lock:
            self._revoke(session, "session_revoked")

    def _new_review(self, payload: dict) -> Review:
        if len(self._pending) >= MAX_PENDING:
            raise PilotDenied("Too many pending approvals.")
        rid = secrets.token_hex(16)
        return Review(rid, _digest({"id": rid, "payload": payload}), self._clock() + APPROVAL_SECONDS)

    def propose_session(self, plan: SessionPlan) -> Review:
        if type(plan) is not SessionPlan:
            raise PilotDenied("Typed session required.")
        with self._lock:
            self._check()
            if not set(plan.roots) <= self._roots.keys() or not set(plan.windows) <= self._windows:
                raise PilotDenied("Resource is not registered by the trusted host.")
            for root_id in plan.roots:
                self._root(root_id)
            review = self._new_review(plan.review())
            self._log("session_requested", subject=review.id)
            self._pending[review.id] = _Pending(review, plan=plan)
            return review

    def _root(self, root_id: str) -> Path:
        root = self._roots.get(root_id)
        if not root:
            raise PilotDenied("Unknown root.")
        for component in (root.path, *root.path.parents):
            _plain(component, directory=True)
        if _identity(_plain(root.path, directory=True), root=True) != root.identity:
            raise PilotDenied("Approved root changed.")
        return root.path

    def _resource(self, action: Action) -> tuple:
        if action.kind in FILE_KINDS:
            root = self._root(action.root_id)
            if action.kind=="git_status" and self._git_identity is not None:
                return self._git_identity(root,action)
            path = root
            parts = _relative(action.relative_path)
            for part in parts:
                path /= part
                _plain(path)
            info = _plain(path, directory=action.kind != "read_file")
            return _identity(info)
        if action.window_id not in self._windows:
            raise PilotDenied("Window unavailable.")
        if self._window_identity is not None:
            return self._window_identity(action)
        # No native adapter: descriptor only, never an actual effect.
        return (action.window_id, action.element_id)

    def propose_action(self, session: str, action: Action) -> Review:
        if type(action) is not Action:
            raise PilotDenied("Typed action required.")
        with self._lock:
            self._check()
            s = self._sessions.get(session)
            if not s or s.remaining <= 0 or action.kind not in s.plan.actions:
                raise PilotDenied("Action is outside an active grant.")
            if action.root_id is not None and action.root_id not in s.plan.roots or action.window_id is not None and action.window_id not in s.plan.windows:
                raise PilotDenied("Resource is outside an active grant.")
            identity = self._resource(action)
            review = self._new_review({"session": session, "action": action.review(), "identity": identity})
            self._log("action_requested", subject=review.id, kind=action.kind)
            self._pending[review.id] = _Pending(review, action=action, session=session, identity=identity)
            return review

    def _approve(self, key, rid: str, digest: str) -> str:
        with self._lock:
            self._check()
            if key is not self._native_key:
                self._log("approval_rejected")
                raise PilotDenied("Native human consent is required.")
            pending = self._pending.get(rid)
            if not pending or pending.approved or not isinstance(digest, str) or not secrets.compare_digest(pending.review.digest, digest):
                self._log("approval_rejected")
                raise PilotDenied("Approval missing, expired, changed or already used.")
            if pending.plan is not None:
                if len(self._sessions) >= MAX_SESSIONS:
                    raise PilotDenied("Session capacity reached.")
                for root_id in pending.plan.roots:
                    self._root(root_id)
                sid = secrets.token_hex(16)
                self._log("session_approved", subject=sid)
                self._sessions[sid] = _Session(pending.plan, self._clock() + pending.plan.duration, pending.plan.max_actions)
                self._pending.pop(rid)
                return sid
            session = self._sessions.get(pending.session)
            if not session or session.remaining <= 0 or self._resource(pending.action) != pending.identity:
                self._pending.pop(rid, None)
                raise PilotDenied("Approved action resource changed.")
            self._log("action_approved", subject=rid, kind=pending.action.kind)
            pending.approved = True
            return rid

    def _claim(self, key, rid: str) -> Lease:
        with self._lock:
            self._check()
            if key is not self._dispatch_key:
                self._log("dispatch_rejected")
                raise PilotDenied("Trusted dispatch is required.")
            pending = self._pending.get(rid)
            if not pending or not pending.approved or not pending.action:
                self._log("dispatch_rejected")
                raise PilotDenied("Action is not approved.")
            session = self._sessions.get(pending.session)
            if not session or session.remaining <= 0 or self._resource(pending.action) != pending.identity:
                self._pending.pop(rid, None)
                raise PilotDenied("Grant or resource changed.")
            if len(self._inflight) >= MAX_INFLIGHT or any(lease.session == pending.session for lease in self._inflight.values()):
                raise PilotDenied("Another bounded action is active.")
            if pending.action.kind in WINDOW_KINDS and any(lease.action.kind in WINDOW_KINDS for lease in self._inflight.values()):
                raise PilotDenied("Another window action is active.")
            self._log("action_claimed", subject=rid, kind=pending.action.kind)
            self._pending.pop(rid)
            session.remaining -= 1
            deadline = min(session.deadline, pending.review.expires_at)
            lease = Lease(self, rid, pending.session, pending.action, pending.identity, deadline)
            self._inflight[rid] = lease
            return lease

    def _checkpoint(self, lease: Lease):
        with self._lock:
            self._check()
            if self._inflight.get(lease.id) is not lease or lease._cancel.is_set() or self._clock() >= lease.deadline or lease.session not in self._sessions:
                lease._cancel.set()
                raise PilotDenied("Action stopped or expired.")
            if self._resource(lease.action) != lease.identity:
                lease._cancel.set()
                raise PilotDenied("Action resource changed.")

    def _finish(self, lease: Lease, success: bool):
        with self._lock:
            if self._inflight.get(lease.id) is not lease:
                raise PilotDenied("Action already completed.")
            try:
                self._checkpoint(lease)
            except PilotDenied:
                success = False
            if self._inflight.get(lease.id) is not lease:
                return False
            self._inflight.pop(lease.id, None)
            lease._cancel.set()
            self._log("action_completed" if success else "action_stopped", subject=lease.id, kind=lease.action.kind)
            return success


@dataclass(frozen=True)
class Lease:
    """One-time dispatch authorisation, not an executor.

    Native adapters must call checkpoint immediately before each bounded effect
    and enforce identity against held OS handles. Stop is cooperative until
    a future native adapter proves interruption of in-flight operations.
    """
    _broker: PilotBroker = field(repr=False, compare=False)
    id: str
    session: str
    action: Action
    identity: tuple
    deadline: float
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False, compare=False)

    def checkpoint(self):
        self._broker._checkpoint(self)

    @property
    def cancelled(self) -> bool:
        try:
            self.checkpoint()
        except PilotDenied:
            return True
        return False

    def finish(self, *, success: bool):
        return self._broker._finish(self, success is True)


class ConsentPort:
    """Keep solely in authenticated native consent UI integration, never model context."""
    def __init__(self, broker, key):
        self._broker, self._key = broker, key

    def approve(self, review_id: str, reviewed_digest: str) -> str:
        return self._broker._approve(self._key, review_id, reviewed_digest)

    def reject(self, review_id: str, reviewed_digest: str) -> None:
        with self._broker._lock:
            self._broker._check()
            if self._key is not self._broker._native_key:
                raise PilotDenied("Native human consent is required.")
            pending=self._broker._pending.get(review_id)
            if (not pending or pending.approved or not isinstance(reviewed_digest,str)
                    or not secrets.compare_digest(pending.review.digest,reviewed_digest)):
                raise PilotDenied("Review unavailable.")
            self._broker._log("review_declined",subject=review_id)
            self._broker._pending.pop(review_id)

    def review_details(self, review_id: str) -> dict:
        with self._broker._lock:
            self._broker._check()
            p = self._broker._pending.get(review_id)
            if not p:
                raise PilotDenied("Approval unavailable.")
            return {"id": p.review.id, "digest": p.review.digest, "expires_at": p.review.expires_at,
                    "plan": p.plan.review() if p.plan else None,
                    "action": p.action.review() if p.action else None,
                    "session": p.session,
                    "root_labels": {key: str(self._broker._roots[key].path) for key in
                                    (p.plan.roots if p.plan else (p.action.root_id,) if p.action and p.action.root_id else ())}}


class DispatchPort:
    """Keep exclusively in the trusted local native worker, never planner/model tools."""
    def __init__(self, broker, key):
        self._broker, self._key = broker, key

    def claim(self, review_id: str) -> Lease:
        return self._broker._claim(self._key, review_id)


def create_broker(*, roots: dict[str, Path], windows: tuple[str, ...] = (),
                  audit: AuditSink, clock: Callable[[], float] = time.monotonic, window_identity=None, git_identity=None):
    """Trusted host composition root. No network interface and no grant on creation."""
    broker = PilotBroker(roots, windows, audit, clock, window_identity, git_identity)
    return broker, ConsentPort(broker, broker._native_key), DispatchPort(broker, broker._dispatch_key)

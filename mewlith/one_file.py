"""One file per artifact: create once, then update that same file in place.

An artifact is identified by ``(conversation_id, kind, slug)`` where the slug
comes from its title. ``create_or_update`` therefore always returns the same
path for the same artifact, however many times it is called: an update
rewrites the existing file, it never creates a second one. A genuinely new
file is made only when the caller explicitly passes ``new=True``; that new
file then becomes the one later updates reuse.

Layout under the registry root::

    manifest.json                       version chains, with hashes
    <conversation>-<hash8>/
        <slug>.<ext>                    the one live file
        .versions/<kind>-<slug>[-n]/
            v0001-<sha256[:12]>.<ext>   snapshot of every version

Updates are atomic: the writer fills a temporary file in the target
directory, the bytes are hashed and snapshotted into ``.versions``, and only
then ``os.replace`` swaps the temp file over the live one. A writer that
raises, or produces nothing, leaves the previous version untouched. Writing
identical bytes again is a no-op: no new version, no new file.

The manifest is rewritten atomically after every change and records, per
artifact, its path and the full version chain (version, sha256, size,
timestamp, snapshot path), so history can be verified against the snapshots
on disk. If a live file is found whose hash the manifest does not know (a
crash between replace and manifest write, or a file placed there before the
registry existed), it is adopted into the chain instead of being lost.

Standard library only.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import threading
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Union

KINDS = ("document", "spreadsheet", "slides", "pdf")

_DEFAULT_EXT = {
    "document": ".docx",
    "spreadsheet": ".xlsx",
    "slides": ".pptx",
    "pdf": ".pdf",
}

MANIFEST_NAME = "manifest.json"
VERSIONS_DIR = ".versions"
_SCHEMA = 1

# A writer fills the path it is given, or returns the bytes/text to store.
# Plain bytes/str are accepted too, for callers that already hold the content.
Writer = Union[Callable[..., Any], bytes, bytearray, str]

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def slugify(text: str) -> str:
    """Title -> filesystem-safe slug (``"Q3 Report!"`` -> ``"q3-report"``)."""
    folded = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
    return (slug[:80].strip("-") or "untitled")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    tmp = target.with_name(f".{target.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
        _fsync_dir(target.parent)
    finally:
        tmp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Artifact:
    """Result of ``create_or_update``: where the one file is, and its version."""

    path: Path
    conversation_id: str
    kind: str
    title: str
    slug: str
    version: int
    sha256: str
    size: int
    created: bool = False  # this call created the file (first version)
    updated: bool = False  # this call changed the bytes of an existing file

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "conversation_id": self.conversation_id,
            "kind": self.kind,
            "title": self.title,
            "slug": self.slug,
            "version": self.version,
            "sha256": self.sha256,
            "size": self.size,
            "created": self.created,
            "updated": self.updated,
        }


class OneFileRegistry:
    """Registry rooted at ``root``; one live file per artifact key."""

    def __init__(self, root: str | Path, conversation_id: str = "default") -> None:
        self.root = Path(root)
        self.conversation_id = str(conversation_id)
        key = str(self.root.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(key, threading.RLock())

    # -- paths ---------------------------------------------------------

    def _conversation_dir(self, conversation_id: str) -> Path:
        # The hash suffix keeps ids that slugify alike ("a b" / "a-b") apart.
        digest = _sha256(conversation_id.encode("utf-8"))[:8]
        return self.root / f"{slugify(conversation_id)}-{digest}"

    def _manifest_path(self) -> Path:
        return self.root / MANIFEST_NAME

    @contextmanager
    def _process_lock(self):
        """Best-effort cross-process lock so two writers cannot interleave
        a version append with another manifest write."""
        self.root.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.root / ".one-file.lock", os.O_CREAT | os.O_RDWR, 0o644)
        try:
            try:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX)
            except ImportError:  # Windows
                try:
                    import msvcrt

                    msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                except (ImportError, OSError):
                    pass
            yield
        finally:
            os.close(fd)

    # -- manifest ------------------------------------------------------

    def _load_manifest(self) -> dict[str, Any]:
        path = self._manifest_path()
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if isinstance(data, dict) and isinstance(data.get("artifacts"), dict):
                data.setdefault("schema", _SCHEMA)
                data.setdefault("current", {})
                return data
        return {"schema": _SCHEMA, "artifacts": {}, "current": {}}

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
        _atomic_write_bytes(self._manifest_path(), payload)

    @staticmethod
    def _key(conversation_id: str, kind: str, slug: str) -> str:
        return f"{conversation_id}\x1f{kind}\x1f{slug}"

    # -- writer ----------------------------------------------------------

    @staticmethod
    def _run_writer(writer: Writer, tmp: Path) -> None:
        if isinstance(writer, (bytes, bytearray)):
            tmp.write_bytes(bytes(writer))
            return
        if isinstance(writer, str):
            tmp.write_text(writer, encoding="utf-8")
            return
        if not callable(writer):
            raise TypeError("writer must be callable, bytes, or str")
        try:
            params = [
                p for p in inspect.signature(writer).parameters.values()
                if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
            ]
            takes_path = bool(params)
        except (TypeError, ValueError):
            takes_path = True
        result = writer(tmp) if takes_path else writer()
        if isinstance(result, (bytes, bytearray)):
            tmp.write_bytes(bytes(result))
        elif isinstance(result, str):
            tmp.write_text(result, encoding="utf-8")
        # Any other return value: the writer filled ``tmp`` itself.

    # -- version chain ---------------------------------------------------

    def _snapshot(self, entry: dict[str, Any], version: int, data: bytes, digest: str) -> str:
        """Keep this version's bytes under .versions; return manifest-relative path."""
        live = self.root / entry["path"]
        history_dir = live.parent / VERSIONS_DIR / f"{entry['kind']}-{live.stem}"
        history_dir.mkdir(parents=True, exist_ok=True)
        snapshot = history_dir / f"v{version:04d}-{digest[:12]}{live.suffix}"
        if not snapshot.is_file():
            _atomic_write_bytes(snapshot, data)
        return snapshot.relative_to(self.root).as_posix()

    def _append_version(self, entry: dict[str, Any], data: bytes, digest: str) -> dict[str, Any]:
        version = int(entry.get("current_version", 0)) + 1
        record = {
            "version": version,
            "sha256": digest,
            "size": len(data),
            "created_at": _now(),
            "history_path": self._snapshot(entry, version, data, digest),
        }
        entry.setdefault("versions", []).append(record)
        entry["current_version"] = version
        return record

    def _adopt_live_file(self, entry: dict[str, Any]) -> None:
        """Fold live bytes the manifest does not know into the chain.

        Covers a crash after ``os.replace`` but before the manifest write,
        and a file that already sat at the artifact path before registration.
        """
        live = self.root / entry["path"]
        if not live.is_file():
            return
        data = live.read_bytes()
        if not data:
            return
        digest = _sha256(data)
        known = {v.get("sha256") for v in entry.get("versions", [])}
        current = entry.get("versions", [{}])[-1] if entry.get("versions") else {}
        if digest != current.get("sha256") or digest not in known:
            self._append_version(entry, data, digest)

    # -- main entry point ------------------------------------------------

    def create_or_update(
        self,
        kind: str,
        title: str,
        writer: Writer,
        *,
        new: bool = False,
        ext: str | None = None,
        conversation_id: str | None = None,
    ) -> Artifact:
        """Create the artifact's file, or update it in place if it exists.

        Same conversation + kind + title slug -> same path, always, unless
        ``new=True`` explicitly asks for a separate file (``<slug>-2`` etc.),
        which then becomes the file later updates reuse.
        """
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}; got {kind!r}")
        if ext is not None:
            ext = ext if ext.startswith(".") else f".{ext}"
            if not re.fullmatch(r"\.[A-Za-z0-9]{1,10}", ext):
                raise ValueError(f"invalid extension {ext!r}")
            ext = ext.lower()
        conv = self.conversation_id if conversation_id is None else str(conversation_id)
        slug = slugify(title)

        with self._lock, self._process_lock():
            manifest = self._load_manifest()
            key = self._key(conv, kind, slug)
            entry = None
            if not new:
                artifact_id = manifest["current"].get(key)
                if artifact_id:
                    entry = manifest["artifacts"].get(artifact_id)
            if entry is not None and ext is not None and entry["ext"] != ext:
                raise ValueError(
                    f"artifact already exists as {entry['ext']}; "
                    "pass new=True for a file with a different extension"
                )
            if entry is None:
                entry = self._new_entry(manifest, conv, kind, title, slug, ext or _DEFAULT_EXT[kind])
                manifest["artifacts"][entry["id"]] = entry
                manifest["current"][key] = entry["id"]
            else:
                entry["title"] = str(title)
                self._adopt_live_file(entry)

            live = self.root / entry["path"]
            live.parent.mkdir(parents=True, exist_ok=True)
            tmp = live.with_name(f".{live.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
            try:
                self._run_writer(writer, tmp)
                if not tmp.is_file() or tmp.stat().st_size == 0:
                    raise ValueError("writer produced no content; existing file left unchanged")
                with open(tmp, "rb+") as fh:
                    os.fsync(fh.fileno())
                data = tmp.read_bytes()
                digest = _sha256(data)
                current = entry["versions"][-1] if entry.get("versions") else None
                if current is not None and current["sha256"] == digest and live.is_file():
                    # Identical bytes: no new version, no new file.
                    self._save_manifest(manifest)
                    return self._artifact(entry, current, created=False, updated=False)
                record = self._append_version(entry, data, digest)
                os.replace(tmp, live)
                _fsync_dir(live.parent)
            finally:
                tmp.unlink(missing_ok=True)

            self._save_manifest(manifest)
            return self._artifact(
                entry, record, created=record["version"] == 1, updated=record["version"] > 1
            )

    def _new_entry(
        self, manifest: dict[str, Any], conv: str, kind: str, title: str, slug: str, ext: str
    ) -> dict[str, Any]:
        conv_dir = self._conversation_dir(conv)
        taken = {e["path"] for e in manifest["artifacts"].values()}
        stem, n = slug, 1
        while True:
            rel = (conv_dir / f"{stem}{ext}").relative_to(self.root).as_posix() \
                if conv_dir.is_relative_to(self.root) else f"{conv_dir.name}/{stem}{ext}"
            # A path already registered, or a different artifact's live file,
            # is never taken over. An unregistered file at the first-choice
            # path is adopted by _adopt_live_file instead (see below).
            if rel not in taken and (n == 1 or not (self.root / rel).exists()):
                break
            n += 1
            stem = f"{slug}-{n}"
        entry = {
            "id": uuid.uuid4().hex,
            "conversation_id": conv,
            "kind": kind,
            "title": str(title),
            "slug": slug,
            "ext": ext,
            "path": rel,
            "current_version": 0,
            "versions": [],
        }
        if n == 1:
            # Preserve any pre-existing unregistered file as version 1.
            self._adopt_live_file(entry)
        return entry

    def _artifact(
        self, entry: dict[str, Any], record: dict[str, Any], *, created: bool, updated: bool
    ) -> Artifact:
        return Artifact(
            path=self.root / entry["path"],
            conversation_id=entry["conversation_id"],
            kind=entry["kind"],
            title=entry["title"],
            slug=entry["slug"],
            version=int(record["version"]),
            sha256=record["sha256"],
            size=int(record["size"]),
            created=created,
            updated=updated,
        )

    # -- lookups -----------------------------------------------------------

    def get(
        self, kind: str, title: str, *, conversation_id: str | None = None
    ) -> Artifact | None:
        """Current artifact for the key, or None if it was never created."""
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}; got {kind!r}")
        conv = self.conversation_id if conversation_id is None else str(conversation_id)
        with self._lock:
            manifest = self._load_manifest()
            artifact_id = manifest["current"].get(self._key(conv, kind, slugify(title)))
            entry = manifest["artifacts"].get(artifact_id) if artifact_id else None
            if entry is None or not entry.get("versions"):
                return None
            return self._artifact(entry, entry["versions"][-1], created=False, updated=False)

    def history(
        self, kind: str, title: str, *, conversation_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Version chain (oldest first) for the key's current artifact."""
        conv = self.conversation_id if conversation_id is None else str(conversation_id)
        with self._lock:
            manifest = self._load_manifest()
            artifact_id = manifest["current"].get(self._key(conv, kind, slugify(title)))
            entry = manifest["artifacts"].get(artifact_id) if artifact_id else None
            return [dict(v) for v in entry.get("versions", [])] if entry else []

    def list_artifacts(self, conversation_id: str | None = None) -> list[Artifact]:
        """Every registered artifact (all files, including superseded ``new`` ones)."""
        with self._lock:
            manifest = self._load_manifest()
            out = []
            for entry in manifest["artifacts"].values():
                if conversation_id is not None and entry["conversation_id"] != str(conversation_id):
                    continue
                if entry.get("versions"):
                    out.append(self._artifact(entry, entry["versions"][-1],
                                              created=False, updated=False))
            return sorted(out, key=lambda a: (a.conversation_id, a.kind, a.slug, str(a.path)))


def create_or_update(
    kind: str,
    title: str,
    writer: Writer,
    *,
    root: str | Path,
    conversation_id: str = "default",
    new: bool = False,
    ext: str | None = None,
) -> Artifact:
    """Module-level shortcut for ``OneFileRegistry(root, conversation_id)``."""
    return OneFileRegistry(root, conversation_id).create_or_update(
        kind, title, writer, new=new, ext=ext
    )

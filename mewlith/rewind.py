"""Run Rewind: checkpoints for one agent run's risky file writes.

Before a run's first risky write to a file, the file's current bytes are copied
into a per-run checkpoint store (``~/.mewlith/run-checkpoints/<run_id>/``) with a
manifest recording whether it existed and its SHA-256. ``undo(run_id)`` then
restores the run's files to their pre-run state:

* modified files are restored from the snapshot (hash verified afterwards),
* files the run created are removed,
* files the run deleted are restored from the snapshot.

Snapshots are taken once per path per run (the first snapshot wins - that is the
pre-run state). Checkpoints are capped: only the newest ``MAX_RUNS`` runs are
kept, and files larger than ``MAX_FILE_BYTES`` are not copied (the manifest
records them as skipped so an undo can say honestly what it could not restore).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any

MAX_RUNS = 20
MAX_FILE_BYTES = 20_000_000

_PATH_KEYS = ("path", "out", "output", "dest", "destination", "target", "to_path", "folder", "file")


class NoCheckpoint(Exception):
    """Raised when undo is asked for a run that has no checkpoint."""


def store_root() -> Path:
    from mewlith import home

    return home.home() / "run-checkpoints"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def candidate_paths(args: Any) -> list[Path]:
    """Absolute paths a tool call may write to, from its arguments (best effort).

    Only plain string path-like arguments count, and URLs never do. Resolution
    goes through the sandbox, so off-limits paths are simply skipped.
    """
    if not isinstance(args, dict):
        return []
    from mewlith import sandbox

    out: list[Path] = []
    for key in _PATH_KEYS:
        raw = args.get(key)
        if not isinstance(raw, str) or not raw.strip() or "://" in raw:
            continue
        try:
            p = sandbox.resolve(raw, allow_outside=True)
        except Exception:
            continue
        if p not in out:
            out.append(p)
    return out


class Checkpoints:
    """The checkpoint store for agent runs (one manifest per run)."""

    def __init__(self, root: Path | None = None):
        self.root = root or store_root()

    def _dir(self, run_id: str) -> Path:
        safe = "".join(c for c in str(run_id) if c.isalnum() or c in "-_")[:64] or "run"
        return self.root / safe

    def _manifest_path(self, run_id: str) -> Path:
        return self._dir(run_id) / "manifest.json"

    def _load(self, run_id: str) -> dict[str, Any] | None:
        mp = self._manifest_path(run_id)
        if not mp.is_file():
            return None
        try:
            return json.loads(mp.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return None

    def _save(self, run_id: str, manifest: dict[str, Any]) -> None:
        d = self._dir(run_id)
        d.mkdir(parents=True, exist_ok=True)
        (d / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")

    def has(self, run_id: str) -> bool:
        return self._load(run_id) is not None

    def snapshot(self, run_id: str, path: Path) -> dict[str, Any] | None:
        """Record ``path``'s pre-run state for ``run_id`` (first snapshot wins).

        Returns the manifest entry, or None when this path was already recorded.
        """
        path = Path(path)
        manifest = self._load(run_id) or {"run_id": run_id, "created": time.time(), "files": []}
        key = str(path)
        if any(f["path"] == key for f in manifest["files"]):
            return None
        entry: dict[str, Any] = {"path": key, "existed": path.is_file(), "sha256": "", "copy": "",
                                 "skipped": ""}
        if entry["existed"]:
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    entry["skipped"] = f"file larger than {MAX_FILE_BYTES} bytes - not copied"
                else:
                    data = path.read_bytes()
                    entry["sha256"] = _sha(data)
                    name = f"f{len(manifest['files'])}.bin"
                    d = self._dir(run_id)
                    d.mkdir(parents=True, exist_ok=True)
                    (d / name).write_bytes(data)
                    entry["copy"] = name
            except OSError as exc:
                entry["skipped"] = f"could not snapshot: {exc}"
        manifest["files"].append(entry)
        self._save(run_id, manifest)
        self._rotate()
        return entry

    def snapshot_args(self, run_id: str, args: Any) -> list[dict[str, Any]]:
        """Snapshot every candidate path in a tool call's arguments."""
        return [e for p in candidate_paths(args) if (e := self.snapshot(run_id, p)) is not None]

    def runs(self) -> list[str]:
        if not self.root.is_dir():
            return []
        dirs = [d for d in self.root.iterdir() if (d / "manifest.json").is_file()]
        return [d.name for d in sorted(dirs, key=lambda d: d.stat().st_mtime, reverse=True)]

    def latest(self) -> str | None:
        rs = self.runs()
        return rs[0] if rs else None

    def _rotate(self) -> None:
        for old in self.runs()[MAX_RUNS:]:
            shutil.rmtree(self._dir(old), ignore_errors=True)

    def undo(self, run_id: str) -> dict[str, Any]:
        """Restore every file in ``run_id``'s checkpoint to its pre-run state."""
        manifest = self._load(run_id)
        if manifest is None:
            raise NoCheckpoint(f"no checkpoint for run '{run_id}'")
        restored: list[str] = []
        removed: list[str] = []
        problems: list[str] = []
        for entry in reversed(manifest["files"]):
            p = Path(entry["path"])
            if entry.get("skipped"):
                problems.append(f"{p}: {entry['skipped']} (not restored)")
                continue
            if entry["existed"]:
                copy = self._dir(run_id) / entry["copy"]
                if not copy.is_file():
                    problems.append(f"{p}: snapshot copy missing (not restored)")
                    continue
                try:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    data = copy.read_bytes()
                    p.write_bytes(data)
                    if _sha(p.read_bytes()) != entry["sha256"]:
                        problems.append(f"{p}: restored but hash does not match the snapshot")
                    else:
                        restored.append(str(p))
                except OSError as exc:
                    problems.append(f"{p}: {exc}")
            else:
                try:
                    if p.is_file():
                        p.unlink()
                        removed.append(str(p))
                except OSError as exc:
                    problems.append(f"{p}: {exc}")
        return {"run_id": run_id, "restored": restored, "removed": removed, "problems": problems}


def undo(run_id: str | None = None, *, root: Path | None = None) -> dict[str, Any]:
    """Undo one run (the latest checkpointed run when ``run_id`` is None).

    Returns a report dict; ``{"ok": False, "error": ...}`` when there is nothing
    to undo, so callers can refuse cleanly instead of crashing.
    """
    store = Checkpoints(root)
    rid = run_id or store.latest()
    if not rid:
        return {"ok": False, "error": "no checkpoints yet - nothing to undo"}
    try:
        report = store.undo(rid)
    except NoCheckpoint as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": not report["problems"], **report}

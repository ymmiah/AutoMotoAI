"""Trusted producer bridge for the experimental, local-only artifact catalog.

Never discover a file from model prose or arbitrary tool-return paths. A producer
calls capture() around its own authorised output operation. Extra-root files are
not copied by this bridge. It cannot be invoked by the model as a tool.
"""
from __future__ import annotations

import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterator

from mewlith import sandbox
from mewlith.artifact_catalog import ArtifactCatalog, CatalogError


def _regular(fd: int) -> None:
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise CatalogError("Artifact output is not a standalone regular file.")


def _check_windows_handle(fd: int, root: Path, relative: Path) -> None:  # pragma: no cover - Windows only
    from mewlith.native_handles import NativeHandleError, check_windows_handle
    try:
        check_windows_handle(fd, root, relative)
    except NativeHandleError as exc:
        raise CatalogError(str(exc)) from None


@contextmanager
def _open_output(root: Path, relative: Path) -> Iterator[BinaryIO]:
    """Read a trusted producer's exact output, rejecting links and special files.

    POSIX: walk beneath a held directory descriptor with no-follow for each
    component. Windows: verify the actual opened handle against the expected path.
    The existing workspace policy remains responsible for authorising the write.
    """
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    if relative.is_absolute() or not relative.parts or any(x == ".." for x in relative.parts):
        raise CatalogError("Invalid artifact output.")
    fd = None
    parents: list[int] = []
    try:
        if os.name == "nt":
            current = root
            for part in relative.parts:
                current /= part
                st = current.lstat()
                if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                    raise CatalogError("Linked artifact outputs are refused.")
            from mewlith.native_handles import NativeHandleError, open_windows_regular
            try:
                fd = open_windows_regular(root, relative)
            except NativeHandleError as exc:
                raise CatalogError(str(exc)) from None
        else:
            if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
                raise CatalogError("Secure artifact output access is unavailable.")
            dir_flags = flags | os.O_DIRECTORY | os.O_NOFOLLOW
            parents.append(os.open(root, dir_flags))
            for part in relative.parts[:-1]:
                parents.append(os.open(part, dir_flags, dir_fd=parents[-1]))
            fd = os.open(relative.parts[-1], flags | os.O_NOFOLLOW, dir_fd=parents[-1])
        _regular(fd)
        with os.fdopen(fd, "rb") as fh:
            fd = None
            yield fh
    except OSError as exc:
        raise CatalogError("Artifact output could not be safely opened.") from exc
    finally:
        if fd is not None:
            os.close(fd)
        for parent in reversed(parents):
            os.close(parent)


class ArtifactEmitter:
    """One trusted task scope, durable replay, and non-fatal artifact errors."""

    def __init__(self, catalog: ArtifactCatalog, scope_id: str, task_id: str, emit: Callable[[dict[str, Any]], None]):
        self.catalog, self.scope_id, self.task_id = catalog, scope_id, task_id
        self.emit = emit
        self.cursor = catalog.list_scope(scope_id, limit=1)["event_watermark"]
        self.outputs: dict[Path, str] = {}
        self.counter = 0

    def _flush(self) -> None:
        while True:
            events = self.catalog.events(self.scope_id, after=self.cursor)
            for event in events:
                self.cursor = event["seq"]
                if event["artifact"]["task_id"] == self.task_id:
                    self.emit(event)
            if len(events) < 100:
                return

    def _unavailable(self, name: str) -> None:
        # Do not report a false ready card or expose paths/exception strings.
        self.emit({"type": "artifact.unavailable", "name": name, "reason": "Managed file copy unavailable."})

    @contextmanager
    def capture(self, source_tool: str, target: Path) -> Iterator[None]:
        root = sandbox.default_root().resolve()
        try:
            relative = target.relative_to(root)
            if not relative.parts or relative.parts[0] == "scratch" or sandbox.sensitive(target):
                raise ValueError
        except ValueError:
            # Do not read or copy an extra root. Existing producer permission is unchanged.
            yield
            return
        aid = self.outputs.get(relative)
        expected = 0
        try:
            if aid is None:
                self.counter += 1
                record = self.catalog.begin(
                    self.scope_id, f"{self.task_id}:{self.counter}", source_tool, target.name, task_id=self.task_id,
                )
                aid = record["artifact_id"]
            else:
                old = self.catalog.get(self.scope_id, aid)
                expected = old["revision"]["number"] if old["revision"] else 0
            self._flush()
        except (CatalogError, OSError, sqlite3.Error):
            self._unavailable(target.name)
            yield
            return
        try:
            yield
        except BaseException:
            if expected == 0:
                try:
                    self.catalog.fail(self.scope_id, aid, "producer_failed")
                    self._flush()
                except (CatalogError, OSError, sqlite3.Error):
                    self._unavailable(target.name)
            raise
        else:
            try:
                with _open_output(root, relative) as stream:
                    self.catalog.publish(self.scope_id, aid, stream, expected_revision=expected)
                self.outputs[relative] = aid
                self._flush()
            except (CatalogError, OSError, sqlite3.Error):
                if expected == 0:
                    try:
                        self.catalog.fail(self.scope_id, aid, "verification_failed")
                        self._flush()
                    except (CatalogError, OSError, sqlite3.Error):
                        pass
                self._unavailable(target.name)

"""Copy-on-write edit sessions with undo/redo snapshots.

The original file is read once, hashed, and never written.  Edits happen
on in-memory snapshots; saving always writes a new file and refuses to
overwrite the original path.
"""
from __future__ import annotations

import os
import re
import time

from .common import (
    FORMATS, LEGACY, MAX_FILE_BYTES, OLE_MAGIC, EditError,
    UnsupportedError, propose_op, sha256, validate_op,
)
from .handlers import apply_bytes, inspect_bytes, preservation_check

MAX_SNAPSHOTS = 50


def detect_format(path: str, data: bytes) -> str:
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext not in FORMATS:
        raise EditError(
            f"unsupported extension .{ext or '(none)'}; supported: "
            + ", ".join("." + f for f in FORMATS))
    if ext in ("docx", "xlsx", "pptx") and not data.startswith(b"PK\x03\x04"):
        if data.startswith(OLE_MAGIC):
            raise EditError(
                f"this .{ext} file actually holds legacy binary content; "
                f"rename it to the matching legacy extension and convert "
                f"a copy to .{ext} first")
        raise EditError(f"this .{ext} file is not a packaged document")
    if ext == "pdf" and not data.startswith(b"%PDF-"):
        raise EditError("this .pdf file does not start with a PDF header")
    return ext


class EditSession:
    """One document being edited, original preserved throughout."""

    def __init__(self, path: str | None, data: bytes, fmt: str):
        if len(data) > MAX_FILE_BYTES:
            raise EditError("file is larger than the safety limit")
        self.path = os.path.abspath(path) if path else None
        self.fmt = fmt
        self._original = bytes(data)
        self.original_hash = sha256(self._original)
        self._snapshots: list[dict] = [
            self._snapshot("original", self._original)]
        self._index = 0

    # -- construction ------------------------------------------------------
    @classmethod
    def open(cls, path: str) -> "EditSession":
        with open(path, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
        fmt = detect_format(path, data)
        session = cls(path, data, fmt)
        session.inspect()  # fail early on a broken document
        return session

    @classmethod
    def from_bytes(cls, fmt: str, data: bytes,
                   name: str = "document") -> "EditSession":
        if fmt not in FORMATS:
            raise EditError(f"unknown format: {fmt!r}")
        detect_format(f"{name}.{fmt}", data)
        session = cls(None, data, fmt)
        session.inspect()
        return session

    # -- state -------------------------------------------------------------
    @staticmethod
    def _snapshot(label: str, data: bytes) -> dict:
        return {"label": label, "data": bytes(data), "hash": sha256(data),
                "bytes": len(data), "at": time.time()}

    @property
    def current(self) -> bytes:
        return self._snapshots[self._index]["data"]

    @property
    def current_hash(self) -> str:
        return self._snapshots[self._index]["hash"]

    @property
    def dirty(self) -> bool:
        return self.current_hash != self.original_hash

    def history(self) -> list[dict]:
        return [{"label": s["label"], "hash": s["hash"][:12],
                 "bytes": s["bytes"],
                 "current": idx == self._index}
                for idx, s in enumerate(self._snapshots)]

    def inspect(self) -> dict:
        info = inspect_bytes(self.fmt, self.current)
        info["original_hash"] = self.original_hash
        info["current_hash"] = self.current_hash
        info["dirty"] = self.dirty
        return info

    def placeholders(self) -> list[str]:
        return self.inspect().get("placeholders", [])

    # -- editing -----------------------------------------------------------
    def apply(self, op: dict) -> dict:
        """Validate and apply one structured operation.

        The result is checked for preservation before it is accepted;
        a failed check rolls the edit back and raises.
        """
        clean = validate_op(op, self.fmt)  # legacy raises convert-only
        before = self.current
        after, detail = apply_bytes(self.fmt, before, clean)
        preservation = preservation_check(self.fmt, before, after,
                                          clean, detail)
        if not preservation["ok"]:
            failed = [c for c in preservation["checks"]
                      if c["status"] == "fail"]
            raise EditError(
                "edit rolled back, preservation check failed: "
                + "; ".join(f"{c['name']} ({c['detail']})" for c in failed))
        # Drop any redo branch, then push the new snapshot.
        del self._snapshots[self._index + 1:]
        self._snapshots.append(self._snapshot(clean["type"], after))
        if len(self._snapshots) > MAX_SNAPSHOTS:
            del self._snapshots[1]  # keep the original snapshot at [0]
        self._index = len(self._snapshots) - 1
        return {"op": clean, "detail": detail,
                "preservation": preservation,
                "hash": self.current_hash,
                "original_hash": self.original_hash}

    def ask(self, ask: str, adviser=None) -> dict:
        """Apply a plain-language ask.

        Deterministic parsing first.  An optional model adviser may
        propose a structured operation when parsing fails; the proposal
        passes the same validation and preservation gates as any other
        operation, and bad advice is discarded.
        """
        op, source = propose_op(ask, self.fmt, adviser=adviser)
        result = self.apply(op)
        result["source"] = source
        return result

    def undo(self) -> dict:
        if self._index == 0:
            raise EditError("nothing to undo")
        self._index -= 1
        return {"label": self._snapshots[self._index]["label"],
                "hash": self.current_hash}

    def redo(self) -> dict:
        if self._index >= len(self._snapshots) - 1:
            raise EditError("nothing to redo")
        self._index += 1
        return {"label": self._snapshots[self._index]["label"],
                "hash": self.current_hash}

    # -- checks and saving ---------------------------------------------------
    def export_check(self, publish: bool = False) -> dict:
        return export_check(self.fmt, self.current, publish=publish,
                            original_hash=self.original_hash,
                            original_path=self.path)

    def publish_check(self) -> dict:
        return self.export_check(publish=True)

    def save_as(self, out_path: str, force: bool = False) -> dict:
        """Write the current snapshot to a *new* file.

        Refuses to overwrite the original, and refuses to write when the
        export check fails (unless force=True is passed explicitly).
        """
        out_abs = os.path.abspath(out_path)
        if self.path and out_abs == self.path:
            raise EditError(
                "refusing to overwrite the original; choose a new path")
        if os.path.splitext(out_abs)[1].lower().lstrip(".") != self.fmt:
            raise EditError(
                f"output must keep the .{self.fmt} extension; "
                "format conversion is a separate step")
        check = self.export_check()
        if not check["ok"] and not force:
            failed = [c for c in check["checks"] if c["status"] == "fail"]
            raise EditError(
                "export check failed, nothing written: "
                + "; ".join(f"{c['name']} ({c['detail']})" for c in failed))
        parent = os.path.dirname(out_abs)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = out_abs + ".tmp-mewlith"
        with open(tmp, "wb") as handle:
            handle.write(self.current)
        os.replace(tmp, out_abs)
        # Prove the original on disk is untouched.
        if self.path and os.path.exists(self.path):
            with open(self.path, "rb") as handle:
                if sha256(handle.read()) != self.original_hash:
                    raise EditError(
                        "the original file changed on disk during editing; "
                        "the copy was still written, please investigate")
        return {"path": out_abs, "hash": self.current_hash,
                "original_hash": self.original_hash,
                "export_check": check}


def export_check(fmt: str, data: bytes, publish: bool = False,
                 original_hash: str | None = None,
                 original_path: str | None = None) -> dict:
    """Export / publish readiness checks for one document.

    Export blocks on structural problems.  Publish additionally blocks
    on unfilled placeholders, macros, external links and script content.
    Warnings never block; they are reported plainly.
    """
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    if fmt in LEGACY:
        add("editable format", "fail" if publish else "warn",
            f".{fmt} is convert-only; convert a copy to .{LEGACY[fmt]} "
            "before publishing")
        info = inspect_bytes(fmt, data)
        add("legacy container", "pass" if info["legacy_container"] else "warn",
            info["note"])
        return {"ok": all(c["status"] != "fail" for c in checks),
                "publish": publish, "checks": checks}

    try:
        info = inspect_bytes(fmt, data)
        add("structure readable", "pass",
            f".{fmt} structure parsed cleanly")
    except EditError as exc:
        add("structure readable", "fail", str(exc))
        return {"ok": False, "publish": publish, "checks": checks}

    if fmt in ("docx", "xlsx", "pptx"):
        add("package parts", "pass", f"{len(info.get('parts', []))} parts")
        add("metadata part",
            "pass" if "docProps/core.xml" in info.get("parts", [])
            else "warn",
            "core metadata present"
            if "docProps/core.xml" in info.get("parts", [])
            else "no core metadata part")
    placeholders = info.get("placeholders", [])
    if placeholders:
        add("placeholders filled", "fail" if publish else "warn",
            "unfilled: " + ", ".join("{{" + p + "}}" for p in placeholders))
    else:
        add("placeholders filled", "pass", "none remaining")
    add("content present", "warn" if info.get("empty") else "pass",
        "document looks empty" if info.get("empty") else "has content")
    if info.get("has_macros"):
        add("macros", "fail" if publish else "warn",
            "macro part present; review before sharing")
    if info.get("external_links"):
        add("external links", "fail" if publish else "warn",
            "links to other files: " + ", ".join(info["external_links"]))
    if info.get("tracked_changes"):
        add("tracked changes", "warn",
            f"{info['tracked_changes']} tracked change(s) still present")
    if info.get("has_comments"):
        add("comments", "warn", "comment parts present")
    if info.get("notes_parts"):
        add("speaker notes", "warn",
            f"{len(info['notes_parts'])} notes part(s) will be shared too")
    if fmt == "pdf":
        add("end-of-file marker", "pass" if info["has_eof"] else "fail",
            "present" if info["has_eof"] else "missing; file may be cut off")
        add("pages", "pass" if info["pages"] else "fail",
            f"{info['pages']} page(s)")
        if info["has_javascript"]:
            add("script content", "fail" if publish else "warn",
                "script actions present; review before sharing")
        if info["has_embedded_files"]:
            add("embedded files", "warn", "embedded file parts present")
        if info["encrypted"]:
            add("encryption", "warn",
                "encrypted; readers will need the password")
    if fmt == "csv":
        if info["ragged_rows"]:
            add("row widths", "warn",
                "ragged rows: " + ", ".join(map(str, info["ragged_rows"])))
        else:
            add("row widths", "pass", "all rows the same width")
        if info["formula_like_cells"]:
            add("formula-like cells", "warn",
                "cells starting with =, + or @ can act as formulas when "
                "opened in a spreadsheet: "
                + ", ".join(info["formula_like_cells"]))
    if original_path and original_hash and os.path.exists(original_path):
        with open(original_path, "rb") as handle:
            unchanged = sha256(handle.read()) == original_hash
        add("original preserved", "pass" if unchanged else "fail",
            "original file hash unchanged" if unchanged
            else "original file changed on disk")
    return {"ok": all(c["status"] != "fail" for c in checks),
            "publish": publish, "checks": checks}


def convert_legacy(fmt: str, data: bytes, converter) -> EditSession:
    """Convert a legacy document through a host-supplied converter.

    The converter callable receives (fmt, data) and must return
    (new_fmt, new_data) where new_fmt is the modern counterpart.  No
    converter is bundled and none is guessed at; without one, legacy
    files stay convert-only.
    """
    if fmt not in LEGACY:
        raise EditError(f".{fmt} is not a legacy format")
    if converter is None:
        raise UnsupportedError(
            f"no converter supplied; .{fmt} is convert-only here")
    new_fmt, new_data = converter(fmt, data)
    if new_fmt != LEGACY[fmt]:
        raise EditError(
            f"converter returned .{new_fmt}, expected .{LEGACY[fmt]}")
    return EditSession.from_bytes(new_fmt, new_data)

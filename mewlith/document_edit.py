"""Edit a document in its own format, without ever touching the original.

The Documents screen can open a .docx, .txt, .md, .csv, .xlsx, .pptx or .pdf
file and change it with a dedicated editor for that format (see
``mewlith.edit_formats``): replace text, fill {{placeholders}}, set a cell,
add a slide, append a PDF page, and so on. Every accepted edit is a validated
structured operation (or a plain ask parsed deterministically into one), is
checked for preservation, and updates the *same* edited file in the
documents folder (version chain kept; never a new file per edit). The file the person opened is only read, is pinned by its SHA-256,
and is re-hashed afterwards to prove it is unchanged.

Legacy .doc, .xls and .ppt files are convert-only: they are recognised and
reported plainly, every edit is refused with conversion guidance, and no
converter is bundled or guessed at. Publish checks block on unfilled
placeholders, macros, external links and script content before sharing.
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from mewlith.document_workspace import _allowed_source, _folder, _root
from mewlith.one_file import OneFileRegistry
from mewlith.edit_formats import (
    ASK_EXAMPLES, FORMATS, LEGACY, MODERN, ConvertOnlyError, EditError,
    EditSession, detect_format_info, sha256,
)
from mewlith.edit_formats.common import ALLOWED_OPS
from mewlith.visual_studio import _auth

router = APIRouter(prefix="/api/documents/edit", tags=["document-edit"])

LABELS = {
    "docx": "Document", "txt": "Text file", "md": "Markdown file",
    "csv": "CSV spreadsheet", "xlsx": "Spreadsheet",
    "pptx": "Slides", "pdf": "PDF",
    "doc": "Legacy document", "xls": "Legacy spreadsheet",
    "ppt": "Legacy slides",
}
NOTES = {
    "docx": "Edited in place in the package: styles, tables, headers and pictures are kept as they are.",
    "txt": "Encoding mark and line endings are kept.",
    "md": "Headings, links and tables stay as written.",
    "csv": "The delimiter is kept; quoting is tidied to the minimum needed.",
    "xlsx": "Other sheets, formulas and merged cells are untouched.",
    "pptx": "Layouts and theme carry over; a new slide is cloned from the last one.",
    "pdf": "Append-only: a new page is added and the original pages stay byte-for-byte. "
           "In-place text editing is refused rather than risk corrupting the page.",
}
_SHA = re.compile(r"^[0-9a-f]{64}$")

# One Files place: every detected format routes to its dedicated editor,
# each with manual controls and a plain-words/AI ask.
EDITORS = {
    "docx": "document", "txt": "document", "md": "document",
    "csv": "spreadsheet", "xlsx": "spreadsheet", "xls": "spreadsheet",
    "pptx": "slides", "ppt": "slides", "pdf": "pdf", "doc": "document",
}
EDITOR_LABELS = {"document": "Document editor",
                 "spreadsheet": "Spreadsheet editor",
                 "slides": "Slides editor", "pdf": "PDF editor"}
MANUAL = {
    "docx": ["Replace text", "Fill gaps", "Add paragraph", "Add heading"],
    "txt": ["Replace text", "Fill gaps", "Add line"],
    "md": ["Replace text", "Fill gaps", "Add heading"],
    "csv": ["Set a cell", "Add a row", "Fill gaps"],
    "xlsx": ["Set a cell", "Add a row", "Fill gaps"],
    "pptx": ["Set slide title", "Add slide", "Fill gaps"],
    "pdf": ["Append a page"],
    "doc": [], "xls": [], "ppt": [],
}


class PathIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., min_length=1, max_length=600)
    sha256: str | None = Field(None, max_length=64)


class ApplyIn(PathIn):
    ask: str | None = Field(None, min_length=1, max_length=4_000)
    op: dict[str, Any] | None = None


class CheckIn(PathIn):
    publish: bool = False


def _open(body: PathIn) -> tuple[Any, str, EditSession]:
    """Allowed source + hash pin + a session over its bytes (never the file)."""
    source = _allowed_source(body.path)
    if source.name.endswith(".document.json"):
        raise HTTPException(422, "That is a Documents draft; edit it on the page instead.")
    data = source.read_bytes()
    try:
        detection = detect_format_info(source.name, data)
        fmt = detection["format"]
    except EditError as exc:
        raise HTTPException(422, str(exc)) from None
    if body.sha256 is not None:
        if not _SHA.match(body.sha256):
            raise HTTPException(422, "invalid SHA-256 precondition")
        if sha256(data) != body.sha256:
            raise HTTPException(409, "This file changed since you opened it. Open it again before editing.")
    try:
        session = EditSession.from_bytes(fmt, data, name=source.stem)
    except EditError as exc:
        raise HTTPException(422, str(exc)) from None
    return source, fmt, session, detection


def _inspect(session: EditSession) -> dict[str, Any]:
    info = dict(session.inspect())
    if isinstance(info.get("text"), str):  # PDF extracted text can be long
        info["text"] = info["text"][:30_000]
    if isinstance(info.get("parts"), list):
        info["parts"] = info["parts"][:200]
    return info


def _summary(source: Any, fmt: str, session: EditSession,
             detection: dict | None = None) -> dict[str, Any]:
    return {
        "path": source.relative_to(_root()).as_posix(),
        "name": source.name,
        "format": fmt,
        "editor": EDITORS[fmt],
        "editor_label": EDITOR_LABELS[EDITORS[fmt]],
        "detection": detection or {"format": fmt, "extension": fmt,
                                    "basis": "extension", "mismatch": False},
        "manual_options": MANUAL[fmt],
        "label": LABELS[fmt],
        "note": NOTES.get(fmt, ""),
        "editable": fmt in MODERN,
        "convert_only": fmt in LEGACY,
        "convert_to": LEGACY.get(fmt),
        "sha256": session.original_hash,
        "operations": sorted(ALLOWED_OPS.get(fmt, set())),
        "inspect": _inspect(session),
        "placeholders": session.placeholders(),
        "export_check": session.export_check(),
        "publish_check": session.publish_check(),
        "message": ((f"This file is really a .{fmt} file, so we opened it in the "
                     f"{EDITOR_LABELS[EDITORS[fmt]]}. " if detection and detection["mismatch"] else "")
                    + ("Convert a copy to ." + LEGACY[fmt] + " first, then edit that copy here. "
                    "The original ." + fmt + " is never modified."
                    if fmt in LEGACY else
                    "Edits are saved as a new copy; your original file is never modified.")),
    }


@router.get("/formats")
def list_formats(request: Request) -> dict[str, Any]:
    _auth(request)
    return {
        "formats": [{
            "format": fmt, "label": LABELS[fmt], "extension": "." + fmt,
            "editable": fmt in MODERN, "convert_only": fmt in LEGACY,
            "convert_to": LEGACY.get(fmt), "note": NOTES.get(fmt, ""),
            "editor": EDITORS[fmt], "editor_label": EDITOR_LABELS[EDITORS[fmt]],
            "manual_options": MANUAL[fmt],
            "operations": sorted(ALLOWED_OPS.get(fmt, set())),
        } for fmt in FORMATS],
        "ask_examples": ASK_EXAMPLES,
    }


@router.post("/inspect")
def inspect_document(body: PathIn, request: Request) -> dict[str, Any]:
    _auth(request)
    source, fmt, session, detection = _open(body)
    return _summary(source, fmt, session, detection)


@router.post("/check")
def check_document(body: CheckIn, request: Request) -> dict[str, Any]:
    _auth(request)
    source, fmt, session, detection = _open(body)
    check = session.export_check(publish=body.publish)
    return {"path": source.relative_to(_root()).as_posix(), "format": fmt,
            "sha256": session.original_hash, **check}


@router.post("/apply")
def apply_edit(body: ApplyIn, request: Request) -> dict[str, Any]:
    """One edit -> the same edited file, updated. Original stays read-only.

    One-file rule: repeated edits update the same artifact (version chain
    kept), never a new file each time, unless the person asks for a new one.
    """
    _auth(request)
    if bool(body.ask) == bool(body.op):
        raise HTTPException(422, "Send exactly one of a plain ask or a structured operation.")
    source, fmt, session, detection = _open(body)
    try:
        result = session.ask(body.ask) if body.ask else session.apply(body.op or {})
    except ConvertOnlyError as exc:
        raise HTTPException(422, {"code": "convert_only", "convert_to": exc.convert_to,
                                  "message": str(exc)}) from None
    except EditError as exc:
        raise HTTPException(422, str(exc)) from None
    stem = source.stem[:-7] if source.stem.endswith("-edited") else source.stem
    artifact = OneFileRegistry(_folder(), "files").create_or_update(
        EDITORS[fmt], stem + "-edited", session.current, ext="." + fmt)
    target = artifact.path
    # Prove the original on disk is untouched before reporting success.
    if sha256(source.read_bytes()) != session.original_hash:
        raise HTTPException(409, "The original file changed on disk during editing; "
                                 "the edited copy was still saved, please check the original.")
    out = _summary(target, fmt, EditSession.from_bytes(fmt, session.current, name=target.stem))
    out.update({
        "original_path": source.relative_to(_root()).as_posix(),
        "original_sha256": session.original_hash,
        "original_preserved": True,
        "op": result["op"], "detail": result["detail"],
        "preservation": result["preservation"],
        "source": result.get("source", "operation"),
        "message": f"Updated your .{fmt} file (version {artifact.version}); the original was not modified.",
        "version": artifact.version, "same_file": not artifact.created,
    })
    return out

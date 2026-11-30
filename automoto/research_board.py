"""Research Studio V2 — cross-claim evidence board.

A board gathers the human-labelled matrix rows of several saved comparison
snapshots into one read-only view. It REFERENCES snapshots; it never copies
their full text and never rewrites them. Each edge records the comparison
path and SHA-256 it came from, so drift in a referenced snapshot is
detectable when the board is opened.

Boards are create-only immutable snapshots in the same private
``artifacts/research/`` folder as studio projects and plans, under the same
size and count limits. Stance labels are human-assigned in the comparisons;
this module assigns none, extracts no claims automatically, and performs no
automatic contradiction detection.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from automoto import document_workspace, research_comparison, research_studio
from automoto.visual_studio import _auth

router = APIRouter(prefix="/api/research/studio/board", tags=["research-board"])
SCHEMA = "research-board-v1"
BOARD_FILE = re.compile(r"^research-board-[0-9a-f]{24}\.research\.json$")
COMPARISON_PREFIX = "artifacts/research/comparisons/"
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SHA = re.compile(r"^[0-9a-f]{64}$")
STANCE = ("supports", "contradicts", "uncertain", "unreviewed")
MAX_BOARD = 150_000
MAX_BOARDS = 150
MAX_COMPARISONS = 50
MAX_EDGES = 500


class BoardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., min_length=3, max_length=120)
    comparisons: list[str] = Field(..., min_length=1)

    @model_validator(mode="after")
    def valid_board(self):
        if not self.title.strip() or CONTROL.search(self.title):
            raise ValueError("Research board title must contain printable text.")
        if len(set(self.comparisons)) != len(self.comparisons):
            raise ValueError("Each comparison may be referenced only once per board.")
        return self


def _file(raw: str) -> Path:
    prefix = "artifacts/research/"
    if not isinstance(raw, str) or len(raw) > 110 or not raw.startswith(prefix):
        raise HTTPException(403, "Only saved private research boards can be opened.")
    name = raw[len(prefix):]
    if not BOARD_FILE.fullmatch(name):
        raise HTTPException(403, "Invalid saved research board name.")
    file = research_studio._folder() / name
    if file.is_symlink() or not file.is_file():
        raise HTTPException(404, "Saved research board not found.")
    return file


def _read(path: Path) -> dict:
    if path.stat().st_size > MAX_BOARD:
        raise HTTPException(413, "Saved research board exceeds the safe limit.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise ValueError("Unsupported research board schema.")
        if not isinstance(data.get("created_at"), str):
            raise ValueError("Research board has no creation time.")
        board = data["board"]
        if not isinstance(board, dict) or not isinstance(board.get("title"), str):
            raise ValueError("Research board has no title.")
        comparisons = board["comparisons"]
        edges = board["edges"]
        if (not isinstance(comparisons, list) or not 1 <= len(comparisons) <= MAX_COMPARISONS
                or not isinstance(edges, list) or len(edges) > MAX_EDGES):
            raise ValueError("Research board references are out of bounds.")
        for ref in comparisons:
            if (not isinstance(ref, dict) or not isinstance(ref.get("path"), str)
                    or not isinstance(ref.get("sha256"), str)
                    or not SHA.fullmatch(ref["sha256"])):
                raise ValueError("Research board comparison reference is malformed.")
        for edge in edges:
            if (not isinstance(edge, dict)
                    or not isinstance(edge.get("claim"), str)
                    or not isinstance(edge.get("source"), str)
                    or edge.get("stance") not in STANCE
                    or isinstance(edge.get("confidence"), bool)
                    or not isinstance(edge.get("confidence"), (int, float))
                    or not isinstance(edge.get("confidence_band"), str)
                    or not isinstance(edge.get("excerpt_index"), int)
                    or isinstance(edge.get("excerpt_index"), bool)
                    or not isinstance(edge.get("comparison_path"), str)
                    or not isinstance(edge.get("comparison_sha256"), str)
                    or not SHA.fullmatch(edge["comparison_sha256"])
                    or not isinstance(edge.get("retraction_flag"), bool)):
                raise ValueError("Research board edge is malformed.")
        return data
    except (UnicodeError, OSError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(422, "Saved research board is corrupt.") from None


def _comparison_file(raw: str) -> Path:
    """Resolve a referenced comparison snapshot for a board build.

    A path outside the comparisons folder is refused (403). A missing or
    unreadable file fails the build (422): a board is never built over a
    snapshot that cannot be read.
    """
    if (not isinstance(raw, str) or not raw.startswith(COMPARISON_PREFIX)
            or not research_comparison.NAME.fullmatch(raw[len(COMPARISON_PREFIX):])):
        raise HTTPException(403, "Only saved private research comparisons can be added to a board.")
    file = research_comparison._folder() / raw[len(COMPARISON_PREFIX):]
    if file.is_symlink() or not file.is_file():
        raise HTTPException(422, f"Referenced comparison cannot be read: {raw}")
    return file


def _comparison_edges(file: Path, path: str, sha256: str) -> list[dict]:
    """One edge per matrix row of a saved comparison snapshot.

    Stance is taken as human-labelled in the snapshot; ``unreviewed`` rows
    are included with that stance, which marks them as unreviewed.
    """
    try:
        raw = file.read_bytes()
        entry = json.loads(raw.decode("utf-8"))
        if not isinstance(entry, dict) or entry.get("schema") != research_comparison.SCHEMA:
            raise ValueError("Unsupported comparison schema.")
        report = entry["report"]
        claim = report["claim"]
        matrix = report["matrix"]
        if not isinstance(claim, str) or not claim.strip() or not isinstance(matrix, list):
            raise ValueError("Comparison report is malformed.")
        edges = []
        for index, row in enumerate(matrix):
            if (not isinstance(row, dict) or not isinstance(row.get("source"), str)
                    or row.get("stance") not in STANCE
                    or isinstance(row.get("confidence"), bool)
                    or not isinstance(row.get("confidence"), (int, float))
                    or not isinstance(row.get("confidence_band"), str)):
                raise ValueError("Comparison matrix row is malformed.")
            edges.append({
                "claim": claim, "source": row["source"], "stance": row["stance"],
                "confidence": row["confidence"], "confidence_band": row["confidence_band"],
                "excerpt_index": index, "comparison_path": path,
                "comparison_sha256": sha256,
                "retraction_flag": row.get("retraction_flag") is True,
            })
        return edges
    except (UnicodeError, OSError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(422, f"Referenced comparison cannot be read: {path}") from None


def _referenced_changed(board: dict) -> list[str]:
    """Paths whose referenced comparison file drifted since the board was built.

    Opening is a read: drift is reported, never failed.
    """
    changed = []
    for ref in board["comparisons"]:
        try:
            file = _comparison_file(ref["path"])
            if document_workspace._sha(file) != ref["sha256"]:
                changed.append(ref["path"])
        except HTTPException:
            changed.append(ref["path"])
    return changed


@router.get("/list")
def list_boards(request: Request):
    _auth(request)
    folder = research_studio._folder()
    if not folder.is_dir():
        return {"boards": []}
    boards = []
    for file in sorted(folder.iterdir(), key=lambda p: p.name, reverse=True):
        if not BOARD_FILE.fullmatch(file.name) or file.is_symlink() or not file.is_file():
            continue
        try:
            data = _read(file)
        except HTTPException:
            continue
        board = data["board"]
        boards.append({
            "path": "artifacts/research/" + file.name,
            "title": board["title"], "created_at": data["created_at"],
            "comparison_count": len(board["comparisons"]),
            "edge_count": len(board["edges"]),
        })
        if len(boards) == MAX_BOARDS:
            break
    return {"boards": boards}


@router.get("/open")
def open_board(request: Request, path: str):
    _auth(request)
    data = _read(_file(path))
    board = data["board"]
    return {
        "path": path, "board": board, "saved_at": data["created_at"],
        "referenced_changed": _referenced_changed(board),
        "historical_snapshot": True, "create_only": True,
        "human_labelled": True, "automatic_contradiction_detection": False,
        "warning": ("A board references saved comparisons; it is not new evidence. "
                    "A changed reference means the comparison moved after this board was built."),
    }


@router.post("/build")
def build_board(body: BoardIn, request: Request):
    _auth(request)
    if len(body.comparisons) > MAX_COMPARISONS:
        raise HTTPException(413, "A research board covers at most 50 comparisons.")
    folder = research_studio._folder(create=True)
    count = sum(1 for item in folder.iterdir()
                if item.is_file() and not item.is_symlink()
                and BOARD_FILE.fullmatch(item.name))
    if count >= MAX_BOARDS:
        raise HTTPException(413, "Research board limit reached (150 saved boards).")
    comparisons = []
    edges: list[dict] = []
    for path in body.comparisons:
        file = _comparison_file(path)
        sha256 = document_workspace._sha(file)
        comparisons.append({"path": path, "sha256": sha256})
        edges.extend(_comparison_edges(file, path, sha256))
        if len(edges) > MAX_EDGES:
            raise HTTPException(413, "A research board covers at most 500 edges.")
    payload = {
        "schema": SCHEMA,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "board": {
            "title": body.title.strip(),
            "comparisons": comparisons,
            "edges": edges,
        },
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_BOARD:
        raise HTTPException(413, "Research board exceeds the 150 KB limit.")
    target = folder / f"research-board-{secrets.token_hex(12)}.research.json"
    document_workspace._atomic_file(target, raw)
    return {
        "path": "artifacts/research/" + target.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "comparison_count": len(comparisons), "edge_count": len(edges),
        "create_only": True, "human_labelled": True,
        "automatic_contradiction_detection": False,
        "warning": ("A board references saved comparisons; it is not new evidence. "
                    "Open it later to check whether any reference has changed."),
    }

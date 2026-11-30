"""Research Studio V1 — private, evidence-first projects over existing document retrieval.

Not a new crawler or AI source generator. Reuses the Document Assistant's
checksum-pinned, bounded local extraction; only verified source excerpts are
persisted. No browsing, external model, source-file modification or citations
constructed from guessed bibliographic details.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from automoto import document_research, document_workspace
from automoto.visual_studio import _auth

router = APIRouter(prefix="/api/research/studio", tags=["research-studio"])
PROJECT_FILE = re.compile(r"^research-[0-9a-f]{24}\.research\.json$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
MAX_PROJECT = 65_000
MAX_PROJECTS = 150
MAX_HISTORY = 150
SCHEMA = "research-studio-v1"
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., min_length=3, max_length=120)
    question: str = Field(..., min_length=3, max_length=320)
    notes: str = Field("", max_length=1400)
    # Ephemeral projects take 1 to 5 pinned sources. With use_index the
    # project searches the persistent V8 document index instead: up to 50
    # pinned sources, or the whole live index when the list is empty.
    sources: list[document_research.PinnedSource] = Field(..., min_length=0, max_length=50)
    mode: Literal["evidence", "outline"] = "evidence"
    use_index: bool = False

    @model_validator(mode="after")
    def valid_project(self):
        if (not self.title.strip() or not self.question.strip()
                or CONTROL.search(self.title) or CONTROL.search(self.question)
                or CONTROL.search(self.notes)):
            raise ValueError("Research title, question and notes must be printable.")
        if not self.use_index and not 1 <= len(self.sources) <= 5:
            raise ValueError("Ephemeral research takes 1 to 5 sources; "
                             "index sources first and use use_index for larger sets.")
        if len({source.path for source in self.sources}) != len(self.sources):
            raise ValueError("Research sources must be distinct.")
        return self


def _folder(create: bool = False) -> Path:
    root = document_workspace._root()
    parent = root / "artifacts"
    folder = parent / "research"
    if parent.is_symlink() or folder.is_symlink():
        raise HTTPException(403, "Research storage may not be a symlink.")
    if create:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.exists() and (not folder.is_dir() or not folder.resolve().is_relative_to(root)):
        raise HTTPException(403, "Research storage must remain in your private workspace.")
    return folder


def _file(raw: str) -> Path:
    prefix = "artifacts/research/"
    if not isinstance(raw, str) or len(raw) > 110 or not raw.startswith(prefix):
        raise HTTPException(403, "Only saved private research projects can be opened.")
    name = raw[len(prefix):]
    if not PROJECT_FILE.fullmatch(name):
        raise HTTPException(403, "Invalid saved research project name.")
    file = _folder() / name
    if file.is_symlink() or not file.is_file():
        raise HTTPException(404, "Saved research project not found.")
    return file


def _read(path: Path) -> dict:
    if path.stat().st_size > MAX_PROJECT:
        raise HTTPException(413, "Saved research project exceeds the safe limit.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise ValueError("Unsupported research schema.")
        # V2 versioned history: optional snapshot fields. Old snapshots
        # without them stay readable (version defaults to 1, parent None);
        # a present field with the wrong type is corruption, not a default.
        version = data.get("version", 1)
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError("Research snapshot version is invalid.")
        for key in ("parent_path", "parent_sha256"):
            value = data.get(key)
            if value is not None and not isinstance(value, str):
                raise ValueError("Research snapshot parent link is invalid.")
        parent_sha = data.get("parent_sha256")
        if parent_sha is not None and not SHA256.fullmatch(parent_sha):
            raise ValueError("Research snapshot parent checksum is invalid.")
        project = ProjectIn.model_validate(data["project"])
        evidence = data["result"]
        if not isinstance(evidence, dict) or not isinstance(evidence.get("evidence"), list):
            raise ValueError("Research evidence is malformed.")
        count = evidence.get("source_count")
        if (not isinstance(count, int) or isinstance(count, bool) or count < 0
                or not evidence.get("read_only")):
            raise ValueError("Research source count is inconsistent.")
        if project.use_index:
            # Index search reports live sources only: stale pinned sources
            # are excluded, and an empty source list searches the whole
            # live index, so the count may be below the pinned list.
            if project.sources and count > len(project.sources):
                raise ValueError("Research source count is inconsistent.")
        elif count != len(project.sources):
            raise ValueError("Research source count is inconsistent.")
        return data
    except (UnicodeError, OSError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(422, "Saved research project is corrupt.") from None


def _status(project: ProjectIn) -> list[dict]:
    sources = []
    for src in project.sources:
        try:
            path = document_research._source_path(src.path)
            state = ("current" if document_workspace._sha(path) == src.sha256
                     else "changed")
        except (HTTPException, OSError, UnicodeError):
            state = "missing_or_unavailable"
        sources.append({"path": src.path, "sha256": src.sha256, "status": state})
    return sources


def _evaluate(project: ProjectIn, request: Request) -> dict:
    # Reuse the existing source extraction, source hashing, excerpt positioning,
    # lexical retrieval and no-invented-citation safeguards verbatim. With
    # use_index the persistent V8 index is searched instead of re-extracting
    # the pinned sources on every request.
    query = document_research.ResearchIn(
        query=project.question, sources=project.sources, mode=project.mode,
        use_index=project.use_index)
    return document_research.query_documents(query, request)


# -- V2 versioned history (shared by studio projects and plans) -------------

def _version_of(data: dict) -> int:
    """Snapshot version; old snapshots without the field are version 1."""
    version = data.get("version", 1)
    return version if isinstance(version, int) and not isinstance(version, bool) else 1


def _truncate(value):
    """A changed diff value, capped at 200 characters for string-like data."""
    if isinstance(value, str):
        return value[:200]
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))[:200]
    return value


def _diff_walk(a, b, prefix: str, added: list[str], removed: list[str],
               changed: list[dict]) -> None:
    """Deterministic recursive walk; dotted paths, lists indexed by position."""
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            child = f"{prefix}.{key}" if prefix else str(key)
            if key not in a:
                added.append(child)
            elif key not in b:
                removed.append(child)
            else:
                _diff_walk(a[key], b[key], child, added, removed, changed)
    elif isinstance(a, list) and isinstance(b, list):
        for index in range(max(len(a), len(b))):
            child = f"{prefix}.{index}"
            if index >= len(a):
                added.append(child)
            elif index >= len(b):
                removed.append(child)
            else:
                _diff_walk(a[index], b[index], child, added, removed, changed)
    elif a != b:
        changed.append({"path": prefix, "old": _truncate(a), "new": _truncate(b)})


def _snapshot_diff(first: dict, second: dict) -> dict:
    """Diff two snapshot entries, excluding identity and version metadata."""
    excluded = {"created_at", "path", "sha256", "parent_path", "parent_sha256", "version"}
    clean_first = {k: v for k, v in first.items() if k not in excluded}
    clean_second = {k: v for k, v in second.items() if k not in excluded}
    added: list[str] = []
    removed: list[str] = []
    changed: list[dict] = []
    _diff_walk(clean_first, clean_second, "", added, removed, changed)
    changed.sort(key=lambda item: item["path"])
    return {"added": sorted(added), "removed": sorted(removed), "changed": changed}


def _history_chain(start: Path, resolve, read) -> dict:
    """Walk the parent_path chain from ``start``, newest first.

    Each parent's SHA-256 is verified against the checksum the child
    recorded before the parent is trusted. A missing parent, a parent
    without a recorded checksum, a checksum mismatch, or a repeated link
    is a broken chain and fails 409 naming the link. The chain is capped
    at 150 entries.
    """
    entries: list[dict] = []
    seen: set[str] = set()
    current: Path | None = start
    expected_sha: str | None = None
    while current is not None:
        rel = current.relative_to(document_workspace._root()).as_posix()
        if current.name in seen:
            raise HTTPException(
                409, f"Version history link is broken: snapshot {rel} repeats.")
        seen.add(current.name)
        try:
            data = read(current)
        except HTTPException as exc:
            if expected_sha is None:
                raise
            raise HTTPException(
                409, f"Version history link is broken: parent snapshot "
                     f"{rel} cannot be read ({exc.detail}).") from None
        actual_sha = document_workspace._sha(current)
        if expected_sha is not None and actual_sha != expected_sha:
            raise HTTPException(
                409, f"Version history link is broken: parent snapshot "
                     f"{rel} changed (checksum mismatch).")
        entries.append({"version": _version_of(data), "path": rel,
                        "sha256": actual_sha, "created_at": data["created_at"]})
        if len(entries) >= MAX_HISTORY:
            break
        parent_path = data.get("parent_path")
        if parent_path is None:
            break
        parent_sha = data.get("parent_sha256")
        if not isinstance(parent_sha, str):
            raise HTTPException(
                409, f"Version history link is broken: snapshot {rel} names "
                     f"parent {parent_path} without a recorded checksum.")
        try:
            current = resolve(parent_path)
        except HTTPException:
            raise HTTPException(
                409, f"Version history link is broken: parent snapshot "
                     f"{parent_path} is missing.") from None
        expected_sha = parent_sha
    return {"history": entries}


class ProjectVersionIn(ProjectIn):
    """A new project version: the full create body plus its parent link."""
    parent_path: str
    parent_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")


@router.get("/sources")
def sources(request: Request):
    _auth(request)
    listing = document_workspace.list_documents(request)["documents"]
    return {"sources": [
        {"name": item["name"], "path": item["path"], "kind": item["kind"],
         "bytes": item["size"]}
        for item in listing
        if (item["path"].endswith(".document.json")
            or item["path"].lower().endswith((".txt", ".md", ".docx", ".pdf")))
    ], "supported": ["PDF", "DOCX", "Markdown", "TXT", "native Document Assistant drafts"],
       "uploads_read_only": True, "internet_used": False}


@router.get("/list")
def list_projects(request: Request):
    _auth(request)
    folder = _folder()
    if not folder.is_dir():
        return {"projects": []}
    projects = []
    for file in sorted(folder.iterdir(), key=lambda p: p.name, reverse=True):
        if not PROJECT_FILE.fullmatch(file.name) or file.is_symlink() or not file.is_file():
            continue
        try:
            data = _read(file)
        except HTTPException:
            continue
        projects.append({
            "path": "artifacts/research/" + file.name, "title": data["project"]["title"],
            "question": data["project"]["question"],
            "created_at": data["created_at"],
            "source_count": len(data["project"]["sources"]),
            "evidence_count": len(data["result"]["evidence"]),
        })
        if len(projects) == 100:
            break
    return {"projects": projects}


@router.get("/open")
def open_project(request: Request, path: str):
    _auth(request)
    file = _file(path)
    data = _read(file)
    project = ProjectIn.model_validate(data["project"])
    return {
        "path": path, "project": project.model_dump(mode="json"),
        "result": data["result"], "saved_at": data["created_at"],
        "source_status": _status(project), "source_files_modified": False,
        "historical_evidence": True,
        "warning": "This is saved evidence, not verified current fact. Rerun retrieval if sources have changed.",
    }


@router.post("/query")
def query_project(body: ProjectIn, request: Request):
    _auth(request)
    report = _evaluate(body, request)
    return {
        "project": body.model_dump(mode="json"), "result": report,
        "source_status": _status(body), "saved": False,
        "no_cloud_model": True, "source_files_modified": False,
    }


@router.post("/save")
def save_project(body: ProjectIn, request: Request):
    _auth(request)
    folder = _folder(create=True)
    count = sum(1 for item in folder.iterdir()
                if item.is_file() and not item.is_symlink()
                and PROJECT_FILE.fullmatch(item.name))
    if count >= MAX_PROJECTS:
        raise HTTPException(413, "Research workspace limit reached (150 saved projects).")
    report = _evaluate(body, request)  # recompute; never accept client-written evidence
    payload = {
        "schema": SCHEMA, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project": body.model_dump(mode="json"),
        "result": report,
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_PROJECT:
        raise HTTPException(413, "Research evidence exceeds private project limits.")
    target = folder / f"research-{secrets.token_hex(12)}.research.json"
    document_workspace._atomic_file(target, raw)
    return {
        "path": "artifacts/research/" + target.name,
        "sha256": hashlib.sha256(raw).hexdigest(), "source_count": len(body.sources),
        "evidence_count": len(report["evidence"]), "create_only": True,
        "applied": False, "verified_citations_only": True,
        "warning": "Evidence excerpts are extracted text, not independently verified facts.",
    }


@router.post("/version")
def version_project(body: ProjectVersionIn, request: Request):
    _auth(request)
    parent_file = _file(body.parent_path)
    parent_data = _read(parent_file)
    if document_workspace._sha(parent_file) != body.parent_sha256:
        raise HTTPException(
            409, "Parent research project changed. Reload it and version again.")
    folder = _folder(create=True)
    count = sum(1 for item in folder.iterdir()
                if item.is_file() and not item.is_symlink()
                and PROJECT_FILE.fullmatch(item.name))
    if count >= MAX_PROJECTS:
        raise HTTPException(413, "Research workspace limit reached (150 saved projects).")
    project = ProjectIn.model_validate(
        body.model_dump(mode="json", exclude={"parent_path", "parent_sha256"}))
    report = _evaluate(project, request)  # recompute; never accept client-written evidence
    version = _version_of(parent_data) + 1
    payload = {
        "schema": SCHEMA, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "parent_path": body.parent_path, "parent_sha256": body.parent_sha256,
        "version": version,
        "project": project.model_dump(mode="json"),
        "result": report,
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_PROJECT:
        raise HTTPException(413, "Research evidence exceeds private project limits.")
    target = folder / f"research-{secrets.token_hex(12)}.research.json"
    document_workspace._atomic_file(target, raw)
    return {
        "path": "artifacts/research/" + target.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "parent_path": body.parent_path, "version": version,
        "source_count": len(project.sources),
        "evidence_count": len(report["evidence"]), "create_only": True,
        "applied": False, "verified_citations_only": True,
        "warning": "Evidence excerpts are extracted text, not independently verified facts.",
    }


@router.get("/diff")
def diff_projects(request: Request, path: str, other: str):
    _auth(request)
    first = _read(_file(path))
    second = _read(_file(other))
    return _snapshot_diff(first, second)


@router.get("/history")
def project_history(request: Request, path: str):
    _auth(request)
    return _history_chain(_file(path), _file, _read)

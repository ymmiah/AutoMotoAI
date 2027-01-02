"""Workspace file routes."""

from __future__ import annotations

import base64
import secrets
import sqlite3
from pathlib import Path
from typing import Any, Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from mewlith import accounts, sandbox, tenancy
from mewlith.routes._common import MAX_UPLOAD, _authorise, _desktop_shell, _dir_size, _local, _session_ok, max_upload

router = APIRouter()


_TABLE_EXT = {".csv", ".tsv", ".tab", ".psv", ".jsonl", ".ndjson", ".parquet", ".pq"}
_DATA_EXT = {".json", ".geojson", ".yaml", ".yml", ".toml", ".xml", ".sqlite", ".sqlite3", ".db"}
_TEXT_EXT = {".log", ".txt", ".md", ".markdown", ".ini", ".cfg", ".conf", ".php", ".css", ".js", ".html"}
_PREVIEW_EXT = {".pdf", ".docx", ".doc", ".odt", ".rtf", ".xlsx", ".xls", ".ods", ".pptx", ".ppt", ".odp"}
_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
_FILES_SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv"}


class UploadIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    data: str = Field(..., max_length=MAX_UPLOAD * 4 // 3 + 1024)  # base64
    dir: str = Field("uploads", max_length=200)


def _ws_path(path: str) -> Path:
    """A path inside the default workspace (never extra roots, never sensitive names)."""
    try:
        return sandbox.resolve(path or ".", base=sandbox.default_root(), allow_outside=False)
    except sandbox.SandboxError as exc:
        raise HTTPException(400, str(exc)) from None


def _safe_name(name: str) -> str:
    import re as _re

    base = Path(name.replace("\\", "/")).name
    if base.startswith("."):
        raise HTTPException(400, "hidden files (names starting with '.') can't be uploaded")
    base = _re.sub(r"[^\w.\- ()]+", "_", base).strip(" .")[:120]
    if not base or base.startswith("."):
        raise HTTPException(400, "bad file name")
    return base


def _view_kind(p: Path) -> str | None:
    from mewlith import archives

    n, ext = p.name.lower(), p.suffix.lower()
    if archives.is_archive_name(n) and ext not in (".docx", ".xlsx", ".pptx"):
        return "archive"
    if ext in _TABLE_EXT or ext in (".xlsx", ".xls", ".ods"):
        return "table"
    if ext in _DATA_EXT:
        return "data"
    if ext in _TEXT_EXT:
        return "text"
    return None


@router.get("/api/files")
def files_list(request: Request, dir: str = ".") -> dict[str, Any]:
    _authorise(request)
    root = sandbox.default_root()
    root.mkdir(parents=True, exist_ok=True)
    d = _ws_path(dir)
    if not d.is_dir():
        raise HTTPException(404, "no such folder")
    items = []
    for p in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:500]:
        if p.name in _FILES_SKIP or sandbox.sensitive(p):
            continue
        try:
            st = p.stat()
        except OSError:
            continue  # a dangling symlink (or unreadable entry) must not break the whole listing
        items.append({"name": p.name, "path": p.relative_to(root).as_posix(), "dir": p.is_dir(),
                      "size": st.st_size if p.is_file() else None, "mtime": int(st.st_mtime),
                      "preview": p.suffix.lower() in _PREVIEW_EXT or p.suffix.lower() in _IMAGE_MIME,
                      "view": _view_kind(p) if p.is_file() else None})
    rel_dir = d.relative_to(root.resolve()).as_posix() if d != root.resolve() else "."
    from mewlith import office

    return {"dir": rel_dir, "items": items, "libreoffice": office.lo_available()}


def _next_upload_path(dest: Path) -> Path | None:
    """First free numbered name for an upload (``name (2).ext`` ... ``name (999).ext``).

    Returns None when every numbered name is taken, so the upload is refused instead
    of silently overwriting the original file.
    """
    if not dest.exists():
        return dest
    stem, ext = dest.stem, dest.suffix
    for i in range(2, 1000):
        cand = dest.with_name(f"{stem} ({i}){ext}")
        if not cand.exists():
            return cand
    return None


@router.post("/api/files/upload")
def files_upload(request: Request, body: UploadIn) -> dict[str, Any]:
    _authorise(request)
    from mewlith import office

    try:
        raw = base64.b64decode(body.data.split(",", 1)[-1], validate=True)
    except ValueError:
        raise HTTPException(400, "data must be base64") from None
    cap = max_upload()
    if len(raw) > cap:
        raise HTTPException(413, f"file too large (max {cap // 1048576} MB)")
    if tenancy.multiuser():
        limit = float(accounts.get_setting("storage_mb")) * 1048576
        if _dir_size(sandbox.default_root()) + len(raw) > limit:
            raise HTTPException(413, f"your storage is full ({limit / 1048576:g} MB) - delete some files first")
    d = _ws_path(body.dir)
    d.mkdir(parents=True, exist_ok=True)
    name = _safe_name(body.name)
    dest = _next_upload_path(_ws_path((d / name).relative_to(sandbox.default_root().resolve()).as_posix()))
    if dest is None:
        raise HTTPException(409, "too many files with this name - rename or delete one first")
    # write under a hidden temporary name, check it, then publish it
    probe = dest.with_name(".upload-" + secrets.token_hex(6) + dest.suffix)
    probe.write_bytes(raw)
    try:
        info = office.inspect_file(probe)
    except office.OfficeError as exc:
        probe.unlink(missing_ok=True)
        raise HTTPException(400, f"refused: {exc}") from None
    arch = None
    from mewlith import archives

    if archives.is_archive_name(dest.name) and dest.suffix.lower() not in (".docx", ".xlsx", ".pptx"):
        try:
            arch = archives.inspect_path(probe)
        except (archives.ArchiveError, OSError) as exc:
            probe.unlink(missing_ok=True)
            raise HTTPException(400, f"refused: {exc}") from None
        if not arch["safe"]:
            probe.unlink(missing_ok=True)
            raise HTTPException(400, "refused: unsafe archive - " + "; ".join(arch["problems"]))
    probe.replace(dest)
    notes: list[str] = []
    if arch:
        notes.append(f"{arch['format']} archive, {arch['files']} file(s), {arch['unpacked_bytes']:,} bytes unpacked")
        notes += arch["warnings"][:3]
    if info and info.get("macros"):
        notes.append("contains macros - Mewlith never runs them")
    if info and info.get("external_links"):
        notes.append(f"{len(info['external_links'])} external link(s) - not followed")
    return {"path": dest.relative_to(sandbox.default_root().resolve()).as_posix(), "size": len(raw), "notes": notes}


@router.get("/api/files/studio-capabilities")
def files_studio_capabilities(request: Request):
    import os
    from mewlith.studio_handoff import STUDIO_EXTENSIONS
    if not _local(request) or not _session_ok(request):
        raise HTTPException(403, "Studio copy requires a local authenticated session.")
    enabled = os.environ.get("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL") == "1"
    return {"enabled": enabled,
            "extensions": {name: sorted(exts) for name, exts in STUDIO_EXTENSIONS.items()} if enabled else {}}


def _retention_enabled(request: Request) -> bool:
    import os
    if not _local(request) or not _session_ok(request):
        raise HTTPException(403,"Managed retention requires a local authenticated session.")
    return (os.environ.get("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL")=="1" and
            os.environ.get("MEWLITH_MANAGED_RETENTION_EXPERIMENTAL")=="1")


class RetentionReviewIn(BaseModel):
    scope: str = Field(...,pattern=r"^[0-9a-f]{12}$",strict=True)


class RetentionRemoveIn(RetentionReviewIn):
    review_token: str = Field(...,pattern=r"^[0-9a-f]{64}$",strict=True)
    confirmation: Literal["REMOVE_MANAGED_COPIES"]


@router.get("/api/files/managed-retention")
def files_managed_retention(request: Request):
    from mewlith.artifact_catalog import ArtifactCatalog, CatalogError
    from mewlith.artifact_retention import inventory
    if not _retention_enabled(request):
        return {"enabled":False,"scopes":[],"total":0,"truncated":False}
    try:
        return {"enabled":True,**inventory(ArtifactCatalog())}
    except (CatalogError,OSError,sqlite3.Error):
        raise HTTPException(409,"Managed-copy inventory unavailable.") from None


@router.post("/api/files/managed-retention/review")
def files_managed_retention_review(request: Request,body: RetentionReviewIn):
    from mewlith.artifact_catalog import ArtifactCatalog, CatalogError
    from mewlith.artifact_retention import review
    from mewlith.routes._common import TASKS
    if not _retention_enabled(request):
        raise HTTPException(404,"Managed retention unavailable.")
    try:
        return review(ArtifactCatalog(),body.scope,active_check=TASKS.active_for_conversation)
    except (CatalogError,OSError,sqlite3.Error):
        raise HTTPException(409,"Deleted-chat copies cannot be reviewed now.") from None


@router.post("/api/files/managed-retention/remove")
def files_managed_retention_remove(request: Request,body: RetentionRemoveIn):
    from mewlith.artifact_catalog import ArtifactCatalog, CatalogError
    from mewlith.artifact_retention import remove
    from mewlith.routes._common import TASKS
    if not _retention_enabled(request):
        raise HTTPException(404,"Managed retention unavailable.")
    try:
        return remove(ArtifactCatalog(),body.scope,body.review_token,active_check=TASKS.active_for_conversation)
    except (CatalogError,OSError,sqlite3.Error):
        raise HTTPException(409,"Retention review no longer valid. Review again.") from None


class StudioCopyIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=1000)
    studio: Literal["documents", "spreadsheets", "visual"]


@router.post("/api/files/studio-copy")
def files_studio_copy(request: Request, body: StudioCopyIn):
    import os
    from mewlith.artifact_catalog import CatalogError
    from mewlith.artifact_producers import _open_output
    from mewlith.studio_handoff import copy_into_studio

    if not _local(request) or not _session_ok(request):
        raise HTTPException(403, "Studio copy requires a local authenticated session.")
    if os.environ.get("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL") != "1":
        raise HTTPException(404, "Studio copy unavailable.")
    root = sandbox.default_root().resolve()
    relative = Path(body.path)
    if relative.is_absolute() or relative.drive or not relative.parts or ".." in relative.parts:
        raise HTTPException(400, "Invalid workspace file.")
    path = _ws_path(body.path)
    if path != root / relative:
        raise HTTPException(400, "Linked or outside workspace file refused.")
    try:
        with _open_output(root, relative) as stream:
            return copy_into_studio(request, stream=stream, name=relative.name, studio=body.studio)
    except CatalogError:
        raise HTTPException(400, "File could not be safely opened.") from None


@router.get("/api/files/download")
def files_download(request: Request, path: str):
    _authorise(request)
    from fastapi.responses import FileResponse

    p = _ws_path(path)
    if not p.is_file():
        raise HTTPException(404, "no such file")
    return FileResponse(p, media_type="application/octet-stream", filename=p.name,
                        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"})


class FileActionIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=400)
    action: Literal["open", "reveal", "save"]


@router.get("/api/files/actions")
def files_actions(request: Request) -> dict[str, Any]:
    """Which file-card buttons work for this client: Open / Show in folder / Save as need this computer."""
    _authorise(request)
    from mewlith import file_actions as fa

    local = _local(request)
    can = fa.available() if local else {"open": False, "reveal": False, "save_dialog": False}
    return {"local": local, "desktop": _desktop_shell(request), "platform": fa.platform() if local else "",
            **can}


@router.post("/api/files/action")
def files_action(request: Request, body: FileActionIn) -> dict[str, Any]:
    """Open a workspace file in its default app, show it in the file manager, or save a copy (OS dialog).

    Security: session token (never a LAN/mobile bearer or a hosted account - this acts on this computer),
    loopback only, a real file inside the default workspace (symlinks resolved, traversal and sensitive
    names refused by _ws_path), and "open" never runs programs or scripts (file_actions.runnable)."""
    _authorise(request, local_only=True)
    if not _local(request) or not _session_ok(request):
        raise HTTPException(403, "files can only be opened on the computer running Mewlith")
    from mewlith import file_actions as fa

    p = _ws_path(body.path)
    if not p.is_file():
        raise HTTPException(404, "no such file")
    try:
        if body.action == "open":
            fa.open_file(p)
            return {"ok": True}
        if body.action == "reveal":
            fa.reveal(p)
            return {"ok": True}
        return fa.save_copy(p)
    except fa.ActionError as exc:
        raise HTTPException(409 if exc.blocked else 422, {"message": str(exc), "blocked": exc.blocked}) from None
    except OSError as exc:
        raise HTTPException(422, {"message": f"couldn't do that ({exc.__class__.__name__})", "blocked": False}) from None


class FileDeleteIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=400)


@router.post("/api/files/delete")
def files_delete(request: Request, body: FileDeleteIn) -> dict[str, Any]:
    """Delete a file or folder inside the workspace (never the workspace itself)."""
    _authorise(request)
    import shutil as _sh

    p = _ws_path(body.path)
    root = sandbox.default_root().resolve()
    if p == root or p == root / "scratch" or not p.exists():
        raise HTTPException(404, "no such file")
    if p.is_dir() and not p.is_symlink():
        _sh.rmtree(p)
    else:
        p.unlink()
    return {"ok": True}


def _viewer_workspace(request: Request, path: str, *, raster_only: bool, page: int, sheet: int = 0, offset: int = 0):
    import os
    from fastapi.responses import Response
    from mewlith.artifact_catalog import CatalogError
    from mewlith.artifact_producers import _open_output
    from mewlith.file_viewer import materialise, preview_info, raster
    if not _local(request) or not _session_ok(request):
        raise HTTPException(403, "Internal viewer requires a local authenticated session.")
    if os.environ.get("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL") != "1":
        raise HTTPException(404, "Internal viewer unavailable.")
    relative=Path(path)
    root=sandbox.default_root().resolve()
    if relative.is_absolute() or relative.drive or not relative.parts or ".." in relative.parts or _ws_path(path)!=root/relative:
        raise HTTPException(400,"Invalid workspace file.")
    try:
        with _open_output(root,relative) as stream, materialise(stream,relative.name) as snapshot:
            if raster_only:
                return Response(raster(snapshot,page=page),media_type="image/png",
                    headers={"X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'","Cache-Control":"no-store"})
            return preview_info(snapshot,page=page,sheet=sheet,offset=offset)
    except CatalogError:
        raise HTTPException(400,"File could not be safely opened.") from None


@router.get("/api/files/preview-info")
def files_preview_info(request: Request,path: str,page: int=1,sheet: int=0,offset: int=0):
    return _viewer_workspace(request,path,raster_only=False,page=page,sheet=sheet,offset=offset)


@router.get("/api/files/view-raster")
def files_view_raster(request: Request,path: str,page: int=1):
    return _viewer_workspace(request,path,raster_only=True,page=page)


@router.get("/api/files/preview")
def files_preview(request: Request, path: str, page: int = 1):
    _authorise(request)
    import hashlib
    import shutil as _sh
    import tempfile as _tf

    from fastapi.responses import FileResponse

    from mewlith import office

    p = _ws_path(path)
    if not p.is_file():
        raise HTTPException(404, "no such file")
    ext = p.suffix.lower()
    headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'"}
    if ext in _IMAGE_MIME:  # never SVG/HTML inline
        return FileResponse(p, media_type=_IMAGE_MIME[ext], headers=headers)
    if ext not in _PREVIEW_EXT:
        raise HTTPException(415, "no preview for this file type")
    page = max(1, min(int(page), 200))
    st = p.stat()
    key = hashlib.sha256(f"{p}|{st.st_mtime_ns}|{st.st_size}|{page}".encode()).hexdigest()[:24]
    from mewlith import home as _home

    cache = _home.home() / "cache" / "previews"
    cache.mkdir(parents=True, exist_ok=True)
    png = cache / f"{key}.png"
    if not png.exists():
        if not _sh.which("pdftoppm"):
            raise HTTPException(501, "previews need pdftoppm (poppler-utils)")
        try:
            with _tf.TemporaryDirectory(prefix="mewlith-prev-") as tmp:
                pdf = p if ext == ".pdf" else office.lo_convert(p, "pdf", Path(tmp), timeout=120)
                import subprocess as _sp

                _sp.run(["pdftoppm", "-png", "-r", "60", "-f", str(page), "-l", str(page), "-singlefile", str(pdf),
                         str(Path(tmp) / "pv")], capture_output=True, timeout=120, check=False)
                out = Path(tmp) / "pv.png"
                if not out.exists():
                    raise HTTPException(404, "no such page")
                _sh.move(str(out), png)
        except office.OfficeError as exc:
            raise HTTPException(422, str(exc)) from None
    return FileResponse(png, media_type="image/png", headers=headers)


@router.get("/api/files/inspect")
def files_inspect(request: Request, path: str, rows: int = 50) -> dict[str, Any]:
    """Archive tree, table preview, structured outline or the tail of a text file (all read-only)."""
    _authorise(request)
    from mewlith import archives
    from mewlith import datafiles as dfm

    p = _ws_path(path)
    if not p.is_file():
        raise HTTPException(404, "no such file")
    kind = _view_kind(p)
    rows = max(1, min(int(rows), 200))
    try:
        if kind == "archive":
            rep = archives.inspect_path(p)
            _, ms, _ = archives.members_path(p)
            entries = [m.as_dict() for m in sorted(ms, key=lambda m: m.name)[:3000]]
            return {"kind": "archive", "report": rep, "entries": entries, "truncated": len(ms) > 3000}
        if kind == "table":
            df, info = dfm.load_table(p, nrows=max(rows, 1000))
            head = df.head(rows)
            cells = [[None if v is None or (isinstance(v, float) and v != v) else str(v)[:200] for v in r]
                     for r in head.itertuples(index=False)]
            lines = len(df)
            if info["kind"] == "csv" and info.get("truncated_at_rows"):
                n, _ = dfm.count_lines(p, 5_000_000)  # big file: estimate from line count
                lines = max(len(df), n - (1 if info.get("header") else 0))
            return {"kind": "table", "columns": [str(c) for c in df.columns], "rows": cells, "total_rows": lines,
                    "estimated": bool(info.get("truncated_at_rows")),
                    "info": {k: v for k, v in info.items() if k in ("encoding", "delimiter", "header", "sheet", "kind")}}
        if kind == "data":
            if dfm.kind_of(p) == "sqlite":
                return {"kind": "data", "outline": [f"{t['type']} {t['name']} ({t['rows']} rows): {', '.join(t['columns'][:20])}"
                                                    for t in dfm.sqlite_schema(p)]}
            return {"kind": "data", "outline": dfm.outline(dfm.load_structured(p), max_depth=4)[:400]}
        if kind == "text":
            return {"kind": "text", "text": dfm.tail(p, 200)}
    except (archives.ArchiveError, dfm.DataError) as exc:
        raise HTTPException(422, str(exc)) from None
    raise HTTPException(415, "no inspector for this file type")


class ArchiveActionIn(BaseModel):
    action: str = Field(..., pattern="^(extract|pack|repack)$")
    path: str = Field(..., min_length=1, max_length=400)


@router.post("/api/files/archive")
def files_archive(request: Request, body: ArchiveActionIn) -> dict[str, Any]:
    """Extract an archive to a new sibling folder, zip a folder, or clean-repack an archive (workspace only)."""
    _authorise(request)
    from mewlith import archives

    p = _ws_path(body.path)
    root = sandbox.default_root().resolve()

    def unique(cand: Path) -> Path:
        if not cand.exists():
            return cand
        for i in range(2, 1000):
            c = cand.with_name(f"{cand.stem} ({i}){cand.suffix}" if cand.suffix else f"{cand.name} ({i})")
            if not c.exists():
                return c
        raise HTTPException(409, "too many copies")
    try:
        if body.action == "extract":
            if not p.is_file():
                raise HTTPException(404, "no such file")
            stem = p.name
            for ext in sorted(archives.ARCHIVE_EXTS, key=len, reverse=True):
                if stem.lower().endswith(ext):
                    stem = stem[: -len(ext)]
                    break
            dest = unique(p.with_name(stem or "extracted"))
            r = archives._extract(p, dest)
            return {"path": dest.relative_to(root).as_posix(), "files": r["files"]}
        if body.action == "pack":
            if not p.is_dir() or p == root:
                raise HTTPException(400, "choose a folder inside the workspace")
            out = unique(p.with_name(p.name + ".zip"))
            r = archives._create([p], out)
        else:
            if not p.is_file():
                raise HTTPException(404, "no such file")
            out = unique(p.with_name(p.name.rsplit(".", 1)[0].removesuffix(".tar") + "-repacked.zip"))
            r = archives.repack(p, out)
        return {"path": out.relative_to(root).as_posix(), "files": r["files"], "bytes": r["bytes_out"],
                "sha256": r["sha256"], "skipped": r["skipped_count"]}
    except archives.ArchiveError as exc:
        raise HTTPException(422, str(exc)) from None

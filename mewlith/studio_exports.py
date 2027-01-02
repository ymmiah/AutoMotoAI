"""Trusted local Studio output attachment, never an arbitrary file-import API.

Only concrete exporter handlers may call this with the path they produced.
The explicit target is a pre-existing local conversation or a new local
Studio output conversation. Failure to capture does not discard the export.
"""
from __future__ import annotations

import os
import io
import hashlib
import sqlite3
import uuid
from pathlib import Path

from fastapi import HTTPException, Request

from mewlith import sandbox
from mewlith.artifact_catalog import ArtifactCatalog, CatalogError
from mewlith.artifact_producers import _open_output
from mewlith.conversations import Conversations


def prepare(request: Request, scope: str | None) -> str | None:
    if scope is None:
        return None
    from mewlith.routes._common import _local, _session_ok
    if os.environ.get("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL") != "1":
        raise HTTPException(404,"Studio chat exports unavailable.")
    if not _local(request) or not _session_ok(request):
        raise HTTPException(403,"Studio chat export requires a local authenticated session.")
    if scope != "new" and not Conversations().get(scope,with_messages=False):
        raise HTTPException(404,"Output conversation unavailable.")
    return scope


def attach(scope: str | None, result: dict, source: str, *, target: Path | None = None, display_name: str | None = None) -> dict:
    if scope is None:
        return result
    # result is produced directly by an allowlisted exporter, never model text.
    root = sandbox.default_root().resolve()
    catalog = None
    aid = None
    try:
        relative = Path(result["path"])
        if relative.is_absolute() or relative.drive or not relative.parts or ".." in relative.parts:
            raise CatalogError("Invalid Studio output.")
        if source == "director_render":
            # Only a successfully produced final MP4 within the managed workspace.
            if (target is None or len(relative.parts)<3 or relative.parent.name!="exports" or
                    relative.name!=relative.parent.parent.name+"_Storyboard_Final.mp4"):
                raise CatalogError("Invalid Director final output.")
        elif relative.parts[0] != "artifacts":
            raise CatalogError("Invalid Studio output.")
        if target is not None and target != root / relative:
            raise CatalogError("Studio output path mismatch.")
        if sandbox.sensitive(root / relative):
            raise CatalogError("Sensitive file.")
        if scope == "new":
            scope = Conversations().create("Studio exports")["id"]
            Conversations().add_message(scope,"assistant","Files exported from your local Mewlith Studios appear here.")
        # Recheck scope, including when the conversation was deleted mid-export.
        if not Conversations().get(scope,with_messages=False):
            raise CatalogError("Output conversation unavailable.")
        catalog = ArtifactCatalog()
        from mewlith.routes.files import _safe_name
        try:
            name = _safe_name(display_name) if display_name else relative.name
        except HTTPException:
            name = relative.name
        if Path(name).suffix.lower() != relative.suffix.lower():
            name = Path(name).stem[:100] + relative.suffix
        record = catalog.begin(scope,uuid.uuid4().hex,source,name)
        aid = record["artifact_id"]
        with _open_output(root,relative) as stream:
            record = catalog.publish(scope,aid,stream)
        return {**result,"chat_artifact":record}
    except (CatalogError,OSError,sqlite3.Error,KeyError,TypeError):
        if catalog is not None and aid is not None:
            try:
                catalog.fail(scope,aid,"verification_failed")
            except (CatalogError,OSError,sqlite3.Error):
                pass
        return {**result,"chat_artifact_error":"Export saved locally, but the verified chat copy could not be created."}


def attach_director(scope: str | None, project: Path, output: Path) -> dict:
    """The Director worker alone supplies the exact output it just rendered."""
    if scope is None:
        return {}
    if output != project / "exports" / (project.name+"_Storyboard_Final.mp4"):
        return {"chat_artifact_error":"Video saved locally; final output was not eligible for chat."}
    root=sandbox.default_root().resolve()
    try:
        relative=output.relative_to(root)
    except ValueError:
        return {"chat_artifact_error":"Video saved locally; external project folders are not copied to chat."}
    result=attach(scope,{"path":relative.as_posix()},"director_render",target=output,display_name=output.name)
    return {k:v for k,v in result.items() if k.startswith("chat_artifact")}


def attach_developer_zip(scope: str | None, result: dict, raw: bytes) -> dict:
    """Only the source-verified Developer research ZIP exporter calls this."""
    if scope is None:
        return result
    catalog=None
    aid=None
    try:
        if (type(raw) is not bytes or len(raw)>320*1024 or
                result.get("filename") not in {"mewlith-research-typst-review.zip","mewlith-research-quarto-review.zip"} or
                result.get("zip_sha256")!=hashlib.sha256(raw).hexdigest()):
            raise CatalogError("Invalid Developer research output.")
        if scope=="new":
            scope=Conversations().create("Studio exports")["id"]
            Conversations().add_message(scope,"assistant","Files exported from your local Mewlith Studios appear here.")
        if not Conversations().get(scope,with_messages=False):
            raise CatalogError("Output conversation unavailable.")
        catalog=ArtifactCatalog()
        aid=catalog.begin(scope,uuid.uuid4().hex,"developer_research_zip",result["filename"])["artifact_id"]
        record=catalog.publish(scope,aid,io.BytesIO(raw))
        return {**result,"chat_artifact":record}
    except (CatalogError,OSError,sqlite3.Error,KeyError,TypeError):
        if catalog is not None and aid is not None:
            try:catalog.fail(scope,aid,"verification_failed")
            except (CatalogError,OSError,sqlite3.Error):pass
        return {**result,"chat_artifact_error":"ZIP export remains available, but its verified chat copy could not be created."}

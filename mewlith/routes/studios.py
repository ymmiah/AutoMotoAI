"""Studio queue routes and registration of the external studio routers."""

from __future__ import annotations

import importlib
from typing import Any
from fastapi import APIRouter, HTTPException, Request
from mewlith import studio_queue as _studio_queue
from mewlith.routes._common import _authorise

router = APIRouter()


@router.get("/api/studio-queue")
def studio_queue_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"jobs": _studio_queue.jobs()}


@router.post("/api/studio-queue")
def studio_queue_add(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        job = _studio_queue.enqueue(str(body.get("studio") or ""), str(body.get("title") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return job


@router.post("/api/studio-queue/cancel")
def studio_queue_cancel(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"jobs": _studio_queue.cancel(str(body.get("id") or ""))}


@router.post("/api/studio-queue/reorder")
def studio_queue_reorder(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        rows = _studio_queue.reorder(str(body.get("id") or ""), str(body.get("direction") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"jobs": rows}


@router.post("/api/studio-queue/progress")
def studio_queue_progress(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    job = _studio_queue.update(str(body.get("id") or ""), str(body.get("progress") or ""))
    if job is None:
        raise HTTPException(404, "That task is not running.")
    return job


@router.post("/api/studio-queue/finish")
def studio_queue_finish(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    rows = _studio_queue.finish(str(body.get("id") or ""), ok=bool(body.get("ok", True)),
                                progress=str(body.get("progress") or ""))
    return {"jobs": rows}

# External studio routers, in the exact order server.py included them before the
# split. ``studio_queue`` has no router; it is imported at its original point
# because importing it has the side effect of creating the shared queue.
_EXTERNAL = (
    "hosted",
    "visual_studio",
    "developer_studio",
    "developer_editor",
    "developer_lifecycle",
    "developer_navigation",
    "developer_languages",
    "developer_lsp",
    "developer_index",
    "developer_grounding",
    "developer_task_plan",
    "developer_safe_patch",
    "developer_safe_create",
    "developer_adapters",
    "developer_latex",
    "developer_bibliography",
    "developer_texbuild",
    "developer_manuscripts",
    "developer_research_transfer",
    "developer_javascript",
    "developer_frontend",
    "developer_sql",
    "developer_data",
    "studio_agent_bridge",
    "studio_queue",
    "developer_php",
    "developer_python",
    "developer_go",
    "developer_rust",
    "developer_native",
    "developer_jvm",
    "developer_dotnet",
    "developer_android",
    "developer_swift",
    "developer_mobile",
    "developer_shell",
    "developer_run",
    "developer_git",
    "git_auth",
    "developer_remote",
    "developer_pulls",
    "developer_mewreview",
    "developer_polyglot",
    "developer_scripting",
    "developer_science",
    "developer_functional",
    "developer_beam",
    "developer_logic",
    "developer_emerging",
    "developer_infra",
    "developer_ios",
    "developer_phone",
    "developer_legacy",
    "developer_wasm",
    "developer_review",
    "developer_debug",
    "developer_devices",
    "visual_documents",
    "visual_brand_kits",
    "document_workspace",
    "document_write",
    "document_edit",
    "document_ai",
    "document_rich",
    "document_research",
    "research_studio",
    "research_plan",
    "research_board",
    "research_discovery",
    "research_comparison",
    "research_publishing",
    "research_ai",
    "research_handoffs",
    "research_acceptance",
    "research_portable",
    "document_recovery",
    "document_quality",
    "spreadsheet_workspace",
    "spreadsheet_ai",
    "commercial_documents",
    "financial_intelligence",
    "business_workflows",
    "invoice_processing",
    "spreadsheet_release",
    "director_storyboard",
)


def register_external(app) -> None:
    """Include every external router on ``app``, preserving order and import side effects."""
    for name in _EXTERNAL:
        module = importlib.import_module(f"mewlith.{name}")
        router_obj = getattr(module, "router", None)
        if router_obj is not None:
            app.include_router(router_obj)

"""Studio queue routes and lazy registration of the external studio routers."""

from __future__ import annotations

import importlib
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.routing import BaseRoute, Match
from starlette.types import Receive, Scope, Send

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


# External studio routers grouped by disjoint URL family prefix so cold start
# does not eagerly import all 84 studio modules. ``studio_queue`` is no longer
# imported as a side effect here; it is initialised explicitly in create_app()
# via FastAPI lifespan.
STUDIO_FAMILIES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("hosted", ("/api/admin", "/api/auth", "/api/devices", "/api/me", "/api/setup"), (
        "hosted",
    )),
    ("visual", ("/api/visual",), (
        "visual_studio",
        "visual_documents",
        "visual_brand_kits",
    )),
    ("agent_bridge", ("/api/agent",), (
        "studio_agent_bridge",
    )),
    ("developer", ("/api/developer",), (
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
    )),
    ("documents", ("/api/documents",), (
        "document_workspace",
        "document_write",
        "document_edit",
        "document_ai",
        "document_rich",
        "document_research",
        "document_recovery",
        "document_quality",
    )),
    ("research", ("/api/research",), (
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
    )),
    ("spreadsheets", ("/api/spreadsheets",), (
        "spreadsheet_workspace",
        "spreadsheet_ai",
        "commercial_documents",
        "financial_intelligence",
        "business_workflows",
        "spreadsheet_release",
    )),
    ("invoices", ("/api/invoices",), (
        "invoice_processing",
    )),
    ("director", ("/api/director",), (
        "director_storyboard",
    )),
)

# Flat tuple of all external router module names (for introspection and tests).
_EXTERNAL: tuple[str, ...] = tuple(
    mod for _, _, mods in STUDIO_FAMILIES for mod in mods
)


class LazyStudioGroup(BaseRoute):
    """Starlette route group that imports a studio family's modules on first matching request."""

    def __init__(self, family: str, prefixes: tuple[str, ...], modules: tuple[str, ...]) -> None:
        self.family = family
        self.name = f"lazy_studio:{family}"
        self.prefixes = prefixes
        self.modules = modules
        self._lock = threading.Lock()
        self._router: APIRouter | None = None
        self._loaded_modules: list[tuple[str, APIRouter]] = []

    @property
    def loaded(self) -> bool:
        return self._router is not None

    def _matches_prefix(self, path: str) -> bool:
        for prefix in self.prefixes:
            if path == prefix or path.startswith(prefix + "/"):
                return True
        return False

    def ensure_loaded(self) -> APIRouter:
        router_obj = self._router
        if router_obj is not None:
            return router_obj
        with self._lock:
            if self._router is not None:
                return self._router
            group_router = APIRouter()
            loaded_mods: list[tuple[str, APIRouter]] = []
            for mod_name in self.modules:
                module = importlib.import_module(f"mewlith.{mod_name}")
                mod_router = getattr(module, "router", None)
                if mod_router is not None:
                    group_router.include_router(mod_router)
                    loaded_mods.append((mod_name, mod_router))
            self._loaded_modules = loaded_mods
            self._router = group_router
            return group_router

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        if scope.get("type") not in ("http", "websocket"):
            return Match.NONE, {}
        path = scope.get("path", "")
        if not self._matches_prefix(path):
            return Match.NONE, {}
        group_router = self.ensure_loaded()
        partial: tuple[Match, Scope] | None = None
        for route in group_router.routes:
            match, child_scope = route.matches(scope)
            if match == Match.FULL:
                return Match.FULL, child_scope
            if match == Match.PARTIAL and partial is None:
                partial = (Match.PARTIAL, child_scope)
        if partial is not None:
            return partial
        return Match.NONE, {}

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        group_router = self.ensure_loaded()
        await group_router(scope, receive, send)

    def url_path_for(self, name: str, /, **path_params: Any) -> str:
        group_router = self.ensure_loaded()
        return group_router.url_path_for(name, **path_params)


def register_external(app) -> list[LazyStudioGroup]:
    """Mount lazy studio family route groups on app without importing them at boot."""
    groups: list[LazyStudioGroup] = []
    for family, prefixes, modules in STUDIO_FAMILIES:
        group = LazyStudioGroup(family, prefixes, modules)
        app.router.routes.append(group)
        groups.append(group)
    return groups


def load_all_external(app) -> list[LazyStudioGroup]:
    """Eagerly load every LazyStudioGroup on app (used for OpenAPI docs and route audits)."""
    groups = [r for r in app.routes if isinstance(r, LazyStudioGroup)]
    for group in groups:
        group.ensure_loaded()
    return groups

"""Status, Doctor and provider catalogue routes."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, HTTPException, Request
from mewlith import __version__, config, hosted, settings as settings_mod, tenancy
from mewlith.routes._common import OS_LABEL, TOOLS, RecommendIn, _authorise, _local, status
from pydantic import BaseModel, Field

router = APIRouter()


@router.get("/api/status")
def get_status(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {**status(), "version": __version__, "os": OS_LABEL,
            "desktop": config.desktop_enabled() and _local(request),
            "tools": [] if tenancy.multiuser() else [{"name": t.name, "risk": t.risk, "args": list(t.args)}
                                                      for t in TOOLS.values()]}


@router.post("/api/status")
def post_status(body: RecommendIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {**status(None if tenancy.multiuser() else body.keys), "version": __version__}


@router.post("/api/doctor")
def doctor_run(body: RecommendIn, request: Request) -> dict[str, Any]:
    """Settings -> Test keys: a 1-token request to each configured model (local mode only)."""
    _authorise(request)
    if tenancy.multiuser():  # also blocked by the hosted allow-list; belt and braces
        raise HTTPException(404, "not available on a hosted Mewlith server")
    from mewlith import doctor

    return doctor.run(body.keys or None, only=(body.only or None))

class DoctorFixIn(BaseModel):
    fix_id: str | None = Field(None, max_length=80)
    issue_id: str | None = Field(None, max_length=80)
    fix_all: bool = False


class DoctorScanIn(BaseModel):
    quick: bool = True


@router.get("/api/doctor/scan")
def doctor_scan_get(request: Request, quick: bool = True) -> dict[str, Any]:
    """Full-system Mewlith Doctor health scan across engine, models, downloads, processes, settings, online AI, and disk."""
    _authorise(request, local_only=True)
    from mewlith import offline_doctor

    return offline_doctor.full_scan(quick=quick)


@router.post("/api/doctor/scan")
def doctor_scan_post(request: Request, body: DoctorScanIn | None = None) -> dict[str, Any]:
    """Full-system Mewlith Doctor health scan (POST variant)."""
    _authorise(request, local_only=True)
    from mewlith import offline_doctor

    return offline_doctor.full_scan(quick=True if body is None else body.quick)


@router.post("/api/doctor/fix")
def doctor_fix(body: DoctorFixIn, request: Request) -> dict[str, Any]:
    """Full-authority Mewlith Doctor 1-click auto-fix for a specific issue or all detected issues."""
    _authorise(request, local_only=True)
    from mewlith import offline_doctor

    fix_id = body.fix_id
    if not fix_id and body.issue_id:
        scan = offline_doctor.full_scan(quick=True)
        for iss in scan.get("issues", []):
            if iss.get("id") == body.issue_id or iss.get("code") == body.issue_id:
                fix_id = iss.get("fix_id")
                break
    return offline_doctor.apply_fix(fix_id=fix_id, fix_all=body.fix_all)



class AIModelsIn(BaseModel):
    provider: str = Field(..., min_length=1, max_length=40)
    keys: dict[str, str] | None = None  # tab-only BYOK keys, this request only


@router.post("/api/ai/catalog")
def ai_catalog(body: RecommendIn, request: Request) -> dict[str, Any]:
    """Settings > AI models: every provider, what it can do, whether it is ready, and the pick per job."""
    _authorise(request, local_only=True)
    from mewlith import ai_tasks

    return ai_tasks.catalog(body.keys or None)


class MediaIn(BaseModel):
    project: str | None = Field(None, max_length=1000)  # a Make a video project: show its overrides too


class FreeKeyIn(BaseModel):
    provider: str = Field(..., min_length=1, max_length=30)
    key: str = Field("", max_length=300)
    session_only: bool = False


class FreeSettingsIn(BaseModel):
    auto_failover: bool | None = None
    paid_allowed: list[str] | None = Field(None, max_length=30)


@router.post("/api/free/catalog")
def free_catalog(request: Request) -> dict[str, Any]:
    """Settings > AI providers > Free AI (Mewlith router): the verified catalogue, which keys you added (never the keys), usage and switches."""
    _authorise(request, local_only=True)
    from mewlith import free_router

    v = free_router.view()
    v["auto_failover_asked"] = bool(settings_mod.get("auto_failover_asked"))
    return v


@router.post("/api/free/key")
def free_key(body: FreeKeyIn, request: Request) -> dict[str, Any]:
    """Save your own key for a free provider in the OS keychain. The key is never logged or returned."""
    _authorise(request, local_only=True)
    from mewlith import free_router

    try:
        where = free_router.set_key(body.provider, body.key, session_only=body.session_only)
    except free_router.FreeError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"ok": True, "stored": where}


@router.post("/api/free/key/remove")
def free_key_remove(body: FreeKeyIn, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import free_router

    if free_router.entry(body.provider) is None:
        raise HTTPException(404, "unknown provider")
    free_router.remove_key(body.provider)
    return {"ok": True}


@router.post("/api/free/test")
def free_test(body: FreeKeyIn, request: Request) -> dict[str, Any]:
    """List the provider's models with your key (the pasted one, or the saved one). The key only goes to the provider's own address."""
    _authorise(request, local_only=True)
    from mewlith import free_router

    try:
        return free_router.test(body.provider, body.key or None)
    except free_router.FreeError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/api/free/settings")
def free_settings(body: FreeSettingsIn, request: Request) -> dict[str, Any]:
    """The once-asked consent ('Automatically switch to your next AI provider...?') and the paid allow-list."""
    _authorise(request, local_only=True)
    patch: dict[str, Any] = {}
    if body.auto_failover is not None:
        patch.update(auto_failover=body.auto_failover, auto_failover_asked=True)
    if body.paid_allowed is not None:
        patch["paid_allowed"] = body.paid_allowed
    try:
        settings_mod.update(patch)
    except settings_mod.SettingsError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"ok": True, "auto_failover": settings_mod.get("auto_failover"), "paid_allowed": settings_mod.get("paid_allowed")}


@router.post("/api/free/token")
def free_token(request: Request) -> dict[str, Any]:
    """The token other apps on this computer use for the local OpenAI-compatible endpoint."""
    _authorise(request, local_only=True)
    from mewlith import free_router

    base = str(request.base_url).rstrip("/")
    return {"base_url": base + "/v1", "token": free_router.router_token(), "models": ["mewlith-free", "mewlith-free:code"]}


class MediaTestIn(BaseModel):
    stage: str = Field(..., min_length=1, max_length=20)
    option: str = Field(..., min_length=1, max_length=60)
    keys: dict[str, str] | None = None  # tab-only BYOK keys (the plan stage), this request only


@router.post("/api/media/catalog")
def media_catalog(body: MediaIn, request: Request) -> dict[str, Any]:
    """Settings > AI providers > Video & media: every pipeline stage, its options (licence-gated) and what is running."""
    _authorise(request, local_only=True)
    from mewlith import director_storyboard as dsb, media_stages

    side = None
    if body.project:
        side = dsb._sidecar(dsb._project(body.project))["settings"]
    return media_stages.catalog(side)


@router.post("/api/media/test")
def media_test(body: MediaTestIn, request: Request) -> dict[str, Any]:
    """Read-only check that a choice can work on this computer. Never sends a key anywhere but the provider's own URL."""
    _authorise(request, local_only=True)
    from mewlith import ai_tasks, media_stages

    try:
        return media_stages.test(body.stage, body.option, body.keys or None)
    except (media_stages.MediaError, ai_tasks.TaskError) as exc:
        raise HTTPException(404, str(exc)) from None


@router.post("/api/ai/models")
def ai_models(body: AIModelsIn, request: Request) -> dict[str, Any]:
    """The models a provider says it serves (also a health check). The URL comes from the registry or a
    checked setting, never from this request, so it cannot be pointed somewhere else."""
    _authorise(request, local_only=True)
    from mewlith import ai_tasks

    try:
        return ai_tasks.live_models(body.provider, body.keys or None)
    except ai_tasks.TaskError as exc:
        raise HTTPException(404, str(exc)) from None

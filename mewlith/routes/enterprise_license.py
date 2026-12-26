"""Enterprise licence routes (Settings > Enterprise Licence)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from mewlith import enterprise_license as ent
from mewlith import tenancy
from mewlith.routes._common import _authorise

router = APIRouter()


class ActivateIn(BaseModel):
    token: str = Field(..., max_length=ent.MAX_TOKEN_CHARS)


def _hosted_guard() -> None:
    if tenancy.multiuser():
        raise HTTPException(403, "Enterprise licences are managed on the local Mewlith install")


def _public(status: dict[str, Any]) -> dict[str, Any]:
    """Status for the UI. Never includes the raw token."""
    out = dict(status)
    out["catalog"] = dict(ent.ENTITLEMENT_CATALOG)
    out["commercial_url"] = ent.COMMERCIAL_URL
    return out


@router.get("/api/enterprise/status")
def enterprise_status(request: Request) -> dict[str, Any]:
    _authorise(request)
    _hosted_guard()
    return _public(ent.license_status())


@router.get("/api/enterprise/machine-id")
def enterprise_machine_id(request: Request) -> dict[str, Any]:
    _authorise(request)
    _hosted_guard()
    return {"machine_fingerprint": ent.machine_fingerprint()}


@router.post("/api/enterprise/activate")
def enterprise_activate(body: ActivateIn, request: Request) -> Any:
    _authorise(request, local_only=True)
    _hosted_guard()
    try:
        return _public(ent.activate(body.token))
    except ent.LicenseError as exc:
        return JSONResponse(status_code=400, content={**_public(ent.license_status()), "detail": exc.message, "reason": exc.reason})


@router.post("/api/enterprise/deactivate")
def enterprise_deactivate(request: Request) -> Any:
    _authorise(request, local_only=True)
    _hosted_guard()
    try:
        return _public(ent.deactivate())
    except ent.LicenseError as exc:
        raise HTTPException(500, exc.message) from None

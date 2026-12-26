"""Mewlith API Forge routes: inspect a .har capture, generate typed clients and a Mewlith Skill."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from mewlith import api_forge
from mewlith.routes._common import _authorise

router = APIRouter()

MAX_HAR_TEXT = 60 * 1024 * 1024


class ForgeInspectIn(BaseModel):
    har: str | dict[str, Any] | list[Any] = Field(..., description="HAR JSON text, or the parsed HAR object")


class ForgeGenerateIn(BaseModel):
    har: str | dict[str, Any] | list[Any] | None = None
    summary: dict[str, Any] | None = None  # a summary returned by /api/forge/inspect (already scrubbed)
    languages: list[str] = Field(default_factory=lambda: ["python", "typescript"], max_length=2)
    skill: bool = True
    refine: bool = False  # optional AI refinement of names/docstrings from the scrubbed summary only
    client_name: str | None = Field(None, max_length=60)


def _rescrub(summary: dict[str, Any]) -> dict[str, Any]:
    """A client-supplied summary is never trusted: scrub token-shaped text again before use."""
    import json

    try:
        clean = json.loads(api_forge.scrub_text(json.dumps(summary)))
    except (TypeError, ValueError):
        raise HTTPException(422, "summary must be a JSON object returned by /api/forge/inspect") from None
    eps = clean.get("endpoints")
    if not isinstance(eps, list) or not all(isinstance(e, dict) and isinstance(e.get("id"), str)
                                           and isinstance(e.get("method"), str) and isinstance(e.get("path"), str)
                                           for e in eps):
        raise HTTPException(422, "summary must contain an 'endpoints' list from /api/forge/inspect")
    clean.setdefault("origins", sorted({str(e.get("origin", "")) for e in eps if e.get("origin")}))
    if not isinstance(clean["origins"], list):
        clean["origins"] = []
    for e in eps:
        e.setdefault("path_params", [])
        e.setdefault("query", [])
        e.setdefault("auth_env", [])
        e.setdefault("pagination", {})
        for key in ("path_params", "query", "auth_env"):
            if not isinstance(e[key], list):
                e[key] = []
        e["query"] = [q for q in e["query"] if isinstance(q, dict) and isinstance(q.get("name"), str)]
        for q in e["query"]:
            if q.get("sensitive"):
                q["env"] = api_forge.env_name_for(q["name"])
        e["auth_env"] = [a for a in e["auth_env"] if a in ("API_FORGE_TOKEN", "API_FORGE_API_KEY",
                                                        "API_FORGE_COOKIE", "API_FORGE_CSRF_TOKEN")]
        if not isinstance(e["pagination"], dict):
            e["pagination"] = {}
        e["path_params"] = [p for p in e["path_params"] if isinstance(p, dict) and isinstance(p.get("name"), str)
                           and p["name"].isidentifier()]
    return clean


@router.get("/api/forge/status")
def forge_status(request: Request) -> dict[str, Any]:
    """Developer Studio > Mewlith API Forge: whether optional live browser capture is available."""
    _authorise(request, local_only=True)
    return api_forge.capture_status()


@router.post("/api/forge/inspect")
def forge_inspect(body: ForgeInspectIn, request: Request) -> dict[str, Any]:
    """Find the JSON / REST / GraphQL endpoints in an uploaded or pasted .har capture (credentials removed)."""
    _authorise(request, local_only=True)
    if isinstance(body.har, str) and len(body.har) > MAX_HAR_TEXT:
        raise HTTPException(413, "This capture is too large (over 60 MB). Record a shorter session.")
    try:
        return api_forge.inspect_har(body.har)
    except api_forge.ForgeError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/api/forge/generate")
def forge_generate(body: ForgeGenerateIn, request: Request) -> dict[str, Any]:
    """Generate typed Python and TypeScript clients, examples and a Mewlith Skill from a capture."""
    _authorise(request, local_only=True)
    if body.har is None and body.summary is None:
        raise HTTPException(422, "Provide a .har capture or an inspected summary.")
    if isinstance(body.har, str) and len(body.har) > MAX_HAR_TEXT:
        raise HTTPException(413, "This capture is too large (over 60 MB). Record a shorter session.")
    try:
        if body.har is not None:
            summary = api_forge.inspect_har(body.har)
        else:
            summary = _rescrub(body.summary or {})
        return api_forge.generate(summary=summary, languages=body.languages, skill=body.skill,
                                  refine=body.refine, client_name=body.client_name or None)
    except api_forge.ForgeError as exc:
        raise HTTPException(422, str(exc)) from None

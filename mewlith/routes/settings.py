"""Settings and disclaimer routes."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, HTTPException, Request
from mewlith import __version__, policy, settings as settings_mod, tenancy
from mewlith.routes._common import _authorise

router = APIRouter()


@router.get("/api/settings")
def settings_get(request: Request) -> dict[str, Any]:
    _authorise(request)
    if tenancy.multiuser():  # never the host's settings (allowed folders etc.)
        return {"theme": "midnight", "default_mode": "agent", "hosted": True, "effective_approval_mode": "ask"}
    return {**settings_mod.load(), "effective_approval_mode": policy.mode()}


@router.get("/api/state")
def state_get(request: Request) -> dict[str, Any]:
    """Typed bootstrap state for the UI: one authorised read, no probing.

    Nothing here touches the keychain or asks a provider anything; it only
    reflects saved settings (and, hosted, a stub - never the host's values),
    so the first paint can be correct without a round of separate calls.
    """
    _authorise(request)
    if tenancy.multiuser():  # never the host's settings (allowed folders etc.)
        stub = {"theme": "midnight", "default_mode": "agent", "hosted": True,
                "effective_approval_mode": "ask"}
        return {"version": __version__, "hosted": True, "mode": "agent", "default_mode": "agent",
                "provider": {"preferred": None},
                "model": {"provider": None, "model": None, "local_model": None, "gguf_model": None},
                "theme": {"stored": "midnight", "accent": settings_mod.DEFAULTS["accent"],
                          "layout": "centred"},
                "offline": False, "effective_approval_mode": "ask", "settings": stub}
    saved = settings_mod.load()
    from mewlith import ai_tasks

    model_provider, model = ai_tasks.pick("chat")
    return {"version": __version__, "hosted": False,
            "mode": saved.get("mode") or saved.get("default_mode") or "agent",
            "default_mode": saved.get("default_mode") or "agent",
            "provider": {"preferred": saved.get("preferred_provider")},
            "model": {"provider": model_provider, "model": model,
                      "local_model": saved.get("local_model"), "gguf_model": saved.get("gguf_model")},
            "theme": {"stored": saved.get("theme"), "accent": saved.get("accent"),
                      "layout": saved.get("layout")},
            "offline": bool(saved.get("offline")), "effective_approval_mode": policy.mode(),
            "settings": saved}


@router.get("/api/disclaimer")
def disclaimer_get(request: Request) -> dict[str, Any]:
    """The first-launch disclaimer and whether this install agreed to the current version."""
    _authorise(request)
    from mewlith import disclaimer

    if tenancy.multiuser():
        return {**disclaimer.load(), "accepted": True, "hosted": True}
    return disclaimer.status(settings_mod.load(), __version__)


@router.post("/api/disclaimer/accept")
def disclaimer_accept(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import disclaimer

    if body.get("agree") is not True:
        raise HTTPException(400, "tick I agree first")
    try:
        rec = disclaimer.record(int(body.get("version") or -1), __version__)
    except (TypeError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from None
    settings_mod.record_disclaimer(rec)
    return disclaimer.status(settings_mod.load(), __version__)


@router.put("/api/settings")
def settings_put(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    try:
        updated = settings_mod.update(body)
        if body.get("offline") is True or body.get("gguf_model"):
            from mewlith import gguf_runtime

            gguf_runtime.prewarm_background()
        return {**updated, "effective_approval_mode": policy.mode()}
    except settings_mod.SettingsError as exc:
        raise HTTPException(400, str(exc)) from None

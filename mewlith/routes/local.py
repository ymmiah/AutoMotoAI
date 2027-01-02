"""Offline and local AI routes."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, HTTPException, Request
from mewlith.routes import _common
from mewlith.routes._common import _authorise
from pathlib import Path
from fastapi import File, UploadFile

router = APIRouter()


@router.get("/api/local")
def local_ai_status(request: Request, fresh: int = 0) -> dict[str, Any]:
    """Offline AI panel: hardware, recommended models, Ollama status, downloads in progress.

    Hardware is cached after the first read. ``fresh=1`` (the Refresh button) reads the hardware again and
    probes Ollama again, so the recommendations follow a new graphics card or freed memory.
    """
    _authorise(request, local_only=True)
    from mewlith import local_llm

    if fresh:
        local_llm._HW.clear()
    return local_llm.status(fresh=bool(fresh))


@router.post("/api/local/gguf/cleanup-legacy")
def local_gguf_cleanup_legacy(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Delete AutoMoto-era duplicate model files, only after the user confirmed in the Offline AI panel."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.delete_legacy_duplicates(confirm=body.get("confirm") is True)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/local/pull")
def local_ai_pull(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Download a model with the local Ollama (one click in Settings)."""
    _authorise(request, local_only=True)
    from mewlith import local_llm

    try:
        return local_llm.pull(str(body.get("model") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/api/local/start")
def local_ai_start(request: Request) -> dict[str, Any]:
    """Start Ollama on this computer by an explicit user action."""
    _authorise(request, local_only=True)
    from mewlith import local_llm

    try:
        return local_llm.start_ollama()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/api/local/test")
def local_ai_test(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """Check that a downloaded local model can actually answer."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime, local_llm

    model = str(body.get("model") or "")
    try:
        if body.get("engine") == "gguf" or gguf_runtime.by_id(model) or model.startswith("custom-"):
            return gguf_runtime.test_model(model)
        return local_llm.test_ollama(model)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/api/local/doctor")
def local_ai_doctor(request: Request) -> dict[str, Any]:
    """Diagnose the selected built-in model without using cloud or downloading anything."""
    _authorise(request, local_only=True)
    from mewlith import offline_doctor

    if any(task.status in {"queued", "running", "waiting_approval"} for task in list(_common.TASKS.tasks.values())):
        return offline_doctor._failure("busy")
    return offline_doctor.run()


@router.post("/api/local/gguf/pull")
def local_gguf_pull(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Download one curated GGUF model. The built-in engine is fetched on first use."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.pull(str(body.get("model") or body.get("id") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/api/local/gguf/jobs")
def local_gguf_jobs(request: Request) -> dict[str, Any]:
    """Lightweight download & engine load progress (zero Ollama or hardware probes)."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    return {"jobs": gguf_runtime.jobs(), "load": gguf_runtime.load_state(),
            "installed": gguf_runtime.installed_ids(), "runtime": gguf_runtime.runtime_status()}


@router.post("/api/local/gguf/pull/cancel")
def local_gguf_pull_cancel(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Cancel an active or paused model download and remove its partial file."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    return gguf_runtime.cancel_download(str(body.get("model") or body.get("id") or ""))


@router.post("/api/local/gguf/pull/pause")
def local_gguf_pull_pause(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Pause an active model download while preserving its partial file for Range resume."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    return gguf_runtime.pause_download(str(body.get("model") or body.get("id") or ""))


@router.post("/api/local/gguf/pull/resume")
def local_gguf_pull_resume(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Resume a paused or interrupted model download from its partial file."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.resume_download(str(body.get("model") or body.get("id") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/api/local/gguf/runtime/ensure")
def local_gguf_runtime_ensure(request: Request) -> dict[str, Any]:
    """Download/verify the built-in llama.cpp runtime binary as its own visible setup step."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.ensure_runtime()
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/api/local/gguf/cancel")
def local_gguf_cancel(request: Request) -> dict[str, Any]:
    """Stop the current built-in generation. The loaded model stays in memory."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    gguf_runtime.cancel_generation()
    return {"ok": True, "cancelled": True}


@router.post("/api/local/gguf/use")
def local_gguf_use(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        res = gguf_runtime.use(str(body.get("model") or body.get("id") or ""))
        gguf_runtime.prewarm_background(res.get("id"))
        return res
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/api/local/gguf/delete")
def local_gguf_delete(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.delete(str(body.get("model") or body.get("id") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/api/local/gguf/import")
def local_gguf_import(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Copy a GGUF file that is already on this computer into the model folder."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.import_file(Path(str(body.get("path") or "")))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/api/local/gguf/upload")
def local_gguf_upload(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    """Accept a GGUF upload from the browser. The bytes are written to the model folder."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.import_stream(file.file, file.filename or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/api/local/mewpet-preview")
def mewpet_preview_capability(request: Request):
    import os
    if not _common._local(request) or not _common._session_ok(request):
        raise HTTPException(403,"MewPet preview requires a local authenticated session.")
    return {"enabled":os.environ.get("MEWLITH_MEWPET_EXPERIMENTAL")=="1",
            "native_overlay":False,"desktop_control":False}

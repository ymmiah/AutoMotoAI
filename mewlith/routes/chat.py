"""Chat, agent, task and conversation routes."""

from __future__ import annotations

from typing import Any
from threading import BoundedSemaphore
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from mewlith import config, sandbox, tenancy
from mewlith.routes import _common
from mewlith.routes._common import MAX_IMAGES, AgentIn, ApproveIn, ChatConvIn, ChatIn, ConvIn, ConvPatch, RecommendIn, _CODING_START_LOCK, _authorise, _check_message, _count_images, _hosted_gate, _is_loopback, _local, _local_apps_ok, _owner, _run_chat, _saver, _session_ok, classify_task, recommend_provider, status
from pydantic import BaseModel, Field
from mewlith.conversations import Conversations
from mewlith.memory import Memory
from mewlith.agent import split_actions, system_prompt
from mewlith.router import AllProvidersFailed, NoProviderError
import secrets
import time


def _model_arg(model: str | None) -> str | None:
    """The chat box's model id, or None. A bad id is refused before it reaches a provider."""
    if model is None:
        return None
    chosen = model.strip()
    if not chosen:
        return None
    from mewlith.ai_tasks import MODEL_RE

    if not MODEL_RE.fullmatch(chosen):
        raise HTTPException(422, "model must be a model id")
    return chosen


def _chat_history_limit() -> int:
    """How many recent messages a streamed chat turn sends (MEWLITH_CHAT_HISTORY_LIMIT, default 20)."""
    try:
        return max(2, min(200, int(config.env("MEWLITH_CHAT_HISTORY_LIMIT", "20") or "20")))
    except ValueError:
        return 20


def automemory_text(content: Any) -> str:
    from mewlith import automemory

    return automemory.user_text(content)


def _learn_in_background(text: str) -> None:
    """Run automemory.learn off the pre-first-token path, in a daemon thread."""
    import contextvars
    import threading

    def run() -> None:
        from mewlith import automemory

        try:
            automemory.learn(Memory(), text, source="chat")
        except Exception:  # noqa: BLE001 - memory is best effort
            pass

    ctx = contextvars.copy_context()
    threading.Thread(target=ctx.run, args=(run,), name="mewlith-automemory", daemon=True).start()


router = APIRouter()


def _v1_auth(request: Request) -> None:
    from mewlith import free_router

    if tenancy.multiuser() or not _is_loopback(request):
        raise HTTPException(403, "the Mewlith free router only answers apps on this computer")
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not (free_router.check_token(bearer) or _session_ok(request)):
        raise HTTPException(401, "use Authorization: Bearer <token from Settings > AI providers > Free AI>")


class V1ChatIn(BaseModel):
    model: str = Field("mewlith-free", max_length=60)
    messages: list[dict[str, Any]] = Field(..., min_length=1, max_length=400)
    stream: bool = False
    temperature: float | None = Field(None, ge=0, le=2)
    max_tokens: int | None = Field(None, ge=1, le=32768)


@router.get("/v1/models")
def v1_models(request: Request) -> dict[str, Any]:
    _v1_auth(request)
    from mewlith import ai_tasks

    ids = ["mewlith-free"] + [f"mewlith-free:{t}" for t in ai_tasks.TASKS]
    return {"object": "list", "data": [{"id": i, "object": "model", "owned_by": "mewlith"} for i in ids]}


@router.post("/v1/chat/completions")
def v1_chat(body: V1ChatIn, request: Request) -> Any:
    """OpenAI-compatible chat on 127.0.0.1: built-in offline AI, then your free providers, then your others, with failover."""
    _v1_auth(request)
    from mewlith import ai_tasks, router

    name, _, job = body.model.partition(":")
    if name != "mewlith-free" or (job and job not in ai_tasks.TASKS):
        raise HTTPException(404, "model must be mewlith-free or mewlith-free:<job> (see /v1/models)")
    msgs = [{"role": str(m.get("role", "user")), "content": m.get("content", "")} for m in body.messages
            if m.get("role") in ("system", "user", "assistant")]
    gen = {k: v for k, v in (("temperature", body.temperature), ("max_tokens", body.max_tokens)) if v is not None}
    try:
        ans = router.ask(msgs, ai_task=job or "chat", **gen)
    except router.FailoverPaused as exc:
        raise HTTPException(409, str(exc)) from None
    except NoProviderError as exc:
        raise HTTPException(503, str(exc)) from None
    except AllProvidersFailed as exc:
        raise HTTPException(502, "; ".join(exc.hints) or "all AI providers failed") from None
    cid, now = "chatcmpl-" + secrets.token_hex(8), int(time.time())
    meta = {"mewlith": {"provider": ans.provider, "switched": [t["switch"] for t in ans.tried if t.get("switch")]}}
    if body.stream:
        import json

        from fastapi.responses import StreamingResponse

        chunk = {"id": cid, "object": "chat.completion.chunk", "created": now, "model": ans.model,
                 "choices": [{"index": 0, "delta": {"role": "assistant", "content": ans.text}, "finish_reason": "stop"}], **meta}
        return StreamingResponse(iter([f"data: {json.dumps(chunk)}\n\n", "data: [DONE]\n\n"]), media_type="text/event-stream")
    return {"id": cid, "object": "chat.completion", "created": now, "model": ans.model, **meta,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": ans.text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


@router.post("/api/recommend")
def recommend(body: RecommendIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"task": classify_task(body.task, has_image=body.has_image),
            "provider": recommend_provider(body.task, has_image=body.has_image, keys=body.keys),
            "provider_any": recommend_provider(body.task, has_image=body.has_image, only_configured=False)}


@router.post("/api/chat")
def chat(body: ChatIn, request: Request):
    _authorise(request)
    if _count_images(body.messages) > MAX_IMAGES:
        raise HTTPException(413, f"max {MAX_IMAGES} images per request")
    meter = _hosted_gate(request)
    desktop = config.desktop_enabled() and _local(request) and body.client != "mobile"
    return _run_chat(body.messages, prefer=body.prefer, need_vision=body.need_vision,
                     keys=None if meter else body.keys, client=body.client, desktop=desktop, meter=meter,
                     model=_model_arg(body.model))


# -- v5 agent --------------------------------------------------------------------
@router.post("/api/agent")
def agent_start(body: AgentIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    meter = _hosted_gate(request)
    desktop = config.desktop_enabled() and _local(request) and body.client != "mobile"
    coding_budget = None
    if body.coding is not None:
        from mewlith import developer_studio, developer_task_plan
        from mewlith.developer_coding_budget import CodingBudget

        if not _local(request) or body.client not in ("web", "desktop") or not body.workspace:
            raise HTTPException(403, "Bounded coding requires a local Developer Studio project.")
        root = developer_studio._project(body.workspace)
        if not developer_studio._trusted(root, developer_studio._load()):
            raise HTTPException(403, "Trust this exact project before starting a coding run.")
        if not isinstance(body.message, str) or not body.message.startswith(body.coding.request):
            raise HTTPException(422, "The coding task must match the reviewed plan request.")
        current = developer_task_plan.task_plan(
            request, developer_task_plan.PlanIn(
                project=str(root), request=body.coding.request,
            ),
        )
        if current["plan_id"] != body.coding.plan_id:
            raise HTTPException(409, "Plan or source files changed. Review a fresh plan.")
        coding_budget = CodingBudget(
            max_steps=body.coding.max_steps,
            max_operations=body.coding.max_operations,
            max_seconds=body.coding.max_seconds,
        )
    conv_id, on_done = None, None
    if body.conversation_id:
        convs = Conversations()
        if not convs.get(body.conversation_id, with_messages=False):
            raise HTTPException(404, "no such conversation")
        if body.message is None:
            raise HTTPException(422, "message is required with conversation_id")
        _check_message(body.message)
        convs.add_message(body.conversation_id, "user", body.message)
        msgs = convs.history(body.conversation_id)
        conv_id = body.conversation_id
        on_done = _saver(conv_id)
    else:
        if not body.messages:
            raise HTTPException(422, "messages or conversation_id is required")
        msgs = [m for m in body.messages if m.get("role") in ("user", "assistant")]
    if _count_images(msgs) > MAX_IMAGES:
        raise HTTPException(413, f"max {MAX_IMAGES} images per request")
    from mewlith import agents as agents_mod

    if body.agent and agents_mod.get(body.agent) is None:
        raise HTTPException(422, f"no agent '{body.agent[:40]}'")
    agent_id = agents_mod.get(body.agent).id if body.agent else None
    unknown = [a for a in (body.agents or []) if agents_mod.get(a) is None]
    if unknown:
        raise HTTPException(422, f"no agent '{str(unknown[0])[:40]}'")
    workspace = None
    if body.workspace:
        if not _local(request):
            raise HTTPException(403, "choosing a workspace folder is only allowed on this computer")
        try:
            workspace = str(sandbox.check_root(body.workspace))
        except sandbox.SandboxError as exc:
            raise HTTPException(400, str(exc)) from None
    from contextlib import nullcontext
    with _CODING_START_LOCK if coding_budget is not None else nullcontext():
        if coding_budget is not None and any(
            t.coding_budget is not None and
            t.status in ("queued", "running", "waiting_approval")
            for t in _common.TASKS.tasks.values()
        ):
            raise HTTPException(409, "Another bounded coding task is still active.")
        task = _common.TASKS.start(msgs, source="web" if meter else body.client, keys=None if meter else body.keys,
                           prefer=body.prefer, model=_model_arg(body.model),
                           max_steps=coding_budget.max_steps if coding_budget else body.max_steps,
                           agent_kwargs={"desktop": desktop, "client": body.client, "workspace": workspace,
                                         "local_apps": _local_apps_ok(request, body.client), "meter": meter,
                                         "coding_budget": coding_budget, "agent_id": agent_id,
                                         "active_agents": (agents_mod.normalise(body.agents) if body.agents is not None
                                                           else agents_mod.selection(workspace)),
                                         "session": body.session or conv_id},
                           conversation_id=conv_id, on_done=on_done, owner=_owner(request),
                           coding_budget=coding_budget,
                           artifact_capture_allowed=_local(request) and _session_ok(request))
    return {"task_id": task.id, "status": task.status, "conversation_id": conv_id,
            "coding_budget": coding_budget.snapshot() if coding_budget else None}


@router.get("/api/tasks")
def tasks_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"tasks": _common.TASKS.list(_owner(request))}


@router.get("/api/tasks/{task_id}")
def task_get(task_id: str, request: Request, since: int = 0) -> dict[str, Any]:
    _authorise(request)
    t = _common.TASKS.get(task_id, _owner(request))
    if not t:
        raise HTTPException(404, "no such task")
    events = t.events[max(0, since):]
    return {**t.summary(), "events": events, "next": max(0, since) + len(events)}


@router.get("/api/tasks/{task_id}/stream")
def task_stream(task_id: str, request: Request, since: int = 0):
    """Real-time SSE stream of task events and status updates (zero polling delay)."""
    import json

    from fastapi.responses import StreamingResponse

    _authorise(request)
    t = _common.TASKS.get(task_id, _owner(request))
    if not t:
        raise HTTPException(404, "no such task")

    def gen():
        idx = max(0, since)
        while True:
            with t._ev_cv:
                if idx >= len(t.events) and t.status in ("queued", "running", "waiting_approval"):
                    t._ev_cv.wait(timeout=15.0)
                batch = list(t.events[idx:])
                idx += len(batch)
                status = t.status
                summary = t.summary()
            if batch or status not in ("queued", "running", "waiting_approval"):
                payload = {**summary, "events": batch, "next": idx}
                yield "data: " + json.dumps(payload) + "\n\n"
            else:
                yield ": keepalive\n\n"
            if status not in ("queued", "running", "waiting_approval"):
                return

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/api/tasks/{task_id}/approve")
def task_approve(task_id: str, body: ApproveIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    if not _common.TASKS.approve(task_id, body.call_id, body.approve, _owner(request)):
        raise HTTPException(409, "nothing waiting for that approval")
    return {"ok": True}


@router.get("/api/tasks/{task_id}/skill-draft")
def task_skill_draft(task_id: str, request: Request) -> dict[str, Any]:
    """A reviewable SKILL.md draft from a finished task. Nothing is saved until the person saves it."""
    _authorise(request, local_only=True)
    from mewlith import task_skills

    t = _common.TASKS.get(task_id, _owner(request))
    if not t:
        raise HTTPException(404, "no such task")
    try:
        return task_skills.draft(t)
    except task_skills.DraftError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/api/tasks/{task_id}/cancel")
def task_cancel(task_id: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    if not _common.TASKS.cancel(task_id, _owner(request)):
        raise HTTPException(404, "no such task")
    return {"ok": True}


# -- conversations (GUI) --------------------------------------------------------------
@router.get("/api/conversations")
def conv_list(request: Request, q: str = "") -> dict[str, Any]:
    _authorise(request)
    return {"conversations": Conversations().list(q)}


@router.post("/api/conversations")
def conv_create(body: ConvIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return Conversations().create(body.title, body.mode)


def _artifact_local(request: Request, cid: str):
    import os
    from mewlith.artifact_catalog import ArtifactCatalog
    if not _local(request) or not _session_ok(request):
        raise HTTPException(403, "Artifacts require a local authenticated session.")
    if os.environ.get("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL") != "1":
        raise HTTPException(404, "Artifacts unavailable.")
    if not Conversations().get(cid, with_messages=False):
        raise HTTPException(404, "Conversation not found.")
    return ArtifactCatalog()


@router.get("/api/conversations/{cid}/artifacts")
def artifact_list(cid: str, request: Request, after_id: str | None = None, limit: int = 100):
    from mewlith.artifact_catalog import CatalogError
    try:
        return _artifact_local(request, cid).list_scope(cid, after_id=after_id, limit=limit)
    except CatalogError:
        raise HTTPException(400, "Artifact list unavailable.") from None


@router.get("/api/conversations/{cid}/artifacts/events")
def artifact_events(cid: str, request: Request, after: int = 0, limit: int = 100):
    from mewlith.artifact_catalog import CatalogError
    try:
        return {"events": _artifact_local(request, cid).events(cid, after=after, limit=limit)}
    except CatalogError:
        raise HTTPException(400, "Artifact events unavailable.") from None


@router.get("/api/conversations/{cid}/artifacts/{artifact_id}/revisions")
def artifact_revisions(cid: str, artifact_id: str, request: Request):
    from mewlith.artifact_catalog import CatalogError
    try:
        return {"revisions": _artifact_local(request, cid).revisions(cid, artifact_id)}
    except CatalogError:
        raise HTTPException(404, "Artifact revisions unavailable.") from None


_ARTIFACT_READ_SLOTS = BoundedSemaphore(2)


@router.get("/api/conversations/{cid}/artifacts/{artifact_id}/content")
def artifact_content(cid: str, artifact_id: str, request: Request, revision: int):
    return _artifact_attachment(cid,artifact_id,request,revision,external=False)


@router.get("/api/conversations/{cid}/artifacts/{artifact_id}/external-copy-info")
def artifact_external_copy_info(cid: str,artifact_id: str,request: Request,revision: int):
    from mewlith.artifact_catalog import CatalogError, MAX_ARTIFACT_BYTES
    from mewlith.artifact_external import external_copy_info
    catalog=_artifact_local(request,cid)
    try:
        record=catalog.get(cid,artifact_id)
        meta=next((r for r in catalog.revisions(cid,artifact_id) if r["number"]==revision),None)
    except CatalogError:
        raise HTTPException(404,"Artifact revision unavailable.") from None
    if not meta or not 0<=meta["byte_size"]<=MAX_ARTIFACT_BYTES:
        raise HTTPException(404,"Artifact revision unavailable.")
    return external_copy_info(record["name"],meta)


@router.get("/api/conversations/{cid}/artifacts/{artifact_id}/external-copy")
def artifact_external_copy(cid: str,artifact_id: str,request: Request,revision: int):
    return _artifact_attachment(cid,artifact_id,request,revision,external=True)


@router.get("/api/conversations/{cid}/artifacts/{artifact_id}/playback")
def artifact_playback(cid: str,artifact_id: str,request: Request,revision: int):
    return _artifact_attachment(cid,artifact_id,request,revision,external=False,playback=True)


def _artifact_attachment(cid: str, artifact_id: str, request: Request, revision: int, *, external: bool, playback: bool=False):
    import hashlib
    import tempfile
    from urllib.parse import quote
    from fastapi.responses import StreamingResponse
    from starlette.background import BackgroundTask
    from mewlith.artifact_catalog import CatalogError, CHUNK, MAX_ARTIFACT_BYTES

    catalog = _artifact_local(request, cid)
    try:
        record = catalog.get(cid, artifact_id)
        meta = next((r for r in catalog.revisions(cid, artifact_id) if r["number"] == revision), None)
    except CatalogError:
        raise HTTPException(404, "Artifact content unavailable.") from None
    if not meta or not 0 <= meta["byte_size"] <= MAX_ARTIFACT_BYTES:
        raise HTTPException(404, "Artifact revision unavailable.")
    if playback:
        from pathlib import Path
        from mewlith.file_viewer import MAX_VIEW_BYTES
        if Path(record["name"]).suffix.lower()!=".mp4" or meta["byte_size"]>MAX_VIEW_BYTES:
            raise HTTPException(415,"Managed playback is limited to bounded MP4 files.")
    if not _ARTIFACT_READ_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "Artifact readers are busy. Try again.")
    copied = None
    closed = False

    def cleanup():
        nonlocal closed
        if closed:
            return
        closed = True
        try:
            if copied is not None:
                copied.close()
        finally:
            _ARTIFACT_READ_SLOTS.release()

    try:
        copied = tempfile.SpooledTemporaryFile(max_size=CHUNK, mode="w+b", dir=catalog.root)
        digest, size = hashlib.sha256(), 0
        with catalog.open_verified(cid, artifact_id, revision=revision) as stream:
            while block := stream.read(CHUNK):
                size += len(block)
                if size > meta["byte_size"]:
                    raise CatalogError("Artifact changed.")
                digest.update(block)
                copied.write(block)
        if size != meta["byte_size"] or digest.hexdigest() != meta["sha256"]:
            raise CatalogError("Artifact changed.")
        copied.seek(0)
        if playback:
            header=copied.read(12)
            if len(header)!=12 or header[4:8]!=b"ftyp":
                raise CatalogError("MP4 container header not recognised.")
            copied.seek(0)
    except (CatalogError, OSError):
        cleanup()
        raise HTTPException(409, "Artifact integrity verification failed.") from None
    except BaseException:
        cleanup()
        raise

    def chunks():
        try:
            while block := copied.read(CHUNK):
                yield block
        finally:
            cleanup()

    filename=record["name"]
    if external:
        from mewlith.artifact_external import external_copy_info
        filename=external_copy_info(filename,meta)["filename"]
    return StreamingResponse(chunks(), media_type="video/mp4" if playback else "application/octet-stream",
        headers={"Content-Disposition": ("inline" if playback else "attachment")+"; filename*=UTF-8''" + quote(filename, safe=""),
                 "Content-Length": str(size), "X-Content-Type-Options": "nosniff",
                 "X-Mewlith-Artifact-Revision": str(revision), "X-Mewlith-Content-SHA256":meta["sha256"],
                 "Content-Security-Policy": "default-src 'none'; sandbox", "Cache-Control": "no-store"},
        background=BackgroundTask(cleanup))


def _artifact_view(cid: str, artifact_id: str, request: Request, revision: int, *, page: int, sheet: int=0, offset: int=0, raster_only: bool=False):
    from fastapi.responses import Response
    from mewlith.artifact_catalog import CatalogError
    from mewlith.file_viewer import materialise, preview_info, raster
    catalog=_artifact_local(request,cid)
    try:
        record=catalog.get(cid,artifact_id)
        meta=next((r for r in catalog.revisions(cid,artifact_id) if r["number"]==revision),None)
        if not meta:
            raise HTTPException(404,"Artifact revision unavailable.")
        with catalog.open_verified(cid,artifact_id,revision=revision) as stream, materialise(stream,record["name"],meta["sha256"]) as path:
            if raster_only:
                return Response(raster(path,page=page),media_type="image/png",
                    headers={"X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'","Cache-Control":"no-store"})
            return preview_info(path,page=page,sheet=sheet,offset=offset)
    except CatalogError:
        raise HTTPException(404,"Verified artifact unavailable.") from None


@router.get("/api/conversations/{cid}/artifacts/{artifact_id}/preview")
def artifact_preview(cid: str,artifact_id: str,request: Request,revision: int,page: int=1,sheet: int=0,offset: int=0):
    return _artifact_view(cid,artifact_id,request,revision,page=page,sheet=sheet,offset=offset)


@router.get("/api/conversations/{cid}/artifacts/{artifact_id}/raster")
def artifact_raster(cid: str,artifact_id: str,request: Request,revision: int,page: int=1):
    return _artifact_view(cid,artifact_id,request,revision,page=page,raster_only=True)


class ManagedStudioCopyIn(BaseModel):
    revision: int = Field(..., ge=1, strict=True)
    studio: str = Field(..., max_length=20)


@router.post("/api/conversations/{cid}/artifacts/{artifact_id}/studio")
def artifact_studio_copy(cid: str, artifact_id: str, body: ManagedStudioCopyIn, request: Request):
    import os
    from mewlith.artifact_catalog import ArtifactCatalog, CatalogError
    from mewlith.studio_handoff import copy_into_studio

    if not _local(request) or not _session_ok(request):
        raise HTTPException(403, "Studio copy requires a local authenticated session.")
    if os.environ.get("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL") != "1":
        raise HTTPException(404, "Studio copy unavailable.")
    if not Conversations().get(cid, with_messages=False):
        raise HTTPException(404, "Conversation not found.")
    try:
        catalog = ArtifactCatalog()
        artifact = catalog.get(cid, artifact_id)
        revision = next((r for r in catalog.revisions(cid, artifact_id) if r["number"] == body.revision), None)
        if not revision:
            raise HTTPException(409, "Verified revision unavailable.")
        with catalog.open_verified(cid, artifact_id, revision=body.revision) as stream:
            return copy_into_studio(request, stream=stream, name=artifact["name"],
                                    studio=body.studio, expected_sha256=revision["sha256"])
    except CatalogError:
        raise HTTPException(404, "Verified artifact unavailable.") from None


@router.get("/api/conversations/{cid}")
def conv_get(cid: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    conv = Conversations().get(cid)
    if not conv:
        raise HTTPException(404, "no such conversation")
    return conv


@router.patch("/api/conversations/{cid}")
def conv_patch(cid: str, body: ConvPatch, request: Request) -> dict[str, Any]:
    _authorise(request)
    convs = Conversations()
    if not convs.get(cid, with_messages=False):
        raise HTTPException(404, "no such conversation")
    if body.title is not None and not convs.rename(cid, body.title):
        raise HTTPException(422, "title is empty")
    if body.mode is not None and not convs.set_mode(cid, body.mode):
        raise HTTPException(422, "mode must be agent or chat")
    return convs.get(cid, with_messages=False)  # type: ignore[return-value]


@router.delete("/api/conversations/{cid}")
def conv_delete(cid: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"ok": Conversations().delete(cid)}


@router.post("/api/conversations/chat")
def conv_chat(body: ChatConvIn, request: Request):
    """Plain (no tools) chat turn inside a saved conversation."""
    _authorise(request)
    convs = Conversations()
    if not convs.get(body.conversation_id, with_messages=False):
        raise HTTPException(404, "no such conversation")
    _check_message(body.message)
    meter = _hosted_gate(request)
    convs.add_message(body.conversation_id, "user", body.message)
    desktop = config.desktop_enabled() and _local(request) and body.client != "mobile"
    msgs = convs.history(body.conversation_id)
    res = _run_chat(msgs, prefer=body.prefer, need_vision=False, keys=None if meter else body.keys,
                    client=body.client, desktop=desktop, meter=meter, model=_model_arg(body.model))
    if isinstance(res, JSONResponse):
        return res
    convs.add_message(body.conversation_id, "assistant", res["text"],
                      {"provider": res["provider"], "model": res["model"], "tried": res["tried"], "mode": "chat",
                       "actions": res.get("actions", [])})
    return res


@router.post("/api/conversations/chat/stream")
def conv_chat_stream(body: ChatConvIn, request: Request):
    """Chat tokens as they are produced. Used when Offline or the built-in engine is selected."""
    import json

    from fastapi.responses import StreamingResponse

    _authorise(request)
    convs = Conversations()
    if not convs.get(body.conversation_id, with_messages=False):
        raise HTTPException(404, "no such conversation")
    _check_message(body.message)
    meter = _hosted_gate(request)
    chosen_model = _model_arg(body.model)
    convs.add_message(body.conversation_id, "user", body.message)
    desktop = config.desktop_enabled() and _local(request) and body.client != "mobile"
    history = convs.history(body.conversation_id, limit=_chat_history_limit())

    def _text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
        return str(content or "")

    def gen():
        from mewlith import gguf_runtime, local_llm

        use_builtin = (local_llm.offline() or body.prefer in {"local", "gguf"}) and gguf_runtime.ready()
        if use_builtin:
            messages = [{"role": "system", "content":
                         "You are a helpful assistant running on this computer. Answer directly and briefly."}]
            for item in history:
                if item.get("role") in {"user", "assistant"}:
                    messages.append({"role": item["role"], "content": _text(item.get("content"))})
            parts: list[str] = []
            started = time.monotonic()
            count = 0
            try:
                for token in gguf_runtime.iter_chat(messages):
                    if gguf_runtime.generation_cancelled():
                        yield "data: " + json.dumps({"cancelled": True}) + "\n\n"
                        return
                    parts.append(token)
                    count += 1
                    elapsed = max(time.monotonic() - started, 0.001)
                    yield "data: " + json.dumps({"token": token, "tps": round(count / elapsed, 1)}) + "\n\n"
            except ValueError as exc:
                yield "data: " + json.dumps({"error": str(exc)[:300]}) + "\n\n"
                return
            if gguf_runtime.generation_cancelled():
                yield "data: " + json.dumps({"cancelled": True}) + "\n\n"
                return
            full = "".join(parts).strip()
            if not full:
                yield "data: " + json.dumps({"error": "The offline model returned no reply."}) + "\n\n"
                return
            elapsed = max(time.monotonic() - started, 0.001)
            # Split load from reply: a cold model can spend most of the wait
            # loading, which used to drag the reported tokens/second down and
            # read as "the model is slow" when it was only starting.
            load_seconds = float(gguf_runtime.load_state().get("load_seconds") or 0.0)
            reply_seconds = round(max(elapsed - load_seconds, 0.001), 1)
            tps = round(count / max(elapsed - load_seconds, 0.001), 1)
            model = gguf_runtime.active_filename() or "builtin"
            convs.add_message(body.conversation_id, "assistant", full,
                              {"provider": "local", "model": model, "mode": "chat", "tps": tps,
                               "load_seconds": load_seconds, "reply_seconds": reply_seconds})
            if meter:
                meter.add(elapsed, requests=1, tokens=max(count, 1), kind="chat", detail=f"local/{model}")
            yield "data: " + json.dumps({"done": True, "text": full, "tps": tps,
                                        "provider": "local", "model": model,
                                        "load_seconds": load_seconds, "reply_seconds": reply_seconds,
                                        "notice": gguf_runtime.load_state().get("note") or ""}) + "\n\n"
            return
        from mewlith import router as _router
        from mewlith.router import iter_ask

        msgs = [m for m in history if m.get("role") in ("user", "assistant")]
        if msgs and msgs[-1].get("role") == "user":
            # Memory writes run beside the model request so token 1 never waits on them.
            try:
                _learn_in_background(automemory_text(msgs[-1].get("content")))
            except Exception:  # noqa: BLE001 - memory is best effort
                pass
        started = time.monotonic()
        ans = None
        try:
            if _common.ask is not _router.ask:
                ans = _common.ask(msgs, need_vision=False, prefer=body.prefer,
                          keys=None if meter else body.keys, model=chosen_model,
                          system=system_prompt(desktop=desktop, client=body.client))
                if ans.text:
                    yield "data: " + json.dumps({"token": ans.text, "provider": ans.provider,
                                                 "model": ans.model}) + "\n\n"
            else:
                for ev in iter_ask(msgs, need_vision=False, prefer=body.prefer,
                                   keys=None if meter else body.keys, model=chosen_model,
                                   system=system_prompt(desktop=desktop, client=body.client)):
                    if ev["type"] == "token":
                        yield "data: " + json.dumps({"token": ev["token"], "provider": ev["provider"],
                                                     "model": ev["model"]}) + "\n\n"
                    elif ev["type"] == "done":
                        ans = ev["answer"]
        except NoProviderError as exc:
            from mewlith import offline_doctor
            yield "data: " + json.dumps({"error": str(exc), "error_info": offline_doctor.structured_error("no_online_keys", detail=str(exc))}) + "\n\n"
            return
        except AllProvidersFailed as exc:
            if meter:
                meter.add(time.monotonic() - started, requests=1, kind="chat", detail="failed")
            yield "data: " + json.dumps({"error": str(exc), "tried": exc.tried, "error_info": exc.structured()}) + "\n\n"
            return
        if ans is None:
            from mewlith import offline_doctor
            yield "data: " + json.dumps({"error": "The model did not answer.", "error_info": offline_doctor.structured_error("empty_reply")}) + "\n\n"
            return
        if meter:
            chars = sum(len(m["content"]) if isinstance(m.get("content"), str) else 2000 for m in msgs) + len(ans.text)
            meter.add(time.monotonic() - started, requests=1, tokens=chars // 4, kind="chat",
                      detail=f"{ans.provider}/{ans.model}")
        text, actions = split_actions(ans.text) if desktop else (ans.text, [])
        convs.add_message(body.conversation_id, "assistant", text,
                          {"provider": ans.provider, "model": ans.model, "tried": ans.tried, "mode": "chat",
                           "actions": actions})
        yield "data: " + json.dumps({"done": True, "text": text, "provider": ans.provider,
                                    "model": ans.model, "tried": ans.tried, "tps": None, "actions": actions}) + "\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")

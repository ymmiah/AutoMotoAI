"""Hindsight Memory Map + MewLoop routes.

Every route sits behind Mewlith's existing sign-in (``_authorise``) and
uses the signed-in user's own MewLoop store (``service.get_map`` keys off
``mewlith.home.home()``, which is per-user in hosted mode). No separate
auth ships with MewLoop. Recording is opt-in: TraceGate consent is off by
default for every source, and Shadow lessons are never served to a model.
"""

from __future__ import annotations

import html as html_mod
import secrets
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from mewlith.mewloop import service
from mewlith.mewloop.evaluate import accessibility_audit, evaluate
from mewlith.mewloop.learnloop import LearnLoopMap
from mewlith.routes._common import CSP, WEB_DIR, _authorise

router = APIRouter()


def _map():
    return service.get_map()


# -- map / store -------------------------------------------------------------

@router.get("/api/hindsight/health")
def health(request: Request) -> dict[str, Any]:
    _authorise(request)
    m = _map()
    return {"ok": True, "fts": bool(getattr(m, "fts_available", False)),
            "health": m.health(), "mode": m.mode()}


@router.get("/api/hindsight/map")
def map_data(request: Request, q: str = "") -> dict[str, Any]:
    _authorise(request)
    return _map().neural_map_data(q)


@router.get("/api/hindsight/aggregate")
def aggregate(request: Request, cell: float = 0.25, kind: str = "", status: str = "") -> dict[str, Any]:
    _authorise(request)
    return _map().aggregate(cell=cell, kind=kind, status=status)


@router.get("/api/hindsight/timeline")
def timeline(request: Request, buckets: int = 24) -> dict[str, Any]:
    _authorise(request)
    return _map().timeline(buckets=buckets)


@router.get("/api/hindsight/search")
def search(request: Request, q: str = "") -> dict[str, Any]:
    _authorise(request)
    return {"results": _map().search_fts(q)}


@router.get("/api/hindsight/explain")
def explain(request: Request, q: str = "") -> dict[str, Any]:
    _authorise(request)
    return _map().explain_recall(q)


@router.get("/api/hindsight/practice")
def practice(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"due": _map().practice_due()}


@router.get("/api/hindsight/contradictions")
def contradictions(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"contradictions": _map().contradictions()}


@router.get("/api/hindsight/eval")
def eval_gates(request: Request) -> dict[str, Any]:
    _authorise(request)
    m = _map()
    lessons = m.search("", kind="lesson", status="approved", limit=5)
    cases = [{"cue": n["title"], "relevant_ids": [n["id"]]} for n in lessons] \
        or [{"cue": "release", "relevant_ids": []}]
    return evaluate(m, cases)


@router.get("/api/hindsight/audit")
def audit(request: Request) -> dict[str, Any]:
    _authorise(request)
    panel = (WEB_DIR / "mewloop.html").read_text(encoding="utf-8")
    return accessibility_audit(panel)


class AddIn(BaseModel):
    kind: str = Field(..., max_length=40)
    title: str = Field(..., min_length=1, max_length=300)
    body: str = Field("", max_length=4000)
    expected: str = Field("", max_length=2000)
    private: bool = False


@router.post("/api/hindsight/add")
def add(body: AddIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        return _map().add(body.kind, body.title, body.body,
                          expected=body.expected, private=body.private)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


class ReviewIn(BaseModel):
    id: int
    actual: str = Field("", max_length=2000)


@router.post("/api/hindsight/review")
def review(body: ReviewIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return _map().review(body.id, body.actual)


class IdIn(BaseModel):
    id: int


@router.post("/api/hindsight/approve")
def approve(body: IdIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"ok": _map().approve_lesson(body.id)}


class GradeIn(BaseModel):
    id: int
    grade: int = Field(..., ge=0, le=3)


@router.post("/api/hindsight/practice/grade")
def practice_grade(body: GradeIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return _map().practice_grade(body.id, body.grade)


class WhatIfIn(BaseModel):
    q: str = Field("", max_length=500)
    without: list[int] = Field(default_factory=list, max_length=100)


@router.post("/api/hindsight/what-if")
def what_if(body: WhatIfIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return _map().what_if(body.q, without_ids=body.without)


@router.post("/api/hindsight/import-memory")
def import_memory(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        return _map().import_memory_export(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


# -- MewLoop self-learning -----------------------------------------------------

@router.get("/api/hindsight/learn/status")
def learn_status(request: Request) -> dict[str, Any]:
    _authorise(request)
    return _map().learn_status()


@router.get("/api/hindsight/learn/simulate")
def learn_simulate(request: Request) -> dict[str, Any]:
    _authorise(request)
    with tempfile.TemporaryDirectory(prefix="mewloop-simulation-") as directory:
        sim = LearnLoopMap(Path(directory) / "simulation.db")
        return sim.run_simulation(days=30)


class ModeIn(BaseModel):
    mode: str = Field(..., pattern="^(off|shadow|active)$")


@router.post("/api/hindsight/learn/mode")
def learn_mode(body: ModeIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"mode": _map().set_mode(body.mode)}


class PrivacyIn(BaseModel):
    paused: bool | None = None
    private_mode: bool | None = None


@router.post("/api/hindsight/learn/privacy")
def learn_privacy(body: PrivacyIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    if body.paused is None and body.private_mode is None:
        raise HTTPException(422, "Select a learning or privacy setting.")
    memory = _map()
    if body.paused is not None:
        memory.set_paused(body.paused)
    if body.private_mode is not None:
        memory.set_private_mode(body.private_mode)
    return {"paused": memory.learning_paused(), "private_mode": memory.private_mode()}


class ConsentIn(BaseModel):
    module: str = Field(..., max_length=40)
    category: str = Field(..., max_length=40)
    enabled: bool


@router.post("/api/hindsight/learn/consent")
def learn_consent(body: ConsentIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        return _map().set_consent(body.module, body.category, body.enabled)
    except ValueError:
        raise HTTPException(422, "Unknown source/category combination.") from None


class EventIn(BaseModel):
    module: str = Field(..., max_length=40)
    event_type: str = Field(..., max_length=60)
    payload: dict[str, Any] = Field(default_factory=dict)
    session_id: str = Field("", max_length=120)


@router.post("/api/hindsight/learn/event")
def learn_event(body: EventIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return _map().ingest_event(body.module, body.event_type, body.payload,
                               session_id=body.session_id)


class BatchIn(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=200)
    action: str = Field(..., pattern="^(approve|reject|snooze)$")
    approved_by_user: bool = False
    days: float = Field(7, gt=0, le=365)


@router.post("/api/hindsight/learn/batch")
def learn_batch(body: BatchIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return _map().batch_review(body.ids, body.action,
                               approved_by_user=body.approved_by_user,
                               days=body.days)


class ExpireIn(BaseModel):
    dry_run: bool = True


@router.post("/api/hindsight/learn/expire-low-value")
def learn_expire(body: ExpireIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return _map().expire_low_value_candidates(dry_run=body.dry_run)


class FeedbackIn(BaseModel):
    source: str = Field(..., max_length=40)
    helpful: bool
    node_id: int | None = None
    note: str = Field("", max_length=300)


@router.post("/api/hindsight/learn/feedback")
def learn_feedback(body: FeedbackIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return _map().record_feedback(body.source, helpful=body.helpful,
                                  node_id=body.node_id, note=body.note)


# -- panel page ------------------------------------------------------------------

@router.get("/mewloop", response_class=HTMLResponse)
def mewloop_page(request: Request) -> HTMLResponse:
    """The Style A Memory Map panel, served only to signed-in users."""
    _authorise(request)
    from mewlith import hosted, tenancy
    html = (WEB_DIR / "mewloop.html").read_text(encoding="utf-8")
    if tenancy.multiuser():
        session = hosted.current_user(request)
        if session:
            meta = '<meta name="mewlith-csrf" content="' + html_mod.escape(session[1], quote=True) + '">'
            html = html.replace("</title>", "</title>" + meta, 1)
    nonce = secrets.token_urlsafe(24)
    html = html.replace("<script>", '<script nonce="' + nonce + '">')
    csp = CSP.replace("script-src 'self'", "script-src 'self' 'nonce-" + nonce + "'", 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store",
                                       "Content-Security-Policy": csp})

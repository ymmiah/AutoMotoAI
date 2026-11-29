"""Research Studio V1 — human-authored research plans.

A plan is written by the researcher before retrieval starts: the question,
its decomposition into sub-questions, which providers to ask and how, and
which kinds of sources the project intends to use. Plans are create-only
immutable snapshots in the same private ``artifacts/research/`` folder as
studio projects, under the same size and count limits.

No model decomposition happens in V1: the user writes the plan, and the
software only checks that it is well formed and printable. A plan may link
to a studio project (``project_id``), but it does not execute anything — it
records intent so the later evidence can be judged against what was planned.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from automoto import document_workspace, research_studio
from automoto.visual_studio import _auth

router = APIRouter(prefix="/api/research/studio/plan", tags=["research-plan"])
SCHEMA = "research-plan-v1"
PLAN_FILE = re.compile(r"^research-plan-[0-9a-f]{24}\.research\.json$")
PROJECT_LINK = re.compile(r"^artifacts/research/research-[0-9a-f]{24}\.research\.json$")
PROVIDER = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MAX_PLAN = 65_000
MAX_PLANS = 150


class SubQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(..., min_length=3, max_length=280)
    rationale: str = Field("", max_length=500)

    @model_validator(mode="after")
    def printable(self):
        if not self.text.strip() or CONTROL.search(self.text) or CONTROL.search(self.rationale):
            raise ValueError("Sub-questions must contain printable text.")
        return self


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(..., min_length=3, max_length=320)
    sub_questions: list[SubQuestion] = Field(..., min_length=1, max_length=12)
    # Per-provider search queries, e.g. {"crossref": [...], "local": [...]}.
    # Provider keys are plain identifiers; the registry that executes them
    # lives in research_discovery, so a plan never names a URL or a host.
    search_strategy: dict[str, list[str]] = Field(..., min_length=1, max_length=8)
    # Intended source kinds and counts, e.g. {"local_documents": 5, "arxiv": 3}.
    source_plan: dict[str, int] = Field(..., min_length=1, max_length=8)
    status: Literal["draft", "active", "complete"] = "draft"
    project_id: str | None = None

    @model_validator(mode="after")
    def valid_plan(self):
        if not self.question.strip() or CONTROL.search(self.question):
            raise ValueError("Research plan question must contain printable text.")
        texts = [item.text.strip().casefold() for item in self.sub_questions]
        if len(set(texts)) != len(texts):
            raise ValueError("Sub-questions must be distinct.")
        for provider, queries in self.search_strategy.items():
            if not PROVIDER.fullmatch(provider):
                raise ValueError("Search strategy provider names must be plain identifiers.")
            if not 1 <= len(queries) <= 8:
                raise ValueError("Each provider needs 1 to 8 search queries.")
            seen: set[str] = set()
            for query in queries:
                if (not isinstance(query, str) or not 3 <= len(query.strip()) <= 180
                        or CONTROL.search(query)):
                    raise ValueError("Search queries must be printable text of 3 to 180 characters.")
                folded = query.strip().casefold()
                if folded in seen:
                    raise ValueError("Search queries must be distinct within a provider.")
                seen.add(folded)
        total = 0
        for kind, count in self.source_plan.items():
            if not PROVIDER.fullmatch(kind):
                raise ValueError("Source plan kinds must be plain identifiers.")
            if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 50:
                raise ValueError("Source plan counts must be whole numbers from 0 to 50.")
            total += count
        if total > 100:
            raise ValueError("A research plan covers at most 100 intended sources.")
        if self.project_id is not None and not PROJECT_LINK.fullmatch(self.project_id):
            raise ValueError("project_id must name a saved research project.")
        return self


def _file(raw: str) -> Path:
    prefix = "artifacts/research/"
    if not isinstance(raw, str) or len(raw) > 110 or not raw.startswith(prefix):
        raise HTTPException(403, "Only saved private research plans can be opened.")
    name = raw[len(prefix):]
    if not PLAN_FILE.fullmatch(name):
        raise HTTPException(403, "Invalid saved research plan name.")
    file = research_studio._folder() / name
    if file.is_symlink() or not file.is_file():
        raise HTTPException(404, "Saved research plan not found.")
    return file


def _read(path: Path) -> dict:
    if path.stat().st_size > MAX_PLAN:
        raise HTTPException(413, "Saved research plan exceeds the safe limit.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise ValueError("Unsupported research plan schema.")
        PlanIn.model_validate(data["plan"])
        if not isinstance(data.get("created_at"), str):
            raise ValueError("Research plan has no creation time.")
        return data
    except (UnicodeError, OSError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(422, "Saved research plan is corrupt.") from None


@router.get("/list")
def list_plans(request: Request):
    _auth(request)
    folder = research_studio._folder()
    if not folder.is_dir():
        return {"plans": []}
    plans = []
    for file in sorted(folder.iterdir(), key=lambda p: p.name, reverse=True):
        if not PLAN_FILE.fullmatch(file.name) or file.is_symlink() or not file.is_file():
            continue
        try:
            data = _read(file)
        except HTTPException:
            continue
        plan = data["plan"]
        plans.append({
            "path": "artifacts/research/" + file.name,
            "question": plan["question"], "status": plan["status"],
            "created_at": data["created_at"],
            "sub_question_count": len(plan["sub_questions"]),
            "project_id": plan.get("project_id"),
        })
        if len(plans) == 100:
            break
    return {"plans": plans}


@router.get("/open")
def open_plan(request: Request, path: str):
    _auth(request)
    data = _read(_file(path))
    return {
        "path": path, "plan": data["plan"], "saved_at": data["created_at"],
        "historical_snapshot": True, "human_authored": True,
        "warning": "A plan records research intent. It does not execute searches or verify facts.",
    }


@router.post("/create")
def create_plan(body: PlanIn, request: Request):
    _auth(request)
    folder = research_studio._folder(create=True)
    count = sum(1 for item in folder.iterdir()
                if item.is_file() and not item.is_symlink()
                and PLAN_FILE.fullmatch(item.name))
    if count >= MAX_PLANS:
        raise HTTPException(413, "Research plan limit reached (150 saved plans).")
    payload = {
        "schema": SCHEMA,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "plan": body.model_dump(mode="json"),
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_PLAN:
        raise HTTPException(413, "Research plan exceeds private plan limits.")
    target = folder / f"research-plan-{secrets.token_hex(12)}.research.json"
    document_workspace._atomic_file(target, raw)
    return {
        "path": "artifacts/research/" + target.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "sub_question_count": len(body.sub_questions),
        "status": body.status, "create_only": True,
        "human_authored": True, "model_decomposition": False,
        "warning": "A plan records intent only; it performs no retrieval and makes no claims.",
    }

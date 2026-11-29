"""Research Studio V1 — human-authored research plans: create-only snapshots."""
from __future__ import annotations

import hashlib
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from automoto import research_plan, research_studio, sandbox, server

BASE = "/api/research/studio/plan"
AUTH = {"X-AutoMoto-Token": server.SESSION_TOKEN}
QUESTION = "What does the audited release process report about deployment security risk?"
TEXT = ("The audited release process reported that deployment security risk was "
        "reduced through an independent evidence review. ") * 6


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOMOTO_HOME", str(tmp_path / "research-plan-home"))
    monkeypatch.delenv("AUTOMOTO_MODE", raising=False)
    monkeypatch.setenv("AUTOMOTO_RATE_LIMIT", "10000")
    # The plan router is new in V1; the main agent wires it into server.py.
    # Tests mount it here so the plan module is verified on its own.
    app = FastAPI()
    app.include_router(research_plan.router)
    app.include_router(research_studio.router)
    return TestClient(app)


def plan(**overrides):
    return {
        "question": QUESTION,
        "sub_questions": [
            {"text": "What did the independent review measure?",
             "rationale": "Scope the claim before searching."},
            {"text": "Which sources disagree about the outcome?",
             "rationale": "Find contradictions early."},
        ],
        "search_strategy": {
            "local": ["audited release process security risk"],
            "crossref": ["deployment security risk review"],
        },
        "source_plan": {"local_documents": 3, "crossref": 5},
        **overrides,
    }


def source():
    p = sandbox.default_root() / "uploads" / "evidence.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(TEXT, encoding="utf-8")
    return p


def saved_project(client):
    path = source()
    payload = {
        "title": "Research audit project", "question": QUESTION,
        "notes": "Compare source excerpts without inventing references.",
        "sources": [{"path": "uploads/evidence.txt",
                     "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}],
        "mode": "evidence",
    }
    response = client.post("/api/research/studio/save", headers=AUTH, json=payload)
    assert response.status_code == 200, response.text
    return response.json()["path"]


def test_authentication_required(client):
    assert client.post(BASE + "/create", json=plan()).status_code == 403
    assert client.get(BASE + "/list").status_code == 403
    assert client.get(BASE + "/open", params={"path": "artifacts/research/x"}).status_code == 403


def test_create_list_open_round_trip_and_create_only(client):
    first = client.post(BASE + "/create", headers=AUTH, json=plan())
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["create_only"] and data["human_authored"]
    assert data["model_decomposition"] is False
    assert data["sub_question_count"] == 2 and data["status"] == "draft"
    rel = data["path"]
    assert rel.startswith("artifacts/research/research-plan-")
    assert rel.endswith(".research.json")
    saved = sandbox.default_root() / rel
    assert saved.is_file()
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == data["sha256"]
    stored = json.loads(saved.read_text(encoding="utf-8"))
    assert stored["schema"] == "research-plan-v1"
    assert stored["plan"]["question"] == QUESTION
    assert stored["plan"]["search_strategy"]["local"] == [
        "audited release process security risk"]
    opened = client.get(BASE + "/open", headers=AUTH, params={"path": rel})
    assert opened.status_code == 200, opened.text
    assert opened.json()["plan"]["source_plan"] == {"local_documents": 3, "crossref": 5}
    assert opened.json()["historical_snapshot"] is True
    second = client.post(BASE + "/create", headers=AUTH, json=plan())
    assert second.status_code == 200 and second.json()["path"] != rel
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == data["sha256"]
    listed = client.get(BASE + "/list", headers=AUTH).json()["plans"]
    assert {item["path"] for item in listed} == {rel, second.json()["path"]}
    assert all(item["status"] == "draft" for item in listed)


def test_plan_may_link_to_a_saved_project(client):
    project_path = saved_project(client)
    response = client.post(BASE + "/create", headers=AUTH,
                           json=plan(project_id=project_path, status="active"))
    assert response.status_code == 200, response.text
    opened = client.get(BASE + "/open", headers=AUTH,
                        params={"path": response.json()["path"]})
    assert opened.json()["plan"]["project_id"] == project_path
    assert opened.json()["plan"]["status"] == "active"


@pytest.mark.parametrize("bad", [
    plan(sub_questions=[]),
    plan(sub_questions=[{"text": "x", "rationale": ""}]),
    plan(sub_questions=[
        {"text": "Same sub-question?", "rationale": ""},
        {"text": "same sub-question?", "rationale": ""}]),
    plan(sub_questions=[{"text": "Valid question?", "rationale": "\x00bad"}]),
    plan(question="  "),
    plan(question="bad\x01question"),
    plan(search_strategy={}),
    plan(search_strategy={"Crossref": ["deployment risk"]}),
    plan(search_strategy={"crossref": []}),
    plan(search_strategy={"crossref": ["x"]}),
    plan(search_strategy={"crossref": ["deployment risk", "deployment risk"]}),
    plan(search_strategy={"crossref": ["ok query", "bad\x7fquery"]}),
    plan(source_plan={}),
    plan(source_plan={"local_documents": 51}),
    plan(source_plan={"local_documents": 60, "crossref": 50}),
    plan(source_plan={"Local Documents": 3}),
    plan(status="archived"),
    plan(project_id="artifacts/research/research-abc.research.json"),
    plan(project_id="/etc/passwd"),
    plan(extra_field="not allowed"),
])
def test_invalid_plans_are_refused(client, bad):
    assert client.post(BASE + "/create", headers=AUTH, json=bad).status_code == 422


@pytest.mark.parametrize("bad", [
    "../../etc/passwd", "/tmp/test.research.json",
    "artifacts/research/../x.research.json",
    "artifacts/research/research-abcdefghijklaaaaaaaaaaaa.research.json",
])
def test_plan_open_never_leaves_private_research_folder(client, bad):
    response = client.get(BASE + "/open", headers=AUTH, params={"path": bad})
    assert response.status_code == 403, (bad, response.text)


def test_saved_plan_schema_tampering_is_refused(client):
    response = client.post(BASE + "/create", headers=AUTH, json=plan())
    assert response.status_code == 200, response.text
    saved = sandbox.default_root() / response.json()["path"]
    payload = json.loads(saved.read_text(encoding="utf-8"))
    payload["schema"] = "research-plan-v999"
    saved.write_text(json.dumps(payload), encoding="utf-8")
    assert client.get(BASE + "/open", headers=AUTH,
                      params={"path": response.json()["path"]}).status_code == 422


def test_plan_is_tenant_isolated(client, tmp_path, monkeypatch):
    response = client.post(BASE + "/create", headers=AUTH, json=plan())
    assert response.status_code == 200, response.text
    rel = response.json()["path"]
    saved = sandbox.default_root() / rel
    monkeypatch.setenv("AUTOMOTO_WORKSPACE", str(tmp_path / "second-workspace"))
    assert client.get(BASE + "/list", headers=AUTH).json()["plans"] == []
    assert client.get(BASE + "/open", headers=AUTH,
                      params={"path": rel}).status_code == 404
    assert saved.exists()


def test_list_is_empty_before_any_plan(client):
    assert client.get(BASE + "/list", headers=AUTH).json() == {"plans": []}

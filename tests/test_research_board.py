"""Research Studio V2 — cross-claim evidence board: references, caps, drift."""
from __future__ import annotations

import hashlib
import json
import secrets

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from automoto import research_board, research_comparison, research_studio, sandbox, server

BASE = "/api/research/studio/board"
COMPARE = "/api/research/studio/compare"
AUTH = {"X-AutoMoto-Token": server.SESSION_TOKEN}
QUESTION = "What does the audited release process report about deployment security risk?"
SOURCE_A = ("The audited release process reported that deployment security risk was "
            "reduced through an independent evidence review, with a limited local "
            "test sample and no claims about other organisations. ") * 15
SOURCE_B = ("The audited release process reported that deployment security risk was "
            "not reduced because detection missed several relevant changes, with "
            "limited testing and uncertain generalisability. ") * 15


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOMOTO_HOME", str(tmp_path / "research-board-home"))
    monkeypatch.setenv("AUTOMOTO_WORKSPACE", str(tmp_path / "private-board-workspace"))
    monkeypatch.delenv("AUTOMOTO_MODE", raising=False)
    monkeypatch.setenv("AUTOMOTO_RATE_LIMIT", "10000")
    # The board router is new in V2; the main agent wires it into server.py.
    # Tests mount it here so the board module is verified on its own.
    app = FastAPI()
    app.include_router(research_board.router)
    app.include_router(research_comparison.router)
    app.include_router(research_studio.router)
    return TestClient(app)


def documents(contents=(SOURCE_A, SOURCE_B)):
    root = sandbox.default_root()
    output = []
    for i, body in enumerate(contents, start=1):
        path = root / "uploads" / f"paper-{i}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        output.append({"path": f"uploads/paper-{i}.txt",
                       "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return output


def saved_project(client, docs=None):
    docs = docs if docs is not None else documents()
    payload = {
        "title": "Source-audited comparison project",
        "question": QUESTION, "mode": "evidence",
        "notes": "Do not assume retrieval establishes causality.", "sources": docs,
    }
    resp = client.post("/api/research/studio/save", headers=AUTH, json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["path"]


def saved_comparison(client, judged=True):
    project = saved_project(client)
    data = client.post(COMPARE + "/prepare", headers=AUTH,
                       json={"project_path": project}).json()
    assert data["evidence_count"] >= 2
    draft = {
        "project_path": data["project_path"], "project_sha256": data["project_sha256"],
        "claim": "Independent review decreased deployment security risk.",
        "annotations": [
            {"evidence_id": e["id"], "stance": "unreviewed", "rationale": ""}
            for e in data["evidence"]
        ],
        "source_reviews": [
            {"source_path": s["path"], "methodology": "not_assessed",
             "quality": "not_assessed", "limitations": ""}
            for s in data["project"]["sources"]
        ],
    }
    if judged:
        chosen = set()
        for e in data["evidence"]:
            if e["source"] not in chosen:
                chosen.add(e["source"])
                position = "supports" if len(chosen) == 1 else "contradicts"
                mark = next(a for a in draft["annotations"] if a["evidence_id"] == e["id"])
                mark["stance"] = position
                mark["rationale"] = ("This excerpt describes lower risk in this test." if
                                     position == "supports" else
                                     "This excerpt describes failure to reduce risk.")
    saved = client.post(COMPARE + "/save", headers=AUTH, json={
        **draft, "acknowledgement": "SAVE REVIEW", "confirm_human_classification": True,
    })
    assert saved.status_code == 200, saved.text
    return saved.json()["path"], data


def fake_comparison(root, rows, claim="A fabricated claim for cap testing."):
    """Minimal readable comparison snapshot (schema + report matrix only)."""
    folder = research_comparison._folder(create=True)
    name = f"comparison-{secrets.token_hex(12)}.comparison.json"
    entry = {
        "schema": research_comparison.SCHEMA,
        "created_at": "2026-11-30T00:00:00+00:00",
        "report": {"claim": claim, "matrix": rows},
    }
    (folder / name).write_text(json.dumps(entry), encoding="utf-8")
    return "artifacts/research/comparisons/" + name


def row(source="uploads/paper-1.txt", stance="unreviewed", pad=0):
    return {"source": source + "x" * pad, "stance": stance,
            "confidence": 0.5, "confidence_band": "low",
            "retraction_flag": False}


def test_authentication_required(client):
    valid = {"title": "Board", "comparisons": [
        "artifacts/research/comparisons/comparison-" + "a" * 24 + ".comparison.json"]}
    assert client.post(BASE + "/build", json=valid).status_code == 403
    assert client.get(BASE + "/list").status_code == 403
    assert client.get(BASE + "/open", params={"path": "artifacts/research/x"}).status_code == 403


def test_build_open_round_trip_one_edge_per_row_unreviewed_marked(client):
    path, data = saved_comparison(client, judged=False)
    root = sandbox.default_root()
    before = hashlib.sha256((root / path).read_bytes()).hexdigest()
    built = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Risk evidence board", "comparisons": [path]})
    assert built.status_code == 200, built.text
    record = built.json()
    assert record["create_only"] and record["human_labelled"]
    assert record["automatic_contradiction_detection"] is False
    assert record["comparison_count"] == 1
    assert record["edge_count"] == data["evidence_count"] >= 2
    rel = record["path"]
    assert rel.startswith("artifacts/research/research-board-")
    assert rel.endswith(".research.json")
    saved = root / rel
    assert saved.is_file()
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == record["sha256"]
    stored = json.loads(saved.read_text(encoding="utf-8"))
    assert stored["schema"] == "research-board-v1"
    assert stored["board"]["title"] == "Risk evidence board"
    assert stored["board"]["comparisons"] == [{"path": path, "sha256": before}]
    assert len(stored["board"]["edges"]) == data["evidence_count"]
    # The board references the snapshot; it never rewrites it.
    assert hashlib.sha256((root / path).read_bytes()).hexdigest() == before
    opened = client.get(BASE + "/open", headers=AUTH, params={"path": rel})
    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert body["historical_snapshot"] is True and body["referenced_changed"] == []
    edges = body["board"]["edges"]
    assert [e["excerpt_index"] for e in edges] == list(range(len(edges)))
    assert all(e["stance"] == "unreviewed" for e in edges)
    assert all(e["comparison_path"] == path for e in edges)
    assert all(e["comparison_sha256"] == before for e in edges)
    assert all(e["retraction_flag"] is False for e in edges)
    assert all(e["claim"] == "Independent review decreased deployment security risk."
               for e in edges)
    assert {e["source"] for e in edges} == {"uploads/paper-1.txt", "uploads/paper-2.txt"}
    # A second build is a new file; the first snapshot is untouched.
    second = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Risk evidence board", "comparisons": [path]})
    assert second.status_code == 200 and second.json()["path"] != rel
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == record["sha256"]


def test_build_preserves_human_stances_across_comparisons(client):
    first, _ = saved_comparison(client, judged=True)
    second, _ = saved_comparison(client, judged=True)
    built = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Two-claim board", "comparisons": [first, second]})
    assert built.status_code == 200, built.text
    assert built.json()["comparison_count"] == 2
    opened = client.get(BASE + "/open", headers=AUTH,
                        params={"path": built.json()["path"]}).json()
    stances = {e["stance"] for e in opened["board"]["edges"]}
    assert stances == {"supports", "contradicts", "unreviewed"}
    assert {e["comparison_path"] for e in opened["board"]["edges"]} == {first, second}


@pytest.mark.parametrize("bad", [
    {"title": "Board", "comparisons": [
        "artifacts/research/comparisons/comparison-" + "a" * 24 + ".comparison.json"]},
    {"title": "Board", "comparisons": ["artifacts/research/research-" + "a" * 24 + ".research.json"]},
    {"title": "Board", "comparisons": ["/etc/passwd"]},
])
def test_build_missing_or_wrong_prefix_comparison_fails_422_or_403(client, bad):
    response = client.post(BASE + "/build", headers=AUTH, json=bad)
    assert response.status_code in (403, 422), response.text


def test_build_missing_comparison_fails_422(client):
    missing = "artifacts/research/comparisons/comparison-" + "a" * 24 + ".comparison.json"
    response = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Board", "comparisons": [missing]})
    assert response.status_code == 422, response.text


def test_build_unreadable_comparison_fails_422(client):
    folder = research_comparison._folder(create=True)
    name = f"comparison-{secrets.token_hex(12)}.comparison.json"
    (folder / name).write_text("{not json", encoding="utf-8")
    response = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Board", "comparisons": ["artifacts/research/comparisons/" + name]})
    assert response.status_code == 422, response.text


def test_build_rejects_bad_title_duplicates_and_empty_list(client):
    path, _ = saved_comparison(client)
    assert client.post(BASE + "/build", headers=AUTH, json={
        "title": "  ", "comparisons": [path]}).status_code == 422
    assert client.post(BASE + "/build", headers=AUTH, json={
        "title": "Board", "comparisons": [path, path]}).status_code == 422
    assert client.post(BASE + "/build", headers=AUTH, json={
        "title": "Board", "comparisons": []}).status_code == 422
    assert client.post(BASE + "/build", headers=AUTH, json={
        "title": "Board", "comparisons": [path], "extra": 1}).status_code == 422


def test_build_fifty_comparison_cap(client):
    root = sandbox.default_root()
    paths = [fake_comparison(root, [row()]) for _ in range(51)]
    response = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Too many comparisons", "comparisons": paths})
    assert response.status_code == 413, response.text
    assert "50" in response.json()["detail"]
    ok = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Fifty comparisons", "comparisons": paths[:50]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["edge_count"] == 50


def test_build_five_hundred_edge_cap(client):
    root = sandbox.default_root()
    path = fake_comparison(root, [row() for _ in range(501)])
    response = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Too many edges", "comparisons": [path]})
    assert response.status_code == 413, response.text
    assert "500" in response.json()["detail"]


def test_build_150kb_cap(client):
    root = sandbox.default_root()
    path = fake_comparison(root, [row(pad=300) for _ in range(500)])
    response = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Too large a board", "comparisons": [path]})
    assert response.status_code == 413, response.text
    assert "150" in response.json()["detail"]


def test_open_reports_referenced_changed_on_drift_and_on_missing(client):
    path, _ = saved_comparison(client)
    built = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Drift board", "comparisons": [path]})
    rel = built.json()["path"]
    target = sandbox.default_root() / path
    target.write_text(target.read_text(encoding="utf-8") + " ", encoding="utf-8")
    opened = client.get(BASE + "/open", headers=AUTH, params={"path": rel})
    assert opened.status_code == 200, opened.text
    assert opened.json()["referenced_changed"] == [path]
    target.unlink()
    gone = client.get(BASE + "/open", headers=AUTH, params={"path": rel})
    assert gone.status_code == 200, gone.text
    assert gone.json()["referenced_changed"] == [path]


def test_board_open_never_leaves_private_research_folder(client):
    for bad in ("../../etc/passwd", "/tmp/test.research.json",
                "artifacts/research/../x.research.json",
                "artifacts/research/research-abcdefghijklaaaaaaaaaaaa.research.json"):
        assert client.get(BASE + "/open", headers=AUTH,
                          params={"path": bad}).status_code == 403, bad


def test_open_missing_board_is_404_and_tampered_board_is_422(client):
    missing = "artifacts/research/research-board-" + "a" * 24 + ".research.json"
    assert client.get(BASE + "/open", headers=AUTH,
                      params={"path": missing}).status_code == 404
    path, _ = saved_comparison(client)
    built = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Tamper board", "comparisons": [path]})
    saved = sandbox.default_root() / built.json()["path"]
    payload = json.loads(saved.read_text(encoding="utf-8"))
    payload["schema"] = "research-board-v999"
    saved.write_text(json.dumps(payload), encoding="utf-8")
    assert client.get(BASE + "/open", headers=AUTH,
                      params={"path": built.json()["path"]}).status_code == 422


def test_list_empty_newest_first_and_counts(client):
    assert client.get(BASE + "/list", headers=AUTH).json() == {"boards": []}
    first, _ = saved_comparison(client)
    second, _ = saved_comparison(client)
    one = client.post(BASE + "/build", headers=AUTH, json={
        "title": "First board", "comparisons": [first]}).json()
    two = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Second board", "comparisons": [first, second]}).json()
    listed = client.get(BASE + "/list", headers=AUTH).json()["boards"]
    assert [item["path"] for item in listed] == sorted(
        [one["path"], two["path"]], reverse=True)
    by_path = {item["path"]: item for item in listed}
    assert by_path[one["path"]]["comparison_count"] == 1
    assert by_path[two["path"]]["comparison_count"] == 2
    assert by_path[two["path"]]["title"] == "Second board"
    assert all(item["edge_count"] >= 2 for item in listed)


def test_board_is_tenant_isolated(client, tmp_path, monkeypatch):
    path, _ = saved_comparison(client)
    built = client.post(BASE + "/build", headers=AUTH, json={
        "title": "Isolated board", "comparisons": [path]})
    assert built.status_code == 200, built.text
    rel = built.json()["path"]
    saved = sandbox.default_root() / rel
    monkeypatch.setenv("AUTOMOTO_WORKSPACE", str(tmp_path / "second-workspace"))
    assert client.get(BASE + "/list", headers=AUTH).json()["boards"] == []
    assert client.get(BASE + "/open", headers=AUTH,
                      params={"path": rel}).status_code == 404
    assert saved.exists()

"""Phase 3 V1 (Agent C): standalone bibliography export for Research Studio.

Same manual DOI bindings and retraction block as a report, no author prose
required. The .bib file is a create-only artifact; no registry is queried.
"""
from __future__ import annotations

import hashlib
import json
import secrets

import pytest
from fastapi.testclient import TestClient

from automoto import document_workspace, research_discovery, sandbox, server

BASE = "/api/research/studio/publish"
AUTH = {"X-AutoMoto-Token": server.SESSION_TOKEN}
QUESTION = "What did the audited release study say about deployment risk?"
A = ("The audited release study reported lower deployment risk after signed "
     "build checks. This was a limited case study and no external causal "
     "conclusions were established. ") * 15
B = ("The audited release study reported unresolved deployment risk after "
     "monitoring gaps. Observed outcomes were limited and the controls "
     "could not generalise to all deployments. ") * 15


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOMOTO_HOME", str(tmp_path / "bibliography-home"))
    monkeypatch.setenv("AUTOMOTO_WORKSPACE", str(tmp_path / "research-workspace"))
    monkeypatch.setenv("AUTOMOTO_RATE_LIMIT", "10000")
    monkeypatch.delenv("AUTOMOTO_MODE", raising=False)
    return TestClient(server.app)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _post(client, suffix, value):
    return client.post(BASE + suffix, headers=AUTH, json=value)


def _source_files():
    base = sandbox.default_root() / "uploads"
    base.mkdir(parents=True, exist_ok=True)
    result = []
    for index, body in enumerate((A, B), start=1):
        file = base / f"study-{index}.txt"
        file.write_text(body, encoding="utf-8")
        result.append({"path": "uploads/" + file.name, "sha256": _sha(file)})
    return result


def _metadata(title, doi, author, year):
    return {
        "doi": doi, "title": title, "authors": [author], "venue": "Journal of Real-Source Checks",
        "publication_date": year, "type": "journal-article",
        "registry": "Crossref",
        "doi_url": "https://doi.org/" + doi,
        "registry_url": "https://api.crossref.org/works/" + doi,
        "retrieved_at": "2026-11-08T12:00:00+00:00",
        "metadata_only": True,
        "provenance": "Previously verified member-deposited Crossref metadata.",
    }


def _meta_file(meta):
    folder = research_discovery._folder("sources", create=True)
    target = folder / f"source-{secrets.token_hex(12)}.source.json"
    raw = json.dumps({"schema": "research-source-v2", "metadata": meta,
                      "saved_at": "2026-11-08T12:00:00+00:00"}).encode()
    document_workspace._atomic_file(target, raw)
    return {"path": target.relative_to(sandbox.default_root()).as_posix(),
            "sha256": _sha(target)}


def _fixture(client, *, reviewed=True):
    sources = _source_files()
    project = client.post("/api/research/studio/save", headers=AUTH, json={
        "title": "V4 source research", "question": QUESTION, "sources": sources,
        "mode": "evidence", "notes": "Two explicit source comparisons.",
    })
    assert project.status_code == 200, project.text
    project_path = project.json()["path"]
    prepared = client.post("/api/research/studio/compare/prepare", headers=AUTH,
                           json={"project_path": project_path})
    assert prepared.status_code == 200, prepared.text
    details = prepared.json()
    annotations = [
        {"evidence_id": e["id"], "stance": (
            "supports" if e["source"] == sources[0]["path"] else "contradicts"
        ) if reviewed else "unreviewed",
         "rationale": (
            "Source text explicitly supports the limited reviewer judgement." if
            e["source"] == sources[0]["path"] else
            "Source text raises questions about the reviewed claim."
         ) if reviewed else ""}
        for e in details["evidence"]
    ]
    review = client.post("/api/research/studio/compare/save", headers=AUTH, json={
        "project_path": project_path, "project_sha256": details["project_sha256"],
        "claim": "The audited release process decreased deployment risk in this case study.",
        "annotations": annotations,
        "source_reviews": [
            {"source_path": s["path"], "methodology": "observational",
             "quality": "not_assessed",
             "limitations": "Small sample; conclusions not generalisable."}
            for s in sources
        ],
        "acknowledgement": "SAVE REVIEW", "confirm_human_classification": True,
    })
    assert review.status_code == 200, review.text
    comparison_path = review.json()["path"]
    first = _meta_file(_metadata(
        "Evaluating Signed Release Checks", "10.5555/release-checks.2025",
        "M. Patel", "2025-09"))
    second = _meta_file(_metadata(
        "Investigating Build Monitoring Gaps", "10.5555/monitoring-gaps.2026",
        "M. Akhtar", "2026"))
    records = [first, second]
    bindings = [
        {
            "source_path": s["path"], "source_sha256": s["sha256"],
            "metadata_path": m["path"], "metadata_sha256": m["sha256"],
            "confirm_same_publication": True,
        } for s, m in zip(sources, records)
    ]
    body = {
        "comparison_path": comparison_path,
        "comparison_sha256": _sha(sandbox.default_root() / comparison_path),
        "style": "harvard", "bindings": bindings,
    }
    return body, sources, records


def _openalex_meta(doi, title, author, year, *, retracted=False, licence=None, access="open"):
    meta = {
        "doi": doi, "title": title, "authors": [author], "venue": "Journal of Real-Source Checks",
        "publication_date": year, "type": "article",
        "registry": "OpenAlex",
        "doi_url": "https://doi.org/" + doi,
        "registry_url": "https://openalex.org/W123456789",
        "retrieved_at": "2026-11-08T12:00:00+00:00",
        "metadata_only": True,
        "provenance": "OpenAlex-indexed work metadata.",
        "retraction_flag": retracted,
        "access": access,
    }
    if licence is not None:
        meta["licence"] = licence
    return meta


def test_bibliography_route_is_private(client):
    # The hosted allowlist entry for this new action is the main agent's
    # follow-up (hosted.py is outside the Agent C partition); privacy here
    # only asserts unauthenticated access is refused.
    assert client.post(BASE + "/bibliography", json={}).status_code in (403, 422)


@pytest.mark.parametrize("style", ["harvard", "ieee"])
def test_bibliography_returns_bib_file_and_formatted_list(client, style):
    body, sources, records = _fixture(client)
    root = sandbox.default_root()
    initial = {s["path"]: _sha(root / s["path"]) for s in sources}
    response = _post(client, "/bibliography", {**body, "style": style})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["format"] == "bib"
    assert data["reference_count"] == 2
    assert data["citation_style"] == style
    assert len(data["formatted_references"]) == 2
    assert data["retraction_blocked"] == []
    assert data["figures_present"] is False
    assert not data["source_files_modified"]
    assert data["no_network_requests"]
    file = root / data["path"]
    assert file.is_file() and file.suffix == ".bib"
    content = file.read_text(encoding="utf-8")
    assert content == data["bibtex"]
    assert "@article{patel2025evaluating," in content
    assert "@article{akhtar2026investigating," in content
    assert "author = {Patel, M.}" in content
    assert "author = {Akhtar, M.}" in content
    assert "doi = {10.5555/release-checks.2025}" in content
    assert "doi = {10.5555/monitoring-gaps.2026}" in content
    assert "journal = {Journal of Real-Source Checks}" in content
    if style == "ieee":
        assert data["formatted_references"][0].startswith("[1]")
        assert data["formatted_references"][1].startswith("[2]")
    else:
        assert any("Patel" in ref for ref in data["formatted_references"])
        assert any("Akhtar" in ref for ref in data["formatted_references"])
    assert {s["path"]: _sha(root / s["path"]) for s in sources} == initial


def test_bibliography_blocked_for_retracted_source(client):
    body, sources, records = _fixture(client)
    retracted = _meta_file(_openalex_meta(
        "10.5555/monitoring-gaps.2026", "Investigating Build Monitoring Gaps",
        "M. Akhtar", "2026", retracted=True))
    bindings = [dict(x) for x in body["bindings"]]
    bindings[1] = {
        "source_path": sources[1]["path"], "source_sha256": sources[1]["sha256"],
        "metadata_path": retracted["path"], "metadata_sha256": retracted["sha256"],
        "confirm_same_publication": True,
    }
    response = _post(client, "/bibliography", {**body, "bindings": bindings})
    assert response.status_code == 422
    assert "Investigating Build Monitoring Gaps" in response.text
    assert "10.5555/monitoring-gaps.2026" in response.text
    bibs = list((sandbox.default_root() / "artifacts" / "documents").glob("*.bib"))
    assert bibs == []


def test_bibliography_requires_complete_valid_bindings(client):
    body, sources, records = _fixture(client)
    assert _post(client, "/bibliography", {**body, "bindings": body["bindings"][:-1]}).status_code == 422
    duplicate = [dict(x) for x in body["bindings"]]
    duplicate[1]["metadata_path"] = duplicate[0]["metadata_path"]
    duplicate[1]["metadata_sha256"] = duplicate[0]["metadata_sha256"]
    assert _post(client, "/bibliography", {**body, "bindings": duplicate}).status_code == 422
    mismatched = [dict(x) for x in body["bindings"]]
    mismatched[0]["source_sha256"] = "0" * 64
    assert _post(client, "/bibliography", {**body, "bindings": mismatched}).status_code == 409
    no_permission = [dict(x) for x in body["bindings"]]
    no_permission[0]["confirm_same_publication"] = False
    assert _post(client, "/bibliography", {**body, "bindings": no_permission}).status_code == 422
    assert _post(client, "/bibliography", {**body, "style": "fabricated"}).status_code == 422


def test_bibliography_licence_unknown_is_a_warning_not_a_block(client):
    body, sources, records = _fixture(client)
    data = _post(client, "/bibliography", body).json()
    assert len(data["licence_warnings"]) == 2
    assert all("Licence unknown" in w for w in data["licence_warnings"])
    licensed = _meta_file(_metadata(
        "Evaluating Signed Release Checks", "10.5555/release-checks.2025",
        "M. Patel", "2025-09") | {"licence": "CC BY 4.0", "access": "open"})
    bindings = [dict(x) for x in body["bindings"]]
    bindings[0] = {
        "source_path": sources[0]["path"], "source_sha256": sources[0]["sha256"],
        "metadata_path": licensed["path"], "metadata_sha256": licensed["sha256"],
        "confirm_same_publication": True,
    }
    data = _post(client, "/bibliography", {**body, "bindings": bindings}).json()
    assert len(data["licence_warnings"]) == 1
    assert "Investigating Build Monitoring Gaps" in data["licence_warnings"][0]


def test_bibliography_does_not_require_reviewed_excerpts(client):
    # A bibliography lists sources, it does not publish a claim: unreviewed
    # excerpts do not block it, but the retraction block still applies.
    body, sources, records = _fixture(client, reviewed=False)
    response = _post(client, "/bibliography", body)
    assert response.status_code == 200, response.text
    assert response.json()["reference_count"] == 2

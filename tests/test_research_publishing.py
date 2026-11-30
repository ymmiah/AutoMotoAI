"""Research Studio V4: actual DOI-backed reports and fail-closed publication gates."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import urllib.request
import zipfile

import pytest
from docx import Document
from fastapi.testclient import TestClient
from pptx import Presentation

from automoto import (
    document_workspace, office, research_discovery, sandbox, server,
)
from automoto.hosted import path_allowed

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
    monkeypatch.setenv("AUTOMOTO_HOME", str(tmp_path / "publishing-home"))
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
    assert len({e["source"] for e in details["evidence"]}) == 2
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
        "title": "Evidence-led review of release automation",
        "author": "A. Student",
        "institution": "Computing Department",
        "introduction": "This report compares source-linked evidence on deployment risk.",
        "interpretation": "The observations suggest different outcomes in the two selected studies.",
        "limitations": "The selected studies have small samples and the source-to-paper association requires human verification.",
        "conclusion": "These reported findings warrant further investigation before stronger claims are made.",
        "style": "harvard", "bindings": bindings,
    }
    return body, sources, project_path, records


def test_private_authenticated_route_allowlist(client):
    for action in ("prepare", "preflight", "save-draft", "export"):
        assert path_allowed("POST", BASE + "/" + action)
        assert _post_anon(client, action).status_code in (403, 422)
    for action in ("publish-online", "delete", "email", "auto-cite", "accept-ai", "upload"):
        assert not path_allowed("POST", BASE + "/" + action)


def _post_anon(client, action):
    return client.post(BASE + "/" + action, json={})


def test_prepare_exposes_pinned_source_and_saved_doi_identity_without_network(client, monkeypatch):
    body, sources, _, _ = _fixture(client)
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw:
                        pytest.fail("V4 must not request external sources"))
    from automoto import netguard
    monkeypatch.setattr(netguard, "request", lambda *a, **kw:
                        pytest.fail("V4 must not query external scholarly registries"))
    before = {p.relative_to(sandbox.default_root()).as_posix(): _sha(p)
              for p in sandbox.default_root().rglob("*") if p.is_file()}
    response = _post(client, "/prepare", {"comparison_path": body["comparison_path"]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["comparison_sha256"] == body["comparison_sha256"]
    assert data["claim"].startswith("The audited release process")
    assert data["review_complete"]
    assert data["no_network_requests"]
    assert len(data["metadata_records"]) == 2
    assert len(data["sources"]) == 2
    assert all(src["path"] in [s["path"] for s in sources] for src in data["sources"])
    assert all(s["status"] == "current" for s in data["source_status"])
    after = {p.relative_to(sandbox.default_root()).as_posix(): _sha(p)
             for p in sandbox.default_root().rglob("*") if p.is_file()}
    assert before == after


@pytest.mark.parametrize("style", ["harvard", "ieee"])
def test_real_word_preflight_uses_only_saved_metadata_and_valid_citations(client, style):
    body, sources, _, _ = _fixture(client)
    body["style"] = style
    response = _post(client, "/preflight", body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ready"]
    assert data["word_build_valid"]
    assert data["word_bytes"] > 1500
    assert data["reference_count"] == 2
    assert data["citation_style"] == style
    assert len(data["formatted_references"]) == 2
    assert not data["science_verified"]
    assert data["no_files_saved"]
    assert data["no_network_requests"]
    assert all("doi" in ref.lower() or "10.5555" in ref for ref in data["formatted_references"])
    assert all("[@r" not in ref for ref in data["formatted_references"])
    markdown = data["report_markdown"]
    assert "[@r1]" in markdown and "[@r2]" in markdown
    assert "10.5555/release-checks.2025" in markdown
    assert "10.5555/monitoring-gaps.2026" in markdown
    assert "SOURCE" not in markdown[:200]
    assert "Research comparison SHA-256" in markdown
    assert "Reviewer" in markdown or "reviewer" in markdown
    assert len(data["source_bindings"]) == 2
    if style == "ieee":
        assert data["formatted_references"][0].startswith("[1]")
        assert data["formatted_references"][1].startswith("[2]")
    else:
        assert any("Patel" in ref for ref in data["formatted_references"])
    assert all(source["sha256"] in markdown for source in sources)


def test_actual_docx_export_contains_real_references_and_original_files_remain(client):
    body, sources, project, records = _fixture(client)
    root = sandbox.default_root()
    initial = {s["path"]: _sha(root/s["path"]) for s in sources}
    project_sha = _sha(root/project)
    comparison_sha = _sha(root/body["comparison_path"])
    no_consent = _post(client, "/export", {**body, "format": "docx"})
    assert no_consent.status_code == 422
    req = {**body, "format": "docx",
           "acknowledgement": "EXPORT REVIEW", "confirm_checked_references": True}
    outcome = _post(client, "/export", req)
    assert outcome.status_code == 200, outcome.text
    result = outcome.json()
    assert result["format"] == "docx"
    assert result["reference_count"] == 2
    assert not result["source_files_modified"]
    assert result["manual_reference_check_required"] is True
    assert result["science_verified"] is False
    file = root / result["path"]
    assert file.is_file() and file.read_bytes()[:2] == b"PK"
    with zipfile.ZipFile(file) as archive:
        assert "word/document.xml" in archive.namelist()
    document = Document(file)
    paragraphs = "\n".join(p.text for p in document.paragraphs)
    assert "Evidence-led review of release automation" in paragraphs
    assert "Evaluating Signed Release Checks" in paragraphs
    assert "Investigating Build Monitoring Gaps" in paragraphs
    assert "10.5555/release-checks.2025" in paragraphs
    assert "Research comparison SHA-256" in paragraphs
    assert {s["path"]: _sha(root/s["path"]) for s in sources} == initial
    assert _sha(root/project) == project_sha
    assert _sha(root/body["comparison_path"]) == comparison_sha


def test_editable_report_saved_separately_for_document_assistant(client):
    body, sources, _, _ = _fixture(client)
    response = _post(client, "/save-draft", {
        **body, "acknowledgement": "SAVE DRAFT",
        "confirm_checked_references": True})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["create_only"] is True
    assert result["editable_in"] == "Document Assistant"
    assert result["reference_count"] == 2
    assert result["path"].endswith(".document.json")
    opened = client.get("/api/documents/open", headers=AUTH,
                        params={"path": result["path"]})
    assert opened.status_code == 200, opened.text
    doc = opened.json()
    assert doc["publication"]["reference_style"] == "harvard"
    assert len(doc["publication"]["references"]) == 2
    assert doc["options"]["page_size"] == "A4"
    assert "[@r1]" in doc["markdown"]
    assert not result["source_files_modified"]


def test_unreviewed_claims_are_flagged_and_block_formal_export(client):
    body, _, _, _ = _fixture(client, reviewed=False)
    result = _post(client, "/preflight", body)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["word_build_valid"]
    assert data["ready"] is False
    assert any("Unreviewed" in w for w in data["warnings"])
    assert _post(client, "/export", {
        **body, "format": "docx", "acknowledgement": "EXPORT REVIEW",
        "confirm_checked_references": True}).status_code == 422
    assert _post(client, "/save-draft", {
        **body, "acknowledgement": "SAVE DRAFT",
        "confirm_checked_references": True}).status_code == 422


def test_unknown_or_missing_doi_binding_is_not_a_formal_citation(client):
    body, sources, _, records = _fixture(client)
    missing = {**body, "bindings": body["bindings"][:-1]}
    assert _post(client, "/preflight", missing).status_code == 422
    duplicate = [dict(x) for x in body["bindings"]]
    duplicate[1]["metadata_path"] = duplicate[0]["metadata_path"]
    duplicate[1]["metadata_sha256"] = duplicate[0]["metadata_sha256"]
    assert _post(client, "/preflight", {**body, "bindings": duplicate}).status_code == 422
    mismatched = [dict(x) for x in body["bindings"]]
    mismatched[0]["source_sha256"] = "0"*64
    assert _post(client, "/preflight", {**body, "bindings": mismatched}).status_code == 409
    no_permission = [dict(x) for x in body["bindings"]]
    no_permission[0]["confirm_same_publication"] = False
    assert _post(client, "/preflight", {**body, "bindings": no_permission}).status_code == 422
    forbidden_path = [dict(x) for x in body["bindings"]]
    forbidden_path[0]["metadata_path"] = "../../secrets.json"
    assert _post(client, "/preflight", {**body, "bindings": forbidden_path}).status_code in (403, 422)


def test_tampered_or_incomplete_scholarly_metadata_refused(client):
    body, _, _, records = _fixture(client)
    target = sandbox.default_root() / records[0]["path"]
    original = json.loads(target.read_text())
    original["metadata"]["title"] = "Unverified new title"
    target.write_text(json.dumps(original))
    assert _post(client, "/preflight", body).status_code == 409
    bindings = [dict(x) for x in body["bindings"]]
    bindings[0]["metadata_sha256"] = _sha(target)
    assert _post(client, "/preflight", {**body, "bindings": bindings}).status_code == 200
    # A privileged local editor can replace metadata and digest; SHA is not
    # a digital signature. Even so, inconsistent identifiers and missing fields
    # fail the existing validation.
    original["metadata"]["publication_date"] = None
    target.write_text(json.dumps(original))
    bindings[0]["metadata_sha256"] = _sha(target)
    assert _post(client, "/preflight", {**body, "bindings": bindings}).status_code == 422
    original["metadata"]["publication_date"] = "2025"
    original["metadata"]["doi_url"] = "https://evil.example/not-the-article"
    target.write_text(json.dumps(original))
    bindings[0]["metadata_sha256"] = _sha(target)
    assert _post(client, "/preflight", {**body, "bindings": bindings}).status_code == 422
    original["metadata"]["doi_url"] = "https://doi.org/10.5555/release-checks.2025"
    original["metadata"]["registry"] = "Not Crossref"
    target.write_text(json.dumps(original))
    bindings[0]["metadata_sha256"] = _sha(target)
    assert _post(client, "/preflight", {**body, "bindings": bindings}).status_code == 422


def test_changed_comparison_and_source_file_rejected(client):
    body, sources, _, _ = _fixture(client)
    comparison = sandbox.default_root()/body["comparison_path"]
    saved = json.loads(comparison.read_text())
    saved["review"]["claim"] = "Changed reviewer claim after comparison selection."
    comparison.write_text(json.dumps(saved))
    assert _post(client, "/preflight", body).status_code == 409
    comparison.write_text(json.dumps(saved))
    updated = {**body, "comparison_sha256": _sha(comparison)}
    assert _post(client, "/preflight", updated).status_code == 422


def test_modified_source_refused_without_mutation(client):
    body, sources, _, _ = _fixture(client)
    source = sandbox.default_root()/sources[0]["path"]
    source.write_text(A + "Different text after comparison.", encoding="utf-8")
    response = _post(client, "/preflight", body)
    assert response.status_code == 409, response.text


def test_malformed_author_sections_and_citation_injection_refused(client):
    body, _, _, _ = _fixture(client)
    for field, invalid in (("introduction", "[@fake] misleading bibliography"),
                           ("conclusion", "Bad\u0000control"),
                           ("title", "<escape>[@r2]</escape>"),
                           ("author", " \t")):
        response = _post(client, "/preflight", {**body, field: invalid})
        assert response.status_code == 422, (field, response.text)
    assert _post(client, "/preflight", {**body, "style": "fabricated"}).status_code == 422
    assert _post(client, "/export", {**body, "format": "exe",
                                   "acknowledgement": "EXPORT REVIEW",
                                   "confirm_checked_references": True}).status_code == 422


def test_tenant_workspace_privacy(client, tmp_path, monkeypatch):
    body, _, _, _ = _fixture(client)
    original = sandbox.default_root() / body["comparison_path"]
    monkeypatch.setenv("AUTOMOTO_WORKSPACE", str(tmp_path / "other-tenants"))
    response = _post(client, "/prepare", {"comparison_path": body["comparison_path"]})
    assert response.status_code == 404
    assert original.is_file()


def test_pdf_has_explicit_local_libreoffice_dependency(client):
    body, _, _, _ = _fixture(client)
    if office.lo_available():
        pytest.skip("PDF conversion is exercised by the native Office CI and manual release acceptance.")
    result = _post(client, "/export", {
        **body, "format": "pdf", "acknowledgement": "EXPORT REVIEW",
        "confirm_checked_references": True})
    assert result.status_code == 501, result.text


# --- Phase 3 V1 (Agent C): PPTX, OpenAlex, retraction/licence, figure guard ---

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


def _rebind(body, sources, index, meta):
    record = _meta_file(meta)
    bindings = [dict(x) for x in body["bindings"]]
    bindings[index] = {
        "source_path": sources[index]["path"], "source_sha256": sources[index]["sha256"],
        "metadata_path": record["path"], "metadata_sha256": record["sha256"],
        "confirm_same_publication": True,
    }
    return {**body, "bindings": bindings}, record


def _slide_texts(path):
    deck = Presentation(str(path))
    texts = []
    for slide in deck.slides:
        texts.append("\n".join(
            shape.text_frame.text for shape in slide.shapes if shape.has_text_frame))
    return deck, texts


def test_pptx_export_contains_claim_source_and_reference_slides(client):
    body, sources, project, records = _fixture(client)
    root = sandbox.default_root()
    initial = {s["path"]: _sha(root / s["path"]) for s in sources}
    result = _post(client, "/export", {
        **body, "format": "pptx", "acknowledgement": "EXPORT REVIEW",
        "confirm_checked_references": True})
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["format"] == "pptx"
    assert data["slides"] == 5
    assert data["reference_count"] == 2
    assert not data["source_files_modified"]
    assert data["manual_reference_check_required"] is True
    assert data["science_verified"] is False
    file = root / data["path"]
    assert file.is_file() and file.suffix == ".pptx"
    assert file.read_bytes()[:2] == b"PK"
    deck, texts = _slide_texts(file)
    assert len(deck.slides) == 5
    assert "Evidence-led review of release automation" in texts[0]
    assert "The audited release process decreased deployment risk" in texts[1]
    assert "10.5555/release-checks.2025" in texts[2]
    assert "10.5555/monitoring-gaps.2026" in texts[3]
    assert "Patel" in texts[4] and "Akhtar" in texts[4]
    assert "Human stance" in texts[2] or "supports" in texts[2]
    assert {s["path"]: _sha(root / s["path"]) for s in sources} == initial


def test_pptx_export_blocked_when_unreviewed(client):
    body, _, _, _ = _fixture(client, reviewed=False)
    assert _post(client, "/export", {
        **body, "format": "pptx", "acknowledgement": "EXPORT REVIEW",
        "confirm_checked_references": True}).status_code == 422


def test_openalex_binding_accepted_when_not_retracted(client):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, _openalex_meta(
        "10.5555/release-checks.2025", "Evaluating Signed Release Checks",
        "M. Patel", "2025-09", licence="CC BY 4.0"))
    response = _post(client, "/preflight", rebound)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ready"]
    assert data["retraction_blocked"] == []
    assert len(data["licence_warnings"]) == 1
    assert "Investigating Build Monitoring Gaps" in data["licence_warnings"][0]
    assert data["source_bindings"][0]["registry"] == "OpenAlex"
    assert data["source_bindings"][0]["access"] == "open"


def test_retracted_openalex_binding_blocks_export_and_preflight_flags_it(client):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 1, _openalex_meta(
        "10.5555/monitoring-gaps.2026", "Investigating Build Monitoring Gaps",
        "M. Akhtar", "2026", retracted=True))
    preflight = _post(client, "/preflight", rebound)
    assert preflight.status_code == 200, preflight.text
    data = preflight.json()
    assert data["ready"] is False
    assert len(data["retraction_blocked"]) == 1
    blocked = data["retraction_blocked"][0]
    assert blocked["doi"] == "10.5555/monitoring-gaps.2026"
    assert "Investigating Build Monitoring Gaps" in blocked["title"]
    assert any("Investigating Build Monitoring Gaps" in w for w in data["warnings"])
    assert any("10.5555/monitoring-gaps.2026" in w for w in data["warnings"])
    export = _post(client, "/export", {
        **rebound, "format": "docx", "acknowledgement": "EXPORT REVIEW",
        "confirm_checked_references": True})
    assert export.status_code == 422
    assert "Investigating Build Monitoring Gaps" in export.text
    assert "10.5555/monitoring-gaps.2026" in export.text
    assert _post(client, "/save-draft", {
        **rebound, "acknowledgement": "SAVE DRAFT",
        "confirm_checked_references": True}).status_code == 422


def test_missing_licence_warns_in_preflight_without_blocking(client):
    body, _, _, _ = _fixture(client)
    data = _post(client, "/preflight", body).json()
    assert data["ready"]
    assert len(data["licence_warnings"]) == 2
    assert all("Licence unknown" in w for w in data["licence_warnings"])
    assert any("Evaluating Signed Release Checks" in w for w in data["licence_warnings"])
    result = _post(client, "/export", {
        **body, "format": "docx", "acknowledgement": "EXPORT REVIEW",
        "confirm_checked_references": True})
    assert result.status_code == 200, result.text


def test_licence_present_removes_warning(client):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, _metadata(
        "Evaluating Signed Release Checks", "10.5555/release-checks.2025",
        "M. Patel", "2025-09") | {"licence": "CC BY 4.0", "access": "open"})
    data = _post(client, "/preflight", rebound).json()
    assert data["ready"]
    assert len(data["licence_warnings"]) == 1
    assert "Investigating Build Monitoring Gaps" in data["licence_warnings"][0]


def test_figure_logo_declaration_in_preflight_and_guard_rejects_payload(client):
    from automoto import research_publishing
    body, _, _, _ = _fixture(client)
    data = _post(client, "/preflight", body).json()
    assert data["figures_present"] is False
    assert "text-only" in data["figure_logo_declaration"]
    assert "no figures, logos or images" in data["report_markdown"].lower()
    with pytest.raises(Exception) as excinfo:
        research_publishing._check_no_figures("# Title\n\n![Figure 1](https://example.invalid/x.png)\n")
    assert excinfo.value.status_code == 422
    with pytest.raises(Exception) as excinfo:
        research_publishing._check_no_figures("<img src=\"https://example.invalid/logo.png\">")
    assert excinfo.value.status_code == 422
    research_publishing._check_no_figures("# Title\n\nPlain text with a [@r1] citation marker.\n")


def test_confidence_text_only_shows_well_formed_values():
    from automoto import research_publishing
    assert research_publishing._confidence_text(
        {"confidence": 0.82, "confidence_band": "high"}) == "Confidence: 0.82 (high)"
    assert research_publishing._confidence_text(
        {"confidence": 0.35, "confidence_band": "low"}) == "Confidence: 0.35 (low)"
    assert research_publishing._confidence_text({}) is None
    assert research_publishing._confidence_text(
        {"confidence": 0.82}) is None
    assert research_publishing._confidence_text(
        {"confidence": 1.4, "confidence_band": "high"}) is None
    assert research_publishing._confidence_text(
        {"confidence": 0.5, "confidence_band": "certain"}) is None


def test_report_surfaces_agent_b_confidence_per_excerpt(client):
    # End-to-end Contract 3: Agent B's matrix rows carry confidence, and the
    # report displays it next to each excerpt.
    body, _, _, _ = _fixture(client)
    data = _post(client, "/preflight", body).json()
    assert data["ready"]
    lines = [line for line in data["report_markdown"].splitlines()
             if line.startswith("Confidence: ")]
    headings = [line for line in data["report_markdown"].splitlines()
                if line.startswith("#### Evidence ")]
    assert len(lines) == len(headings) >= 2
    assert all(re.fullmatch(r"Confidence: 0\.\d\d \((low|medium|high)\)", line)
               for line in lines)


def test_prepare_lists_openalex_records_with_retraction_and_licence(client):
    body, sources, _, _ = _fixture(client)
    _meta_file(_openalex_meta(
        "10.5555/monitoring-gaps.2026", "Investigating Build Monitoring Gaps",
        "M. Akhtar", "2026", retracted=True, licence="CC BY 4.0"))
    data = _post(client, "/prepare", {"comparison_path": body["comparison_path"]}).json()
    assert len(data["metadata_records"]) == 3
    openalex = [r for r in data["metadata_records"] if r["registry"] == "OpenAlex"]
    assert len(openalex) == 1
    assert openalex[0]["retraction_flag"] is True
    assert openalex[0]["licence"] == "CC BY 4.0"
    assert openalex[0]["access"] == "open"

# --- Phase 3 V2 (Agent C, Contract 4): non-DOI publishing ---
# Saved-record shapes mirror the providers exactly (tests/test_research_providers.py):
# Wikipedia records carry "authors": [] (no per-page authors), doi None, and
# url == registry_url == the page URL; arXiv records carry real authors,
# a version-pinned id, and url == registry_url == the abs URL.

WIKI_URL = "https://en.wikipedia.org/wiki/Secure_software_release"
ARXIV_URL = "https://arxiv.org/abs/2401.12345v2"


def _wiki_meta(*, retracted=False, licence="CC BY-SA 4.0", authors=None,
               url=None, registry_url=None, title="Secure software release"):
    return {
        "id": "wiki:en:Secure software release@123456789",
        "title": title, "authors": [] if authors is None else authors,
        "venue": "Wikipedia", "publication_date": "2026-10-15",
        "type": "encyclopedia-article",
        "url": WIKI_URL if url is None else url,
        "doi": None, "registry": "Wikipedia",
        "registry_url": WIKI_URL if registry_url is None else registry_url,
        "retrieved_at": "2026-11-08T12:00:00+00:00",
        "metadata_only": True,
        "provenance": "English Wikipedia article introduction, revision-pinned.",
        "retraction_flag": retracted, "licence": licence, "access": "open",
    }


def _arxiv_meta(*, retracted=False,
                licence="http://arxiv.org/licenses/nonexclusive-distrib/1.0/",
                authors=None, url=None, doi="10.5555/research-security.2026",
                version=2, record_id="arXiv:2401.12345v2"):
    return {
        "id": record_id,
        "title": "Evidence and resilience in secure release automation",
        "authors": ["Amina Test", "Sam Researcher"] if authors is None else authors,
        "venue": "Journal of Test Engineering", "publication_date": "2024-01-15",
        "type": "preprint",
        "url": ARXIV_URL if url is None else url,
        "doi": doi, "registry": "arXiv",
        "registry_url": ARXIV_URL if url is None else url,
        "retrieved_at": "2026-11-08T12:00:00+00:00",
        "metadata_only": True,
        "provenance": "arXiv API metadata (version-pinned).",
        "retraction_flag": retracted, "licence": licence, "access": "open",
        "version": version,
    }


def test_wikipedia_binding_accepted_and_renders_contributors_only_in_output(client):
    body, sources, _, records = _fixture(client)
    rebound, record = _rebind(body, sources, 0, _wiki_meta())
    response = _post(client, "/preflight", rebound)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ready"]
    assert data["retraction_blocked"] == []
    assert data["source_bindings"][0]["registry"] == "Wikipedia"
    assert data["source_bindings"][0]["doi"] is None
    assert data["source_bindings"][0]["id"] == "wiki:en:Secure software release@123456789"
    assert data["source_bindings"][0]["url"] == WIKI_URL
    assert any("Wikipedia contributors" in ref for ref in data["formatted_references"])
    markdown = data["report_markdown"]
    assert "wiki:en:Secure software release@123456789" in markdown
    assert WIKI_URL in markdown
    assert "Registered identifier: wiki:en:Secure software release@123456789" in markdown
    # The display author is output-only: the saved record still has no authors.
    saved = json.loads((sandbox.default_root() / record["path"]).read_text())
    assert saved["metadata"]["authors"] == []
    assert "Wikipedia contributors" not in json.dumps(saved["metadata"])


def test_wikipedia_record_with_real_authors_uses_them(client):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, _wiki_meta(authors=["A. Person"]))
    data = _post(client, "/preflight", rebound).json()
    assert any("A. Person" in ref for ref in data["formatted_references"])
    assert not any("Wikipedia contributors" in ref for ref in data["formatted_references"])


def test_arxiv_binding_accepted_with_real_authors(client):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, _arxiv_meta())
    response = _post(client, "/preflight", rebound)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ready"]
    assert data["source_bindings"][0]["registry"] == "arXiv"
    assert data["source_bindings"][0]["id"] == "arXiv:2401.12345v2"
    assert data["source_bindings"][0]["url"] == ARXIV_URL
    assert any("Amina Test" in ref for ref in data["formatted_references"])
    assert any("Sam Researcher" in ref for ref in data["formatted_references"])
    markdown = data["report_markdown"]
    assert "arXiv:2401.12345v2" in markdown
    assert ARXIV_URL in markdown
    assert "Registered identifier: arXiv:2401.12345v2" in markdown


@pytest.mark.parametrize("bad_meta", [
    _wiki_meta(url="https://en.wikipedia.org/wiki/Release_automation"),
    _wiki_meta(registry_url="https://en.wikipedia.org/wiki/Release_automation"),
    _wiki_meta(url=WIKI_URL + "?oldid=123456789"),
    _wiki_meta(url="https://en.wikipedia.org/wiki/Secure_software_release/"),
    _wiki_meta(title="Release automation"),
    _wiki_meta(url="https://fr.wikipedia.org/wiki/Secure_software_release",
               registry_url="https://fr.wikipedia.org/wiki/Secure_software_release"),
])
def test_wikipedia_url_or_identity_mismatch_is_422(client, bad_meta):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, bad_meta)
    assert _post(client, "/preflight", rebound).status_code == 422


@pytest.mark.parametrize("bad_meta", [
    _arxiv_meta(url="https://arxiv.org/abs/2401.12345v1"),
    _arxiv_meta(url="https://arxiv.org/abs/2401.12345"),
    _arxiv_meta(url="https://arxiv.org/abs/2401.99999v2"),
    _arxiv_meta(url="https://arxiv.org/pdf/2401.12345v2"),
    _arxiv_meta(record_id="arXiv:2401.12345v2", version=1),
    _arxiv_meta(record_id="arXiv:2401.12345v1", version=2,
                url="https://arxiv.org/abs/2401.12345v1"),
])
def test_arxiv_url_or_version_mismatch_is_422(client, bad_meta):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, bad_meta)
    assert _post(client, "/preflight", rebound).status_code == 422


def test_arxiv_unversioned_id_accepts_matching_versioned_url(client):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, _arxiv_meta(
        record_id="arXiv:2401.12345", version=2,
        url="https://arxiv.org/abs/2401.12345v2"))
    assert _post(client, "/preflight", rebound).status_code == 200


@pytest.mark.parametrize("bad_authors", [
    [], ["Amina Test"] * 9, ["A" * 101],
])
def test_arxiv_authors_validated_like_doi_records(client, bad_authors):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, _arxiv_meta(authors=bad_authors))
    assert _post(client, "/preflight", rebound).status_code == 422


@pytest.mark.parametrize("meta", [_wiki_meta(retracted=True), _arxiv_meta(retracted=True)])
def test_retracted_non_doi_source_blocks_export_and_save_draft(client, meta):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, meta)
    preflight = _post(client, "/preflight", rebound)
    assert preflight.status_code == 200, preflight.text
    data = preflight.json()
    assert data["ready"] is False
    assert len(data["retraction_blocked"]) == 1
    blocked = data["retraction_blocked"][0]
    assert blocked["registry"] == meta["registry"]
    assert blocked["id"] == meta["id"]
    assert any(meta["title"] in w for w in data["warnings"])
    assert any(meta["id"] in w for w in data["warnings"])
    export = _post(client, "/export", {
        **rebound, "format": "docx", "acknowledgement": "EXPORT REVIEW",
        "confirm_checked_references": True})
    assert export.status_code == 422
    assert meta["title"] in export.text
    assert meta["id"] in export.text
    assert _post(client, "/save-draft", {
        **rebound, "acknowledgement": "SAVE DRAFT",
        "confirm_checked_references": True}).status_code == 422


def test_prepare_lists_wikipedia_and_arxiv_records(client):
    body, sources, _, _ = _fixture(client)
    _meta_file(_wiki_meta())
    _meta_file(_arxiv_meta())
    data = _post(client, "/prepare", {"comparison_path": body["comparison_path"]}).json()
    assert len(data["metadata_records"]) == 4
    wiki = [r for r in data["metadata_records"] if r["registry"] == "Wikipedia"]
    arxiv = [r for r in data["metadata_records"] if r["registry"] == "arXiv"]
    assert len(wiki) == 1 and len(arxiv) == 1
    assert wiki[0]["id"] == "wiki:en:Secure software release@123456789"
    assert wiki[0]["url"] == WIKI_URL
    assert wiki[0]["authors"] == []
    assert arxiv[0]["id"] == "arXiv:2401.12345v2"
    assert arxiv[0]["url"] == ARXIV_URL
    assert arxiv[0]["authors"] == ["Amina Test", "Sam Researcher"]


def test_both_non_doi_bindings_export_docx(client):
    body, sources, _, _ = _fixture(client)
    rebound, _ = _rebind(body, sources, 0, _wiki_meta())
    rebound, _ = _rebind(rebound, sources, 1, _arxiv_meta())
    result = _post(client, "/export", {
        **rebound, "format": "docx", "acknowledgement": "EXPORT REVIEW",
        "confirm_checked_references": True})
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["reference_count"] == 2
    assert not data["source_files_modified"]
    file = sandbox.default_root() / data["path"]
    document = Document(file)
    paragraphs = "\n".join(p.text for p in document.paragraphs)
    assert "Secure software release" in paragraphs
    assert "Evidence and resilience in secure release automation" in paragraphs
    assert "Wikipedia contributors" in paragraphs
    assert "arXiv:2401.12345v2" in paragraphs
    assert WIKI_URL in paragraphs

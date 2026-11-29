"""Research Studio tools pin local sources and stay offline-safe."""

from automoto import hosted, research_comparison, research_discovery, research_publishing, sandbox, tools as tools_mod
from automoto.research_studio_tools import (
    research_bibliography, research_compare_prepare, research_discovery_save_source,
    research_discovery_search, research_plan_create, research_plan_list, research_query,
    research_save, research_verify_doi,
)
from automoto.tools import ToolContext, ToolFailed

CTX = ToolContext()


def test_registered_levels_and_offline_filter(monkeypatch):
    tools = tools_mod.build()
    assert tools["research_query"].level == "safe"
    assert tools["research_save"].level == "risky"
    assert tools["research_verify_doi"].level == "safe"
    assert "research_query" in hosted.hosted_tools()
    monkeypatch.setenv("AUTOMOTO_OFFLINE", "1")
    offline = tools_mod.build()
    assert "research_verify_doi" not in offline and "research_query" in offline


def test_query_and_save_call_the_studio(monkeypatch):
    notes = sandbox.default_root() / "uploads" / "notes.md"
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text("# Meeting notes\n\n- Ship the beta on Friday\n- Yasin owns the release\n", encoding="utf-8")
    seen = {}
    from automoto import research_studio
    real = research_studio.query_project

    def wrap(body, request):
        seen["sha"] = body.sources[0].sha256
        seen["question"] = body.question
        return real(body, request)

    monkeypatch.setattr(research_studio, "query_project", wrap)
    out = research_query(CTX, "What was agreed about the Friday beta release?", ["uploads/notes.md"], "Friday beta")
    assert seen["sha"] and "Friday" in out and seen["question"].startswith("What was agreed")
    saved = research_save(CTX, "What was agreed about the Friday beta release?", ["uploads/notes.md"], "Friday beta")
    assert "artifacts/research/" in saved and ".research.json" in saved


def test_verify_doi_calls_the_studio(monkeypatch):
    def fake(body, request):
        return {"doi": body.doi, "verified": False, "saved": False}

    monkeypatch.setattr(research_discovery, "verify_doi", fake)
    out = research_verify_doi(CTX, "10.1000/xyz123")
    assert "10.1000/xyz123" in out and "false" in out.lower()


def test_bad_doi_is_the_studios_error():
    try:
        research_verify_doi(CTX, "not-a-doi")
    except ToolFailed as exc:
        assert exc
    else:
        raise AssertionError("expected the studio to reject the DOI")


def test_new_tool_levels_hosted_and_offline_filter(monkeypatch):
    tools = tools_mod.build()
    assert tools["research_plan_create"].level == "risky"
    assert tools["research_plan_list"].level == "safe"
    assert tools["research_discovery_search"].level == "safe"
    assert tools["research_discovery_save_source"].level == "risky"
    assert tools["research_compare_prepare"].level == "safe"
    assert tools["research_bibliography"].level == "risky"
    for name in ("research_plan_create", "research_plan_list", "research_discovery_search",
                 "research_discovery_save_source", "research_compare_prepare", "research_bibliography"):
        assert name in hosted.hosted_tools()
    monkeypatch.setenv("AUTOMOTO_OFFLINE", "1")
    offline = tools_mod.build()
    assert "research_discovery_search" not in offline
    assert "research_discovery_save_source" not in offline
    assert "research_plan_list" in offline and "research_compare_prepare" in offline


def test_plan_create_and_list_call_the_studio():
    out = research_plan_create(
        CTX, "Does sleep improve memory?",
        [{"text": "What do sleep studies show?", "rationale": "Core question."}],
        {"crossref": ["sleep memory consolidation"]}, {"local_documents": 2}, "draft")
    assert "artifacts/research/" in out and ".research.json" in out
    listed = research_plan_list(CTX)
    assert "Does sleep improve memory?" in listed


def test_discovery_search_and_save_source_call_the_studio(monkeypatch):
    def fake_search(body, request):
        return {"results": [{"id": body.query, "provider": body.provider}], "count": 1}

    monkeypatch.setattr(research_discovery, "search", fake_search)
    out = research_discovery_search(CTX, "sleep memory", "crossref", 3)
    assert "sleep memory" in out

    def fake_save(body, request):
        return {"id": body.id, "provider": body.provider, "saved": True}

    monkeypatch.setattr(research_discovery, "save_source", fake_save)
    out = research_discovery_save_source(CTX, "arXiv:2401.12345v2", "arxiv")
    assert "arXiv:2401.12345v2" in out


def test_compare_prepare_and_bibliography_call_the_studio(monkeypatch):
    def fake_prepare(body, request):
        return {"project": body.project_path, "excerpts": []}

    monkeypatch.setattr(research_comparison, "prepare", fake_prepare)
    out = research_compare_prepare(
        CTX, "artifacts/research/research-0123456789abcdef01234567.research.json")
    assert "research-0123456789abcdef01234567" in out

    def fake_bibliography(body, request):
        return {"bibtex": "@article{patel2025evaluating,}", "style": body.style, "count": 1}

    monkeypatch.setattr(research_publishing, "bibliography", fake_bibliography)
    bindings = [{"source_path": "uploads/a.pdf", "source_sha256": "a" * 64,
                 "metadata_path": "artifacts/research/discovery-0123456789abcdef01234567.json",
                 "metadata_sha256": "b" * 64},
                {"source_path": "uploads/b.pdf", "source_sha256": "d" * 64,
                 "metadata_path": "artifacts/research/discovery-123456789abcdef012345678.json",
                 "metadata_sha256": "e" * 64}]
    out = research_bibliography(
        CTX, "artifacts/research/comparison-0123456789abcdef01234567.json", "c" * 64,
        bindings, "ieee")
    assert "ieee" in out

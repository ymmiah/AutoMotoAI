"""Research Studio tools. Evidence comes from the studio's pinned local retrieval.

DOI lookup is online-only and is removed in offline mode by the registry.
A later research module auto-registers as ``automoto/<name>_studio_tools.py``.
"""

from __future__ import annotations

import json

from automoto.studio_registry import S, StudioSpec, call_studio, obj, studio_request
from automoto.tools import Tool, ToolContext, ToolFailed


def research_query(ctx: ToolContext, question: str, paths: list | str, title: str = "",
                   mode: str = "evidence") -> str:
    from automoto import research_studio

    body = research_studio.ProjectIn.model_validate(_project(question, paths, title, mode))
    return call_studio(research_studio.query_project, body, studio_request("POST"))


def research_save(ctx: ToolContext, question: str, paths: list | str, title: str = "",
                  mode: str = "evidence") -> str:
    from automoto import research_studio

    body = research_studio.ProjectIn.model_validate(_project(question, paths, title, mode))
    return call_studio(research_studio.save_project, body, studio_request("POST"))


def research_list(ctx: ToolContext) -> str:
    from automoto import research_studio

    return call_studio(research_studio.list_projects, studio_request("GET"))


def research_verify_doi(ctx: ToolContext, doi: str) -> str:
    """Live DOI check. The registry hides this tool when offline mode is on."""
    from automoto import research_discovery

    body = research_discovery.DoiIn.model_validate({"doi": doi})
    return call_studio(research_discovery.verify_doi, body, studio_request("POST"))


def research_plan_create(ctx: ToolContext, question: str, sub_questions: list, search_strategy: dict,
                         source_plan: dict, status: str = "draft", project_id: str | None = None) -> str:
    """Save a human-authored research plan. No model decomposition in V1."""
    from automoto import research_plan

    body = research_plan.PlanIn.model_validate({
        "question": question,
        "sub_questions": [{"text": item.get("text", ""), "rationale": item.get("rationale", "")}
                          for item in sub_questions],
        "search_strategy": search_strategy,
        "source_plan": source_plan,
        "status": status if status in ("draft", "active", "complete") else "draft",
        "project_id": project_id,
    })
    return call_studio(research_plan.create_plan, body, studio_request("POST"))


def research_plan_list(ctx: ToolContext) -> str:
    from automoto import research_plan

    return call_studio(research_plan.list_plans, studio_request("GET"))


def research_discovery_search(ctx: ToolContext, query: str, provider: str = "crossref",
                              limit: int = 8) -> str:
    """Search one scholarly provider (crossref, openalex, wikipedia, arxiv). Online-only."""
    from automoto import research_discovery

    body = research_discovery.SearchIn.model_validate(
        {"query": query, "provider": provider, "limit": limit})
    return call_studio(research_discovery.search, body, studio_request("POST"))


def research_discovery_save_source(ctx: ToolContext, record_id: str, provider: str = "crossref") -> str:
    """Save a provider record by id. The server re-fetches it; client metadata is never trusted."""
    from automoto import research_discovery

    body = research_discovery.SaveSource.model_validate(
        {"id": record_id, "provider": provider, "confirm_metadata_only": True})
    return call_studio(research_discovery.save_source, body, studio_request("POST"))


def research_compare_prepare(ctx: ToolContext, project_path: str) -> str:
    """Prepare the evidence matrix draft for a saved project. Read-only; no labels are assigned."""
    from automoto import research_comparison

    body = research_comparison.ProjectRef.model_validate({"project_path": project_path})
    return call_studio(research_comparison.prepare, body, studio_request("POST"))


def research_bibliography(ctx: ToolContext, comparison_path: str, comparison_sha256: str,
                          bindings: list, style: str = "harvard") -> str:
    """Standalone .bib file + formatted reference list for one comparison's bound sources."""
    from automoto import research_publishing

    body = research_publishing.BibliographyIn.model_validate({
        "comparison_path": comparison_path,
        "comparison_sha256": comparison_sha256,
        "style": style if style in ("harvard", "ieee") else "harvard",
        "bindings": [{**item, "confirm_same_publication": True} for item in bindings],
    })
    return call_studio(research_publishing.bibliography, body, studio_request("POST"))


def _project(question: str, paths: list | str, title: str, mode: str) -> dict:
    sources = [_pin(path) for path in _paths(paths)]
    if not sources:
        raise ToolFailed("Name at least one local source file.")
    label = (title or question).strip()
    if len(label) < 3:
        raise ToolFailed("Give the research question at least three characters.")
    return {"title": label[:120], "question": question, "sources": sources,
            "mode": mode if mode in ("evidence", "outline") else "evidence"}


def _pin(path: str) -> dict:
    """Checksum from the studio, then the query re-checks it. A changed file is refused."""
    from automoto import document_research

    info = json.loads(call_studio(document_research.source_info, str(path), studio_request("GET")))
    return {"path": info["path"], "sha256": info["sha256"]}


def _paths(value: list | str) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(item) for item in value if str(item).strip()]


STUDIO = StudioSpec(
    id="research",
    name="Research Studio",
    hosted_ok=True,
    approval="risky",
    online_only=("research_verify_doi", "research_discovery_search", "research_discovery_save_source"),
    words=r"\b(doi|literature|research studio|research question|research evidence|crossref|openalex|wikipedia|arxiv|research plan|bibliography|slides)\b|\b10\.\d{4,9}/",
    exts=(),
    skills=("research-studio",),
    fuzzy=("doi", "literature", "citation", "research plan", "bibliography"),
    how="Answer only from the user's files: research_query with the file paths. It pins each file's "
        "checksum and returns quotes, not a made-up bibliography. research_save writes a new evidence "
        "project. research_verify_doi checks a DOI online and is unavailable offline; never invent a DOI "
        "or a citation the tool did not return. research_plan_create saves a human-authored research "
        "plan (question, sub-questions, search strategy, source plan). research_discovery_search looks "
        "up Crossref, OpenAlex, Wikipedia or arXiv; research_discovery_save_source saves a provider "
        "record by id after the server re-fetches it. research_compare_prepare drafts the evidence "
        "matrix for a saved project without assigning labels — only a human assigns support or "
        "contradiction. research_bibliography exports a .bib file and reference list for a comparison's "
        "bound sources. Name the saved file when you finish.",
    labels={
        "research_query": "Searching your sources",
        "research_save": "Saving the research project",
        "research_list": "Listing research projects",
        "research_verify_doi": "Checking the DOI",
        "research_plan_create": "Saving the research plan",
        "research_plan_list": "Listing research plans",
        "research_discovery_search": "Searching the scholarly provider",
        "research_discovery_save_source": "Saving the provider record",
        "research_compare_prepare": "Preparing the evidence matrix",
        "research_bibliography": "Exporting the bibliography",
    },
    tools=(
        Tool("research_query", "Find evidence for a question in local files. Pins each file's checksum. "
             "Does not browse, invent citations, or modify the sources. mode is evidence or outline.",
             obj({"question": S, "paths": {"type": "array", "items": S}, "title": S, "mode": S},
                 ["question", "paths"]), "safe", research_query),
        Tool("research_save", "Save a new evidence project from local files. Sources are checksum-pinned. "
             "Create-only; sources are not edited.",
             obj({"question": S, "paths": {"type": "array", "items": S}, "title": S, "mode": S},
                 ["question", "paths"]), "risky", research_save),
        Tool("research_list", "List saved Research Studio projects.", obj({}), "safe", research_list),
        Tool("research_verify_doi", "Check a DOI with the studio's online lookup. Unavailable in offline mode. "
             "Does not save a citation unless you then research_save local evidence.",
             obj({"doi": S}, ["doi"]), "safe", research_verify_doi),
        Tool("research_plan_create", "Save a human-authored research plan: question, sub-questions with "
             "rationales, per-provider search strategy, and intended source counts. Create-only; no model "
             "decomposition.",
             obj({"question": S,
                  "sub_questions": {"type": "array", "items": {"type": "object", "properties": {
                      "text": S, "rationale": S}, "required": ["text"]}},
                  "search_strategy": {"type": "object", "additionalProperties": {"type": "array", "items": S}},
                  "source_plan": {"type": "object", "additionalProperties": {"type": "integer"}},
                  "status": S, "project_id": S},
                 ["question", "sub_questions", "search_strategy", "source_plan"]), "risky", research_plan_create),
        Tool("research_plan_list", "List saved research plans.", obj({}), "safe", research_plan_list),
        Tool("research_discovery_search", "Search one scholarly provider (crossref, openalex, wikipedia, "
             "arxiv) for publication metadata. Online-only; metadata only, no full text, no paywall bypass.",
             obj({"query": S, "provider": S, "limit": {"type": "integer"}}, ["query"]),
             "safe", research_discovery_search),
        Tool("research_discovery_save_source", "Save a provider record by id (DOI, arXiv id, or Wikipedia "
             "revision id). The server re-fetches the record; client metadata is never trusted.",
             obj({"record_id": S, "provider": S}, ["record_id"]), "risky", research_discovery_save_source),
        Tool("research_compare_prepare", "Prepare the evidence matrix draft for a saved project. Read-only; "
             "assigns no support or contradiction labels.",
             obj({"project_path": S}, ["project_path"]), "safe", research_compare_prepare),
        Tool("research_bibliography", "Export a standalone .bib file plus a Harvard or IEEE reference list "
             "for one comparison's bound sources. Retracted sources block the export.",
             obj({"comparison_path": S, "comparison_sha256": S, "style": S,
                  "bindings": {"type": "array", "items": {"type": "object", "properties": {
                      "source_path": S, "source_sha256": S, "metadata_path": S,
                      "metadata_sha256": S}, "required": ["source_path", "source_sha256", "metadata_path",
                                                          "metadata_sha256"]}}},
                 ["comparison_path", "comparison_sha256", "bindings"]), "risky", research_bibliography),
    ),
)

"""Research Studio V4: source-pinned academic reports and DOI-backed references.

Reuses V1/V3 evidence verification, V2 saved Crossref metadata and the existing
Document Assistant document/PDF exporter. Does not infer source-paper identity, query
the network, generate conclusions, or overwrite existing research and reports.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mewlith import document_publishing, document_workspace, research_comparison, research_discovery
from mewlith import office, office_build
from mewlith.visual_studio import _auth

router = APIRouter(prefix="/api/research/studio/publish", tags=["research-publishing"])
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
CITE = re.compile(r"\[@[^\]\n]*\]")
PREFIX = "artifacts/research/sources/"
MAX_MARKDOWN = 48_000
# Contract 6: retrieval and publishing are text-only. No figure, logo or image
# payload is ever carried into a report; preflight states this and refuses
# any such payload if one is ever present.
FIGURE_LOGO_DECLARATION = (
    "Research retrieval and publishing are text-only: no figures, logos or "
    "images are carried into this report. Any figure or logo payload is "
    "refused at preflight."
)
_FIGURE_RE = re.compile(r"!\[|<img\b", re.IGNORECASE)
_BIBTEX_ESCAPE = re.compile(r"([\\{}%])")


class CompareRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comparison_path: str = Field(..., min_length=45, max_length=140)


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_path: str = Field(..., min_length=3, max_length=600)
    source_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    metadata_path: str = Field(..., min_length=45, max_length=140)
    metadata_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    confirm_same_publication: Literal[True]


class ReportIn(CompareRef):
    comparison_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    title: str = Field(..., min_length=5, max_length=140)
    author: str = Field(..., min_length=2, max_length=130)
    institution: str = Field("", max_length=140)
    introduction: str = Field(..., min_length=15, max_length=1600)
    interpretation: str = Field("", max_length=1400)
    limitations: str = Field(..., min_length=12, max_length=1300)
    conclusion: str = Field(..., min_length=15, max_length=1500)
    style: Literal["harvard", "ieee"] = "harvard"
    bindings: list[Binding] = Field(..., min_length=2, max_length=5)

    @model_validator(mode="after")
    def safe(self):
        for value in (self.title, self.author, self.institution, self.introduction,
                      self.interpretation, self.limitations, self.conclusion):
            if CONTROL.search(value) or CITE.search(value):
                raise ValueError("Author text cannot contain controls or fabricated citation markers.")
        if any(not x.strip() for x in (self.title, self.author, self.introduction,
                                        self.limitations, self.conclusion)):
            raise ValueError("Report title and required authored sections cannot be blank.")
        if len({b.source_path for b in self.bindings}) != len(self.bindings):
            raise ValueError("A source may be bound to one bibliographic entry only.")
        if len({b.metadata_path for b in self.bindings}) != len(self.bindings):
            raise ValueError("One bibliographic record cannot be presented as several different publications.")
        return self


class ExportIn(ReportIn):
    format: Literal["docx", "pdf", "pptx"] = "docx"
    acknowledgement: Literal["EXPORT REVIEW"]
    confirm_checked_references: Literal[True]


class SaveDraftIn(ReportIn):
    acknowledgement: Literal["SAVE DRAFT"]
    confirm_checked_references: Literal[True]


class BibliographyIn(CompareRef):
    """Standalone bibliography for the bound sources of one comparison.

    Uses the same manual bibliographic bindings as a report, but needs no author prose.
    """
    comparison_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    style: Literal["harvard", "ieee"] = "harvard"
    bindings: list[Binding] = Field(..., min_length=2, max_length=5)

    @model_validator(mode="after")
    def safe(self):
        if len({b.source_path for b in self.bindings}) != len(self.bindings):
            raise ValueError("A source may be bound to one bibliographic entry only.")
        if len({b.metadata_path for b in self.bindings}) != len(self.bindings):
            raise ValueError("One bibliographic record cannot be presented as several different publications.")
        return self


def _check_no_figures(markdown: str) -> None:
    """Contract 6 carry-block: fail if any figure/logo payload is present.

    Author text and quotes are Markdown-escaped before assembly, so image
    syntax cannot survive the current builders; this is defence in depth
    for any future content path.
    """
    if _FIGURE_RE.search(markdown):
        raise HTTPException(422, "Figure or logo payload detected in report content; publishing is text-only.")


def _confidence_text(excerpt: dict) -> str | None:
    """Contract 3 display: surface Agent B's per-assertion confidence, if present.

    Only well-formed values are shown; anything else is omitted, never invented.
    """
    confidence = excerpt.get("confidence")
    band = excerpt.get("confidence_band")
    if (isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
            and 0.0 <= float(confidence) <= 1.0 and band in ("low", "medium", "high")):
        return f"Confidence: {float(confidence):.2f} ({band})"
    return None


def _identifier(item: dict) -> str:
    """The citable identifier: the DOI for DOI registries, the provider id
    for Wikipedia/arXiv records (their identity, even when an arXiv record
    also carries a DOI)."""
    if item.get("registry") in ("Wikipedia", "arXiv"):
        return item.get("id") or item.get("doi") or "unidentified"
    return item.get("doi") or item.get("id") or "unidentified"


def _retraction_message(retracted: list[dict]) -> str:
    names = "; ".join(
        f"{item['title']} ({_identifier(item)}, {item['registry']})" for item in retracted)
    return ("Retracted source bound: " + names +
            " — unbind the source before export.")


def _bibtex_authors(authors: list[str]) -> str:
    """'M. Patel' -> 'Patel, M.'; 'Patel, M.' is kept; joined with ' and '."""
    out = []
    for name in authors:
        name = name.strip()
        if "," in name:
            family, given = (part.strip() for part in name.split(",", 1))
        else:
            parts = name.split()
            if len(parts) >= 2:
                family, given = parts[-1], " ".join(parts[:-1])
            else:
                family, given = parts[0], ""
        out.append(f"{family}, {given}" if given else family)
    return " and ".join(out)


def _bibtex_key(authors: list[str], year: str, title: str, used: set[str]) -> str:
    """authorYearTitle-style key, e.g. patel2025evaluating; suffixed on collision."""
    first = authors[0].strip() if authors else "anon"
    if "," in first:
        family = first.split(",", 1)[0]
    else:
        family = first.split()[-1]
    family = re.sub(r"[^a-z0-9]", "", family.lower()) or "anon"
    words = re.findall(r"[A-Za-z0-9]+", title.lower())
    base = family + year + (words[0] if words else "untitled")
    key, suffix = base, ord("a")
    while key in used:
        key = base + chr(suffix)
        suffix += 1
    used.add(key)
    return key


def _bibtex_escape(value: str) -> str:
    return _BIBTEX_ESCAPE.sub(r"\\\1", value)


def _bibtex_entry(item: dict, key: str) -> str:
    """One deterministic BibTeX entry from a validated publishing record.

    DOI records keep the existing @article/@misc shape with a doi field.
    Non-DOI records are @misc: Wikipedia carries the page URL, arXiv
    carries the arXiv id in eprint. No journal is fabricated for either.
    """
    is_article = item["type"] in ("journal-article", "article") and item["venue"]
    entry_type = "article" if is_article else "misc"
    # The Wikipedia display author is a collective name, not a personal
    # family/given name: keep it verbatim instead of reversing it.
    author_field = ("Wikipedia contributors" if item["authors"] == ["Wikipedia contributors"]
                    else _bibtex_authors(item["authors"]))
    fields = [
        ("author", author_field),
        ("title", item["title"]),
    ]
    if is_article:
        fields.append(("journal", item["venue"]))
    fields.append(("year", item["year"]))
    if item.get("doi"):
        fields.append(("doi", item["doi"]))
    if item["registry"] == "arXiv":
        fields.append(("eprint", item["id"][len("arXiv:"):]))
    fields.append(("url", item["url"]))
    fields.append(("note", "Retrieved " + item["retrieved_at"][:10] +
                   " from " + item["registry"] + ". Metadata only."))
    body = ",\n".join(f"  {name} = {{{_bibtex_escape(value)}}}" for name, value in fields)
    return f"@{entry_type}{{{key},\n{body}\n}}"


def _bibtex(records: list[dict]) -> str:
    used: set[str] = set()
    entries = [_bibtex_entry(item, _bibtex_key(item["authors"], item["year"],
                                               item["title"], used))
               for item in records]
    return "\n\n".join(entries) + "\n"


def _slide_text(value: str) -> str:
    """Plain slide text: strip the Harvard renderer's *italic* markers."""
    return re.sub(r"\*([^*]+)\*", r"\1", value).strip()


def _slides(body: ReportIn, source: document_workspace.DocumentSource, state: dict) -> dict:
    """Contract 5 slide deck: title + claim + one slide per source + references.

    Text-only layouts throughout (Contract 6); no image, logo or figure slide.
    """
    report = state["report"]
    records = state["records"]
    refs = source.publication.references
    formatted = [_slide_text(ref.format(body.style, i)) if body.style == "ieee"
                 else _slide_text(ref.format("harvard"))
                 for i, ref in enumerate(refs, start=1)]
    lookup = {item["source_path"]: (i, item) for i, item in enumerate(records, 1)}
    counts = report["counts"]
    slides: list[dict] = [{
        "layout": "title", "title": body.title,
        "subtitle": body.author +
        (f" — {body.institution}" if body.institution.strip() else "") +
        "  •  " + source.publication.document_date,
    }, {
        "layout": "bullets", "title": "Reviewer-assessed claim",
        "bullets": [
            report["claim"],
            f"Evidence: {counts['supports']} supports · {counts['contradicts']} contradicts · "
            f"{counts['uncertain']} uncertain · {counts['unreviewed']} unreviewed",
            "Cross-source reviewer-labelled disagreement: " +
            ("Present" if report["disagreement_flag"] else "Not established"),
            "Human-labelled stances; not machine-verified.",
        ],
    }]
    for item in report["source_coverage"]:
        i, meta = lookup[item["path"]]
        bullets = [
            ("DOI: " + meta["doi"] if meta["registry"] in ("Crossref", "OpenAlex")
             else "Identifier: " + meta["id"]),
            f"Registry: {meta['registry']} ({meta['publication_date']})",
            "Methodology: " + item["methodology"].replace("_", " ") +
            "; quality: " + item["quality"].replace("_", " "),
            "Excerpts: " + str(item["excerpt_count"]) +
            ("; coverage gap: " + item["gap"].replace("_", " ") if item["gap"] else ""),
        ]
        notes: list[str] = []
        for excerpt in report["matrix"]:
            if excerpt["source"] != item["path"]:
                continue
            quote = excerpt["quote"]
            confidence = _confidence_text(excerpt)
            bullets.append(f"{excerpt['id']} — {excerpt['stance']}: "
                           + ("“" + quote[:160] + ("…”" if len(quote) > 160 else "”")))
            if confidence:
                bullets.append(confidence)
            notes.append(f"{excerpt['id']} ({excerpt['stance']}): {quote}")
        slides.append({
            "layout": "bullets",
            "title": f"Source {i}: {meta['title'][:80]}",
            "bullets": bullets,
            "notes": "\n\n".join(notes),
        })
    slides.append({"layout": "bullets", "title": "References", "bullets": formatted})
    return {"slides": slides[:300],
            "properties": {"title": body.title, "author": body.author}}


def _comparison(raw: str, sha256: str | None = None) -> tuple[dict, dict, str]:
    path = research_comparison._file(raw)
    digest = document_workspace._sha(path)
    if sha256 is not None and sha256 != digest:
        raise HTTPException(409, "Comparison changed: reload the source and reviews.")
    entry = research_comparison._read_saved(path)
    ref = research_comparison.ProjectRef(project_path=entry["review"]["project_path"])
    current = research_comparison._prepare(ref, entry["project_sha256"])
    if (entry["project"] != current["project"]
            or entry["evidence"] != current["evidence"]
            or entry["partial_sources"] != current["partial_sources"]):
        raise HTTPException(422, "Historical review differs from current source-verified research.")
    reviewed = research_comparison.ComparisonIn.model_validate(entry["review"])
    if research_comparison._report(current, reviewed) != entry["report"]:
        raise HTTPException(422, "Historical review content is inconsistent.")
    return entry, current, digest


def _metadata_path(raw: str) -> Path:
    if not isinstance(raw, str) or not raw.startswith(PREFIX) or not research_discovery.FILE.fullmatch(raw[len(PREFIX):]):
        raise HTTPException(403, "Only privately saved V2 bibliographic records are supported.")
    path = research_discovery._folder("sources") / raw[len(PREFIX):]
    if path.is_symlink() or not path.is_file():
        raise HTTPException(404, "Saved bibliographic record does not exist.")
    if path.stat().st_size > research_discovery.MAX_METADATA_BYTES:
        raise HTTPException(413, "Bibliographic record is oversized.")
    return path


def _required(value: object, cap: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > cap:
        raise ValueError("Bibliographic record has missing or oversized fields.")
    if CONTROL.search(value) or CITE.search(value):
        raise ValueError("Bibliographic record has unsafe or forged citation text.")
    return value.strip()


# Contract 4 (V2): non-DOI provider identities. Wikipedia ids are
# wiki:<lang>:<title>@<revid>; arXiv ids are arXiv:<core>[v<n>] as the
# provider returns them (new-style YYMM.NNNNN or legacy subject/NNNNNNN).
_WIKI_ID = re.compile(r"^wiki:([a-z]{2,3}(?:-[a-z]+)?):(.+)@([0-9]+)$")
_ARXIV_ID = re.compile(
    r"^arXiv:([A-Za-z\-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(v\d+)?$")


def _wiki_title(value: str) -> str:
    # MediaWiki titles use spaces; URLs use underscores; the first letter
    # is case-insensitive. Compare on that basis, never on raw strings.
    return value.replace("_", " ").strip().casefold()


def _authors(meta: dict, registry: str) -> list[str]:
    """Validate saved authors exactly like DOI records (1-8, each <=100 chars).

    Wikipedia records carry no per-page authors (the saved record has
    ``authors: []``): an empty or missing list renders as
    ["Wikipedia contributors"] in the report/bibliography output ONLY.
    That display name is never written into the saved record and is never
    claimed to be a registered author. A Wikipedia record that already
    carries a real authors list uses that list instead, validated as usual.
    """
    authors = meta.get("authors")
    if registry == "Wikipedia" and (authors is None or authors == []):
        return ["Wikipedia contributors"]
    if not isinstance(authors, list) or not 1 <= len(authors) <= 8:
        raise ValueError("Author information must be present in the saved record.")
    return [_required(author, 100) for author in authors]


def _metadata(binding: Binding) -> dict:
    path = _metadata_path(binding.metadata_path)
    if document_workspace._sha(path) != binding.metadata_sha256:
        raise HTTPException(409, "Saved bibliographic record changed: reselect the original bibliographic metadata.")
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(envelope, dict) or envelope.get("schema") != "research-source-v2":
            raise ValueError("Wrong bibliographic source schema.")
        meta = envelope["metadata"]
        registry = meta.get("registry")
        if not isinstance(meta, dict) or registry not in ("Crossref", "OpenAlex", "Wikipedia", "arXiv"):
            raise ValueError("Only Crossref-, OpenAlex-, Wikipedia- or arXiv-verified saved records can be used in V4.")
        title = _required(meta.get("title"), 320)
        publication_date = _required(meta.get("publication_date"), 10)
        if not re.fullmatch(r"[12][0-9]{3}(?:-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12][0-9]|3[01]))?)?", publication_date):
            raise ValueError("A real publication year must be known; no dates are guessed.")
        retrieved_at = _required(meta.get("retrieved_at"), 55)
        if datetime.fromisoformat(retrieved_at).tzinfo is None:
            raise ValueError("A source retrieval date with timezone is required.")
        venue = meta.get("venue")
        if venue is not None:
            venue = _required(venue, 180)
        kind = meta.get("type")
        if kind is not None:
            kind = _required(kind, 60)
        # Contract 4: retraction is a safety gate, so a malformed flag fails
        # closed; licence/access are informational and normalise to unknown.
        retraction_flag = meta.get("retraction_flag", False)
        if not isinstance(retraction_flag, bool):
            raise ValueError("Retraction flag must be a boolean.")
        licence = meta.get("licence")
        if licence is not None:
            licence = _required(licence, 200)
        access = meta.get("access")
        if access not in ("open", "closed", "unknown"):
            access = "unknown"
        if registry in ("Crossref", "OpenAlex"):
            # DOI rules unchanged: DOI normalisation + doi_url must equal
            # https://doi.org/<doi>.
            doi = research_discovery._normalise_doi(_required(meta.get("doi"), 260))
            if meta.get("doi_url") != "https://doi.org/" + doi:
                raise ValueError("Canonical DOI URL does not match the registered DOI.")
            record_id = meta.get("id")
            if record_id is not None:
                if not isinstance(record_id, str) or research_discovery._normalise_doi(record_id) != doi:
                    raise ValueError("Saved record id does not match the registered DOI.")
            else:
                record_id = doi
            url = "https://doi.org/" + doi
        elif registry == "Wikipedia":
            # Identity is the provider id; a Wikipedia record must not
            # carry a DOI. Canonical URL check, no guessing, no fetching:
            # url and registry_url must both be the page URL for the stored
            # title on the stored language subdomain.
            if meta.get("doi") is not None or meta.get("doi_url") is not None:
                raise ValueError("A Wikipedia record must not carry a DOI.")
            doi = None
            record_id = _required(meta.get("id"), 300)
            match = _WIKI_ID.fullmatch(record_id)
            if not match:
                raise ValueError("Wikipedia record id must look like wiki:en:<title>@<revid>.")
            lang, id_title = match.group(1), match.group(2)
            if _wiki_title(id_title) != _wiki_title(title):
                raise ValueError("Wikipedia record id does not name the stored title.")
            url = ("https://" + lang + ".wikipedia.org/wiki/"
                   + quote(title.replace(" ", "_")))
            if meta.get("url") != url or meta.get("registry_url") != url:
                raise ValueError("Canonical Wikipedia URL does not match the stored title.")
        else:  # arXiv
            # Identity is the provider id. Canonical URL check, no guessing,
            # no fetching: url must be https://arxiv.org/abs/<core>, where
            # <core> is the stored id without the arXiv: prefix; an optional
            # vN suffix must match the stored version when present.
            record_id = _required(meta.get("id"), 120)
            match = _ARXIV_ID.fullmatch(record_id)
            if not match:
                raise ValueError("arXiv record id must look like arXiv:YYMM.NNNNNvN.")
            base, suffix = match.group(1), match.group(2)
            version = meta.get("version")
            if version is not None:
                if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                    raise ValueError("arXiv record version must be a positive integer.")
                if suffix and int(suffix[1:]) != version:
                    raise ValueError("arXiv record id does not match the stored version.")
            elif suffix:
                version = int(suffix[1:])
            url = _required(meta.get("url"), 600)
            prefix = "https://arxiv.org/abs/"
            if not url.startswith(prefix):
                raise ValueError("Canonical arXiv URL does not match the stored id.")
            core = url[len(prefix):]
            if suffix:
                allowed = {base + suffix}
            else:
                allowed = {base}
                if version is not None:
                    allowed.add(base + "v" + str(version))
            if core not in allowed:
                raise ValueError("Canonical arXiv URL does not match the stored id.")
            doi_raw = meta.get("doi")
            doi = (research_discovery._normalise_doi(_required(doi_raw, 260))
                   if doi_raw is not None else None)
        authors = _authors(meta, registry)
    except (ValueError, TypeError, OSError, UnicodeError, KeyError, HTTPException):
        raise HTTPException(422, "Saved bibliographic record is missing required or consistent metadata.") from None
    return {
        "source_path": binding.source_path, "source_sha256": binding.source_sha256,
        "metadata_path": binding.metadata_path, "metadata_sha256": binding.metadata_sha256,
        "id": record_id, "url": url,
        "doi": doi, "title": title, "authors": authors, "year": publication_date[:4],
        "publication_date": publication_date, "retrieved_at": retrieved_at,
        "venue": venue, "type": kind, "registry": registry,
        "retraction_flag": retraction_flag, "licence": licence, "access": access,
    }


def _records(current: dict, bindings: list[Binding]) -> list[dict]:
    sources = current["project"]["sources"]
    if len(sources) != len(bindings) or {s["path"] for s in sources} != {b.source_path for b in bindings}:
        raise HTTPException(422, "Link exactly one saved bibliographic record to every pinned original document.")
    by_source = {b.source_path: b for b in bindings}
    result = []
    for source in sources:
        binding = by_source[source["path"]]
        if binding.source_sha256 != source["sha256"]:
            raise HTTPException(409, "Document fingerprint does not match the confirmed publication association.")
        result.append(_metadata(binding))
    if len({_identifier(item) for item in result}) != len(result):
        raise HTTPException(422, "Two different documents cannot be presented as separate publications under one identifier.")
    return result


def _reference(meta: dict, i: int) -> document_publishing.Reference:
    names = meta["authors"]
    return document_publishing.Reference(
        id="r" + str(i), authors=", ".join(names), author_label=names[0],
        year=meta["year"], title=meta["title"],
        type="journal" if meta["type"] in ("journal-article", "article") and meta["venue"] else "web",
        journal=meta["venue"] if meta["type"] in ("journal-article", "article") else None,
        doi=meta["doi"], url=meta["url"],
        accessed=meta["retrieved_at"][:10],
    )


def _plain(value: str) -> str:
    if CITE.search(value):
        raise HTTPException(422, "Source quotation contains citation-marker syntax; review it manually.")
    return re.sub(r"([\\*_{}\[\]#|<>~])", r"\\\1", value.replace("\r", ""))


def _paragraphs(value: str) -> str:
    return "\n\n".join(_plain(p.strip()) for p in re.split(r"\n\s*\n", value.strip()) if p.strip())


def _quotation(value: str) -> str:
    return "\n".join("> " + _plain(line) for line in value.splitlines())


def _assemble(body: ReportIn) -> tuple[document_workspace.DocumentSource, dict]:
    entry, current, digest = _comparison(body.comparison_path, body.comparison_sha256)
    records = _records(current, body.bindings)
    refs = [_reference(item, i) for i, item in enumerate(records, 1)]
    report = entry["report"]
    lookup = {item["source_path"]: (i, item) for i, item in enumerate(records, 1)}
    parts = [
        "# " + _plain(body.title), "",
        "## Research provenance and limitations", "",
        "This is a human-reviewed evidence comparison, not an automatically verified scientific conclusion. "
        "Bibliographic fields come from historical registry metadata and may need checking against the original publication.", "",
        FIGURE_LOGO_DECLARATION, "",
        "Research comparison SHA-256: " + digest, "",
        "Original research question:", "", _quotation(current["project"]["question"]), "",
        "## Research context and scope", "", _paragraphs(body.introduction), "",
        "## Reviewer-assessed claim", "", _quotation(report["claim"]), "",
        "## Evidence by source", "",
    ]
    for source in report["source_coverage"]:
        i, meta = lookup[source["path"]]
        parts.extend([
            "### Source " + str(i) + ": " + _plain(meta["title"]), "",
            "Registered source reference: [@r" + str(i) + "]", "",
            "Local source file: " + _plain(source["path"]), "",
            "Pinned document SHA-256: " + source["sha256"], "",
            "Registered DOI: " + meta["doi"] if meta["registry"] in ("Crossref", "OpenAlex")
            else "Registered identifier: " + meta["id"], "",
            "Registered URL: " + meta["url"], "",
            "Registry metadata captured: " + meta["retrieved_at"], "",
            "Methodology (reviewer-labelled): " + source["methodology"].replace("_", " "), "",
            "Quality (reviewer-labelled): " + source["quality"].replace("_", " "), "",
            "Source coverage: " + str(source["excerpt_count"]) + " excerpts", "",
        ])
        if source["limitations"]:
            parts.extend(["Reviewer limitations: " + _plain(source["limitations"]), ""])
        if source["gap"]:
            parts.extend(["Evidence coverage warning: " + source["gap"].replace("_", " "), ""])
        for excerpt in report["matrix"]:
            if excerpt["source"] != source["path"]:
                continue
            parts.extend([
                "#### Evidence " + excerpt["id"], "",
                _quotation(excerpt["quote"]), "",
                "Human stance: " + excerpt["stance"] + " (not machine-verified)", "",
                "Reviewer explanation: " + (_plain(excerpt["rationale"]) if excerpt["rationale"]
                                             else "Unreviewed"), "",
                "Extracted section: " + _plain(excerpt["section"]) + ", offset " +
                str(excerpt["offset"]) +
                (", PDF page " + str(excerpt["page"]) if excerpt["page"] else
                 " (no verified page number)"), "",
            ])
            confidence = _confidence_text(excerpt)
            if confidence:
                parts.extend([confidence, ""])
    counts = report["counts"]
    parts.extend([
        "## Evidence comparison summary", "",
        "Reviewer-labelled passages: supports " + str(counts["supports"]) +
        "; contradicts " + str(counts["contradicts"]) +
        "; uncertain " + str(counts["uncertain"]) +
        "; unreviewed " + str(counts["unreviewed"]) + ".", "",
        "Cross-source reviewer-labelled disagreement: " +
        ("Present" if report["disagreement_flag"] else "Not established") + ".", "",
        "## Interpretation (author supplied)", "",
        _paragraphs(body.interpretation) if body.interpretation.strip() else
        "No additional interpretation was entered.", "",
        "## Limitations and uncertainty", "", _paragraphs(body.limitations), "",
    ])
    for warning in report["warnings"]:
        parts.extend(["- " + _plain(warning), ""])
    parts.extend([
        "## Conclusion (author supplied)", "", _paragraphs(body.conclusion), "",
        "## Citation verification note", "",
        "References were compiled from historical registry snapshots and deliberately linked "
        "to local files by the author. A valid DOI does not establish peer review or prove that "
        "the selected file is the corresponding paper. Verify author names, year, journal, "
        "document version, DOI, claim context and institutional reference formatting.", "",
    ])
    markdown = "\n".join(parts)
    _check_no_figures(markdown)
    if len(markdown) > MAX_MARKDOWN:
        raise HTTPException(413, "Generated report exceeds bounded Markdown size.")
    pub = document_publishing.PublicationOptions(
        reference_style=body.style, author=body.author, institution=body.institution,
        document_date=datetime.now().date().isoformat(),
        cover_page=True, contents_page=True, template="academic-report", references=refs,
    )
    doc = document_workspace.DocumentSource(
        name=body.title, markdown=markdown,
        options=document_workspace.LayoutOptions(
            page_size="A4", font="Times New Roman", font_size=11,
            line_spacing=1.5, margins_cm=2.5, page_numbers=True,
        ), publication=pub,
    )
    retracted = [item for item in records if item["retraction_flag"]]
    licence_warnings = [
        f"Licence unknown for '{item['title']}' ({_identifier(item)}); "
        "check the publisher's terms before citing."
        for item in records if not item["licence"]
    ]
    return doc, {
        "comparison_sha256": digest,
        "review_complete": bool(report["all_assessed"]),
        "references": len(refs),
        "report": report, "records": records,
        "retracted": [
            {"source_path": item["source_path"], "doi": item["doi"],
             "id": item["id"], "title": item["title"], "registry": item["registry"]}
            for item in retracted
        ],
        "licence_warnings": licence_warnings,
        "source_bindings": [
            {"source_path": item["source_path"], "source_sha256": item["source_sha256"],
             "doi": item["doi"], "id": item["id"], "url": item["url"],
             "metadata_sha256": item["metadata_sha256"],
             "metadata_path": item["metadata_path"], "publication_date": item["publication_date"],
             "registry": item["registry"], "retraction_flag": item["retraction_flag"],
             "licence": item["licence"], "access": item["access"],
             "author_confirmed_association": True} for item in records
        ],
        "warnings": list(report["warnings"]) + [
            "Bibliographic metadata was checked when saved in V2, not against a live registry during this report.",
            "Author display names may require manual adaptation to your institution's Harvard or IEEE variant.",
            "The association between a local file and a publication was confirmed by the author, not independently proved.",
        ],
    }


@router.post("/prepare")
def prepare(body: CompareRef, request: Request):
    _auth(request)
    entry, current, digest = _comparison(body.comparison_path)
    records = []
    for path, data in research_discovery._saved_metadata():
        meta = data["metadata"]
        if meta.get("registry") not in ("Crossref", "OpenAlex", "Wikipedia", "arXiv"):
            continue
        records.append({
            "path": path.relative_to(document_workspace._root()).as_posix(),
            "sha256": document_workspace._sha(path), "doi": meta.get("doi"),
            "id": meta.get("id") or meta.get("doi"),
            "url": meta.get("url") or meta.get("doi_url"),
            "title": meta.get("title"), "authors": meta.get("authors"),
            "publication_date": meta.get("publication_date"),
            "retrieved_at": meta.get("retrieved_at"), "venue": meta.get("venue"),
            "registry": meta.get("registry"),
            "retraction_flag": meta.get("retraction_flag", False) is True,
            "licence": meta.get("licence"),
            "access": meta.get("access") or "unknown",
        })
    return {
        "comparison_path": body.comparison_path, "comparison_sha256": digest,
        "sources": current["project"]["sources"],
        "source_status": current["source_status"],
        "claim": entry["report"]["claim"],
        "review_complete": entry["report"]["all_assessed"],
        "metadata_records": records[:200],
        "no_network_requests": True, "source_files_modified": False,
        "warning": "Only link a source to its actual publication after personally checking the original.",
    }


@router.post("/preflight")
def preflight(body: ReportIn, request: Request):
    _auth(request)
    source, state = _assemble(body)
    result = document_workspace.preflight_document(source, request)
    ready = bool(state["review_complete"]) and not state["retracted"]
    warnings = (result["warnings"] + state["warnings"] + state["licence_warnings"]
                + ([] if ready else ["Unreviewed excerpts remain; report export is blocked."])
                + ([_retraction_message(state["retracted"])] if state["retracted"] else []))
    return {
        "ready": ready, "word_build_valid": result["ready"],
        "word_bytes": result["word_bytes"],
        "reference_count": state["references"], "citation_style": body.style,
        "formatted_references": [
            ref.format(body.style, i) if body.style == "ieee" else ref.format("harvard")
            for i, ref in enumerate(source.publication.references, start=1)
        ],
        "report_markdown": source.markdown,
        "warnings": warnings,
        "retraction_blocked": state["retracted"],
        "licence_warnings": state["licence_warnings"],
        "figure_logo_declaration": FIGURE_LOGO_DECLARATION,
        "figures_present": False,
        "source_bindings": state["source_bindings"],
        "no_files_saved": True, "no_network_requests": True,
        "science_verified": False, "manual_reference_check_required": True,
    }


@router.post("/save-draft")
def save_draft(body: SaveDraftIn, request: Request):
    _auth(request)
    source, state = _assemble(body)
    if not state["review_complete"]:
        raise HTTPException(422, "All V3 excerpts require human classification before formal report saving.")
    if state["retracted"]:
        raise HTTPException(422, _retraction_message(state["retracted"]))
    saved = document_workspace.save_document(source, request)
    return {
        **saved, "create_only": True, "editable_in": "Document Assistant",
        "reference_count": state["references"], "citation_style": body.style,
        "source_files_modified": False, "manual_reference_check_required": True,
    }


@router.post("/export")
def export(body: ExportIn, request: Request, artifact_scope: str | None = None):
    _auth(request)
    from mewlith import studio_exports
    scope = studio_exports.prepare(request, artifact_scope)
    source, state = _assemble(body)
    if not state["review_complete"]:
        raise HTTPException(422, "All V3 excerpts require human classification before export.")
    if state["retracted"]:
        raise HTTPException(422, _retraction_message(state["retracted"]))
    if body.format == "pptx":
        from tempfile import TemporaryDirectory
        spec = _slides(body, source, state)
        with TemporaryDirectory(prefix="mewlith-research-pptx-") as td:
            produced = Path(td) / "slides.pptx"
            try:
                office_build.create_pptx(spec, produced)
                office.inspect_file(produced)
                data = produced.read_bytes()
            except (office.OfficeError, ValueError, OSError) as exc:
                raise HTTPException(422, f"slide export failed: {str(exc)[:450]}") from None
        target = document_workspace._unique(body.title, ".pptx")
        document_workspace._atomic_file(target, data)
        return studio_exports.attach(scope, {
            "path": target.relative_to(document_workspace._root()).as_posix(),
            "format": "pptx", "slides": len(spec["slides"]),
            "warnings": state["warnings"] + state["licence_warnings"],
            "message": "Published a new slide deck from the reviewed report; original documents unchanged",
            "source_files_modified": False,
            "reference_count": state["references"], "citation_style": body.style,
            "comparison_sha256": state["comparison_sha256"],
            "manual_reference_check_required": True, "science_verified": False,
        }, "research_export", target=target, display_name=body.title+".pptx")
    result = document_workspace.export_document(
        document_workspace.ExportIn(**source.model_dump(), format=body.format), request)
    return studio_exports.attach(scope, {
        **result, "source_files_modified": False,
        "reference_count": state["references"], "citation_style": body.style,
        "comparison_sha256": state["comparison_sha256"],
        "manual_reference_check_required": True, "science_verified": False,
    }, "research_export", display_name=body.title+"."+body.format)


@router.post("/bibliography")
def bibliography(body: BibliographyIn, request: Request):
    """Standalone .bib file + formatted reference list for the bound sources.

    Same manual bibliographic bindings as a report, same retraction block, no author
    prose required. The .bib file is a create-only artifact; nothing is
    overwritten and no registry is queried.
    """
    _auth(request)
    entry, current, digest = _comparison(body.comparison_path, body.comparison_sha256)
    records = _records(current, body.bindings)
    refs = [_reference(item, i) for i, item in enumerate(records, 1)]
    retracted = [item for item in records if item["retraction_flag"]]
    if retracted:
        raise HTTPException(422, _retraction_message([
            {"source_path": item["source_path"], "doi": item["doi"],
             "id": item["id"], "title": item["title"], "registry": item["registry"]}
            for item in retracted]))
    licence_warnings = [
        f"Licence unknown for '{item['title']}' ({_identifier(item)}); "
        "check the publisher's terms before citing."
        for item in records if not item["licence"]
    ]
    bibtex = _bibtex(records)
    target = document_workspace._unique("research-bibliography", ".bib")
    document_workspace._atomic_file(target, bibtex.encode("utf-8"))
    return {
        "path": target.relative_to(document_workspace._root()).as_posix(),
        "format": "bib", "bibtex": bibtex,
        "formatted_references": [
            ref.format(body.style, i) if body.style == "ieee" else ref.format("harvard")
            for i, ref in enumerate(refs, start=1)
        ],
        "reference_count": len(refs), "citation_style": body.style,
        "comparison_sha256": digest,
        "source_bindings": [
            {"source_path": item["source_path"], "source_sha256": item["source_sha256"],
             "doi": item["doi"], "id": item["id"], "url": item["url"],
             "metadata_sha256": item["metadata_sha256"],
             "metadata_path": item["metadata_path"], "publication_date": item["publication_date"],
             "registry": item["registry"], "retraction_flag": item["retraction_flag"],
             "licence": item["licence"], "access": item["access"],
             "author_confirmed_association": True} for item in records
        ],
        "licence_warnings": licence_warnings,
        "retraction_blocked": [],
        "figure_logo_declaration": FIGURE_LOGO_DECLARATION,
        "figures_present": False,
        "source_files_modified": False, "no_network_requests": True,
        "manual_reference_check_required": True, "science_verified": False,
    }

"""Research Studio — pluggable scholarly and reference provider registry.

Each provider talks to exactly one approved host over HTTPS through the
DNS-pinned SSRF guard (``netguard``) and returns metadata-only records in one
shape. There is no generic web search: a provider is a named, rate-limited
adapter for a single legitimate public API, and new sources are added by
registering a provider, not by touching every call site.

Offline mode is enforced by the caller: discovery endpoints call
``research_discovery._online()`` before dispatching to a provider.

Result shape (all providers)::

    {"id", "title", "authors", "venue", "publication_date", "type", "url",
     "doi", "registry", "registry_url", "retrieved_at", "provenance",
     "retraction_flag": bool, "licence": str | None,
     "access": "open" | "closed" | "unknown"}

``id`` is the identity key a saved record is deduplicated on: the DOI for
Crossref/OpenAlex, the version-pinned arXiv ID for arXiv, and the
revision-pinned ``wiki:<lang>:<title>@<revid>`` for Wikipedia.
"""
from __future__ import annotations

import re
from typing import Protocol
from urllib.parse import quote, urlencode

from fastapi import HTTPException

from automoto.research_provider_http import (
    DOI,
    USER_AGENT,
    _clean,
    _date_parts,
    _doi_url,
    _now,
    fetch_json,
    fetch_response,
    normalise_doi,
)

__all__ = [
    "DOI", "USER_AGENT", "_clean", "_date_parts", "_doi_url", "_now",
    "fetch_json", "fetch_response", "normalise_doi", "Provider", "PROVIDERS",
    "register_provider", "get_provider", "CROSSREF", "OPENALEX",
]


class Provider(Protocol):
    """One approved public metadata source."""

    name: str
    rate_limit_s: float
    timeout_s: float

    def search(self, query: str, limit: int) -> list[dict]:
        """Return up to ``limit`` metadata-only records for ``query``."""
        ...

    def fetch_by_id(self, record_id: str) -> dict | None:
        """Re-fetch one record by its provider id, or None when not found."""
        ...


class CrossrefProvider:
    """Crossref deposited bibliographic metadata (no retraction data)."""

    name = "crossref"
    rate_limit_s = 0.6
    timeout_s = 10.0
    host = "api.crossref.org"

    def search(self, query: str, limit: int) -> list[dict]:
        url = "https://api.crossref.org/works?" + urlencode({
            "query.bibliographic": query.strip(), "rows": limit,
            "select": "DOI,title,author,container-title,published,issued,"
                      "published-online,type,license",
        })
        data = fetch_json(url, self.host, timeout_s=self.timeout_s)
        message = data.get("message")
        records = message.get("items", []) if isinstance(message, dict) else []
        if not isinstance(records, list):
            raise HTTPException(502, "Scholarly search returned an unexpected result list.")
        when = _now()
        return [r for r in (self.convert(item, when) for item in records[:limit]) if r]

    def convert(self, item: dict, retrieved_at: str) -> dict | None:
        if not isinstance(item, dict):
            return None
        try:
            doi = normalise_doi(item.get("DOI") or "")
        except HTTPException:
            return None
        title = item.get("title")
        if not isinstance(title, list) or not title or not isinstance(title[0], str):
            return None
        title = _clean(title[0], 400)
        if not title:
            return None
        names = []
        for person in (item.get("author") or [])[:12]:
            if not isinstance(person, dict):
                continue
            name = _clean(" ".join([person.get("given") or "", person.get("family") or ""]), 100)
            if name:
                names.append(name)
        container = item.get("container-title")
        venue = _clean(container[0], 180) if isinstance(container, list) and container else None
        licence = None
        for entry in (item.get("license") or []):
            if isinstance(entry, dict) and isinstance(entry.get("URL"), str) \
                    and entry["URL"].startswith("http"):
                licence = entry["URL"][:300]
                break
        return {
            "id": doi, "doi": doi, "title": title, "authors": names[:8], "venue": venue,
            "publication_date": _date_parts(item),
            "type": _clean(item.get("type"), 60) or None,
            "url": _doi_url(doi), "doi_url": _doi_url(doi),
            "registry": "Crossref",
            "registry_url": "https://api.crossref.org/works/" + quote(doi, safe="/"),
            "retrieved_at": retrieved_at,
            "provenance": "Member-deposited Crossref metadata. Neither peer-review status nor article claims are independently verified.",
            "metadata_only": True,
            # Crossref works metadata carries no retraction signal; a record
            # is never presented as retracted on Crossref evidence alone.
            "retraction_flag": False,
            "licence": licence,
            "access": "open" if licence else "unknown",
        }

    def fetch_by_id(self, record_id: str) -> dict | None:
        doi = normalise_doi(record_id)
        url = "https://api.crossref.org/works/" + quote(doi, safe="/")
        data = fetch_json(url, self.host, timeout_s=self.timeout_s)
        record = self.convert(data.get("message"), _now())
        if not record or record["doi"] != doi:
            return None
        return record


class OpenAlexProvider:
    """OpenAlex-indexed work metadata, including its retraction flag."""

    name = "openalex"
    rate_limit_s = 0.6
    timeout_s = 10.0
    host = "api.openalex.org"

    def search(self, query: str, limit: int) -> list[dict]:
        url = "https://api.openalex.org/works?" + urlencode({
            "search": query.strip(), "per_page": limit,
            "select": "id,doi,title,authorships,publication_date,primary_location,"
                      "type,is_retracted,open_access",
        })
        data = fetch_json(url, self.host, timeout_s=self.timeout_s)
        records = data.get("results", [])
        if not isinstance(records, list):
            raise HTTPException(502, "Scholarly search returned an unexpected result list.")
        when = _now()
        return [r for r in (self.convert(item, when) for item in records[:limit]) if r]

    def convert(self, item: dict, retrieved_at: str) -> dict | None:
        if not isinstance(item, dict):
            return None
        try:
            doi = normalise_doi(item.get("doi") or "")
        except HTTPException:
            return None
        title = _clean(item.get("title"), 400)
        if not title:
            return None
        names = []
        for authorship in (item.get("authorships") or [])[:10]:
            if isinstance(authorship, dict):
                author = authorship.get("author") or {}
                if isinstance(author, dict) and author.get("display_name"):
                    names.append(_clean(author["display_name"], 100))
        location = item.get("primary_location") or {}
        journal = location.get("source") if isinstance(location, dict) else None
        venue = _clean(journal.get("display_name"), 180) if isinstance(journal, dict) else None
        date = item.get("publication_date")
        date = date if isinstance(date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else None
        registry_id = item.get("id") or ""
        if not isinstance(registry_id, str) or not re.fullmatch(r"https://openalex\.org/W[0-9]+", registry_id):
            registry_id = None
        open_access = item.get("open_access") or {}
        is_oa = open_access.get("is_oa") if isinstance(open_access, dict) else None
        licence = location.get("license") if isinstance(location, dict) else None
        licence = licence if isinstance(licence, str) and licence.startswith("http") else None
        return {
            "id": doi, "doi": doi, "title": title, "authors": names[:8], "venue": venue,
            "publication_date": date, "type": _clean(item.get("type"), 60) or None,
            "url": _doi_url(doi), "doi_url": _doi_url(doi),
            "registry": "OpenAlex", "registry_url": registry_id,
            "retrieved_at": retrieved_at,
            "provenance": "OpenAlex-indexed work metadata. Search ranking, review status and study claims are not verified.",
            "metadata_only": True,
            "retraction_flag": item.get("is_retracted") is True,
            "licence": licence,
            "access": "open" if is_oa is True else "closed" if is_oa is False else "unknown",
        }

    def fetch_by_id(self, record_id: str) -> dict | None:
        doi = normalise_doi(record_id)
        # OpenAlex serves a single work at /works/doi:<doi> (slash kept, as
        # in the API's own examples); the response is the work, not a list.
        url = "https://api.openalex.org/works/doi:" + quote(doi, safe="/")
        data = fetch_json(url, self.host, timeout_s=self.timeout_s)
        record = self.convert(data, _now())
        if not record or record["doi"] != doi:
            return None
        return record


CROSSREF = CrossrefProvider()
OPENALEX = OpenAlexProvider()

PROVIDERS: dict[str, Provider] = {}


def register_provider(provider: Provider) -> None:
    """Add a provider to the registry (keyed by its ``name``)."""
    if not provider.name or not isinstance(provider.name, str):
        raise ValueError("A provider needs a non-empty string name.")
    PROVIDERS[provider.name] = provider


def get_provider(name: str) -> Provider:
    try:
        return PROVIDERS[name]
    except KeyError:
        raise HTTPException(422, "Unknown scholarly provider.") from None


# The Wikipedia and arXiv adapters live in their own modules so each API's
# etiquette, identity scheme and parsing stays with the host it talks to.
# They are registered here to keep PROVIDERS the single source of truth.
# (They import only the leaf helper module, so this cannot cycle.)
from automoto.research_arxiv import ArxivProvider  # noqa: E402
from automoto.research_wikipedia import WikipediaProvider  # noqa: E402

register_provider(CROSSREF)
register_provider(OPENALEX)
register_provider(WikipediaProvider())
register_provider(ArxivProvider())

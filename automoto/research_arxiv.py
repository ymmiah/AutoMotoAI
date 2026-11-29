"""Research Studio — arXiv adapter (arXiv API, Atom metadata only).

Records are version-pinned: the id is ``arXiv:<id>v<n>`` exactly as the API
returns it, so a saved record always names the exact version it came from.
Only metadata is fetched (title, authors, dates, DOI, journal reference,
licence link, abstract as ``extract``) — no PDF download, no full text.

arXiv papers are open access; the record's licence is the licence link the
record itself carries, when present. arXiv carries no retraction signal in
its API records, so ``retraction_flag`` is always False here — a record is
never presented as retracted on arXiv evidence alone.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

from defusedxml import ElementTree as SafeXML
from fastapi import HTTPException

from automoto.research_provider_http import _clean, _now, fetch_response

HOST = "export.arxiv.org"
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_NS = "{http://arxiv.org/schemas/atom}"
# New-style 2401.12345 and legacy hep-th/9901001, each with an optional v<n>.
ARXIV_ID = re.compile(
    r"^arXiv:([A-Za-z\-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(v\d+)?$")
BARE_ID = re.compile(
    r"^([A-Za-z\-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(v\d+)?$")
ABS_ID = re.compile(
    r"arxiv\.org/abs/([A-Za-z\-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5}(?:v\d+)?)")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}T.*")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _base(record_id: str) -> str:
    return re.sub(r"v\d+$", "", record_id)


class ArxivProvider:
    """arXiv via the export API (max 1 request per 3 seconds)."""

    name = "arxiv"
    rate_limit_s = 3.0
    timeout_s = 10.0
    host = HOST

    def _fetch_entries(self, url: str) -> list:
        result = fetch_response(url, HOST, timeout_s=self.timeout_s,
                                accept="application/atom+xml",
                                content_must_contain="xml")
        try:
            root = SafeXML.fromstring(result.body)
        except (SafeXML.ParseError, ValueError):
            # ValueError covers defusedxml's forbidden-entity/DTD errors:
            # an XML bomb must be a 502, never an unhandled 500.
            raise HTTPException(502, "arXiv metadata response was malformed.") from None
        if root.tag != ATOM + "feed":
            raise HTTPException(502, "arXiv metadata response was malformed.")
        return root.findall(ATOM + "entry")

    def search(self, query: str, limit: int) -> list[dict]:
        query = (query or "").strip()
        id_match = ARXIV_ID.fullmatch(query)
        if id_match:
            search_query = "id_list:" + id_match.group(1) + (id_match.group(2) or "")
        elif BARE_ID.fullmatch(query):
            search_query = "id_list:" + query
        else:
            safe = query.replace('"', " ")
            search_query = f'all:"{safe}"'
        params = {"search_query": search_query, "start": 0, "max_results": limit,
                  "sortBy": "relevance", "sortOrder": "descending"}
        url = f"https://{HOST}/api/query?" + urlencode(params)
        entries = self._fetch_entries(url)
        when = _now()
        return [r for r in (self.convert(entry, when) for entry in entries[:limit]) if r]

    def convert(self, entry, retrieved_at: str) -> dict | None:
        def text(tag: str, parent=None):
            element = (parent if parent is not None else entry).find(tag)
            return _clean(element.text, 400) if element is not None and element.text else None

        raw_id = text(ATOM + "id")
        match = ABS_ID.search(raw_id or "")
        if not match:
            return None
        arxiv_id = match.group(1)
        title = text(ATOM + "title")
        if not title:
            return None
        authors = []
        for author in entry.findall(ATOM + "author")[:12]:
            name = text(ATOM + "name", author)
            if name:
                authors.append(name)
        published = text(ATOM + "published")
        date = published[:10] if published and DATE.match(published) else None
        updated = text(ATOM + "updated")
        doi = None
        doi_element = entry.find(ARXIV_NS + "doi")
        if doi_element is not None and doi_element.text:
            candidate = doi_element.text.strip().lower()
            if candidate.startswith("10."):
                doi = candidate
        journal_ref = None
        journal_element = entry.find(ARXIV_NS + "journal_ref")
        if journal_element is not None and journal_element.text:
            journal_ref = _clean(journal_element.text, 180)
        category = None
        primary = entry.find(ARXIV_NS + "primary_category")
        if primary is not None:
            category = primary.get("term")
        licence = None
        for link in entry.findall(ATOM + "link"):
            if link.get("rel") == "license" and (link.get("href") or "").startswith("http"):
                licence = link.get("href")[:300]
                break
        summary_element = entry.find(ATOM + "summary")
        summary = _clean(summary_element.text, 900) \
            if summary_element is not None and summary_element.text else None
        version = re.search(r"v(\d+)$", arxiv_id)
        abs_url = "https://arxiv.org/abs/" + arxiv_id
        return {
            "id": "arXiv:" + arxiv_id, "title": title, "authors": authors[:8],
            "venue": journal_ref or (f"arXiv:{category}" if category else "arXiv"),
            "publication_date": date, "type": "preprint",
            "url": abs_url, "doi": doi, "registry": "arXiv",
            "registry_url": abs_url, "retrieved_at": retrieved_at,
            "provenance": "arXiv API metadata (version-pinned). Preprint, not "
                          "peer-reviewed publication; check the journal reference "
                          "and the current version before citing.",
            "retraction_flag": False, "licence": licence, "access": "open",
            "extract": summary,
            "version": int(version.group(1)) if version else 1,
            "updated": updated[:10] if updated and DATE.match(updated) else None,
        }

    def fetch_by_id(self, record_id: str) -> dict | None:
        match = ARXIV_ID.fullmatch((record_id or "").strip())
        if not match:
            raise HTTPException(
                422, "arXiv record id must look like arXiv:2401.12345 "
                     "(optionally with a version, e.g. v2).")
        bare = match.group(1) + (match.group(2) or "")
        params = {"search_query": "id_list:" + bare, "start": 0, "max_results": 1}
        entries = self._fetch_entries(f"https://{HOST}/api/query?" + urlencode(params))
        if not entries:
            return None
        record = self.convert(entries[0], _now())
        if not record:
            return None
        # The base id must match, and a requested version must be the one
        # returned — an unversioned request accepts whatever is current.
        if _base(record["id"]) != _base("arXiv:" + bare):
            return None
        if match.group(2) and record.get("version") != int(match.group(2)[1:]):
            return None
        return record

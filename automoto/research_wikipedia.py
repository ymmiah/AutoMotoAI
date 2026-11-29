"""Research Studio — Wikipedia adapter (MediaWiki API, metadata + intro extract).

English Wikipedia only in V1. Records are revision-pinned: the id is
``wiki:en:<title>@<revid>``, so a saved record always names the exact
revision it came from. Only the article introduction (plaintext extract) is
returned — no full-article fetch, no edit, no login.

Text on Wikipedia is CC BY-SA 4.0; the record carries that licence and its
provenance says so. Facts still need the article's own cited sources: a
Wikipedia listing is a reference entry, not verified scholarly evidence.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

from fastapi import HTTPException

from automoto.research_provider_http import _clean, _now, fetch_json

LANG = "en"
HOST = "en.wikipedia.org"
LICENCE = "CC BY-SA 4.0"
WIKI_ID = re.compile(r"^wiki:([a-z]{2,3}(?:-[a-z]+)?):(.+)@([0-9]+)$")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _normalise_title(title: str) -> str:
    # MediaWiki titles use spaces; URLs use underscores; the first letter is
    # case-insensitive. Compare on that basis, never on raw strings.
    return title.replace("_", " ").strip().casefold()


class WikipediaProvider:
    """English Wikipedia via the MediaWiki API (max 1 request per second)."""

    name = "wikipedia"
    rate_limit_s = 1.0
    timeout_s = 10.0
    host = HOST

    def search(self, query: str, limit: int) -> list[dict]:
        params = {
            "action": "query", "generator": "search", "gsrsearch": query.strip(),
            "gsrlimit": limit, "prop": "extracts|info|revisions",
            "exintro": 1, "explaintext": 1, "rvprop": "ids|timestamp",
            "inprop": "url", "format": "json", "formatversion": 2,
        }
        url = f"https://{HOST}/w/api.php?" + urlencode(params)
        data = fetch_json(url, HOST, timeout_s=self.timeout_s)
        query_block = data.get("query")
        pages = query_block.get("pages") if isinstance(query_block, dict) else []
        if not isinstance(pages, list):
            return []
        when = _now()
        return [r for r in (self.convert(page, when) for page in pages[:limit]) if r]

    def convert(self, page: dict, retrieved_at: str) -> dict | None:
        if not isinstance(page, dict):
            return None
        title = _clean(page.get("title"), 200)
        revisions = page.get("revisions")
        revision = revisions[0] if isinstance(revisions, list) and revisions else None
        if not title or not isinstance(revision, dict):
            return None
        revid = revision.get("revid")
        timestamp = revision.get("timestamp")
        if not isinstance(revid, int) or not isinstance(timestamp, str) \
                or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T.*", timestamp):
            return None
        url = page.get("canonicalurl")
        if not isinstance(url, str) or not url.startswith("https://en.wikipedia.org/wiki/"):
            from urllib.parse import quote

            url = "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))
        extract = _clean(page.get("extract"), 900) or None
        return {
            "id": f"wiki:en:{title}@{revid}",
            "title": title, "authors": [], "venue": "Wikipedia",
            "publication_date": timestamp[:10], "type": "encyclopedia-article",
            "url": url, "doi": None, "registry": "Wikipedia",
            "registry_url": url, "retrieved_at": retrieved_at,
            "provenance": "English Wikipedia article introduction, revision-pinned. "
                          "Text is CC BY-SA 4.0; facts still need the article's own cited sources.",
            "retraction_flag": False, "licence": LICENCE, "access": "open",
            "extract": extract,
        }

    def fetch_by_id(self, record_id: str) -> dict | None:
        match = WIKI_ID.fullmatch((record_id or "").strip())
        if not match:
            raise HTTPException(
                422, "Wikipedia record id must look like wiki:en:<title>@<revid>.")
        lang, title, revid = match.group(1), match.group(2), match.group(3)
        if lang != LANG:
            raise HTTPException(422, "Only English Wikipedia (wiki:en:...) is supported.")
        if CONTROL.search(title) or not (1 <= len(title) <= 200):
            raise HTTPException(422, "Wikipedia record id has an invalid title.")
        params = {
            "action": "query", "prop": "extracts|info|revisions", "revids": revid,
            "rvprop": "ids|timestamp", "inprop": "url",
            "exintro": 1, "explaintext": 1, "format": "json", "formatversion": 2,
        }
        data = fetch_json(f"https://{HOST}/w/api.php?" + urlencode(params),
                          HOST, timeout_s=self.timeout_s)
        query_block = data.get("query")
        pages = query_block.get("pages") if isinstance(query_block, dict) else []
        if not isinstance(pages, list) or not pages:
            return None
        page = pages[0]
        if not isinstance(page, dict) or page.get("missing"):
            return None
        record = self.convert(page, _now())
        if not record:
            return None
        # The revision and the title must both be the ones requested: a
        # revision id alone does not prove which article it belongs to.
        if record["id"].rsplit("@", 1)[1] != revid:
            return None
        if _normalise_title(record["title"]) != _normalise_title(title):
            return None
        return record

"""Research Studio V3 — provider registry, Wikipedia and arXiv adapters.

All external calls are mocked at the netguard boundary: no real network.
"""
from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

from automoto import netguard
from automoto.research_arxiv import ArxivProvider
from automoto.research_providers import (
    PROVIDERS,
    CrossrefProvider,
    OpenAlexProvider,
    fetch_json,
    get_provider,
    normalise_doi,
    register_provider,
)
from automoto.research_wikipedia import WikipediaProvider

DOI = "10.5555/research-security.2026"

CROSSREF_ITEM = {
    "DOI": DOI,
    "title": ["Evidence and resilience in secure release automation"],
    "author": [{"given": "Amina", "family": "Test"}],
    "container-title": ["Journal of Test Engineering"],
    "published": {"date-parts": [[2026, 11]]},
    "type": "journal-article",
    "license": [{"URL": "https://creativecommons.org/licenses/by/4.0/"}],
}
OPENALEX_ITEM = {
    "id": "https://openalex.org/W12345678",
    "doi": "https://doi.org/" + DOI,
    "title": "Evidence and resilience in secure release automation",
    "authorships": [{"author": {"display_name": "Amina Test"}}],
    "publication_date": "2026-11-01",
    "primary_location": {
        "source": {"display_name": "Journal of Test Engineering"},
        "license": "https://creativecommons.org/licenses/by/4.0/",
    },
    "type": "article",
    "is_retracted": False,
    "open_access": {"is_oa": True, "oa_url": "https://doi.org/" + DOI},
}
WIKI_SEARCH = {
    "batchcomplete": True,
    "query": {"pages": [
        {"pageid": 123, "ns": 0, "title": "Secure software release",
         "canonicalurl": "https://en.wikipedia.org/wiki/Secure_software_release",
         "extract": "Secure software release is the practice of shipping software with evidence.",
         "revisions": [{"revid": 123456789, "timestamp": "2026-10-15T12:00:00Z"}]},
        {"pageid": 124, "ns": 0, "title": "Release automation",
         "canonicalurl": "https://en.wikipedia.org/wiki/Release_automation",
         "extract": "Release automation covers the tooling.",
         "revisions": [{"revid": 987654321, "timestamp": "2026-09-01T08:30:00Z"}]},
    ]},
}
WIKI_SINGLE = {
    "batchcomplete": True,
    "query": {"pages": [WIKI_SEARCH["query"]["pages"][0]]},
}
ARXIV_FEED = """<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry>
<id>http://arxiv.org/abs/2401.12345v2</id>
<updated>2024-02-01T00:00:00Z</updated>
<published>2024-01-15T00:00:00Z</published>
<title>Evidence and resilience in secure release automation</title>
<summary>We study how release evidence changes review priorities across a
tested software system.</summary>
<author><name>Amina Test</name></author>
<author><name>Sam Researcher</name></author>
<arxiv:doi>10.5555/research-security.2026</arxiv:doi>
<arxiv:comment>12 pages</arxiv:comment>
<arxiv:journal_ref>Journal of Test Engineering</arxiv:journal_ref>
<arxiv:primary_category term="cs.SE" scheme="http://arxiv.org/schemas/atom"/>
<link href="http://arxiv.org/abs/2401.12345v2" rel="alternate" type="text/html"/>
<link title="pdf" href="http://arxiv.org/pdf/2401.12345v2" rel="related" type="application/pdf"/>
<link href="http://arxiv.org/licenses/nonexclusive-distrib/1.0/" rel="license"
      title="arXiv non-exclusive license"/>
</entry>
</feed>"""
ARXIV_EMPTY = ('<feed xmlns="http://www.w3.org/2005/Atom"'
               ' xmlns:arxiv="http://arxiv.org/schemas/atom"></feed>')


def test_registry_has_four_providers_with_contract_attributes():
    assert set(PROVIDERS) == {"crossref", "openalex", "wikipedia", "arxiv"}
    for name, provider in PROVIDERS.items():
        assert provider.name == name
        assert provider.rate_limit_s > 0
        assert provider.timeout_s > 0
        assert callable(provider.search)
        assert callable(provider.fetch_by_id)
    assert PROVIDERS["wikipedia"].rate_limit_s == 1.0
    assert PROVIDERS["arxiv"].rate_limit_s == 3.0
    assert PROVIDERS["crossref"].rate_limit_s == 0.6
    assert PROVIDERS["openalex"].rate_limit_s == 0.6


def test_register_provider_adds_and_get_provider_rejects_unknown():
    class Dummy:
        name = "dummy"
        rate_limit_s = 1.0
        timeout_s = 5.0

        def search(self, query, limit):
            return []

        def fetch_by_id(self, record_id):
            return None

    register_provider(Dummy())
    assert PROVIDERS["dummy"].name == "dummy"
    try:
        assert get_provider("dummy").name == "dummy"
        with pytest.raises(HTTPException) as exc:
            get_provider("no-such-provider")
        assert exc.value.status_code == 422
    finally:
        PROVIDERS.pop("dummy", None)


def test_crossref_convert_adds_contract_fields_and_licence():
    record = CrossrefProvider().convert(CROSSREF_ITEM, "2026-11-29T00:00:00+00:00")
    assert record["id"] == DOI
    assert record["doi"] == DOI
    assert record["url"] == "https://doi.org/" + DOI
    assert record["retraction_flag"] is False
    assert record["licence"] == "https://creativecommons.org/licenses/by/4.0/"
    assert record["access"] == "open"
    assert record["metadata_only"] is True
    unlicensed = {k: v for k, v in CROSSREF_ITEM.items() if k != "license"}
    plain = CrossrefProvider().convert(unlicensed, "2026-11-29T00:00:00+00:00")
    assert plain["licence"] is None
    assert plain["access"] == "unknown"


def test_openalex_convert_licence_access_and_retraction():
    record = OpenAlexProvider().convert(OPENALEX_ITEM, "2026-11-29T00:00:00+00:00")
    assert record["id"] == DOI
    assert record["registry_url"] == "https://openalex.org/W12345678"
    assert record["licence"] == "https://creativecommons.org/licenses/by/4.0/"
    assert record["access"] == "open"
    assert record["retraction_flag"] is False
    closed = dict(OPENALEX_ITEM)
    closed["open_access"] = {"is_oa": False}
    assert OpenAlexProvider().convert(closed, "2026-11-29T00:00:00+00:00")["access"] == "closed"
    retracted = dict(OPENALEX_ITEM, is_retracted=True)
    assert OpenAlexProvider().convert(retracted, "2026-11-29T00:00:00+00:00")["retraction_flag"] is True


def test_normalise_doi_accepts_forms_and_rejects_junk():
    assert normalise_doi("https://doi.org/10.5555/RESEARCH-SECURITY.2026") == DOI
    assert normalise_doi("doi:10.5555/research-security.2026") == DOI
    for bad in ("10.5555/", "wrong-value", "https://doi.org/../admin", "10.5555/x?redirect=1"):
        with pytest.raises(HTTPException) as exc:
            normalise_doi(bad)
        assert exc.value.status_code == 422


def test_fetch_json_rejects_unapproved_host_and_maps_failures(monkeypatch):
    def fake(url, **opts):
        return netguard.Response(url, 200, "application/json", b'{"ok": true}')

    monkeypatch.setattr(netguard, "request", fake)
    assert fetch_json("https://api.crossref.org/works", "api.crossref.org") == {"ok": True}
    with pytest.raises(HTTPException) as exc:
        fetch_json("https://evil.example.org/works", "api.crossref.org")
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        fetch_json("http://api.crossref.org/works", "api.crossref.org")
    assert exc.value.status_code == 422

    def not_found(url, **opts):
        return netguard.Response(url, 404, "application/json", b'{"error": "gone"}')

    monkeypatch.setattr(netguard, "request", not_found)
    with pytest.raises(HTTPException) as exc:
        fetch_json("https://api.crossref.org/works/10.1/x", "api.crossref.org")
    assert exc.value.status_code == 404

    def broken(url, **opts):
        return netguard.Response(url, 200, "application/json", b"<html>not JSON</html>")

    monkeypatch.setattr(netguard, "request", broken)
    with pytest.raises(HTTPException) as exc:
        fetch_json("https://api.crossref.org/works", "api.crossref.org")
    assert exc.value.status_code == 502

    def html(url, **opts):
        return netguard.Response(url, 200, "text/html", b"<html/>")

    monkeypatch.setattr(netguard, "request", html)
    with pytest.raises(HTTPException) as exc:
        fetch_json("https://api.crossref.org/works", "api.crossref.org")
    assert exc.value.status_code == 502


def _wiki_fake(monkeypatch, payload=None, single=None):
    def fake(url, **opts):
        assert opts["max_redirects"] == 0
        assert "en.wikipedia.org" in url
        body = single if single is not None and "revids=" in url else payload
        return netguard.Response(url, 200, "application/json", json.dumps(body).encode())

    monkeypatch.setattr(netguard, "request", fake)


def test_wikipedia_search_returns_revision_pinned_records(monkeypatch):
    _wiki_fake(monkeypatch, payload=WIKI_SEARCH)
    results = WikipediaProvider().search("secure software release", 5)
    assert len(results) == 2
    record = results[0]
    assert record["id"] == "wiki:en:Secure software release@123456789"
    assert record["doi"] is None
    assert record["registry"] == "Wikipedia"
    assert record["venue"] == "Wikipedia"
    assert record["publication_date"] == "2026-10-15"
    assert record["licence"] == "CC BY-SA 4.0"
    assert record["access"] == "open"
    assert record["retraction_flag"] is False
    assert "shipping software with evidence" in record["extract"]
    assert record["url"] == "https://en.wikipedia.org/wiki/Secure_software_release"


def test_wikipedia_search_empty_results(monkeypatch):
    _wiki_fake(monkeypatch, payload={"batchcomplete": True})
    assert WikipediaProvider().search("nothing matches this", 5) == []


def test_wikipedia_fetch_by_id_validates_revision_and_title(monkeypatch):
    _wiki_fake(monkeypatch, payload=WIKI_SEARCH, single=WIKI_SINGLE)
    provider = WikipediaProvider()
    record = provider.fetch_by_id("wiki:en:Secure software release@123456789")
    assert record is not None
    assert record["id"] == "wiki:en:Secure software release@123456789"
    for bad in ("wiki:en:NoRevisionHere", "wiki:fr:Titre@123", "not-a-wiki-id",
                "wiki:en:Secure software release@notanumber"):
        with pytest.raises(HTTPException) as exc:
            provider.fetch_by_id(bad)
        assert exc.value.status_code == 422
    # A revision belonging to another article must not be accepted as this one.
    assert provider.fetch_by_id("wiki:en:Release automation@123456789") is None


def _arxiv_fake(monkeypatch):
    def fake(url, **opts):
        assert opts["max_redirects"] == 0
        assert "export.arxiv.org" in url
        feed = ARXIV_EMPTY if "9999.99999" in url else ARXIV_FEED
        return netguard.Response(url, 200, "application/atom+xml; charset=utf-8",
                                 feed.encode())

    monkeypatch.setattr(netguard, "request", fake)
    return fake


def test_arxiv_search_returns_version_pinned_records(monkeypatch):
    _arxiv_fake(monkeypatch)
    results = ArxivProvider().search("secure release automation", 5)
    assert len(results) == 1
    record = results[0]
    assert record["id"] == "arXiv:2401.12345v2"
    assert record["version"] == 2
    assert record["doi"] == DOI
    assert record["registry"] == "arXiv"
    assert record["type"] == "preprint"
    assert record["venue"] == "Journal of Test Engineering"
    assert record["publication_date"] == "2024-01-15"
    assert record["authors"] == ["Amina Test", "Sam Researcher"]
    assert record["licence"] == "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"
    assert record["access"] == "open"
    assert record["retraction_flag"] is False
    assert "release evidence" in record["extract"]
    assert record["url"] == "https://arxiv.org/abs/2401.12345v2"


def test_arxiv_search_by_id_uses_id_list(monkeypatch):
    calls = []

    def fake(url, **opts):
        calls.append(url)
        return netguard.Response(url, 200, "application/atom+xml", ARXIV_FEED.encode())

    monkeypatch.setattr(netguard, "request", fake)
    assert len(ArxivProvider().search("arXiv:2401.12345", 5)) == 1
    assert "id_list" in calls[0]
    assert len(ArxivProvider().search("2401.12345v2", 5)) == 1
    assert "id_list" in calls[1]


def test_arxiv_search_empty_feed_and_malformed_xml(monkeypatch):
    def empty(url, **opts):
        return netguard.Response(url, 200, "application/atom+xml", ARXIV_EMPTY.encode())

    monkeypatch.setattr(netguard, "request", empty)
    assert ArxivProvider().search("nothing matches this", 5) == []

    def broken(url, **opts):
        return netguard.Response(url, 200, "application/atom+xml", b"<feed><entry>")

    monkeypatch.setattr(netguard, "request", broken)
    with pytest.raises(HTTPException) as exc:
        ArxivProvider().search("secure release", 5)
    assert exc.value.status_code == 502

    def bomb(url, **opts):
        payload = (b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lollollol">]>'
                   b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>')
        return netguard.Response(url, 200, "application/atom+xml", payload)

    monkeypatch.setattr(netguard, "request", bomb)
    with pytest.raises(HTTPException) as exc:
        ArxivProvider().search("secure release", 5)
    assert exc.value.status_code == 502


def test_arxiv_fetch_by_id_validates_id_and_version(monkeypatch):
    _arxiv_fake(monkeypatch)
    provider = ArxivProvider()
    record = provider.fetch_by_id("arXiv:2401.12345v2")
    assert record is not None
    assert record["id"] == "arXiv:2401.12345v2"
    # Unversioned request accepts the current version.
    assert provider.fetch_by_id("arXiv:2401.12345")["id"] == "arXiv:2401.12345v2"
    # A different version must not be accepted as the requested one.
    assert provider.fetch_by_id("arXiv:2401.12345v1") is None
    # Unknown id: empty feed means not found.
    assert provider.fetch_by_id("arXiv:9999.99999") is None
    for bad in ("arXiv:not-an-id", "2401.12345", "http://arxiv.org/abs/2401.12345"):
        with pytest.raises(HTTPException) as exc:
            provider.fetch_by_id(bad)
        assert exc.value.status_code == 422

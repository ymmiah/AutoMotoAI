"""Research Studio V2 — explicit, rate-limited scholarly registry and webpage discovery.

Crossref and OpenAlex provide *deposited bibliographic metadata*, not verified
research outcomes. No model, speculative citation, arbitrary crawler, page
execution or automatic source import. Public requests use AutoMoto's existing
DNS-pinned SSRF guard and obey local offline configuration.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlsplit
from urllib.robotparser import RobotFileParser

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from automoto import config, document_workspace, netguard, research_providers, settings
from automoto.research_providers import PROVIDERS, fetch_response, normalise_doi
from automoto.tools import html_to_text, _title
from automoto.visual_studio import _auth

router = APIRouter(prefix="/api/research/studio/discovery", tags=["research-discovery"])
# DOI validation and the Crossref/OpenAlex converters live in the provider
# registry now; these names stay so existing callers (publishing, tools,
# tests) keep working unchanged.
DOI = research_providers.DOI
_normalise_doi = normalise_doi
_clean = research_providers._clean


def _crossref(item: dict, retrieved_at: str) -> dict | None:
    return research_providers.CROSSREF.convert(item, retrieved_at)


def _openalex(item: dict, retrieved_at: str) -> dict | None:
    return research_providers.OPENALEX.convert(item, retrieved_at)
FILE = re.compile(r"^source-[0-9a-f]{24}\.source\.json$")
PAGE = re.compile(r"^web-[0-9a-f]{24}\.web\.json$")
DOC = re.compile(r"^web-source-[0-9a-f]{24}\.txt$")
MAX_SAVED = 200
MAX_METADATA_BYTES = 16_000
MAX_PAGE_TEXT = 9_000
MAX_PAGE_BODY = 250_000
_RATE_LOCK = threading.Lock()
_LAST_REQUEST = 0.0
_MIN_INTERVAL = 0.6
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(..., min_length=3, max_length=180)
    # The provider must be a key of the registry (research_providers.PROVIDERS);
    # the registry — not this model — is the source of truth for what exists.
    provider: str = "crossref"
    limit: int = Field(8, ge=1, le=10)

    @model_validator(mode="after")
    def validated_query(self):
        if self.provider not in PROVIDERS:
            raise ValueError("Unknown scholarly provider.")
        if CONTROL.search(self.query) or len(self.query.strip()) < 3:
            raise ValueError("Search terms must be printable, with at least three meaningful characters.")
        return self


class DoiIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doi: str = Field(..., min_length=7, max_length=260)


class SaveDoi(DoiIn):
    confirm_metadata_only: Literal[True]


class SaveSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(..., min_length=3, max_length=300)
    provider: str = "crossref"
    confirm_metadata_only: Literal[True]

    @model_validator(mode="after")
    def validated_source(self):
        if self.provider not in PROVIDERS:
            raise ValueError("Unknown scholarly provider.")
        if CONTROL.search(self.id) or not self.id.strip():
            raise ValueError("A provider record id is required.")
        return self


class CapturePage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(..., min_length=12, max_length=900)
    confirm_public_capture: Literal[True]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _online() -> None:
    configured = (config.env("AUTOMOTO_OFFLINE", "") or "").lower()
    if configured in ("1", "yes", "true", "on") or settings.get("offline"):
        raise HTTPException(403, "Research discovery requires Internet access; offline mode is enabled.")


def _rate(min_interval: float = _MIN_INTERVAL) -> None:
    global _LAST_REQUEST
    # Do not accumulate unbounded pending jobs or retry a provider automatically.
    # The caller passes the provider's own interval (MediaWiki 1 s, arXiv 3 s);
    # the default keeps the previous 0.6 s floor for the registry providers.
    with _RATE_LOCK:
        current = time.monotonic()
        if current - _LAST_REQUEST < min_interval:
            raise HTTPException(429, "Scholarly lookup is rate-limited. Retry shortly.")
        _LAST_REQUEST = current


def _get(url: str, *, host: str, cap: int = 350_000) -> netguard.Response:
    _online()
    _rate()
    return fetch_response(url, host, cap=cap)


def _json(url: str, host: str) -> dict:
    result = _get(url, host=host)
    try:
        data = json.loads(result.body)
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (UnicodeError, ValueError, TypeError):
        raise HTTPException(502, "Scholarly metadata response was malformed.") from None


def _folder(kind: str, create: bool = False) -> Path:
    root = document_workspace._root()
    parent = root / "artifacts"
    research = parent / "research"
    directory = research / kind
    if kind not in ("sources", "pages"):
        raise HTTPException(422, "Unsupported private research archive.")
    if any(p.is_symlink() for p in (parent, research, directory)):
        raise HTTPException(403, "Research archive cannot use symlinks.")
    if create:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory.exists() and (not directory.is_dir() or
                               not directory.resolve().is_relative_to(root)):
        raise HTTPException(403, "Research archive is not private.")
    return directory


def _saved_metadata() -> list[tuple[Path, dict]]:
    folder = _folder("sources")
    if not folder.is_dir():
        return []
    output = []
    for path in sorted(folder.iterdir()):
        if not FILE.fullmatch(path.name) or not path.is_file() or path.is_symlink():
            continue
        if path.stat().st_size > MAX_METADATA_BYTES:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema") == "research-source-v2" and isinstance(data.get("metadata"), dict):
                output.append((path, data))
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
            continue
        if len(output) >= MAX_SAVED:
            break
    return output


@router.post("/search")
def search(body: SearchIn, request: Request):
    _auth(request)
    _online()
    when = _now()
    provider = PROVIDERS[body.provider]
    # One shared rate gate, with the provider's own interval: Crossref/OpenAlex
    # 0.6 s, MediaWiki 1 s, arXiv 3 s.
    _rate(provider.rate_limit_s)
    results = provider.search(body.query.strip(), body.limit)
    seen, deduped = set(), []
    for record in results:
        key = record.get("id")
        if key and key not in seen:
            seen.add(key)
            deduped.append(record)
    return {
        "provider": body.provider, "query": body.query.strip(), "results": deduped,
        "retrieved_at": when, "source_type": "bibliographic_metadata_only",
        "not_verified_claims": True, "external_request": True, "paid_api_required": False,
        "warning": "A DOI and registry listing do not establish peer review, reliable findings or full-text access. Verify the original publication.",
    }


@router.post("/verify-doi")
def verify_doi(body: DoiIn, request: Request):
    _auth(request)
    doi = _normalise_doi(body.doi)
    url = "https://api.crossref.org/works/" + quote(doi, safe="/")
    response = _json(url, "api.crossref.org")
    metadata = _crossref(response.get("message"), _now())
    if not metadata or metadata["doi"] != doi:
        raise HTTPException(422, "DOI metadata did not match the requested identifier.")
    return {"verified_in": "Crossref", "metadata": metadata, "registry_record_found": True,
            "research_claims_verified": False, "full_text_downloaded": False}


@router.get("/saved")
def saved_sources(request: Request):
    _auth(request)
    return {
        "sources": [
            {"path": p.relative_to(document_workspace._root()).as_posix(), **data["metadata"]}
            for p, data in _saved_metadata()
        ], "metadata_only": True,
    }


@router.get("/saved-entry")
def saved_entry(path: str, request: Request):
    _auth(request)
    prefix = "artifacts/research/sources/"
    if not isinstance(path, str) or not path.startswith(prefix) or not FILE.fullmatch(path[len(prefix):]):
        raise HTTPException(403, "Invalid private scholarly record path.")
    file = _folder("sources") / path[len(prefix):]
    if file.is_symlink() or not file.is_file():
        raise HTTPException(404, "Private scholarly record not found.")
    if file.stat().st_size > MAX_METADATA_BYTES:
        raise HTTPException(413, "Stored scholarly record is too large.")
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        if data.get("schema") != "research-source-v2" or not isinstance(data.get("metadata"), dict):
            raise ValueError
    except (UnicodeError, OSError, ValueError, TypeError, AttributeError):
        raise HTTPException(422, "Scholarly record is malformed.") from None
    return {"path": path, "metadata": data["metadata"],
            "historical_snapshot": True, "claim_verification": False}


def _find_saved(meta: dict) -> tuple[Path, dict] | None:
    """Return the stored record matching ``meta`` by provider id, else by DOI."""
    for path, entry in _saved_metadata():
        stored = entry["metadata"]
        if meta.get("id") and stored.get("id") == meta["id"]:
            return path, entry
        if meta.get("doi") and stored.get("doi") == meta["doi"]:
            return path, entry
    return None


def _write_saved(meta: dict) -> tuple[Path, str]:
    """Store one provider record; returns (path, sha256 of the stored file)."""
    folder = _folder("sources", create=True)
    if len(_saved_metadata()) >= MAX_SAVED:
        raise HTTPException(413, "Scholarly source library has reached its 200-record limit.")
    data = {
        "schema": "research-source-v2", "saved_at": _now(), "metadata": meta,
        "licence": "Metadata only; original publication copyrights are not transferred.",
    }
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_METADATA_BYTES:
        raise HTTPException(413, "Scholarly metadata exceeds the safe storage limit.")
    target = folder / f"source-{secrets.token_hex(12)}.source.json"
    document_workspace._atomic_file(target, raw)
    return target, hashlib.sha256(raw).hexdigest()


@router.post("/save-doi")
def save_doi(body: SaveDoi, request: Request):
    _auth(request)
    verified = verify_doi(DoiIn(doi=body.doi), request)
    meta = verified["metadata"]
    found = _find_saved(meta)
    if found:
        path, entry = found
        return {"path": path.relative_to(document_workspace._root()).as_posix(),
                "already_saved": True, "metadata": entry["metadata"],
                "fresh_metadata": meta, "source_files_modified": False}
    target, digest = _write_saved(meta)
    return {"path": target.relative_to(document_workspace._root()).as_posix(),
            "already_saved": False, "metadata": meta,
            "sha256": digest, "source_files_modified": False,
            "citation_ready": False}


@router.post("/save-source")
def save_source(body: SaveSource, request: Request):
    """Save a non-DOI provider record (Wikipedia, arXiv, or any registry id).

    The record is never taken from the client: the server re-fetches it from
    the provider by id and stores exactly what the provider returned, with
    its retraction flag, licence and access as populated at save time.
    ``save-doi`` stays the DOI-only path.
    """
    _auth(request)
    _online()
    provider = PROVIDERS[body.provider]
    _rate(provider.rate_limit_s)
    record = provider.fetch_by_id(body.id.strip())
    if record is None:
        raise HTTPException(404, "No record with that identifier was found in this registry.")
    found = _find_saved(record)
    if found:
        path, entry = found
        return {"path": path.relative_to(document_workspace._root()).as_posix(),
                "already_saved": True, "metadata": entry["metadata"],
                "fresh_metadata": record, "source_files_modified": False}
    target, digest = _write_saved(record)
    return {"path": target.relative_to(document_workspace._root()).as_posix(),
            "already_saved": False, "metadata": record,
            "sha256": digest, "source_files_modified": False,
            "citation_ready": False}


def _safe_page_url(url: str) -> tuple[str, str]:
    if CONTROL.search(url):
        raise HTTPException(422, "Page URL contains unsupported control characters.")
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password \
            or parts.port not in (None, 443):
        raise HTTPException(422, "Use a public HTTPS webpage without credentials or custom ports.")
    if parts.fragment or len(parts.query) > 300 or len(url) > 900:
        raise HTTPException(422, "URL fragments or oversized queries are not permitted.")
    origin = "https://" + parts.hostname.lower()
    return url.strip(), origin


def _fetch_page(url: str) -> dict:
    _online()
    target, origin = _safe_page_url(url)
    host = urlsplit(target).hostname
    try:
        rules = netguard.request(origin + "/robots.txt", timeout=8, total_timeout=16,
                                 max_bytes=75_000, max_redirects=0)
    except (netguard.BlockedURL, OSError, TimeoutError, ValueError):
        raise HTTPException(503, "Could not check this site's robots.txt safely.") from None
    if rules.status == 200:
        robot = RobotFileParser()
        robot.parse(rules.text().splitlines()[:4000])
        if not robot.can_fetch("AutoMotoAI", target):
            raise HTTPException(403, "Website's robots.txt does not permit this page to be collected.")
        delay = robot.crawl_delay("AutoMotoAI") or robot.crawl_delay("*") or 0
        if delay and delay > 1:
            raise HTTPException(403, "This website requires a longer crawl delay; page capture is unavailable.")
    elif rules.status != 404:
        raise HTTPException(403, "Website robots policy could not be confirmed.")
    _rate()
    try:
        page = netguard.request(target, timeout=10, total_timeout=25,
                                max_bytes=MAX_PAGE_BODY, max_redirects=0,
                                headers={"Accept": "text/html,text/plain"})
    except (netguard.BlockedURL, OSError, TimeoutError, ValueError):
        raise HTTPException(503, "Public webpage could not be collected safely.") from None
    if page.status != 200 or urlsplit(page.url).hostname != host:
        raise HTTPException(422, "Webpage redirected, blocked or returned an unexpected response.")
    mime = page.content_type.lower().split(";", 1)[0]
    if mime not in ("text/html", "text/plain"):
        raise HTTPException(415, "Only public HTML and plain-text webpages are supported.")
    extracted = html_to_text(page.text()) if mime == "text/html" else page.text()
    partial = len(extracted) > MAX_PAGE_TEXT
    text = extracted[:MAX_PAGE_TEXT].strip()
    if len(text) < 40:
        raise HTTPException(422, "Webpage had insufficient accessible text for an evidence snapshot.")
    title = _title(page.text()) if mime == "text/html" else urlsplit(target).hostname
    return {
        "url": target, "title": _clean(title, 180), "retrieved_at": _now(),
        "text": text, "chars": len(text), "truncated": partial,
        "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "warning": "Captured webpage is untrusted extracted text, not independently verified scholarly evidence.",
    }


@router.post("/capture-page")
def capture_page(body: CapturePage, request: Request):
    _auth(request)
    item = _fetch_page(body.url)
    folder = _folder("pages", create=True)
    if len([p for p in folder.iterdir() if PAGE.fullmatch(p.name) and p.is_file()]) >= 100:
        raise HTTPException(413, "Public page snapshot limit reached (100).")
    doc_folder = document_workspace._folder()
    doc_folder.mkdir(parents=True, exist_ok=True)
    if doc_folder.is_symlink():
        raise HTTPException(403, "Document workspace cannot be a symlink.")
    token = secrets.token_hex(12)
    doc_path = doc_folder / f"web-source-{token}.txt"
    provenance_path = folder / f"web-{token}.web.json"
    source_text = (
        "UNVERIFIED PUBLIC WEBPAGE SNAPSHOT — RETRIEVED TEXT, NOT VERIFIED SCHOLARLY FACT\n"
        f"Page title: {item['title']}\nOriginal URL: {item['url']}\n"
        f"Retrieved UTC: {item['retrieved_at']}\n"
        f"Text SHA-256: {item['content_sha256']}\n\n"
        + item["text"]
    ).encode("utf-8")
    metadata = {
        "schema": "research-web-v2",
        "page": {key: value for key, value in item.items() if key != "text"},
        "document": doc_path.relative_to(document_workspace._root()).as_posix(),
        "document_sha256": hashlib.sha256(source_text).hexdigest(),
    }
    try:
        document_workspace._atomic_file(doc_path, source_text)
        document_workspace._atomic_file(
            provenance_path, json.dumps(metadata, ensure_ascii=False).encode("utf-8"))
    except Exception:
        # Do not leave an untracked imported source on partial write.
        doc_path.unlink(missing_ok=True)
        raise
    return {"document": metadata["document"], "sha256": metadata["document_sha256"],
            "provenance": provenance_path.relative_to(document_workspace._root()).as_posix(),
            "source_url": item["url"], "retrieved_at": item["retrieved_at"],
            "truncated": item["truncated"], "source_files_modified": False,
            "user_confirmed": True, "claim_verification": False,
            "warning": "Only public extracted webpage text was captured. Check licensing and read the original page before citing."}

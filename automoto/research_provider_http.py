"""Research Studio — shared HTTP and validation helpers for providers.

Leaf module: imported by the provider registry and by each adapter. It
imports nothing from the research package, so there is no import cycle.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

from fastapi import HTTPException

from automoto import netguard

USER_AGENT = netguard.UA  # "Mozilla/5.0 (compatible; AutoMotoAI/5.0; ...)"
DOI = re.compile(r"^10\.[0-9]{4,9}/[^\s<>\"#?]{1,220}$", re.I)
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value, size: int = 240) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:size]


def normalise_doi(raw: str) -> str:
    """Validate and canonicalise a DOI; 422 when it is not a DOI."""
    value = (raw or "").strip()
    if value.lower().startswith("https://doi.org/"):
        value = value[len("https://doi.org/"):]
    elif value.lower().startswith("doi:"):
        value = value[4:].strip()
    # DOI suffix is case-insensitive and may contain punctuation, but not
    # fragments, whitespace or URL query delimiters in this bounded version.
    value = value.strip().lower()
    if not DOI.fullmatch(value) or ".." in value or "%2f" in value:
        raise HTTPException(422, "Enter a valid DOI beginning 10.xxxx/...")
    return value


def fetch_response(url: str, host: str, *, timeout_s: float = 10.0,
                   total_timeout_s: float = 22.0, cap: int = 350_000,
                   accept: str = "application/json",
                   content_must_contain: str = "json") -> netguard.Response:
    """One approved HTTPS request through the SSRF guard.

    Mirrors the failure contract of the original discovery fetcher: unapproved
    host 422, blocked/failed transport 503, registry quota 429, missing record
    404, unexpected status or content 503/502. No redirects are followed.
    """
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname != host:
        raise HTTPException(422, "Unapproved scholarly registry host.")
    try:
        result = netguard.request(
            url, timeout=timeout_s, total_timeout=total_timeout_s, max_bytes=cap,
            max_redirects=0,
            headers={"Accept": accept, "User-Agent": USER_AGENT})
    except (netguard.BlockedURL, OSError, TimeoutError, ValueError):
        raise HTTPException(503, "Scholarly source lookup failed securely.") from None
    if result.status in (403, 429):
        raise HTTPException(429, "Scholarly registry quota or access limit was reached.")
    if result.status == 404:
        raise HTTPException(404, "The requested record was not found in this registry.")
    if result.status != 200 or urlsplit(result.url).hostname != host:
        raise HTTPException(503, "Scholarly registry did not return a valid response.")
    if content_must_contain not in result.content_type.lower():
        raise HTTPException(502, "Scholarly registry returned unexpected content.")
    return result


def fetch_json(url: str, host: str, *, timeout_s: float = 10.0,
               total_timeout_s: float = 22.0, cap: int = 350_000) -> dict:
    result = fetch_response(url, host, timeout_s=timeout_s,
                            total_timeout_s=total_timeout_s, cap=cap)
    try:
        data = json.loads(result.body)
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (UnicodeError, ValueError, TypeError):
        raise HTTPException(502, "Scholarly metadata response was malformed.") from None


def _date_parts(item: dict) -> str | None:
    for key in ("published", "issued", "published-print", "published-online"):
        date = item.get(key)
        if not isinstance(date, dict):
            continue
        parts = date.get("date-parts")
        if not isinstance(parts, list) or not parts or not isinstance(parts[0], list):
            continue
        p = parts[0]
        if not p or not isinstance(p[0], int) or not 1000 <= p[0] <= 2200:
            continue
        if len(p) > 1 and isinstance(p[1], int) and 1 <= p[1] <= 12:
            if len(p) > 2 and isinstance(p[2], int) and 1 <= p[2] <= 31:
                return f"{p[0]:04d}-{p[1]:02d}-{p[2]:02d}"
            return f"{p[0]:04d}-{p[1]:02d}"
        return str(p[0])
    return None


def _doi_url(doi: str) -> str:
    return "https://doi.org/" + quote(doi, safe="/")

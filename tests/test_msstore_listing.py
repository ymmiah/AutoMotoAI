"""Microsoft Store listing compliance tests (Policy 10.1.3 & Store identity)."""
from __future__ import annotations

import re
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LISTING_PATH = ROOT / "packaging" / "msstore" / "listing.md"
CERT_NOTES_PATH = ROOT / "packaging" / "msstore" / "certification-notes.md"

# Microsoft Store Policy 10.1.3 forbids third-party product titles in Search Terms.
_FORBIDDEN_SEARCH_TERMS = (
    "word",
    "excel",
    "powerpoint",
    "microsoft",
    "office",
    "photoshop",
    "claude",
    "copilot",
    "gemini",
    "ollama",
    "notion",
    "github",
    "google",
    "apple",
    "chat" + "gpt",
)


def _extract_search_terms(markdown: str) -> list[str]:
    match = re.search(
        r"^## Search terms[^\n]*\n+" + r"`{3}[^\n]*\n(.*?)\n`{3}",
        markdown,
        re.MULTILINE | re.DOTALL,
    )
    assert match, "Missing '## Search terms' fenced block in packaging/msstore/listing.md"
    return [line.strip() for line in match.group(1).splitlines() if line.strip()]


def test_msstore_search_terms_policy_10_1_3():
    text = LISTING_PATH.read_text(encoding="utf-8")
    terms = _extract_search_terms(text)

    assert 1 <= len(terms) <= 7, f"Store policy allows at most 7 search terms; got {len(terms)}"
    lowered = [t.lower() for t in terms]
    assert len(lowered) == len(set(lowered)), f"Duplicate search terms found: {terms}"

    for term in terms:
        assert len(term) <= 30, f"Search term exceeds 30-char Partner Center limit: {term!r}"
        for forbidden in _FORBIDDEN_SEARCH_TERMS:
            assert not re.search(rf"\b{re.escape(forbidden)}\b", term, re.IGNORECASE), (
                f"Policy 10.1.3 violation: third-party product title {forbidden!r} in search term {term!r}"
            )


def test_msstore_identity_and_store_id_unchanged():
    from mewlith import brand

    assert brand.STORE_ID == "9N9J7FLSSFG8"
    assert "9N9J7FLSSFG8" in brand.STORE_URL

    msix_path = ROOT / "packaging" / "msstore" / "msix.py"
    msix_ns = runpy.run_path(str(msix_path))
    assert msix_ns["APP_ID"] == "AutoMotoAI"
    assert "ymmiah.AutoMotoAI" in msix_path.read_text(encoding="utf-8")

    listing_text = LISTING_PATH.read_text(encoding="utf-8")
    assert "ymmiah.AutoMotoAI" in listing_text


def test_msstore_certification_notes_basics():
    notes = CERT_NOTES_PATH.read_text(encoding="utf-8")
    assert "https://ymmiah.github.io/AutoMotoAI/PRIVACY.html" in notes
    assert "never updates itself" in notes or "switched off" in notes
    assert "runFullTrust" in notes

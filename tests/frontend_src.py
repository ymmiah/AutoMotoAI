"""Concatenated GUI source for string-assertion tests (MEW-02).

app.js is a thin composition root; the feature code lives in flat
app-*.js modules beside it. Tests that assert a string exists (or does
not) in "the app" read the whole set through here.
"""
from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "mewlith" / "web" / "static"


def app_source() -> str:
    files = [STATIC / "app.js", *sorted(STATIC.glob("app-*.js"))]
    return "\n".join(f.read_text(encoding="utf-8") for f in files)

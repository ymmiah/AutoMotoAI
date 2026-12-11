"""The disclaimer users agree to on first launch (and see in the installers): one text file, one version.

The text lives in mewlith/disclaimer.md. Its first line carries "disclaimer-version: N". The app asks again
only when N changes; the accepted N and app version are stored in settings ("disclaimer_accepted").
"""
from __future__ import annotations

import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

PATH = Path(__file__).with_name("disclaimer.md")
_VERSION = re.compile(r"disclaimer-version:\s*(\d+)")


@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    raw = PATH.read_text(encoding="utf-8")
    m = _VERSION.search(raw.splitlines()[0] if raw else "")
    version = int(m.group(1)) if m else 0
    text = re.sub(r"<!--.*?-->\s*", "", raw, flags=re.S).strip() + "\n"
    return {"version": version, "text": text}


def plain_text() -> str:
    """The text without Markdown marks, one line per paragraph, for the installers' licence pages."""
    paras = []
    for block in load()["text"].split("\n\n"):
        lines = [re.sub(r"^#+\s*", "", ln).strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if lines[0] and block.lstrip().startswith("#"):
            head, rest = lines[0].upper(), lines[1:]
            paras.append(head + (": " + " ".join(rest) if rest else ""))
        elif lines[0].startswith("- "):
            paras.append("\n".join(lines))
        else:
            paras.append(" ".join(lines))
    return "\n\n".join(paras)


def status(settings: dict[str, Any], app_version: str) -> dict[str, Any]:
    d = load()
    acc = settings.get("disclaimer_accepted") if isinstance(settings.get("disclaimer_accepted"), dict) else None
    accepted = bool(acc and acc.get("version") == d["version"])
    return {**d, "accepted": accepted, "accepted_record": acc, "app_version": app_version}


def record(version: int, app_version: str) -> dict[str, Any]:
    d = load()
    if int(version) != d["version"]:
        raise ValueError("that is not the current disclaimer")
    return {"version": d["version"], "app_version": app_version, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

"""Engine plug-in registry and licence gate (stdlib only; shared by the scripts and by Mewlith).

``data/engine_registry.json`` lists every engine Director knows: what it does (``kind``), its licence,
the verdict (INCLUDE / COND / EXCLUDE), whether it is wired in (``status``), how it runs and which
adapter class or function speaks for it. Every engine run and every download asks :func:`check` first:

* **INCLUDE** runs.
* **COND** runs only when the person accepted the stated conditions (``accept_conditions=True``);
  never the silent default.
* **EXCLUDE**, an unknown id, or a retired / not-wired engine is refused with :class:`LicenceRefused`.

Dispatch: by default the engines Director can run (and their adapters) come from the manifest, so a new
engine is one manifest entry plus one adapter. ``MEWLITH_ENGINE_REGISTRY=legacy`` switches dispatch back to
the built-in lists; the licence gate still runs in both modes, and both give the same result today
(a test keeps them identical).

Run ``python scripts/_registry.py`` to validate the manifest and print the licence table.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent.parent / "data"
MANIFEST = DATA / "engine_registry.json"
VERDICTS = ("INCLUDE", "COND", "EXCLUDE")
STATUSES = ("active", "not-wired", "retired")
RUNS = ("in-process", "subprocess")
LEGACY_TTS = ("kokoro", "canora", "piper", "parler")
LEGACY_ADAPTERS = {"kokoro": "narrate:Kokoro", "canora": "narrate:Canora", "piper": "narrate:Piper", "parler": "narrate:Parler",
                   "whisper": "transcribe:load_model", "flux": "make_visuals:do_stills", "wan": "make_visuals:do_clips"}
_ID = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
_ADAPTER = re.compile(r"^[a-z_][a-z0-9_]*:[A-Za-z_][A-Za-z0-9_]*$")
_CACHE: dict[str, Any] = {}


class LicenceRefused(Exception):
    """The licence gate refused an engine; the message says why and what (if anything) would allow it."""


def mode() -> str:
    """'registry' (default) or 'legacy' (MEWLITH_ENGINE_REGISTRY=legacy)."""
    return "legacy" if os.environ.get("MEWLITH_ENGINE_REGISTRY", "").strip().lower() == "legacy" else "registry"


def registry(path: Path | None = None) -> dict[str, Any]:
    p = Path(path or MANIFEST)
    key = str(p)
    if key not in _CACHE:
        _CACHE[key] = json.loads(p.read_text(encoding="utf-8"))
    return _CACHE[key]


def entry(engine_id: str, reg: dict[str, Any] | None = None) -> dict[str, Any] | None:
    return (reg or registry())["engines"].get(str(engine_id))


def licence_class(licence: str, reg: dict[str, Any] | None = None) -> str:
    """'permissive', 'share_alike', 'non_commercial' or 'other' for a licence string."""
    lic = str(licence).strip().lower()
    for cls, names in (reg or registry())["licence_classes"].items():
        if lic in {n.lower() for n in names}:
            return cls
    return "other"


def validate(reg: dict[str, Any] | None = None) -> list[str]:
    """Problems with the manifest ([] when it is sound). Used by the tests and by ``python scripts/_registry.py``."""
    reg = reg or registry()
    out: list[str] = []
    kinds = set(reg.get("kinds", []))
    for eid, e in reg.get("engines", {}).items():
        where = f"engine {eid!r}"
        if not _ID.match(eid):
            out.append(f"{where}: id must be lower-case letters, digits and dashes")
        for field in ("kind", "name", "licence", "licence_source", "verdict", "status", "run"):
            if not e.get(field):
                out.append(f"{where}: missing {field}")
        if e.get("kind") not in kinds:
            out.append(f"{where}: unknown kind {e.get('kind')!r}")
        if e.get("verdict") not in VERDICTS:
            out.append(f"{where}: verdict must be one of {', '.join(VERDICTS)}")
        if e.get("status") not in STATUSES:
            out.append(f"{where}: status must be one of {', '.join(STATUSES)}")
        if e.get("run") not in RUNS:
            out.append(f"{where}: run must be one of {', '.join(RUNS)}")
        cls = licence_class(e.get("licence", ""), reg)
        if cls == "non_commercial" and e.get("verdict") != "EXCLUDE":
            out.append(f"{where}: a non-commercial licence must be EXCLUDE")
        if e.get("verdict") == "INCLUDE" and cls == "share_alike" and e.get("run") != "subprocess":
            out.append(f"{where}: a share-alike/GPL engine must run as its own program (run: subprocess)")
        if e.get("verdict") == "INCLUDE" and cls == "other":
            out.append(f"{where}: INCLUDE needs a recognised permissive licence (or COND with conditions)")
        if e.get("verdict") == "COND" and not e.get("conditions"):
            out.append(f"{where}: COND needs the conditions the person accepts")
        if e.get("verdict") == "EXCLUDE" and not e.get("reason"):
            out.append(f"{where}: EXCLUDE needs a reason")
        if e.get("status") == "active":
            if e.get("verdict") == "EXCLUDE":
                out.append(f"{where}: an EXCLUDE engine cannot be active")
            if not _ADAPTER.match(str(e.get("adapter", ""))):
                out.append(f"{where}: an active engine needs adapter 'module:Name'")
            if not e.get("pins"):
                out.append(f"{where}: an active engine needs pins 'file.json#key'")
    return out


def check(engine_id: str, accept_conditions: bool = False, reg: dict[str, Any] | None = None) -> dict[str, Any]:
    """The licence gate. Returns the manifest entry, or raises LicenceRefused."""
    e = entry(engine_id, reg)
    if e is None:
        raise LicenceRefused(f"engine {engine_id!r} is not in the engine registry (data/engine_registry.json), "
                             "so its licence was never checked; it cannot run")
    if e["verdict"] == "EXCLUDE":
        raise LicenceRefused(f"{e['name']} is EXCLUDE ({e['licence']}): {e.get('reason', '')} Director never runs or downloads it.")
    if e["verdict"] == "COND" and not accept_conditions:
        raise LicenceRefused(f"{e['name']} is COND ({e['licence']}): {e.get('conditions', '')} It runs only after you "
                             "read and accept those conditions; it is never the silent default.")
    if e["status"] != "active":
        raise LicenceRefused(f"{e['name']} is {e['status']} in Director (no engine adapter ships), so it cannot run here.")
    return e


def allowed(engine_id: str, accept_conditions: bool = False) -> bool:
    try:
        check(engine_id, accept_conditions)
        return True
    except LicenceRefused:
        return False


def engines(kind: str = "", status: str = "active", reg: dict[str, Any] | None = None) -> tuple[str, ...]:
    """Engine ids by kind and status, in manifest order (legacy mode: the built-in voice list)."""
    if mode() == "legacy" and reg is None and kind == "tts" and status == "active":
        return LEGACY_TTS
    return tuple(eid for eid, e in (reg or registry())["engines"].items()
                 if (not kind or e["kind"] == kind) and (not status or e["status"] == status))


def tts_engines() -> tuple[str, ...]:
    """Voice engines that can speak by default: active, not EXCLUDE, not COND."""
    if mode() == "legacy":
        return LEGACY_TTS
    return tuple(eid for eid in engines("tts") if registry()["engines"][eid]["verdict"] == "INCLUDE")


def adapter(engine_id: str, reg: dict[str, Any] | None = None) -> str:
    if mode() == "legacy" and reg is None:
        if engine_id not in LEGACY_ADAPTERS:
            raise LicenceRefused(f"engine {engine_id!r} has no built-in adapter")
        return LEGACY_ADAPTERS[engine_id]
    e = entry(engine_id, reg)
    if not e or not e.get("adapter"):
        raise LicenceRefused(f"engine {engine_id!r} has no adapter in the engine registry")
    return e["adapter"]


def resolve(engine_id: str, accept_conditions: bool = False, reg: dict[str, Any] | None = None) -> Any:
    """Gate the engine, then import its adapter ('module:Name') from this scripts folder."""
    check(engine_id, accept_conditions, reg)
    mod_name, attr = adapter(engine_id, reg).split(":", 1)
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    main = sys.modules.get("__main__")
    if main is not None and Path(str(getattr(main, "__file__", "") or "")).stem == mod_name:
        return getattr(main, attr)  # the adapter lives in the script that is running (e.g. narrate.py)
    return getattr(importlib.import_module(mod_name), attr)


def clone_engines(reg: dict[str, Any] | None = None) -> tuple[str, ...]:
    """Cloning engines whose clips may be logged by consent_gate (any status, never EXCLUDE)."""
    return tuple(eid for eid, e in (reg or registry())["engines"].items()
                 if e["kind"] == "clone" and e["verdict"] != "EXCLUDE")


def voice_verdict(engine_id: str, voice: str, catalogue: dict[str, Any] | None = None) -> str:
    """Per-voice verdict: 'OK', or the voice's own verdict (e.g. 'SHARE-ALIKE') for engines with per-voice licences."""
    if engine_id != "piper":
        return "OK"
    if catalogue is None:
        catalogue = json.loads((DATA / "voices.json").read_text(encoding="utf-8"))
    v = catalogue["engines"]["piper"]["voices"].get(voice) or {}
    return str(v.get("verdict", "UNVERIFIED"))


def table_md(reg: dict[str, Any] | None = None) -> str:
    """Markdown licence table of every registered engine (sections/models.md, between the REGISTRY markers)."""
    rows = ["| Engine id | Kind | Licence | Verdict | Status |", "|---|---|---|---|---|"]
    for eid, e in (reg or registry())["engines"].items():
        rows.append(f"| `{eid}` {e['name']} | {e['kind']} | {e['licence']} | **{e['verdict']}** | {e['status']} |")
    return "\n".join(rows)


if __name__ == "__main__":
    problems = validate()
    print("\n".join(problems) if problems else table_md())
    sys.exit(1 if problems else 0)

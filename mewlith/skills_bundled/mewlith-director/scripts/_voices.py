"""The voice catalogue: languages and accents -> local voices (Kokoro, Canora, Piper, Indic Parler-TTS). Stdlib only.

../data/voices.json lists, per language/accent (locale), the stock voices that may be used commercially
worldwide (UK included), every model file pinned to a revision with its size and SHA-256, and an honest
status: "local" (voiced on this computer) or "fallback" (copy-ready lines and free-first options; nothing
is faked). Voice ids are ``engine:voice`` - kokoro:bf_emma, canora:zofia, piper:ro_RO-mihai-medium,
piper:en_GB-vctk-medium#12 (speaker 12), parler:Aditi. A bare Kokoro id (bf_emma) still works.
No voice cloning: only these stock voices.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import _registry as R  # noqa: E402 - stdlib-only engine registry and licence gate (same folder)

DATA = Path(__file__).resolve().parent.parent / "data"
# Voice engines Director can speak with: the engine registry's active INCLUDE voice engines
# (MEWLITH_ENGINE_REGISTRY=legacy: the built-in list). Both are kokoro, canora, piper, parler today.
ENGINES = R.tts_engines()
_ID = re.compile(r"^(?:(" + "|".join(map(re.escape, ENGINES)) + r"):)?([A-Za-z][A-Za-z0-9_.-]{1,40})(?:#(\d{1,3}))?$")


class VoiceError(ValueError):
    pass


def catalogue() -> dict:
    return json.loads((DATA / "voices.json").read_text(encoding="utf-8"))


def kokoro_pins() -> dict:
    return json.loads((DATA / "engines.json").read_text(encoding="utf-8"))["kokoro"]


def locale(lang: str) -> tuple[str, dict] | None:
    """The catalogue entry for a language or accent code (en-GB, ar-EG, es-MX ...), or None when it is not listed."""
    c = catalogue()
    key = str(lang or "").strip().replace("_", "-")
    low = key.lower()
    key = c["aliases"].get(low, key)
    for code, entry in c["locales"].items():
        if code.lower() == key.lower():
            return code, entry
    return None


def base(lang: str) -> str:
    return str(lang or "").replace("_", "-").split("-")[0].lower()


def parse(voice: str) -> tuple[str, str, int | None]:
    """'engine:name#speaker' -> (engine, name, speaker). Bare names are looked up across the catalogue."""
    raw = str(voice or "").strip()
    m = _ID.match(raw)
    if not m:
        raise VoiceError(f"'{raw}' is not a stock voice id")
    engine, name, spk = m.group(1), m.group(2), m.group(3)
    if not engine:
        hits = [e for e in ENGINES if name in names(e)]
        if not hits:
            raise VoiceError(f"'{name}' is not a stock voice")
        engine = hits[0]
    if name not in names(engine):
        raise VoiceError(f"'{name}' is not a stock {engine} voice")
    return engine, name, int(spk) if spk is not None else None


def names(engine: str) -> set[str]:
    c = catalogue()["engines"]
    if engine == "kokoro":
        return set(kokoro_pins()["voices"])
    if engine == "canora":
        return {v for m in c["canora"]["models"].values() for v in m["voices"]}
    if engine == "piper":
        return set(c["piper"]["voices"])
    if engine == "parler":
        return {v for vs in c["parler"]["speakers"].values() for v in vs}
    return set()


def voice_id(engine: str, name: str, speaker: int | None = None) -> str:
    return f"{engine}:{name}" + (f"#{speaker}" if speaker is not None else "")


def locales_of(engine: str, name: str) -> list[str]:
    """Locales whose list carries this voice (any speaker)."""
    want = voice_id(engine, name)
    return [code for code, e in catalogue()["locales"].items() if want in e.get("voices", [])]


def canora_model(name: str) -> tuple[str, dict]:
    for code, m in catalogue()["engines"]["canora"]["models"].items():
        if name in m["voices"]:
            return code, m
    raise VoiceError(f"'{name}' is not a Canora voice")


def parler_lang(name: str) -> str:
    for code, vs in catalogue()["engines"]["parler"]["speakers"].items():
        if name in vs:
            return code
    raise VoiceError(f"'{name}' is not an Indic Parler speaker")


def folders(engine: str, name: str) -> list[tuple[str, dict]]:
    """(folder under the models dir, {relative file: {size, sha256|git_sha1}}) the voice needs."""
    c = catalogue()["engines"]
    if engine == "kokoro":
        k = kokoro_pins()
        return [(k["id"], {**k["files"], f"voices/{name}.pt": k["voices"][name]})]
    if engine == "canora":
        _, m = canora_model(name)
        keep = {r: v for r, v in m["files"].items() if not r.startswith("voices/") or r == f"voices/{name}.pt"}
        return [(m["id"], keep)]
    if engine == "piper":
        return [(c["piper"]["id"], c["piper"]["voices"][name]["files"])]
    if engine == "parler":
        p = c["parler"]
        return [(p["id"], p["files"]), (p["tokenizer"]["id"], p["tokenizer"]["files"])]
    raise VoiceError(f"unknown engine {engine}")


def missing_files(models: Path, engine: str, name: str) -> list[str]:
    out = []
    for folder, files in folders(engine, name):
        for rel, meta in files.items():
            p = models / folder / rel
            if not p.is_file():
                out.append(f"missing {folder}/{rel}")
            elif p.stat().st_size != int(meta["size"]):
                out.append(f"wrong size {folder}/{rel}")
    return out


ESPEAK_WINDOWS = (r"C:\Program Files\eSpeak NG\espeak-ng.exe", r"C:\Program Files (x86)\eSpeak NG\espeak-ng.exe")


def espeak_bin() -> str:
    """The espeak-ng program (Canora's phonemiser runs it as a separate program), or ''."""
    env = os.environ.get("ESPEAK_NG_BIN", "")
    if env and Path(env).is_file():
        return env
    found = shutil.which("espeak-ng") or shutil.which("espeak")
    if found:
        return found
    for p in ESPEAK_WINDOWS:
        if Path(p).is_file():
            return p
    return ""


def missing_software(engine: str) -> str:
    """'' when this Python can run the engine, else what to install (in words)."""
    def has(mod: str) -> bool:
        try:
            return importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError):
            return False
    if engine in ("kokoro", "canora") and not has("kokoro"):
        return "the kokoro package (python -m pip install \"kokoro>=0.9.4,<1\")"
    if engine == "canora" and not espeak_bin():
        return ("the espeak-ng program (Windows: winget install --id eSpeak-NG.eSpeak-NG -e; macOS: brew install espeak-ng; "
                "Linux: your package manager's espeak-ng)")
    if engine == "piper" and not (has("piper_tts") or has("piper")):
        return "Piper (python -m pip install \"piper-tts>=1.3,<2\"; GPL-3.0, Mewlith runs it as its own program)"
    if engine == "parler" and not has("parler_tts"):
        return "Indic Parler-TTS (python -m pip install \"parler-tts==0.2.3\" \"protobuf>=7.36\")"
    return ""


def credit(engine: str, name: str) -> str:
    c = catalogue()["engines"]
    if engine == "kokoro":
        k = kokoro_pins()
        return f"{k['name']} ({k['licence']}, {k['licence_source']}), stock voice {name}. {k['credit']}"
    if engine == "canora":
        code, m = canora_model(name)
        return c["canora"]["credit"].format(lang=m["label"]) + f" Stock voice {name}. {m['repo']}@{m['revision'][:8]}"
    if engine == "piper":
        v = c["piper"]["voices"][name]
        return c["piper"]["credit"].format(voice=name, licence=v["licence"])
    if engine == "parler":
        return c["parler"]["credit"].format(voice=name)
    return name


def table_md() -> str:
    """Markdown table of languages and accents (pasted into sections/models.md between the ACCENTS markers;
    a test keeps them in sync). Regenerate: python scripts/_voices.py"""
    c = catalogue()
    rows = ["| Language / accent | Code | Status | Local stock voices (engine:voice) | Notes |", "|---|---|---|---|---|"]
    for code, e in c["locales"].items():
        vs = e.get("voices", [])
        shown = ", ".join(f"`{v}`" for v in vs[:4]) + (f" (+{len(vs) - 4})" if len(vs) > 4 else "") if vs else "-"
        note = " ".join(x for x in (e.get("accents", ""), e.get("setup", ""), e.get("note", "")) if x)
        status = "**local**" if e["status"] == "local" else "fallback (copy-ready lines + options)"
        rows.append(f"| {e['name']} | `{code}` | {status} | {shown} | {note.replace('|', '/')} |")
    return "\n".join(rows)


if __name__ == "__main__":
    print(table_md())

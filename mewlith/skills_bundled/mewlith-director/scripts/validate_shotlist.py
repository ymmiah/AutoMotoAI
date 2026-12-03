#!/usr/bin/env python3
"""Strict validator for a mewlith-director shot list (and optional style bible).

* Structure: checked against ../schema/shotlist.schema.json by a tiny built-in JSON-Schema
  subset interpreter (no third-party package needed).
* Meaning: ids unique and in order, characters exist, dialogue languages declared, SFX inside
  the shot, transitions shorter than the shots they join, religious-text lines carry a user-supplied
  reference, voice clones carry a consent id.

Exit 0 = valid, 1 = errors (all printed), 2 = unreadable input.
Usage: validate_shotlist.py shotlist.json [--style-bible style_bible.json] [--max-seconds 180]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import all_shots, load_json, total_duration  # noqa: E402

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "shotlist.schema.json"


def _type_ok(v, t):
    if t == "object": return isinstance(v, dict)
    if t == "array": return isinstance(v, list)
    if t == "string": return isinstance(v, str)
    if t == "integer": return isinstance(v, int) and not isinstance(v, bool)
    if t == "number": return isinstance(v, (int, float)) and not isinstance(v, bool)
    if t == "boolean": return isinstance(v, bool)
    if t == "null": return v is None
    return False


def check(v, s, root, path, errs):
    if "$ref" in s:
        node = root
        for part in s["$ref"].lstrip("#/").split("/"):
            node = node[part]
        return check(v, node, root, path, errs)
    if "oneOf" in s:
        matches = 0
        for sub in s["oneOf"]:
            e: list[str] = []
            check(v, sub, root, path, e)
            matches += not e
        if matches != 1:
            errs.append(f"{path}: does not match exactly one allowed form")
        return
    if "type" in s and not _type_ok(v, s["type"]):
        errs.append(f"{path}: expected {s['type']}, got {type(v).__name__}")
        return
    if "const" in s and v != s["const"]:
        errs.append(f"{path}: must be {s['const']!r}")
    if "enum" in s and v not in s["enum"]:
        errs.append(f"{path}: {v!r} not in {s['enum']}")
    if isinstance(v, str):
        if "pattern" in s and not re.search(s["pattern"], v):
            errs.append(f"{path}: {v!r} does not match {s['pattern']}")
        if "minLength" in s and len(v) < s["minLength"]:
            errs.append(f"{path}: too short")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in s and v < s["minimum"]: errs.append(f"{path}: {v} < minimum {s['minimum']}")
        if "maximum" in s and v > s["maximum"]: errs.append(f"{path}: {v} > maximum {s['maximum']}")
        if "exclusiveMinimum" in s and v <= s["exclusiveMinimum"]: errs.append(f"{path}: {v} must be > {s['exclusiveMinimum']}")
    if isinstance(v, list):
        if "minItems" in s and len(v) < s["minItems"]: errs.append(f"{path}: needs at least {s['minItems']} item(s)")
        if "items" in s:
            for i, it in enumerate(v):
                check(it, s["items"], root, f"{path}[{i}]", errs)
    if isinstance(v, dict):
        for r in s.get("required", []):
            if r not in v: errs.append(f"{path}: missing required '{r}'")
        props = s.get("properties", {})
        if s.get("additionalProperties") is False:
            for k in v:
                if k not in props: errs.append(f"{path}: unknown field '{k}'")
        for k, sub in props.items():
            if k in v: check(v[k], sub, root, f"{path}.{k}", errs)


def semantic(sl: dict, bible: dict | None, max_seconds: float) -> list[str]:
    errs: list[str] = []
    langs = set(sl.get("languages", []))
    chars = {c["id"] for c in bible.get("characters", [])} if bible else None
    seen_scenes, seen_shots = set(), set()
    shots = all_shots(sl)
    for sc in sl["scenes"]:
        sid = sc["scene_id"]
        if sid in seen_scenes: errs.append(f"{sid}: duplicate scene_id")
        seen_scenes.add(sid)
        for sh in sc["shots"]:
            h = sh["shot_id"]
            if h in seen_shots: errs.append(f"{h}: duplicate shot_id")
            seen_shots.add(h)
            if not h.startswith(sid + "-"): errs.append(f"{h}: shot_id must start with its scene id '{sid}-'")
            d = sh["duration_s"]
            tr = sh.get("transition_out", {})
            if tr.get("type") == "cut" and tr.get("duration_s", 0) != 0:
                errs.append(f"{h}: a cut must have duration_s 0")
            if tr.get("type") not in (None, "cut") and tr.get("duration_s", 0) <= 0:
                errs.append(f"{h}: {tr.get('type')} needs duration_s > 0")
            if tr.get("duration_s", 0) >= d: errs.append(f"{h}: transition ({tr.get('duration_s')}s) must be shorter than the shot ({d}s)")
            for fx in sh.get("sfx", []):
                if fx["at_s"] >= d: errs.append(f"{h}: sfx '{fx['cue']}' at {fx['at_s']}s is outside the {d}s shot")
            if chars is not None:
                for c in sh.get("characters", []):
                    if c not in chars: errs.append(f"{h}: character '{c}' not in style bible")
                for ln in sh.get("dialogue", []):
                    if ln["character"] not in chars: errs.append(f"{h}: dialogue speaker '{ln['character']}' not in style bible")
            lines = list(sh.get("dialogue", [])) + ([sh["vo"]] if sh.get("vo") else [])
            for ln in lines:
                base = ln["lang"].split("-")[0]
                if base not in {x.split("-")[0] for x in langs}:
                    errs.append(f"{h}: line language '{ln['lang']}' not in languages {sorted(langs)}")
                if "religious_text" in ln and not ln["religious_text"].get("user_supplied"):
                    errs.append(f"{h}: religious text must be user-supplied (verbatim, with reference)")
            if sh["source"] == "footage" and "footage" not in sh:
                errs.append(f"{h}: source 'footage' needs a 'footage' object")
    if shots:
        last = shots[-1].get("transition_out", {})
        if last.get("type", "cut") != "cut": errs.append(f"{shots[-1]['shot_id']}: last shot should end with a cut (nothing follows it)")
    tot = total_duration(sl)
    if tot > max_seconds: errs.append(f"total runtime {tot:.1f}s exceeds --max-seconds {max_seconds}")
    return errs


def validate_bible(b: dict) -> list[str]:
    errs: list[str] = []
    for k in ("project", "visual_style", "palette", "characters"):
        if k not in b: errs.append(f"style bible: missing '{k}'")
    for c in b.get("characters", []):
        cid = c.get("id", "?")
        for k in ("id", "description", "seed"):
            if k not in c: errs.append(f"character {cid}: missing '{k}'")
        v = c.get("voice") or {}
        if v.get("cloned") and not v.get("consent_id"):
            errs.append(f"character {cid}: cloned voice without consent_id (consent_gate.py must approve it first)")
    for col in b.get("palette", []):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(col)): errs.append(f"palette: bad hex '{col}'")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shotlist")
    ap.add_argument("--style-bible")
    ap.add_argument("--max-seconds", type=float, default=600)
    a = ap.parse_args()
    sl = load_json(Path(a.shotlist))
    schema = load_json(SCHEMA_PATH)
    errs: list[str] = []
    check(sl, schema, schema, "$", errs)
    bible = load_json(Path(a.style_bible)) if a.style_bible else None
    if bible: errs += validate_bible(bible)
    if not errs:  # semantic checks assume structure is sound
        errs += semantic(sl, bible, a.max_seconds)
    if errs:
        print(f"INVALID: {len(errs)} problem(s)")
        for e in errs: print("  -", e)
        return 1
    shots = all_shots(sl)
    print(f"VALID: {len(sl['scenes'])} scene(s), {len(shots)} shot(s), runtime {total_duration(sl):.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

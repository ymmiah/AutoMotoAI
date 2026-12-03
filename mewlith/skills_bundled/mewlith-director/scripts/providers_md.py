#!/usr/bin/env python3
"""Regenerate sections/providers.md (reference/providers.md in the standalone skill) from data/providers.json (the one source of truth).

Usage: providers_md.py [--check]     --check exits 1 if providers.md is out of date (used by the tests).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JSON = ROOT / "data" / "providers.json"
# In Mewlith the doc lives in sections/; in the standalone skill it is reference/ and tool names are script names.
STANDALONE = not (ROOT / "sections").exists()
MD = ROOT / ("reference" if STANDALONE else "sections") / "providers.md"
SCRIPT = {"director_loudnorm": "loudnorm_2pass", "director_qc": "qc_check"}
ORDER = {"local": 0, "free": 1, "free_tier": 2, "paid": 3}
KIND_TITLE = {"video": "Video", "image": "Images", "voice": "Voice", "music": "Music", "sfx": "Sound effects"}


def render() -> str:
    d = json.loads(JSON.read_text(encoding="utf-8"))
    out = ["# Where else to make it: providers, free first", "",
           f"Checked **{d['checked']}**. {d['note']}", "",
           "Use when a shot, still, voice line, music cue or sound effect cannot be made locally (no GPU, model missing, unsupported language, quality not good enough, or the person prefers another tool). Call `director_prompt_pack(shot_id, kind)` for the copyable prompts and the options below, let the person pick, then `director_import_asset` to bring the file back. The director never locks the person into one provider, never calls a provider, and never handles their keys.", "",
           "Data: `data/providers.json` (edit there, then run `scripts/providers_md.py`).", ""]
    for kind, title in KIND_TITLE.items():
        ps = sorted((p for p in d["providers"] if kind in p["kinds"]), key=lambda p: (ORDER.get(p["cost"], 9), p["name"]))
        if not ps:
            continue
        out += [f"## {title}", "", "| Provider | Cost | Free plan / limits | Commercial use | Link |", "|---|---|---|---|---|"]
        for p in ps:
            cell = lambda t: t.replace("|", "/")
            out.append(f"| {cell(p['name'])} | {d['cost_labels'].get(p['cost'], p['cost'])} | {cell(p['free_note'])} | {cell(p['commercial'])} | {p['url']} |")
        out.append("")
    out += ["## Not available or not usable", ""]
    out += [f"- **{x['name']}**: {x['reason']} ({x['source']})" for x in d.get("not_available", [])]
    out += ["", "## Prompt syntax that differs", ""]
    out += [f"- **{p['name']}**: {p['params']}" for p in d["providers"] if p.get("params")]
    out += ["- Everything else: plain text prompt plus a separate negative-prompt field if the tool has one.", ""]
    text = "\n".join(out)
    if STANDALONE:
        text = re.sub(r"director_(\w+)", lambda m: SCRIPT.get(m.group(0), m.group(1)) + ".py", text)
    return text


def main(argv: list[str]) -> int:
    text = render()
    if argv[:1] == ["--check"]:
        return 0 if MD.exists() and MD.read_text(encoding="utf-8") == text else 1
    MD.write_text(text, encoding="utf-8")
    print(f"wrote {MD}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

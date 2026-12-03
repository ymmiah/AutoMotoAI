#!/usr/bin/env python3
"""Worldwide delivery presets: loudness standards and platform aspect/loudness defaults.

Data lives in ../data/presets.json (edit it to add a platform; no code change needed).
Usage: presets.py list                  -> every loudness standard and platform
       presets.py show <id>             -> one platform (e.g. tiktok) or loudness preset (e.g. ebu_r128)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "presets.json"


def load() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def loudness(name: str) -> tuple[float, float, float]:
    d = load()
    key = d["loudness_aliases"].get(name, name)
    if key not in d["loudness"]:
        raise KeyError(f"unknown loudness preset '{name}' (known: {', '.join(sorted(d['loudness']))})")
    p = d["loudness"][key]
    return p["lufs"], p["tp"], p["lra"]


def platform(name: str) -> dict:
    d = load()
    key = name.lower().replace(" ", "_").replace("-", "_")
    if key not in d["platforms"]:
        raise KeyError(f"unknown platform '{name}' (known: {', '.join(sorted(d['platforms']))})")
    p = dict(d["platforms"][key]); p["id"] = key
    lp = d["loudness"][p["loudness"]]
    p["loudness_values"] = {"lufs": lp["lufs"], "tp": lp["tp"], "lra": lp["lra"], "source": p["loudness_source"]}
    return p


def describe() -> str:
    d = load()
    out = [f"Checked {d['checked']}. {d['note']}", "", "Loudness standards:"]
    for k, p in d["loudness"].items():
        out.append(f"- {k}: {p['lufs']} LUFS, true peak {p['tp']} dBTP [{p['source']}] - {p['label']}")
    out += ["", "Platforms (aspect | loudness preset [source]):"]
    for k, p in d["platforms"].items():
        out.append(f"- {k}: {p['name']} | {p['aspect']}{' (also ' + ', '.join(p['also']) + ')' if p['also'] else ''} | "
                   f"{p['loudness']} [{p['loudness_source']}] - {p['notes']}")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    if not argv or argv[0] == "list":
        print(describe()); return 0
    if argv[0] == "show" and len(argv) == 2:
        try:
            print(json.dumps(platform(argv[1]), indent=2, ensure_ascii=False)); return 0
        except KeyError:
            try:
                l = loudness(argv[1]); print(json.dumps({"lufs": l[0], "tp": l[1], "lra": l[2]}, indent=2)); return 0
            except KeyError as e:
                print(f"ERROR: {e}", file=sys.stderr); return 2
    print(__doc__, file=sys.stderr); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

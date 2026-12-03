#!/usr/bin/env python3
"""Create the project folder layout (idempotent) and a PROJECT_LOG.md / CREDITS.md skeleton.

Usage: init_project.py <ProjectName> [--root <folder>] [--mark-text "My Studio"] [--mark-logo logo.png]
                       [--mark-position tl|tr|bl|br|tc|bc|c] [--mark-opacity 0.75]
The root is configurable: the user's own computer folder, a workspace, or the Mewlith app's project dir.
There is no default brand mark. Give --mark-text and/or --mark-logo to switch the person's own mark on: the
settings go to <project>/brand.json (edit it any time); without them brand_mark.py does nothing.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

DIRS = ["brief", "script", "storyboard", "assets/characters", "assets/music", "assets/sfx", "assets/footage", "consent",
        "gen/images", "gen/video", "audio/music", "audio/stems", "match", "luts", "edit", "captions", "exports", "imports", "assets/imported", "assets/brand"]
LOG = """# PROJECT_LOG - {name}

## Brief (one line)
- Purpose / audience / platform (see presets) / length / languages (+ scripts for captions):
- Mode: auto | checkpoint        Aspect: from the platform preset (9:16 vertical, 16:9 landscape, 1:1, 4:5)

## Assumptions made in Auto mode
-

## Tools and versions (models, seeds, ffmpeg)
-

## Voice cloning
- none  (if any: speaker, consent file in consent/, CONSENT_LOG.jsonl verified, watermark on, disclosed in CREDITS.md)

## Render settings / open issues
-
"""
CREDITS = """# CREDITS - {name}

Made with: Mewlith Director workflow.

## AI-generated material (disclosure - keep this; label AI-generated media everywhere you publish)
- Images: <model + version, licence>
- Video: <model + version, licence>
- Voice: <engine; stock voice or cloned-with-consent speaker>   <- required wording if cloned: "AI-generated voice of <name>, used with their consent"
- Music / SFX: <model + version, licence>

## Outside assets (title, author, URL, licence)
-
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("name"); ap.add_argument("--root", default=".")
    ap.add_argument("--mark-text"); ap.add_argument("--mark-logo"); ap.add_argument("--mark-opacity", type=float, default=0.75)
    ap.add_argument("--mark-position", choices=["tl", "tr", "bl", "br", "tc", "bc", "c"], default="tl")
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", a.name):
        print("project name: letters, digits, _ and - only (max 64)", file=sys.stderr); return 2
    base = Path(a.root) / a.name
    for d in DIRS:
        (base / d).mkdir(parents=True, exist_ok=True)
    for fn, tpl in (("PROJECT_LOG.md", LOG), ("CREDITS.md", CREDITS)):
        p = base / fn
        if not p.exists():
            p.write_text(tpl.format(name=a.name), encoding="utf-8")
    if a.mark_text or a.mark_logo:
        cfg: dict = {"position": a.mark_position, "opacity": a.mark_opacity}
        if a.mark_text:
            cfg["text"] = a.mark_text
        if a.mark_logo:
            lp = Path(a.mark_logo)
            if not lp.is_file():
                print(f"logo not found: {a.mark_logo}", file=sys.stderr); return 2
            shutil.copy2(lp, base / "assets/brand" / lp.name)
            cfg["logo"] = f"assets/brand/{lp.name}"
        (base / "brand.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"brand mark configured: {base / 'brand.json'}")
    print(f"project ready: {base.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

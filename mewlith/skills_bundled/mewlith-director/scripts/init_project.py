#!/usr/bin/env python3
"""Create the project folder layout (idempotent) and a PROJECT_LOG.md / CREDITS.md skeleton.

Usage: init_project.py <ProjectName> [--root <folder>]      (root defaults to the current folder)
The root is configurable: the user's own computer folder, a workspace, or the Mewlith app's project dir.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DIRS = ["brief", "script", "storyboard", "assets/characters", "assets/music", "assets/sfx", "assets/footage", "consent",
        "gen/images", "gen/video", "audio/music", "audio/stems", "match", "luts", "edit", "captions", "exports"]
LOG = """# PROJECT_LOG - {name}

## Brief (one line)
- Purpose / audience / platform / length / languages:
- Mode: auto | checkpoint        Aspect: 9:16 (master 16:9 if YouTube)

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

Made with: Mewlith Director workflow. Mark: Y.M.M.

## AI-generated material (disclosure)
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
    print(f"project ready: {base.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

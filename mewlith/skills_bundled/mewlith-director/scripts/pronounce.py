#!/usr/bin/env python3
"""Manage the pronunciation lexicon: add, list, remove, test, or suggest words.

Built-in defaults are only the product's own words (Mewlith, AutoMoto, Mew). Your names, brands and
places are saved in the Mewlith data folder (~/.mewlith/director/pronunciations.json) or, for one
project, in script/pronunciations.json. Captions keep the original spelling.

Usage:
  pronounce.py list [--shotlist script/shotlist.json]
  pronounce.py add "Name" --say "NAY-oh" [--ipa /ˈneɪoʊ/] [--scope user|project --shotlist ...]
  pronounce.py remove "Name" [--scope user|project --shotlist ...]
  pronounce.py suggest --shotlist script/shotlist.json
  pronounce.py test "Name" [--say "NAY-oh"] [--voice kokoro:bf_emma] [--lang en-GB]
               --models-dir DIR --out audio/sample.wav
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import die  # noqa: E402
from _pronounce import (  # noqa: E402
    add, apply, bundled_keys, format_list, lexicon, remove, store_path, suggest_shotlist, user_file,
)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["list", "add", "remove", "suggest", "test"])
    ap.add_argument("word", nargs="?", default="", help="the word or phrase to add, remove or test")
    ap.add_argument("--say", default="", help="respelling (NAY-oh) or IPA (/ˈneɪoʊ/)")
    ap.add_argument("--ipa", default="", help="IPA in addition to a respelling")
    ap.add_argument("--scope", choices=["user", "project"], default="user")
    ap.add_argument("--shotlist", default="")
    ap.add_argument("--models-dir", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--voice", default="")
    ap.add_argument("--lang", default="en-GB")
    ap.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    a = ap.parse_args()

    if a.action == "list":
        print(format_list(lexicon(a.shotlist or None)))
        print(f"Your global file: {user_file()}")
        if a.shotlist:
            from _pronounce import project_path
            print(f"This project file: {project_path(a.shotlist)}")
        return 0

    if a.action == "suggest":
        if not a.shotlist:
            die("--shotlist is required for suggest")
        rows = suggest_shotlist(a.shotlist)
        if not rows:
            print("No likely names or brands found that are not already in the list.")
            return 0
        print("# Suggested words (not added yet)")
        for r in rows:
            print(f"- {r['word']}  ({r['why']}, {r['count']}×)  — add with: pronounce.py add \"{r['word']}\" --say \"...\"")
        return 0

    if a.action == "add":
        if not a.word or not (a.say or a.ipa):
            die("add needs a word and --say (respelling or IPA)")
        e = add(a.word, a.say, ipa=a.ipa, scope=a.scope, shotlist=a.shotlist or None)
        print(f"OK added {e.word} -> {e.hint or e.respell or e.ipa}  ({store_path(a.scope, a.shotlist or None)})")
        return 0

    if a.action == "remove":
        if not a.word:
            die("remove needs a word")
        if a.word.casefold() in bundled_keys() and a.scope == "user":
            # Removing from the user file only undoes an override; built-ins stay.
            pass
        if not remove(a.word, scope=a.scope, shotlist=a.shotlist or None):
            if a.word.casefold() in bundled_keys():
                die(f"{a.word} is a built-in product word. To change it, add an override with --say; it cannot be removed.")
            die(f"{a.word} is not in your {a.scope} list")
        print(f"OK removed {a.word} from the {a.scope} list")
        return 0

    if a.action == "test":
        if not a.word:
            die("test needs a word")
        if a.say or a.ipa:
            add(a.word, a.say, ipa=a.ipa, scope=a.scope, shotlist=a.shotlist or None)
        lex = lexicon(a.shotlist or None)
        spoken = apply(a.word, lex, engine="kokoro" if not (a.voice.startswith("piper") or a.voice.startswith("canora") or a.voice.startswith("parler")) else (a.voice.split(":", 1)[0] if ":" in a.voice else "kokoro"))
        print(f"SPEAKS {a.word} as: {spoken}")
        if not (a.models_dir and a.out):
            print("Pass --models-dir and --out to hear it.")
            return 0
        from pathlib import Path as _P
        import subprocess
        cmd = [sys.executable, str(_P(__file__).parent / "narrate.py"),
               "--models-dir", a.models_dir, "--text", a.word, "--lang", a.lang, "--out", a.out,
               "--device", a.device]
        if a.voice:
            cmd += ["--voice", a.voice]
        if a.shotlist:
            cmd += []  # lexicon already loaded by narrate via user/project files
        p = subprocess.run(cmd)
        return p.returncode

    die(f"unknown action {a.action}")
    return 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Never lock the user in: a ready-to-copy prompt pack for ONE shot + provider choices, free first.

Use when a shot, still, voice line, music cue or sound effect cannot be made locally (no GPU, model missing,
unsupported language, quality not good enough, or the person simply prefers another tool).

Prints Markdown. Every copyable block is a fenced code block, so the chat shows a copy button on it.
Provider options come from ../data/providers.json (edit that file to add or update a provider).
No network calls, no API keys. The person uses the provider's site themselves, then imports the file with
import_asset.py.

Usage: prompt_pack.py shotlist.json --shot S01-01 [--style-bible style_bible.json] [--kind video|image|voice|music|sfx]
                      [--project-dir <dir>] [--full]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ASPECTS, all_shots, die, load_json  # noqa: E402
import tts_voices  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data" / "providers.json"
ORDER = {"local": 0, "free": 1, "free_tier": 2, "paid": 3}
CAM_WORDS = {"static": "locked-off camera", "pan": "slow pan", "tilt": "slow tilt", "dolly_in": "slow push-in", "dolly_out": "slow pull-back",
             "truck": "sideways tracking move", "pedestal": "vertical rise", "handheld": "subtle handheld", "orbit": "slow orbit around the subject",
             "zoom_in": "slow zoom in", "zoom_out": "slow zoom out", "crane": "crane move", "tracking": "tracking shot following the subject"}
SIZE_WORDS = {"ECU": "extreme close-up", "CU": "close-up", "MCU": "medium close-up", "MS": "medium shot", "MWS": "medium wide shot", "WS": "wide shot", "EWS": "extreme wide shot"}
ANGLE_WORDS = {"eye": "eye-level", "low": "low angle", "high": "high angle", "dutch": "dutch angle", "over_shoulder": "over-the-shoulder", "top_down": "top-down", "pov": "point-of-view"}


def providers() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def options_for(kind: str) -> list[dict]:
    d = providers()
    ps = [p for p in d["providers"] if kind in p["kinds"]]
    return sorted(ps, key=lambda p: (ORDER.get(p["cost"], 9), p["name"]))


def find_shot(shotlist: dict, shot_id: str) -> dict:
    for s in all_shots(shotlist):
        if s["shot_id"] == shot_id:
            return s
    die(f"shot '{shot_id}' not in the shot list (have: {', '.join(s['shot_id'] for s in all_shots(shotlist))})")
    raise SystemExit(2)


def build(shotlist: dict, bible: dict | None, shot: dict, kind: str) -> dict:
    """Return the structured pack (also used by the app tool and the tests)."""
    bible = bible or {}
    cam = shot["camera"]
    chars = {c["id"]: c for c in bible.get("characters", [])}
    cast = [chars[c] for c in shot.get("characters", []) if c in chars]
    cast_text = "; ".join(f"{c.get('name', c['id'])}: {c['description']}" + (f", wearing {c['wardrobe']}" if c.get("wardrobe") else "") for c in cast)
    cam_text = f"{SIZE_WORDS.get(cam['shot_size'], cam['shot_size'])}, {ANGLE_WORDS.get(cam['angle'], cam['angle'])}, {cam['lens_mm']} mm lens, {CAM_WORDS.get(cam['movement'], cam['movement'])}"
    style = ", ".join(x for x in (bible.get("visual_style"), bible.get("lighting"), bible.get("lens_language")) if x)
    aspect = shotlist["aspect"]
    w, h = ASPECTS.get(aspect, (0, 0))
    refs = []
    for c in cast:
        refs += c.get("ref_images", [])
    refs += shot.get("refs", [])
    pack: dict = {"shot_id": shot["shot_id"], "kind": kind, "aspect": aspect, "size": f"{w}x{h}" if w else "",
                  "duration_s": shot["duration_s"], "fps": shotlist["fps"], "seed": shot["seed"],
                  "references": list(dict.fromkeys(refs)), "negative": bible.get("negative_prompt", ""), "palette": bible.get("palette", [])}
    if kind in ("image", "video"):
        base = shot.get("video_prompt") if kind == "video" and shot.get("video_prompt") else ""
        parts = [shot["image_prompt"]] + ([base] if base else []) + [shot["action"]] + ([cast_text] if cast_text and cast_text not in shot["image_prompt"] else []) + [cam_text, style]
        pack["positive"] = ". ".join(p.strip().rstrip(".") for p in parts if p).strip() + "."
        if kind == "video":
            pack["notes"] = ("Start from a still of this shot if the tool offers image-to-video (use the reference images). "
                             f"Ask for {shot['duration_s']} s; most tools give 4-10 s, so trim in the edit. Keep the audio off: sound is added later.")
        else:
            pack["notes"] = "Use the reference images for character consistency if the tool accepts them. Do not ask the tool to draw logos or readable text."
    elif kind == "voice":
        lines = list(shot.get("dialogue", [])) + ([shot["vo"]] if shot.get("vo") else [])
        pack["lines"] = [{"speaker": l.get("character", "voice-over"), "lang": l["lang"], "text": l["text"], "voice": l.get("voice", "")} for l in lines]
        pack["coverage"] = [tts_voices.render(tts_voices.coverage(l["lang"])) for l in lines][:3]
        pack["notes"] = ("Paste each line exactly as written (any script). Religious or quoted text must stay verbatim. "
                         "Cloning a real person's voice needs their recorded consent first.")
        if not lines:
            pack["notes"] = "This shot has no spoken line."
    elif kind == "music":
        mc = shot.get("music_cue") or {}
        pack["positive"] = f"Instrumental underscore, {mc.get('mood', 'cinematic')}, about {max(shot['duration_s'], 20):g} seconds, no vocals, loopable ending."
        pack["notes"] = "Ask for music you can use commercially on the plan you are on. Import as the cue id " + str(mc.get("id", "M1")) + "."
    elif kind == "sfx":
        pack["cues"] = [{"cue": f["cue"], "at_s": f["at_s"], "prompt": f.get("prompt", f["cue"])} for f in shot.get("sfx", [])]
        pack["notes"] = "One short file per cue (1-4 s)."
    pack["options"] = [{k: p.get(k, "") for k in ("id", "name", "cost", "good_for", "free_note", "commercial", "free_short", "commercial_short", "watermark", "regions", "url", "source", "prompt_style", "params")}
                       for p in options_for(kind)]
    return pack


def midjourney(pack: dict) -> str:
    no = ", ".join(x.strip() for x in pack["negative"].split(",") if x.strip())
    s = f"{pack['positive'].rstrip('.')} --ar {pack['aspect']} --seed {pack['seed']}"
    return s + (f" --no {no}" if no else "")


def render(pack: dict, project_dir: str = "", full: bool = False) -> str:
    d = providers()
    out = [f"# Prompt pack - {pack['shot_id']} ({pack['kind']})", ""]
    if pack["kind"] in ("image", "video"):
        out += ["**Positive prompt** (copy):", "```text", pack["positive"], "```",
                "**Negative prompt** (copy; paste into the tool's negative field if it has one, otherwise skip it):", "```text", pack["negative"] or "(none in the style bible)", "```",
                f"**Settings:** aspect {pack['aspect']} ({pack['size']}), "
                + (f"duration {pack['duration_s']} s, {pack['fps']} fps, " if pack["kind"] == "video" else "")
                + f"seed {pack['seed']} (use it if the tool has a seed field)."]
        if pack["references"]:
            out += ["**Reference images to attach:**"] + [f"- `{r}`" for r in pack["references"]]
        if pack["kind"] == "image":
            out += ["", "**If you use Midjourney** (its parameters go after the prompt):", "```text", midjourney(pack), "```"]
    elif pack["kind"] == "voice":
        for l in pack["lines"]:
            out += [f"**{l['speaker']}** ({l['lang']}) - copy exactly:", "```text", l["text"], "```"]
        out += [""] + ["```text\n" + c + "\n```" for c in pack.get("coverage", [])]
    elif pack["kind"] == "music":
        out += ["**Music prompt** (copy):", "```text", pack["positive"], "```"]
    else:
        for c in pack["cues"]:
            out += [f"**{c['cue']}** at {c['at_s']} s (copy):", "```text", c["prompt"], "```"]
    out += ["", pack.get("notes", ""), "", f"## Where to make it (free first; checked {d['checked']})", "",
            "Free tiers, prices and regions change often: this is what was read on the checked date. Re-check the linked page before commercial work. "
            "I never contact a provider or handle your keys." + ("" if full else " Full terms: the `providers` section of the skill."), ""]
    for p in pack["options"]:
        if full:
            out.append(f"- **{p['name']}** - {d['cost_labels'].get(p['cost'], p['cost'])}. {p['good_for']}  ")
            out.append(f"  Free/limits: {p['free_note']}  ")
            out.append(f"  Commercial use: {p['commercial']}  ")
            out.append(f"  Link: {p['url']}  (terms source: {p['source']})")
        else:
            out.append(f"- **{p['name']}** - {d['cost_labels'].get(p['cost'], p['cost'])}. {p['free_short']} Commercial: {p['commercial_short']} {p['url']}")
    if not pack["options"]:
        out.append("No provider listed for this kind: make it yourself, or ask for another option.")
    gone = "; ".join(f"{x['name']} ({x.get('short', x['reason'])})" for x in d.get("not_available", []))
    out += ["", f"Not usable: {gone}.", "",
            "## When you have the file", f"Drop it in the project folder{(' (' + project_dir + ')') if project_dir else ''} (for example `imports/`) and tell me which tool and plan you used "
            "(free or paid): I will check it, conform it to the project, add it to the shot list and CREDITS.md, and carry on."]
    text = "\n".join(out)
    text = re.sub(r"([^\n])\n```text", r"\1\n\n```text", text)   # blank line around every fence so any Markdown renderer
    return re.sub(r"```\n([^\n])", r"```\n\n\1", text)          # shows it as a code block with a copy button


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shotlist"); ap.add_argument("--shot", required=True); ap.add_argument("--style-bible")
    ap.add_argument("--kind", choices=["video", "image", "voice", "music", "sfx"], default="video")
    ap.add_argument("--project-dir", default=""); ap.add_argument("--json", action="store_true")
    ap.add_argument("--full", action="store_true", help="long provider details (can exceed the app tool output cap)")
    a = ap.parse_args()
    sl = load_json(Path(a.shotlist))
    bible = load_json(Path(a.style_bible)) if a.style_bible else None
    pack = build(sl, bible, find_shot(sl, a.shot), a.kind)
    print(json.dumps(pack, indent=1, ensure_ascii=False) if a.json else render(pack, a.project_dir, a.full))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Narration: script -> voice-over WAV with Kokoro-82M (Apache-2.0), locally, from pinned weights.

Kokoro speaks English (US, UK), Spanish, French, Hindi, Italian, Japanese, Portuguese (Brazil) and Mandarin.
For any other language (Bangla, Urdu, Arabic, Thai ...) nothing is faked: the line is not voiced and the
script prints the copy-ready text plus voice options, free first, so the person can make it elsewhere or
record it, then import it (import_asset.py --kind voice). No voice cloning here: only Kokoro's stock voices.

Text is used exactly as written (religious or quoted text must be supplied verbatim by the person).

Usage:
  narrate.py --models-dir <dir> --shotlist script/shotlist.json --audio-dir audio [--style-bible sb.json] [--shot S01-01 ...]
  narrate.py --models-dir <dir> --text-file vo.txt | --text "..." --lang en-GB --out audio/narration.wav [--voice bf_emma]
  options:   [--speed 1.0] [--device auto|cpu|cuda] [--gap 0.25] [--credits CREDITS.md] [--check] [--verify]
--check prints what would be voiced and what needs another route, without loading the engine.
Exit codes: 0 done, 5 some lines are in a language Kokoro does not cover (options printed),
            6 engine or model files missing (install steps printed), 2 bad input.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _engines import NO_ENGINE, NOT_COVERED, check_files, die, offline_env, pins, to_floats, write_wav  # noqa: E402

FOLDER = "kokoro-82m"


def kokoro_lang(lang: str) -> dict | None:
    """The Kokoro entry for a language code, or None when Kokoro does not speak it."""
    k = pins()["kokoro"]
    key = str(lang or "").strip().replace("_", "-")
    key = k["aliases"].get(key.lower(), key)
    for code, entry in k["languages"].items():
        if code.lower() == key.lower():
            return {"lang": code, **entry}
    return None


def coverage_text() -> str:
    langs = pins()["kokoro"]["languages"]
    return ", ".join(f"{v['name']} (`{k}`)" for k, v in langs.items())


def voices_for(code: str) -> list[str]:
    return sorted(v for v in pins()["kokoro"]["voices"] if v[0] == code)


def pick_voice(line: dict, entry: dict, bible: dict | None, override: str = "") -> str:
    """The stock Kokoro voice for a line. A file path or unknown name is refused: no cloning in this phase."""
    want = override or line.get("voice") or ""
    if not want and bible and line.get("character"):
        for c in bible.get("characters", []):
            if c.get("id") == line["character"] and c.get("voice"):
                want = c["voice"]
    want = str(want).strip()
    if want.lower().startswith("kokoro:"):
        want = want.split(":", 1)[1].strip()
    if not want or want.lower() in ("default", "stock", "kokoro"):
        return entry["voice"]
    known = pins()["kokoro"]["voices"]
    if want not in known:
        return ""  # caller reports: not a stock voice (cloning is not part of narration)
    if want[0] != entry["code"]:
        die(f"voice '{want}' is for another language; for {entry['name']} use one of: {', '.join(voices_for(entry['code']))}")
    return want


def lines_of(shot: dict) -> list[dict]:
    out = []
    for d in shot.get("dialogue", []) or []:
        out.append({"speaker": d.get("character", "voice"), "character": d.get("character"), "lang": d["lang"], "text": d["text"],
                    "religious": "religious_text" in d})
    if shot.get("vo"):
        v = shot["vo"]
        out.append({"speaker": "voice-over", "lang": v["lang"], "text": v["text"], "voice": v.get("voice", ""),
                    "religious": "religious_text" in v})
    return out


def fallback(items: list[dict]) -> str:
    """Copy-ready text and free-first options for lines Kokoro cannot voice. Every copyable part is a fenced block."""
    import prompt_pack
    import tts_voices
    d = prompt_pack.providers()
    out = ["# Narration: lines to make another way", "",
           f"Kokoro (the local narration engine) speaks: {coverage_text()}.",
           "These lines are in a language it does not speak, so they were **not** voiced (nothing is faked or "
           "read with the wrong language's voice). Options, free first:", "",
           "1. **Record it yourself** (or someone with a recorded consent statement): free, any language, any dialect, best for "
           "names and religious text.",
           "2. **A voice service you choose** (below). You use their site; I never contact a provider or handle your keys.",
           "3. **Captions only**: skip the voice and keep the subtitles.", ""]
    langs = sorted({it["lang"] for it in items})
    for lang in langs:
        out += [f"## Voice coverage for `{lang}`", "", "```text", tts_voices.render(tts_voices.coverage(lang)), "```", ""]
    out += ["## Lines to paste (copy exactly)", ""]
    for it in items:
        where = f"{it['shot']} - " if it.get("shot") else ""
        out += [f"**{where}{it['speaker']}** (`{it['lang']}`) - save as `{it['target']}`:", "", "```text", it["text"], "```", ""]
        if it.get("religious"):
            out += ["Religious text: keep it exactly as supplied, with its reference; listen back before use.", ""]
    fams = {l.replace("_", "-").split("-")[0].lower() for l in langs}
    out += [f"## Where to make it (free first; checked {d['checked']})", ""]
    for p in prompt_pack.options_for("voice"):
        covered = p.get("languages")
        if covered and not fams & {c.split("-")[0].lower() for c in covered}:
            continue
        out.append(f"- **{p['name']}** - {d['cost_labels'].get(p['cost'], p['cost'])}. {p['free_short']} "
                   f"Commercial: {p['commercial_short']} {p['url']}")
    out += ["", "Free tiers and terms change: re-read the linked page before commercial work.", "",
            "## When you have the file",
            "Put it in the project (for example `imports/`) and import it as kind `voice` for that shot "
            "(`director_import_asset`, or `import_asset.py <project> --shot <id> --file <path> --kind voice --provider <id> --plan free|paid|local|other`). "
            "It is then conformed to 48 kHz and placed by the mixer like any other voice-over."]
    return "\n".join(out)


def load_engine(models: Path, device: str, verify: bool):
    k = pins()["kokoro"]
    root = models / FOLDER
    bad = check_files(root, k["files"], deep=verify)
    if bad:
        die("Kokoro model files are not ready (" + "; ".join(bad[:4]) + "). Download them first (Mewlith: "
            "director_models_download engine=kokoro), or copy the pinned files into " + str(root), NO_ENGINE)
    offline_env()
    try:
        from kokoro import KModel, KPipeline  # noqa: F401
    except ImportError as exc:
        die(f"the Kokoro engine is not installed in this Python ({exc}). Install it (Python 3.10-3.12): "
            "python -m pip install \"kokoro>=0.9.4,<1\" (Mewlith: director_engines shows the exact commands)", NO_ENGINE)
    dev = device
    if dev == "auto":
        try:
            import torch
            dev = "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:  # noqa: BLE001 - no torch CUDA -> CPU
            dev = "cpu"
    model = KModel(repo_id=k["repo"], config=str(root / "config.json"), model=str(root / "kokoro-v1_0.pth")).to(dev).eval()
    return model, dev


def synth(model, pipes: dict, entry: dict, voice: str, text: str, speed: float, models: Path) -> list[float]:
    from kokoro import KPipeline
    k = pins()["kokoro"]
    code = entry["code"]
    if code not in pipes:
        pipes[code] = KPipeline(lang_code=code, repo_id=k["repo"], model=model)
    vfile = models / FOLDER / "voices" / f"{voice}.pt"
    meta = k["voices"][voice]
    if not vfile.is_file() or vfile.stat().st_size != int(meta["size"]):
        die(f"voice '{voice}' is not downloaded yet (Mewlith: director_models_download engine=kokoro voices=[\"{voice}\"])", NO_ENGINE)
    samples: list[float] = []
    for r in pipes[code](text, voice=str(vfile), speed=speed):
        audio = getattr(r, "audio", None)
        if audio is None and isinstance(r, tuple) and len(r) >= 3:
            audio = r[2]
        samples += to_floats(audio)
    if not samples:
        die(f"Kokoro returned no audio for: {text[:60]}", 1)
    return samples


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models-dir", required=True)
    ap.add_argument("--shotlist"); ap.add_argument("--audio-dir"); ap.add_argument("--style-bible")
    ap.add_argument("--shot", action="append", default=[])
    ap.add_argument("--text-file"); ap.add_argument("--text", help="the narration itself (instead of --text-file)")
    ap.add_argument("--lang"); ap.add_argument("--out")
    ap.add_argument("--voice", default="")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    ap.add_argument("--gap", type=float, default=0.25, help="silence between lines of one shot (s)")
    ap.add_argument("--credits"); ap.add_argument("--check", action="store_true"); ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    if not 0.5 <= a.speed <= 2.0:
        die("speed: 0.5 to 2.0")
    models = Path(a.models_dir)
    bible = json.loads(Path(a.style_bible).read_text(encoding="utf-8")) if a.style_bible else None

    jobs: list[dict] = []  # one output file each: {"target", "shot", "lines"}
    if a.text_file or a.text:
        if not (a.lang and a.out):
            die("--text/--text-file needs --lang and --out")
        text = (a.text if a.text else Path(a.text_file).read_text(encoding="utf-8")).strip()
        if not text:
            die("the text file is empty")
        jobs.append({"target": a.out, "shot": "", "lines": [{"speaker": "narration", "lang": a.lang, "text": text, "voice": a.voice}]})
    elif a.shotlist:
        if not a.audio_dir:
            die("--shotlist needs --audio-dir")
        sl = json.loads(Path(a.shotlist).read_text(encoding="utf-8"))
        want = set(a.shot)
        for sc in sl["scenes"]:
            for sh in sc["shots"]:
                if want and sh["shot_id"] not in want:
                    continue
                ls = lines_of(sh)
                if ls:
                    jobs.append({"target": str(Path(a.audio_dir) / f"{sh['shot_id']}_vo.wav"), "shot": sh["shot_id"], "lines": ls})
        if want - {j["shot"] for j in jobs}:
            die("no spoken line in shot(s): " + ", ".join(sorted(want - {j["shot"] for j in jobs})))
    else:
        die("give --shotlist + --audio-dir, or --text-file + --lang + --out")

    ready, other = [], []
    for j in jobs:
        plan = []
        for ln in j["lines"]:
            entry = kokoro_lang(ln["lang"])
            voice = pick_voice(ln, entry, bible, a.voice) if entry else ""
            if entry and not voice:
                die(f"'{ln.get('voice') or a.voice}' is not a Kokoro stock voice. Narration uses stock voices only (no voice "
                    f"cloning here). For {entry['name']} use one of: {', '.join(voices_for(entry['code']))}")
            plan.append((ln, entry, voice))
        if all(e for _, e, _ in plan):
            ready.append((j, plan))
        else:  # a shot is voiced whole or not at all: never half a shot in a wrong voice
            other += [{**ln, "shot": j["shot"], "target": j["target"]} for ln, e, _ in plan if not e]

    for j, plan in ready:
        desc = "; ".join(f"{e['lang']} {v}" for _, e, v in plan)
        print(f"{'PLAN' if a.check else 'VOICE'} {j['shot'] or 'narration'} -> {j['target']} ({desc})")
    for it in other:
        print(f"OTHER {it['shot'] or 'narration'} {it['lang']}: not a Kokoro language")
    if a.check:
        if other:
            print("\n" + fallback(other))
        return NOT_COVERED if other else 0

    made = []
    if ready:
        model, dev = load_engine(models, a.device, a.verify)
        rate = int(pins()["kokoro"]["sample_rate"])
        pipes: dict = {}
        for j, plan in ready:
            samples: list[float] = []
            for n, (ln, entry, voice) in enumerate(plan):
                if n:
                    samples += [0.0] * int(rate * max(0.0, a.gap))
                samples += synth(model, pipes, entry, voice, ln["text"], a.speed, models)
            secs = write_wav(Path(j["target"]), samples, rate)
            made.append((j, plan, secs))
            print(f"OK {j['target']}  {secs:.2f}s  ({dev})")
    if made and a.credits:
        k = pins()["kokoro"]
        used = sorted({v for _, plan, _ in made for _, _, v in plan})
        with Path(a.credits).open("a", encoding="utf-8") as fh:
            fh.write(f"\n- AI-generated voice-over: {k['name']} ({k['licence']}, {k['licence_source']}), stock voices "
                     f"{', '.join(used)}. {k['credit']}\n")
    if other:
        print("\n" + fallback(other))
        return NOT_COVERED
    return 0


if __name__ == "__main__":
    sys.exit(main())

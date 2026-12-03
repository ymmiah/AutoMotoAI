#!/usr/bin/env python3
"""Import a file the person made elsewhere (any provider) into the project, so the pipeline carries on.

Checks the file (resolution, fps, duration, audio rate), conforms it to the project (size, fps, 48 kHz
audio), puts it where the next stage looks for it, records it in the shot list (`assets` on the shot, and
`source: footage` for pictures and clips) and in CREDITS.md (provider, plan, licence note, AI-generated
label), and keeps the original under assets/imported/.

Where things go (so assemble.py / mix_audio.py find them without extra arguments):
  video  -> gen/video/<shot>.mp4        image -> gen/video/<shot>.png (a still shot, slow push-in) + original
  voice  -> audio/<shot>_vo.wav         sfx   -> audio/<shot>_sfx<N>.wav        music -> audio/music/<ID>.wav

Safety: the input must be an existing local file (URLs and option-like names are refused); names inside the
project are built from validated ids only; nothing is sent anywhere; the shot list is validated after the
edit and put back if it would become invalid. --dry-run checks and reports without changing anything.

Usage: import_asset.py <project-dir> --shot S01-01 --file <path> --kind video|image|voice|music|sfx
         [--provider <id or name>] [--plan free|paid|local|other] [--ai-generated yes|no]
         [--shotlist script/shotlist.json] [--sfx-index 1] [--music-id M1] [--dry-run]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ASPECTS, all_shots, die, ffprobe_json, load_json, need, run  # noqa: E402
import validate_shotlist  # noqa: E402

EXT = {"video": {".mp4", ".mov", ".mkv", ".webm", ".m4v"}, "image": {".png", ".jpg", ".jpeg", ".webp"},
       "voice": {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".aac"}}
EXT["music"] = EXT["sfx"] = EXT["voice"]
MAX_BYTES = 4 * 1024 ** 3
PROVIDERS = Path(__file__).resolve().parent.parent / "data" / "providers.json"


def provider_info(name: str) -> dict | None:
    try:
        data = json.loads(PROVIDERS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    key = name.strip().lower()
    for p in data["providers"]:
        if key in (p["id"].lower(), p["name"].lower()):
            return p
    return None


def commercial_status(info: dict | None, plan: str) -> tuple[str, str]:
    """(yes|no|check, note). Free-plan terms come from providers.json; unknown providers are 'check'."""
    if info is None:
        return "check", "Provider not in the providers list: confirm its terms yourself before commercial use."
    if plan == "local":
        return "check", f"Made locally: the licence of the model used applies. {info['commercial']}"
    if plan == "paid":
        return "check", f"Paid plan: {info['commercial']} (confirm your plan includes commercial rights)"
    fp = info.get("free_plan_commercial", "check")
    return fp, f"Free plan: {info['commercial']}"


def safe_input(raw: str) -> Path:
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        die("a URL was given; download the file yourself and pass the local path")
    if raw.startswith("-"):
        die("the file name must not start with '-'")
    p = Path(raw).expanduser()
    if not p.is_file():
        die(f"file not found: {raw}")
    p = p.resolve()
    return p


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe(p: Path, kind: str) -> tuple[dict, list[str], list[str]]:
    """Return (facts, problems, warnings)."""
    info = ffprobe_json(p)
    streams = info["streams"]
    v = next((s for s in streams if s["codec_type"] == "video"), None)
    a = next((s for s in streams if s["codec_type"] == "audio"), None)
    facts: dict = {"duration_s": round(float(info["format"].get("duration") or 0), 3)}
    problems: list[str] = []
    if kind in ("video", "image"):
        if not v:
            problems.append("no picture stream found")
        else:
            facts["width"], facts["height"] = int(v["width"]), int(v["height"])
            if kind == "video":
                num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
                facts["fps"] = round(float(num) / float(den or 1), 3) if float(den or 1) else 0.0
        facts["has_audio"] = bool(a)
    else:
        if not a:
            problems.append("no audio stream found")
        else:
            facts["sample_rate"] = int(a.get("sample_rate") or 0)
            facts["channels"] = int(a.get("channels") or 0)
    return facts, problems, []


def conform(src: Path, dst: Path, kind: str, size: tuple[int, int], fps: float, has_audio: bool, dur: float | None) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    fit = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
    if kind == "video":
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", src, "-vf", f"{fit},fps={fps}", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"]
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"] if has_audio else ["-an"]
        run(cmd + ["-movflags", "+faststart", dst])
    elif kind == "image":
        run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vf", fit, "-frames:v", "1", dst])
    else:
        ch = ["-ac", "2"] if kind == "music" else []
        run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn", "-ar", "48000", *ch, "-c:a", "pcm_s16le", dst])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project"); ap.add_argument("--shot", required=True); ap.add_argument("--file", required=True)
    ap.add_argument("--kind", required=True, choices=["video", "image", "voice", "music", "sfx"])
    ap.add_argument("--provider", default="unknown"); ap.add_argument("--plan", choices=["free", "paid", "local", "other"], default="other")
    ap.add_argument("--ai-generated", choices=["yes", "no"], default="yes")
    ap.add_argument("--shotlist", default="script/shotlist.json")
    ap.add_argument("--sfx-index", type=int, default=1); ap.add_argument("--music-id", default="M1")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    need("ffmpeg"); need("ffprobe")

    proj = Path(a.project).resolve()
    if not proj.is_dir():
        die(f"project folder not found: {a.project}")
    if not re.fullmatch(r"S[0-9]{2,3}-[0-9]{2,3}", a.shot):
        die("shot id must look like S01-01")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", a.music_id):
        die("music id: letters, digits, _ and - only")
    if not 1 <= a.sfx_index <= 99:
        die("sfx index must be 1-99")
    src = safe_input(a.file)
    if src.suffix.lower() not in EXT[a.kind]:
        die(f"a {a.kind} file must be one of {', '.join(sorted(EXT[a.kind]))} (got '{src.suffix}')")
    if src.stat().st_size > MAX_BYTES:
        die("file is larger than 4 GB")
    sl_path = (proj / a.shotlist).resolve()
    if proj not in sl_path.parents:
        die("the shot list must be inside the project folder")
    sl = load_json(sl_path)
    shot = next((s for s in all_shots(sl) if s["shot_id"] == a.shot), None)
    if shot is None:
        die(f"shot {a.shot} is not in {a.shotlist}")
    size = ASPECTS.get(sl["aspect"])
    if not size:
        die(f"unknown project aspect {sl['aspect']}")
    fps = float(sl["fps"])

    facts, problems, warns = probe(src, a.kind)
    if problems:
        die("; ".join(problems))
    if a.kind in ("video", "image"):
        sw, sh_ = facts["width"], facts["height"]
        if min(sw, sh_) < min(size) * 0.5:
            warns.append(f"low resolution: {sw}x{sh_} will be scaled up to {size[0]}x{size[1]} and look soft")
        src_ar, dst_ar = sw / sh_, size[0] / size[1]
        if abs(src_ar - dst_ar) / dst_ar > 0.15:
            cropped = 1 - (min(src_ar, dst_ar) / max(src_ar, dst_ar))
            warns.append(f"aspect {sw}:{sh_} differs from the project's {sl['aspect']}: about {cropped:.0%} will be cropped to fill the frame")
    if a.kind == "video":
        if abs(facts["fps"] - fps) > 0.5:
            warns.append(f"frame rate {facts['fps']} fps will be converted to {fps:g} fps")
        if facts["duration_s"] < shot["duration_s"] - 0.05:
            warns.append(f"clip is {facts['duration_s']:.1f}s, shorter than the planned {shot['duration_s']}s: the last frame will be held")
        elif facts["duration_s"] > shot["duration_s"] + 0.5:
            warns.append(f"clip is {facts['duration_s']:.1f}s, longer than the planned {shot['duration_s']}s: it will be trimmed in the assembly")
    if a.kind in ("voice", "music", "sfx") and facts.get("sample_rate", 48000) < 32000:
        warns.append(f"low sample rate ({facts['sample_rate']} Hz) will be resampled to 48 kHz; quality will not improve")

    info = provider_info(a.provider)
    cleared, lic_note = commercial_status(info, a.plan)
    pname = info["name"] if info else a.provider
    if cleared == "no":
        warns.append(f"NOT cleared for commercial use: {lic_note}")
    ai = a.ai_generated == "yes"

    dest = {"video": f"gen/video/{a.shot}.mp4", "image": f"gen/video/{a.shot}.png", "voice": f"audio/{a.shot}_vo.wav",
            "sfx": f"audio/{a.shot}_sfx{a.sfx_index}.wav", "music": f"audio/music/{a.music_id}.wav"}[a.kind]
    digest = sha256(src)
    keep = f"assets/imported/{a.shot}_{a.kind}_{digest[:8]}{src.suffix.lower()}"
    print(f"checked: {a.kind} {src.name}  {json.dumps(facts)}")
    for w in warns:
        print(f"WARNING: {w}")
    if a.dry_run:
        print(f"DRY RUN: would write {dest}, keep the original as {keep}, update {a.shotlist} and CREDITS.md. Nothing changed.")
        return 0

    out = proj / dest
    conform(src, out, a.kind, size, fps, bool(facts.get("has_audio")), None)
    (proj / keep).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, proj / keep)
    if a.kind == "image":  # also a copy among the generated stills (used as a start frame for image-to-video elsewhere)
        (proj / "gen/images").mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, proj / f"gen/images/{a.shot}{src.suffix.lower()}")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    asset = {"kind": a.kind, "file": dest, "provider": pname, "plan": a.plan, "ai_generated": ai, "commercial_cleared": cleared,
             "imported_at": stamp, "sha256": digest, "licence_note": lic_note[:400]}
    backup = sl_path.with_suffix(".json.bak")
    shutil.copy2(sl_path, backup)
    shot.setdefault("assets", [])
    shot["assets"] = [x for x in shot["assets"] if not (x["kind"] == a.kind and x["file"] == dest)] + [asset]
    if a.kind in ("video", "image"):
        shot["source"] = "footage"
        shot["footage"] = {"file": dest}
    tmp = sl_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(sl, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    errs: list[str] = []
    schema = load_json(validate_shotlist.SCHEMA_PATH)
    validate_shotlist.check(json.loads(tmp.read_text(encoding="utf-8")), schema, schema, "$", errs)
    if errs:
        tmp.unlink(missing_ok=True)
        shutil.copy2(backup, sl_path)
        die("the shot list would become invalid, nothing was changed there: " + "; ".join(errs[:3]))
    tmp.replace(sl_path)

    ledger = proj / "assets" / "imports.json"
    items = json.loads(ledger.read_text(encoding="utf-8")) if ledger.exists() else []
    items.append({"shot_id": a.shot, **asset, "original": keep})
    ledger.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    cp = proj / "CREDITS.md"
    line = (f"- {a.shot} ({a.kind}): {'AI-generated' if ai else 'made by the person (not AI)'} - {pname}, {a.plan} plan, imported {stamp[:10]}; "
            f"commercial use: {cleared}. {lic_note}\n")
    head = "" if cp.exists() and "## Imported assets" in cp.read_text(encoding="utf-8") else "\n## Imported assets (made outside Mewlith)\n"
    with cp.open("a", encoding="utf-8") as fh:
        fh.write(head + line)

    print(f"OK imported {a.kind} for {a.shot}: {dest}  (original kept: {keep})")
    print(f"shot list updated ({a.shotlist}; previous version: {backup.name}); CREDITS.md updated; provider: {pname}, plan: {a.plan}, "
          f"AI-generated: {'yes' if ai else 'no'}, commercial: {cleared}")
    print("Next: carry on with the pipeline (assemble -> colour -> audio -> loudnorm -> captions -> QC).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Shared helpers for the mewlith-director scripts (stdlib only)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

XFADE = {
    "dissolve": "dissolve", "fade_black": "fadeblack", "fade_white": "fadewhite",
    "wipe_left": "wipeleft", "wipe_right": "wiperight",
    "slide_left": "slideleft", "slide_right": "slideright",
}
ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}


def die(msg: str, code: int = 2) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def need(binary: str) -> str:
    p = shutil.which(binary)
    if not p:
        die(f"'{binary}' not found on PATH. Install FFmpeg (https://ffmpeg.org/download.html).")
    return p


def run(cmd: list[str], check: bool = True, quiet: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if check and r.returncode != 0:
        tail = "\n".join(r.stderr.strip().splitlines()[-12:])
        die(f"command failed ({r.returncode}): {' '.join(str(c) for c in cmd[:6])} ...\n{tail}", 1)
    return r


def ffprobe_json(path: Path) -> dict:
    r = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path])
    return json.loads(r.stdout)


def duration_of(path: Path) -> float:
    return float(ffprobe_json(path)["format"]["duration"])


def has_audio(path: Path) -> bool:
    return any(s.get("codec_type") == "audio" for s in ffprobe_json(path)["streams"])


def load_json(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        die(f"cannot read JSON {path}: {e}")
        raise


def all_shots(shotlist: dict) -> list[dict]:
    return [sh for sc in shotlist["scenes"] for sh in sc["shots"]]


def timeline(shotlist: dict) -> list[dict]:
    """Start/end of every shot on the final timeline, accounting for overlapping transitions.

    A non-cut transition_out of shot i overlaps the last d seconds of shot i with shot i+1,
    so shot i+1 starts d seconds earlier than the plain sum of durations.
    """
    shots = all_shots(shotlist)
    out, t = [], 0.0
    for i, sh in enumerate(shots):
        d = float(sh["duration_s"])
        out.append({"shot_id": sh["shot_id"], "start": round(t, 3), "end": round(t + d, 3),
                    "transition_out": sh.get("transition_out", {"type": "cut", "duration_s": 0})})
        tr = sh.get("transition_out", {"type": "cut", "duration_s": 0})
        overlap = float(tr.get("duration_s", 0)) if (tr.get("type", "cut") != "cut" and i < len(shots) - 1) else 0.0
        t += d - overlap
    return out


def total_duration(shotlist: dict) -> float:
    tl = timeline(shotlist)
    return tl[-1]["end"] if tl else 0.0


def hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        die(f"bad hex colour: {h}")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]

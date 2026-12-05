#!/usr/bin/env python3
"""Sync gate for a finished cut: every voice line sits inside its own shot, lines never overlap, captions follow the voice.

Measures, per shot with a voice file (<audio-dir>/<shot_id>_vo.wav):
  * where the line is placed (shot start + the same lead mix_audio.py uses: --vo-offset, or after the incoming transition),
  * where speech actually is inside the file (ffmpeg silencedetect), so the speech start/end on the cut's timeline,
  * the shot's own span and its clean span (outside the transitions into and out of it).
Fails when: a line starts before its shot, a line runs past its shot's clean end (into the transition / the next shot),
two lines overlap or leave less than --min-gap between them, a line runs past the end of the video, or (with --srt) a
caption cue that begins a line starts more than --max-drift from the speech, or a cue spans the break between two lines.

Usage: sync_check.py --timeline exports/x.mp4.timeline.json --shotlist script/shotlist.json --audio-dir audio
         [--srt captions/x.srt] [--out exports/x.sync.json] [--min-gap 0.15] [--max-drift 0.12]
Exit 0 = in sync, 3 = problems found (the report lists each one), 1 = bad input.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import all_shots, die, duration_of, load_json  # noqa: E402
from mix_audio import vo_lead  # noqa: E402


def speech_bounds(path: Path, floor_db: float = -40.0, min_sil: float = 0.2) -> tuple[float, float, float]:
    """(first speech, last speech, file length) in seconds inside a voice file."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",  # nosec B603 - fixed args, no shell
                        f"silencedetect=n={floor_db}dB:d={min_sil}", "-f", "null", "-"], capture_output=True, text=True)
    dur = duration_of(path)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    a = ends[0] if starts and starts[0] <= 0.02 and ends else 0.0
    b = dur
    if starts and starts[-1] > a and (len(ends) < len(starts) or ends[-1] >= dur - 0.02):
        b = starts[-1]
    return round(max(0.0, a), 3), round(max(a, b), 3), round(dur, 3)


def srt_cues(path: Path) -> list[tuple[float, float, str]]:
    def t(s: str) -> float:
        h, m, rest = s.strip().split(":")
        sec, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000
    cues = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        lines = block.strip().splitlines()
        for i, ln in enumerate(lines):
            if "-->" in ln:
                a, b = ln.split("-->")
                cues.append((t(a), t(b), " ".join(lines[i + 1:])))
                break
    return cues


def check(timeline: list[dict], shots: list[dict], audio_dir: Path, vo_offset: float = 0.15, min_gap: float = 0.15,
          max_drift: float = 0.12, cues: list[tuple[float, float, str]] | None = None) -> dict:
    by_id = {s["shot_id"]: s for s in shots}
    total = float(timeline[-1]["end"]) if timeline else 0.0
    rows, problems = [], []
    for i, t in enumerate(timeline):
        sid = t["shot_id"]
        inc = float((timeline[i - 1].get("transition_out") or {}).get("duration_s") or 0) if i else 0.0
        out = float((t.get("transition_out") or {}).get("duration_s") or 0) if i + 1 < len(timeline) else 0.0
        row = {"shot_id": sid, "shot_start": t["start"], "shot_end": t["end"],
               "clean_start": round(t["start"] + inc, 3), "clean_end": round(t["end"] - out, 3)}
        f = audio_dir / f"{sid}_vo.wav"
        sh = by_id.get(sid, {})
        if (sh.get("vo") or sh.get("dialogue")) and f.is_file():
            a, b, dur = speech_bounds(f)
            at = t["start"] + vo_lead(inc, vo_offset)
            row.update(voice_start=round(at, 3), voice_end=round(at + dur, 3), speech_start=round(at + a, 3), speech_end=round(at + b, 3))
            if row["speech_start"] < t["start"] - 0.01:
                problems.append(f"{sid}: the line starts {t['start'] - row['speech_start']:.2f} s before its shot")
            if row["speech_end"] > row["clean_end"] + 0.02:
                problems.append(f"{sid}: the line runs {row['speech_end'] - row['clean_end']:.2f} s past its shot"
                                + (" (into the transition)" if out and row["speech_end"] <= t["end"] else ""))
            if row["speech_end"] > total + 0.01:
                problems.append(f"{sid}: the line runs {row['speech_end'] - total:.2f} s past the end of the video")
        rows.append(row)
    spoken = [r for r in rows if "speech_start" in r]
    overlaps = 0
    for p, n in zip(spoken, spoken[1:]):
        gap = round(n["speech_start"] - p["speech_end"], 3)
        p["gap_to_next"] = gap
        if gap < 0:
            overlaps += 1
            problems.append(f"{p['shot_id']} and {n['shot_id']}: the lines overlap by {-gap:.2f} s")
        elif gap < min_gap - 0.005:
            problems.append(f"{p['shot_id']} and {n['shot_id']}: only {gap:.2f} s between the lines (want {min_gap:.2f} s)")
    drift = None
    if cues is not None:
        drift = 0.0
        for k, r in enumerate(spoken):
            near = [c for c in cues if abs(c[0] - r["speech_start"]) <= 0.8]
            if not near:
                problems.append(f"{r['shot_id']}: no caption starts with the line")
                continue
            c = min(near, key=lambda c: abs(c[0] - r["speech_start"]))
            d = round(c[0] - r["speech_start"], 3)
            r["caption_drift"] = d
            drift = max(drift, abs(d))
            if abs(d) > max_drift:
                problems.append(f"{r['shot_id']}: the caption starts {abs(d) * 1000:.0f} ms {'after' if d > 0 else 'before'} the voice")
        for c in cues:
            for p, n in zip(spoken, spoken[1:]):
                if c[0] < p["speech_end"] - 0.05 and c[1] > n["speech_start"] + 0.05:
                    problems.append(f"a caption (\"{c[2][:40]}\") spans the break between {p['shot_id']} and {n['shot_id']}")
    return {"ok": not problems, "overlaps": overlaps, "max_caption_drift_s": drift, "shots": rows, "problems": problems,
            "rules": {"min_gap_s": min_gap, "max_caption_drift_s": max_drift, "vo_offset_s": vo_offset}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--shotlist", required=True)
    ap.add_argument("--audio-dir", required=True)
    ap.add_argument("--srt", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--vo-offset", type=float, default=0.15)
    ap.add_argument("--min-gap", type=float, default=0.15)
    ap.add_argument("--max-drift", type=float, default=0.12)
    a = ap.parse_args()
    tl = load_json(Path(a.timeline))
    if not isinstance(tl, list) or not tl:
        die("the timeline has no shots")
    cues = srt_cues(Path(a.srt)) if a.srt else None
    rep = check(tl, all_shots(load_json(Path(a.shotlist))), Path(a.audio_dir), a.vo_offset, a.min_gap, a.max_drift, cues)
    text = json.dumps(rep, indent=1, ensure_ascii=False)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if rep["ok"] else 3


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Label a finished video as AI-generated: container metadata (always) + an optional on-screen label.

Why: several jurisdictions require disclosure of AI-generated or manipulated media (see sections/legal.md:
EU AI Act Art. 50 from 2 Aug 2026, China's labelling measures + GB 45438-2025, US state laws). Labelling by
default is the safe worldwide behaviour, and it costs nothing. This tool never claims legal compliance for you.

* Metadata: written without re-encoding (stream copy): title is kept; `comment` + `ai_generated=true` +
  `ai_disclosure=<text>` are added (MP4/MOV tags; MKV/WebM carry them as ordinary tags).
* On-screen label (--visible start|always|none, default none): a small text box. Text height is at least 5% of
  the short edge and it is shown for at least 2 s at the start (the shape China's rules ask for) - use it for
  realistic people, cloned or synthetic voices, news-like content, and for China-bound platforms.
  The text defaults to "AI-generated"; pass --text in the viewer's language (any script; font chosen by script).
* --credits CREDITS.md appends a one-line record of what was applied.

Usage: ai_label.py in.mp4 out.mp4 [--visible none|start|always] [--seconds 3] [--text "AI-generated"]
                   [--position bl|tl|br|tr|bc|tc] [--detail "voice cloned with consent"] [--credits CREDITS.md]
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import die, ffprobe_json, need  # noqa: E402
import brand_mark  # noqa: E402

DEFAULT_TEXT = "AI-generated"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src"); ap.add_argument("dst")
    ap.add_argument("--visible", choices=["none", "start", "always"], default="none")
    ap.add_argument("--seconds", type=float, default=3.0, help="how long the label shows with --visible start (min 2)")
    ap.add_argument("--text", default=DEFAULT_TEXT); ap.add_argument("--lang", default="")
    ap.add_argument("--position", choices=["bl", "tl", "br", "tr", "bc", "tc"], default="bl")
    ap.add_argument("--detail", default="", help="extra disclosure for the metadata, e.g. 'voice cloned with consent of <name>'")
    ap.add_argument("--credits", help="CREDITS.md to append a record to")
    a = ap.parse_args()
    need("ffmpeg"); need("ffprobe")
    src, dst = Path(a.src).resolve(), Path(a.dst).resolve()
    if src == dst:
        die("output must be a different file from the input")
    disclosure = DEFAULT_TEXT if a.text == DEFAULT_TEXT else f"{DEFAULT_TEXT} / {a.text}"
    if a.detail:
        disclosure += f" - {a.detail}"
    meta = ["-metadata", f"comment={disclosure}", "-metadata", "ai_generated=true", "-metadata", f"ai_disclosure={disclosure}"]
    movflags = ["-movflags", "use_metadata_tags+faststart"] if dst.suffix.lower() in (".mp4", ".mov", ".m4v") else []
    if a.visible == "none":
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-map", "0", "-c", "copy", *meta, *movflags, str(dst)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        mode = "metadata only"
    else:
        vs = [s for s in ffprobe_json(src)["streams"] if s["codec_type"] == "video"][0]
        W, H = int(vs["width"]), int(vs["height"])
        short = min(W, H)
        size = max(18, round(short * 0.055))                          # text height >= 5% of the short edge
        secs = max(2.0, a.seconds)
        tmp = Path(tempfile.mkdtemp(prefix="ailabel_"))
        try:
            font = brand_mark.font_file(a.text, None, a.lang)
            shutil.copy(font, tmp / ("lab" + font.suffix.lower()))
            (tmp / "lab.txt").write_text(a.text, encoding="utf-8")
            pos = "tl" if a.position in ("tl",) else a.position
            x, y = brand_mark.xy(pos, W, H, True)
            en = "" if a.visible == "always" else f":enable='lt(t,{secs})'"
            vf = (f"drawtext=fontfile=lab{font.suffix.lower()}:textfile=lab.txt:fontsize={size}:fontcolor=white:"
                  f"box=1:boxcolor=black@0.55:boxborderw={size // 3}:x={x}:y={y}{en}")
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", vf, "-map", "0:v", "-map", "0:a?", "-c:v", "libx264",
                   "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", *meta, *movflags, str(dst)]
            r = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        mode = f"metadata + on-screen label ({a.visible}, {size}px)"
    if r.returncode != 0:
        die("ffmpeg failed:\n" + r.stderr[-500:], 1)
    if a.credits:
        p = Path(a.credits)
        line = f"- AI-generated label applied {date.today().isoformat()}: {mode}; text: \"{a.text}\"\n"
        with p.open("a", encoding="utf-8") as fh:
            fh.write(line if p.exists() and p.stat().st_size else "# CREDITS\n\n" + line)
    print(f"OK {dst}  ({mode})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

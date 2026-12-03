#!/usr/bin/env python3
"""Add the small corner mark (default "Y.M.M.") to a video, placed inside the platform-safe area.

9:16: top-left at ~14% of the height (below the top 250 px UI zone). 16:9 / 1:1: top-left with a 3% margin.
Font comes from fontconfig (Noto Sans by default). Opacity default 0.75. Video is re-encoded once (CRF 18); audio copied.
Usage: brand_mark.py in.mp4 out.mp4 [--text "Y.M.M."] [--corner tl|tr|bl|br] [--opacity 0.75] [--font-family "Noto Sans"]
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import die, ffprobe_json, need  # noqa: E402
import _fonts  # noqa: E402


FALLBACK = ("Noto Sans", "DejaVu Sans", "Arial", "Segoe UI", "Helvetica", "Liberation Sans")


def font_file(family: str) -> Path:
    if shutil.which("fc-match"):
        r = subprocess.run(["fc-match", "-f", "%{file}", f"{family}:bold"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout and Path(r.stdout).is_file():
            return Path(r.stdout)
    for fam in (family, *FALLBACK):  # Windows/macOS: read the font files directly
        f = _fonts.find(fam, "YM.")
        if f:
            return f
    die(f"no font found for the mark (tried {family} and {', '.join(FALLBACK)})")
    raise SystemExit(2)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("src"); ap.add_argument("dst")
    ap.add_argument("--text", default="Y.M.M."); ap.add_argument("--corner", choices=["tl", "tr", "bl", "br"], default="tl")
    ap.add_argument("--opacity", type=float, default=0.75); ap.add_argument("--font-family", default="Noto Sans")
    a = ap.parse_args(); need("ffmpeg")
    vs = [s for s in ffprobe_json(Path(a.src))["streams"] if s["codec_type"] == "video"][0]
    W, H = int(vs["width"]), int(vs["height"])
    size = max(18, round(min(W, H) * 0.03)); m = round(min(W, H) * 0.04)
    top = round(H * 0.14) if H > W else m                    # below the 9:16 top UI zone
    bottom = round(H * 0.22) if H > W else m                 # above the 9:16 bottom UI zone
    x = {"tl": f"{m}", "bl": f"{m}", "tr": f"w-tw-{m}", "br": f"w-tw-{m}"}[a.corner]
    y = {"tl": f"{top}", "tr": f"{top}", "bl": f"h-th-{bottom}", "br": f"h-th-{bottom}"}[a.corner]
    text = a.text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019")
    tmp = Path(tempfile.mkdtemp(prefix="mark_"))
    font = font_file(a.font_family)
    shutil.copy(font, tmp / ("mark" + font.suffix.lower()))  # relative font path: no drive-letter escaping on Windows
    vf = (f"drawtext=fontfile=mark{font.suffix.lower()}:text='{text}':fontsize={size}:fontcolor=white@{a.opacity}:"
          f"shadowcolor=black@0.5:shadowx=2:shadowy=2:x={x}:y={y}")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(Path(a.src).resolve()), "-vf", vf, "-c:v", "libx264", "-crf", "18",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", str(Path(a.dst).resolve())], cwd=tmp, capture_output=True, text=True)
    shutil.rmtree(tmp, ignore_errors=True)
    if r.returncode != 0:
        die("ffmpeg failed:\n" + r.stderr[-500:])
    print(f"OK {a.dst}  (mark '{a.text}' at {a.corner}, {size}px)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

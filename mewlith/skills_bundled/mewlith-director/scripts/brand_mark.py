#!/usr/bin/env python3
"""Add the person's own corner mark (text or logo image) to a video, inside the platform-safe area.

There is NO default mark: it is off unless the person configures it - either per project in
`<project>/brand.json` (written by init_project.py --mark-text/--mark-logo) or with flags here.
Text can be in any script (Bengali, Arabic, Thai, CJK ...): the font is chosen by script (see _scripts.py).

brand.json:  {"text": "My Studio", "logo": "assets/logo.png", "position": "tl", "opacity": 0.75, "scale": 0.03}
  text / logo : one or both; logo is a PNG (transparent background recommended); relative paths are
                resolved against the folder holding brand.json
  position    : tl tr bl br tc bc c         opacity: 0..1        scale: text height / logo width as a share of the short edge
                                                                    (defaults: text 0.03, logo 0.12)
9:16 keeps clear of the top 14% and bottom 22% (platform UI); 16:9 and 1:1 use a 4% margin.
Video is re-encoded once (CRF 18); audio is copied. Without any mark configured: prints SKIPPED, writes nothing, exit 0.

Usage: brand_mark.py in.mp4 out.mp4 [--config brand.json] [--text "..."] [--logo logo.png] [--position tl]
                     [--opacity 0.75] [--scale 0.03] [--font-family "Noto Sans"]
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import die, ffprobe_json, need  # noqa: E402
import _fonts  # noqa: E402
import _scripts  # noqa: E402

POSITIONS = ("tl", "tr", "bl", "br", "tc", "bc", "c")


def load_config(path: Path | None) -> dict:
    if not path:
        return {}
    try:
        cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        die(f"cannot read brand config {path}: {e}")
        raise
    if not isinstance(cfg, dict):
        die("brand config must be a JSON object")
    base = Path(path).resolve().parent
    if cfg.get("logo") and not Path(cfg["logo"]).is_absolute():
        cfg["logo"] = str(base / cfg["logo"])
    return cfg


def validate(cfg: dict) -> dict:
    pos = cfg.get("position", "tl")
    if pos not in POSITIONS:
        die(f"position must be one of {', '.join(POSITIONS)}")
    try:
        op = float(cfg.get("opacity", 0.75))
    except (TypeError, ValueError):
        die("opacity must be a number between 0 and 1"); raise
    if not 0 <= op <= 1:
        die("opacity must be between 0 and 1")
    sc = cfg.get("scale")
    if sc is not None and not 0.01 <= float(sc) <= 0.5:
        die("scale must be between 0.01 and 0.5")
    if cfg.get("logo") and not Path(cfg["logo"]).is_file():
        die(f"logo file not found: {cfg['logo']}")
    return {**cfg, "position": pos, "opacity": op}


def font_file(text: str, family: str | None, lang: str = "") -> Path:
    """A font file that covers every character of the mark (any script)."""
    chars = "".join(ch for ch in text if not ch.isspace())
    if family:
        f = _fonts.find(family, chars)
        if f:
            return f
        die(f"font '{family}' not found or it does not cover the mark text. Install a font that covers it, or leave --font-family out.")
    counts = _scripts.detect(text, lang) or {"latin": 1}
    primary = max(counts, key=counts.get)
    for fam in _scripts.font_candidates(primary, lang):
        f = _fonts.find(fam, chars)
        if f:
            return f
    hit = _fonts.any_covering(chars)
    if hit:
        return hit[1]
    die(f"no installed font covers the mark text. {_scripts.noto_install_hint(primary, lang)}")
    raise SystemExit(2)


def xy(position: str, W: int, H: int, text_mode: bool) -> tuple[str, str]:
    m = round(min(W, H) * 0.04)
    top = round(H * 0.14) if H > W else m                    # below the 9:16 top UI zone
    bottom = round(H * 0.22) if H > W else m                 # above the 9:16 bottom UI zone
    w, h = ("tw", "th") if text_mode else ("w", "h")
    W_, H_ = ("w", "h") if text_mode else ("W", "H")
    xs = {"tl": f"{m}", "bl": f"{m}", "tr": f"{W_}-{w}-{m}", "br": f"{W_}-{w}-{m}", "tc": f"({W_}-{w})/2", "bc": f"({W_}-{w})/2", "c": f"({W_}-{w})/2"}
    ys = {"tl": f"{top}", "tr": f"{top}", "tc": f"{top}", "bl": f"{H_}-{h}-{bottom}", "br": f"{H_}-{h}-{bottom}", "bc": f"{H_}-{h}-{bottom}", "c": f"({H_}-{h})/2"}
    return xs[position], ys[position]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src"); ap.add_argument("dst")
    ap.add_argument("--config", help="brand.json (per-project mark settings)")
    ap.add_argument("--text"); ap.add_argument("--logo"); ap.add_argument("--position", choices=POSITIONS)
    ap.add_argument("--opacity", type=float); ap.add_argument("--scale", type=float)
    ap.add_argument("--font-family"); ap.add_argument("--lang", default="")
    a = ap.parse_args()
    cfg = load_config(Path(a.config) if a.config else None)
    for k in ("text", "logo", "position", "opacity", "scale"):
        if getattr(a, k) is not None:
            cfg[k] = getattr(a, k)
    if a.font_family:
        cfg["font_family"] = a.font_family
    if not (cfg.get("text") or cfg.get("logo")):
        print("SKIPPED: no brand mark is configured (set text or logo in brand.json, or pass --text/--logo). Nothing written.")
        return 0
    cfg = validate(cfg)
    need("ffmpeg"); need("ffprobe")
    vs = [s for s in ffprobe_json(Path(a.src))["streams"] if s["codec_type"] == "video"][0]
    W, H = int(vs["width"]), int(vs["height"])
    short = min(W, H)
    tmp = Path(tempfile.mkdtemp(prefix="mark_"))
    inputs = ["-i", str(Path(a.src).resolve())]
    chain: list[str] = []
    cur = "0:v"
    try:
        if cfg.get("logo"):
            lw = max(16, round(short * float(cfg.get("scale") or 0.12)))
            shutil.copy(cfg["logo"], tmp / ("logo" + Path(cfg["logo"]).suffix.lower()))
            inputs += ["-i", "logo" + Path(cfg["logo"]).suffix.lower()]
            x, y = xy(cfg["position"], W, H, False)
            chain.append(f"[1:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={cfg['opacity']}[lg]")
            chain.append(f"[{cur}][lg]overlay=x={x}:y={y}[v1]")
            cur = "v1"
        if cfg.get("text"):
            size = max(18, round(short * (float(cfg["scale"]) if (cfg.get("scale") and not cfg.get("logo")) else 0.03)))
            font = font_file(cfg["text"], cfg.get("font_family"), cfg.get("lang", a.lang))
            shutil.copy(font, tmp / ("mark" + font.suffix.lower()))  # relative path: no drive-letter escaping on Windows
            (tmp / "mark.txt").write_text(cfg["text"], encoding="utf-8")  # textfile= avoids all quoting/escaping problems
            tx, ty = xy(cfg["position"], W, H, True)
            if cfg.get("logo"):  # text under the logo
                ty = f"{ty}+{round(short * 0.12) + size // 2}" if cfg["position"] in ("tl", "tr", "tc") else ty
            chain.append(f"[{cur}]drawtext=fontfile=mark{font.suffix.lower()}:textfile=mark.txt:fontsize={size}:"
                         f"fontcolor=white@{cfg['opacity']}:shadowcolor=black@0.5:shadowx=2:shadowy=2:x={tx}:y={ty}[v2]")
            cur = "v2"
        cmd = ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(chain), "-map", f"[{cur}]", "-map", "0:a?",
               "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", str(Path(a.dst).resolve())]
        r = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if r.returncode != 0:
        die("ffmpeg failed:\n" + r.stderr[-500:])
    what = " + ".join(x for x in (f"text '{cfg.get('text')}'" if cfg.get("text") else "", "logo" if cfg.get("logo") else "") if x)
    print(f"OK {a.dst}  (mark: {what} at {cfg['position']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

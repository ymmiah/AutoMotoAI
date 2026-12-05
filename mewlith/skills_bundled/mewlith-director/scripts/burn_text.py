#!/usr/bin/env python3
"""Burn text and titles into a video: each item has its own words, timing, place, size, colour and style.

The list is JSON: {"items": [{"text": "Hello", "start": 0.5, "end": 3.0, "pos": "bc", "size": 7,
"color": "#ffffff", "style": "title"}]}
* pos: tl tc tr / ml mc mr / bl bc br (top/middle/bottom, left/centre/right), inside a 5% safe margin.
  The bottom row sits 20% up, above the captions band, so titles and captions never collide.
* size: font size as a percentage of the video height (2 to 20).
* style: title (bold, outlined), subtitle (on a dark box), lower (lower third: bold on a dark band), plain.
Fonts are picked the same way as burn_captions.py (a font that really covers the characters; none = exit 4).
Rendered through libass with PlayRes = the real video size, so every number is in real pixels. Text is never
interpreted as ASS codes ({ } and backslashes are neutralised).

Usage: burn_text.py in.mp4 text.json out.mp4
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import die, ffprobe_json, need  # noqa: E402
import burn_captions as bc  # noqa: E402  (font planning shared with the captions)

ALIGN = {"bl": 1, "bc": 2, "br": 3, "ml": 4, "mc": 5, "mr": 6, "tl": 7, "tc": 8, "tr": 9}
STYLES = ("title", "subtitle", "lower", "plain")


def ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def ass_colour(hexcol: str) -> str:
    h = hexcol.lstrip("#")
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        h = "ffffff"
    return f"&H{h[4:6]}{h[2:4]}{h[0:2]}&".upper()


def esc(text: str, rtl: bool) -> str:
    x = text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\r", "")
    if rtl:
        x = "\n".join("\u200f" + ln for ln in x.split("\n"))
    return x.replace("\n", "\\N")


def main() -> int:
    if len(sys.argv) != 4:
        die(__doc__)
    video, spec, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]).resolve()
    need("ffmpeg"); need("ffprobe")
    items = [i for i in json.loads(spec.read_text(encoding="utf-8")).get("items", []) if str(i.get("text", "")).strip()]
    if not items:
        shutil.copy(video, out)
        print(f"OK {out}  (no text items: copied)")
        return 0
    conf = subprocess.run(["ffmpeg", "-hide_banner", "-buildconf"], capture_output=True, text=True).stdout
    if "--enable-libass" not in conf:
        die("this ffmpeg lacks libass, so text cannot be burnt in. Use a full ffmpeg build.")
    alltext = "".join(str(i["text"]) for i in items)
    pl = bc.plan(alltext, "")
    missing = [sc for sc, f in pl["fonts"].items() if f is None]
    if missing:
        for sc in missing:
            print(f"NO FONT covers the {sc} characters used. " + bc._scripts.noto_install_hint(sc, ""), file=sys.stderr)
        return 4
    font = pl["fonts"][pl["primary"]]
    vs = [s for s in ffprobe_json(video)["streams"] if s["codec_type"] == "video"][0]
    W, H = int(vs["width"]), int(vs["height"])
    mx, my = round(W * 0.05), round(H * 0.05)
    styles = []
    for name in STYLES:
        box = name in ("subtitle", "lower")
        bold = 0 if name in ("subtitle", "plain") else 1
        border, outline, shadow = (3, max(6, H // 90), 0) if box else (1, max(2, H // 300) if name == "title" else 1, 1 if name == "title" else 0)
        back = "&H70000000" if box else "&H80000000"
        outline_col = back if box else "&H00000000"
        styles.append(f"Style: {name},{font},{max(16, H // 14)},&H00FFFFFF,&H00FFFFFF,{outline_col},{back},{bold},0,0,0,100,100,0,0,"
                      f"{border},{outline},{shadow},2,{mx},{mx},{my},1")
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
            "MarginR, MarginV, Encoding\n" + "\n".join(styles) +
            "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    events = []
    for n, i in enumerate(items):
        style = i.get("style") if i.get("style") in STYLES else "title"
        size = max(12, round(H * max(2.0, min(20.0, float(i.get("size", 7)))) / 100))
        an = ALIGN.get(i.get("pos"), 2)
        fade = min(250, int((float(i["end"]) - float(i["start"])) * 250))
        tags = f"{{\\an{an}\\fs{size}\\c{ass_colour(str(i.get('color', '#ffffff')))}\\fad({fade},{fade})}}"
        mv = round(H * 0.2) if an in (1, 2, 3) else 0  # bottom row: above the captions
        events.append(f"Dialogue: {n},{ass_time(float(i['start']))},{ass_time(float(i['end']))},{style},,0,0,{mv},,{tags}{esc(str(i['text']), pl['rtl'])}")
    tmp = Path(tempfile.mkdtemp(prefix="text_"))
    try:
        (tmp / "text.ass").write_text(head + "\n".join(events) + "\n", encoding="utf-8")
        vf = "ass=text.ass"
        used = {f for f in pl["fonts"].values() if f}
        if any(f in bc.FONT_FILES for f in used):  # no fontconfig: hand libass the exact files by a relative path
            (tmp / "fonts").mkdir(exist_ok=True)
            for f in used:
                if f in bc.FONT_FILES:
                    shutil.copy(bc.FONT_FILES[f], tmp / "fonts" / bc.FONT_FILES[f].name)
            vf = "ass=text.ass:fontsdir=fonts"
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vf", vf, "-c:v", "libx264", "-crf", "18",
                            "-pix_fmt", "yuv420p", "-c:a", "copy", str(out)], cwd=tmp, capture_output=True, text=True)
        if r.returncode != 0:
            die("ffmpeg failed:\n" + r.stderr[-500:], 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"OK {out}  ({len(items)} text item{'s' if len(items) != 1 else ''}, font {font})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

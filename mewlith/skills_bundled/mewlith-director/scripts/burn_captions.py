#!/usr/bin/env python3
"""Burn captions into a video, for any writing system (script-aware font check, wrapping and RTL).

* Reads .srt or .vtt. Detects the scripts used (Latin, Cyrillic, Greek, Arabic/Persian/Urdu, Hebrew,
  Devanagari, Bengali, Gurmukhi, Gujarati, Tamil, Telugu, Kannada, Malayalam, Sinhala, Thai, Lao, Khmer,
  Myanmar, Tibetan, Ethiopic, Armenian, Georgian, Hangul, Kana, Han) - see _scripts.py.
* Picks a font that REALLY covers the characters (Noto family first, other installed covering fonts next).
  No covering font = STOP (exit 4) and name the free Noto font to install - never render tofu boxes silently.
* Needs ffmpeg built with libass + harfbuzz (complex-script shaping); checked and reported. libass applies the
  Unicode bidi algorithm; RTL cues get a right-to-left mark so a line that starts with a number or a Latin
  word keeps the right base direction. ALWAYS look at the --grab frame for RTL and Indic scripts.
* Keeps the line breaks written in the .srt/.vtt (up to 3 lines, each within the line length + 25%), so a
  hand-broken caption stays as written; other cues (or --rewrap) are wrapped to <=2 lines using a script-aware line length (Latin ~32, Indic ~28, Arabic ~28, Thai ~26, CJK ~16
  full-width characters). Text without spaces (CJK, Thai, Lao, Khmer, Myanmar) breaks between characters and
  keeps closing punctuation off the start of a line. Keeps captions inside the vertical safe zone.
* Han characters are shared by Chinese/Japanese/Korean: pass --lang zh-Hans | zh-Hant | ja | ko (or let kana/
  hangul decide).
* Religious-text rule: never type sacred text of any faith from memory - captions for it come from user-supplied
  text with a reference.

Usage: burn_captions.py in.mp4 captions.srt out.mp4 [--lang <code>] [--size 54] [--grab 2.0] [--check-only]
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ASPECTS, die, ffprobe_json, need, run  # noqa: E402
import _fonts  # noqa: E402
import _scripts  # noqa: E402

HAVE_FC = shutil.which("fc-list") is not None  # Linux; Windows/macOS read the font files directly (_fonts)
FONT_FILES: dict[str, Path] = {}  # family -> file, when found without fontconfig (handed to libass via fontsdir)

def parse_cues(text: str) -> list[tuple[str, str, str]]:
    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    cues = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [l for l in block.split("\n") if l.strip()]
        for i, l in enumerate(lines):
            m = re.match(r"(\d+:)?(\d\d):(\d\d)[.,](\d{3})\s*-->\s*(\d+:)?(\d\d):(\d\d)[.,](\d{3})", l.strip())
            if m:
                g = m.groups()
                t0 = f"{int((g[0] or '0:')[:-1]):02d}:{g[1]}:{g[2]},{g[3]}"
                t1 = f"{int((g[4] or '0:')[:-1]):02d}:{g[5]}:{g[6]},{g[7]}"
                cues.append((t0, t1, "\n".join(" ".join(x.split()) for x in lines[i + 1:])))
                break
    return cues


def family_covers(family: str, chars: str) -> bool:
    if not HAVE_FC:
        f = _fonts.find(family, chars)
        if f:
            FONT_FILES[family] = f
        return f is not None
    cps = " ".join(f"{ord(c):04x}" for c in sorted(set(chars)) if not c.isspace())
    r = subprocess.run(["fc-list", f"{family}:charset={cps}", "family"], capture_output=True, text=True)
    return r.returncode == 0 and bool(r.stdout.strip())


def pick_font(script: str, chars: str, lang: str | None) -> str | None:
    for fam in _scripts.font_candidates(script, lang or ""):
        if family_covers(fam, chars):
            return fam
    if not HAVE_FC:
        hit = _fonts.any_covering(chars)
        if hit:
            FONT_FILES[hit[0]] = hit[1]
            return hit[0]
        return None
    r = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True)
    for fam in sorted({l.split(",")[0].strip() for l in r.stdout.splitlines() if l.strip()}):
        if family_covers(fam, chars):
            return fam
    return None


def plan(alltext: str, lang: str = "") -> dict:
    """Decide script, direction, line width and font per script. Pure given the installed fonts."""
    counts = _scripts.detect(alltext, lang)
    if not counts:
        counts = {"latin": 1}
    hint = (lang or "").lower().split("-")[0]
    primary = max(counts, key=counts.get)
    forced = _scripts.LANG_SCRIPT.get(hint)
    if forced in counts:
        primary = forced
    if primary == "latin" and len(counts) > 1:  # prefer the non-Latin script when it is substantial
        non_latin = {k: v for k, v in counts.items() if k != "latin"}
        if sum(non_latin.values()) >= 0.2 * counts["latin"]:
            primary = max(non_latin, key=non_latin.get)
    fonts: dict[str, str | None] = {}
    for sc in counts:
        chars = "".join(ch for ch in alltext if _scripts.detect(ch, lang).get(sc))
        fonts[sc] = pick_font(sc, chars or "A", lang)
    return {"scripts": counts, "primary": primary, "rtl": _scripts.is_rtl(primary), "cpl": _scripts.lines_width(counts),
            "nospace": bool(_scripts.SCRIPTS[primary].get("nospace")), "fonts": fonts}


def font_runs(line: str, fonts: dict[str, str | None], default: str) -> str:
    """Tag each run of a caption line with the font that covers its writing system (libass {\\fn...}), so a Bangla line with
    English words shows the Bangla in Noto Sans Bengali and the English in the Latin font. Neutral characters stay in the
    current run. Nothing is added when every script uses the same font."""
    if len({f for f in fonts.values() if f} | {default}) < 2:
        return line
    out, cur, buf = [], default, ""
    for ch in line:
        sc = _scripts._script_of(ord(ch))
        want = (fonts.get(sc) or default) if sc else cur
        if want != cur:
            if buf:
                out.append(buf)
                buf = ""
            out.append("{\\fn" + want + "}")
            cur = want
        buf += ch
    out.append(buf)
    return "".join(out)


def font_line(line: str, fonts: dict[str, str | None], default: str) -> str:
    """font_runs for one caption line, back to the default font at its end (the next line starts from it)."""
    tagged = font_runs(line, fonts, default)
    return tagged + "{\\fn" + default + "}" if tagged != line else line


def _line_width(line: str, nospace: bool) -> int:
    return sum(_scripts._width(c) for c in line) if nospace else len(line)


def layout_cue(text: str, width: int, nospace: bool, rewrap: bool = False) -> str:
    """The author's line breaks when they fit (<=3 lines, each <= width + 25%); otherwise script-aware wrapping."""
    rows = [r.strip() for r in text.split("\n") if r.strip()]
    limit = width * (2 if nospace else 1) * 1.25
    if not rewrap and 1 < len(rows) <= 3 and all(_line_width(r, nospace) <= limit for r in rows):
        return "\n".join(rows)
    return _scripts.wrap(("" if nospace else " ").join(rows), width, nospace=nospace)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("captions"); ap.add_argument("out")
    ap.add_argument("--lang", default="", help="language code (bn, ur, ar, fa, he, hi, th, zh-Hans, zh-Hant, ja, ko, ...); resolves Urdu vs Arabic and CJK Han")
    ap.add_argument("--font-family", help="force this family; stops (exit 4) if it does not cover the characters used")
    ap.add_argument("--size", type=int, default=0, help="font size px at output resolution (default: 5%% of the short edge)")
    ap.add_argument("--scale", type=float, default=1.0, help="multiply the default font size (0.6 to 2.0), used when --size is not given")
    ap.add_argument("--style", choices=("classic", "box"), default="classic", help="classic = white with a dark outline; box = white on a dark box")
    ap.add_argument("--grab", type=float, help="also write <out>.grab.png of the rendered frame at this time")
    ap.add_argument("--check-only", action="store_true", help="only check fonts + libass, do not render")
    ap.add_argument("--rewrap", action="store_true", help="ignore the line breaks in the captions file and wrap every cue")
    a = ap.parse_args()
    need("ffmpeg"); need("ffprobe")

    conf = subprocess.run(["ffmpeg", "-hide_banner", "-buildconf"], capture_output=True, text=True).stdout
    for need_flag in ("--enable-libass", "--enable-libharfbuzz"):
        if need_flag not in conf:
            die(f"this ffmpeg lacks {need_flag}; complex-script captions (Bangla/Arabic) would render wrongly. Use a full ffmpeg build.")

    cues = parse_cues(Path(a.captions).read_text(encoding="utf-8"))
    if not cues:
        die("no cues found in captions file")
    alltext = "".join(c[2] for c in cues)
    pl = plan(alltext, a.lang)
    primary = pl["primary"]
    print(f"scripts found: {sorted(pl['scripts'])}  | primary: {primary}{'  (right-to-left)' if pl['rtl'] else ''}")
    missing = [sc for sc, f in pl["fonts"].items() if f is None]
    if a.font_family:
        chars = "".join(ch for ch in alltext if not ch.isspace())
        if not family_covers(a.font_family, chars or "A"):
            print(f"font '{a.font_family}' does not cover the characters used. " + _scripts.noto_install_hint(primary, a.lang), file=sys.stderr)
            return 4
        pl["fonts"] = {sc: a.font_family for sc in pl["fonts"]}
        missing = []
    elif missing:
        for sc in missing:
            print(f"NO FONT covers the {sc} characters used. " + _scripts.noto_install_hint(sc, a.lang), file=sys.stderr)
        return 4
    font = pl["fonts"][primary]
    extra = sorted({f for sc, f in pl["fonts"].items() if f and f != font})
    print(f"font: {font}" + (f"  (+ {', '.join(extra)} for the other scripts)" if extra else "") + "  (libass+harfbuzz present)")
    if a.check_only:
        return 0

    vs = [s for s in ffprobe_json(Path(a.video))["streams"] if s["codec_type"] == "video"][0]
    W, H = int(vs["width"]), int(vs["height"])
    sc = max(0.6, min(2.0, a.scale))
    size = a.size or max(round(28 * sc), round(min(W, H) * 0.05 * sc))
    portrait = H > W
    width = pl["cpl"]
    margin_v = round(H * 400 / 1920) if portrait else round(H * 0.07)
    margin_lr = round(W * 0.07)
    tmp = Path(tempfile.mkdtemp(prefix="caps_"))
    # Write ASS ourselves with PlayRes = real output size, so every number below is in real pixels.
    # (ffmpeg's own SRT->ASS conversion uses a 384x288 canvas: sizes/margins there silently scale ~6.7x.)
    def ass_t(t: str) -> str:
        hh, mm, rest = t.split(":"); ss, ms = rest.split(",")
        return f"{int(hh)}:{mm}:{ss}.{int(ms)//10:02d}"
    def esc(x: str) -> str:
        x = x.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
        rows = x.split("\n")
        if pl["rtl"]:  # right-to-left mark first on every line: base direction RTL even if a line starts with a digit/Latin
            rows = ["\u200f" + ln for ln in rows]
        return "\\N".join(font_line(ln, pl["fonts"], font) for ln in rows)
    nospace = pl["nospace"]

    def cue_text(tx: str) -> str:
        return esc(layout_cue(tx, width, nospace, a.rewrap))
    box = a.style == "box"
    border = f"3,{max(4, size // 5)},0" if box else f"1,{max(2, size // 18)},1"
    outline_col = "&HB0000000" if box else "&H00000000"
    ass = tmp / "captions.ass"
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,{outline_col},&H80000000,1,0,0,0,100,100,0,0,{border},2,"
            f"{margin_lr},{margin_lr},{margin_v},1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    ass.write_text(head + "".join(f"Dialogue: 0,{ass_t(t0)},{ass_t(t1)},Default,,0,0,0,,{cue_text(tx)}\n"
                                  for t0, t1, tx in cues), encoding="utf-8")
    vf = "ass=captions.ass"
    used = {f for f in pl["fonts"].values() if f}
    if any(f in FONT_FILES for f in used):  # no fontconfig: give libass the exact files, by a relative path (no drive-letter escaping)
        (tmp / "fonts").mkdir(exist_ok=True)
        for f in used:
            if f in FONT_FILES:
                shutil.copy(FONT_FILES[f], tmp / "fonts" / FONT_FILES[f].name)
        vf = "ass=captions.ass:fontsdir=fonts"
    out = Path(a.out).resolve()
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(Path(a.video).resolve()), "-vf", vf, "-c:v", "libx264", "-crf", "18",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", str(out)], cwd=tmp, capture_output=True, text=True)
    if r.returncode != 0:
        die("ffmpeg failed:\n" + r.stderr[-500:], 1)
    print(f"OK {out}  (font size {size}px, bottom margin {margin_v}px)")
    if a.grab is not None:
        g = Path(str(out) + ".grab.png")
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a.grab}", "-i", out, "-frames:v", "1", g])
        print(f"frame grab: {g}  <- LOOK at it: conjuncts, vowel signs, letter joining, nothing clipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())

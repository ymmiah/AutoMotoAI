#!/usr/bin/env python3
"""Burn captions into a video with a script-aware font check (Bangla / Arabic / Urdu / Latin).

* Reads .srt or .vtt. Detects scripts per file (Bengali U+0980-09FF, Arabic U+0600-06FF/0750/FB50/FE70).
* Picks a font that REALLY covers the characters, using fontconfig (fc-list ':charset=...').
  Preferred families: Bengali -> Noto Sans Bengali, Hind Siliguri, Noto Serif Bengali, Atma, any other with lang bn;
  Arabic -> Noto Naskh Arabic, Noto Sans Arabic; Urdu (--lang ur) -> Noto Nastaliq Urdu first.
  No covering font = STOP with install instructions (never render tofu boxes silently).
* Needs ffmpeg built with libass + harfbuzz (complex-script shaping); checked and reported.
* Re-wraps to <=2 lines of ~32 chars (Latin) / ~28 (Bengali/Arabic), keeps captions inside the 9:16 safe zone
  (top 250 px and bottom 400 px of 1920 stay clear).
* --grab T writes a PNG of the rendered frame at T seconds so a human/assistant can eyeball conjuncts and shaping.
* Scripture rule: never type Qur'an/Hadith from memory - captions for it must come from user-supplied text.

Usage: burn_captions.py in.mp4 captions.srt out.mp4 [--lang bn|ur|ar|en] [--size 54] [--grab 2.0] [--check-only]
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

HAVE_FC = shutil.which("fc-list") is not None  # Linux; Windows/macOS read the font files directly (_fonts)
FONT_FILES: dict[str, Path] = {}  # family -> file, when found without fontconfig (handed to libass via fontsdir)

PREFER = {
    "bn": ["Noto Sans Bengali", "Hind Siliguri", "Noto Serif Bengali", "Atma", "Kalpurush", "SolaimanLipi", "Mukti"],
    "ar": ["Noto Naskh Arabic", "Noto Sans Arabic", "Amiri", "Cairo"],
    "ur": ["Noto Nastaliq Urdu", "Noto Naskh Arabic", "Noto Sans Arabic"],
    "en": ["Noto Sans", "DejaVu Sans", "Liberation Sans", "Arial"],
}
HELP_INSTALL = {
    "bn": "Install Noto Sans Bengali or Hind Siliguri (Google Fonts, OFL) and re-run.",
    "ar": "Install Noto Naskh Arabic (Google Fonts, OFL) and re-run.",
    "ur": "Install Noto Nastaliq Urdu (Google Fonts, OFL) and re-run.",
    "en": "Install Noto Sans and re-run.",
}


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
                cues.append((t0, t1, " ".join(x.strip() for x in lines[i + 1:])))
                break
    return cues


def detect_scripts(s: str) -> set[str]:
    out = set()
    if re.search(r"[\u0980-\u09FF]", s): out.add("bn")
    if re.search(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]", s): out.add("ar")
    if re.search(r"[A-Za-z]", s): out.add("en")
    return out


def wrap(text: str, width: int, max_lines: int = 2) -> str:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur: lines.append(cur)
    if len(lines) > max_lines:  # squeeze overflow into the last line rather than dropping words
        lines = lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])]
    return "\n".join(lines)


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
    key = "ur" if (script == "ar" and lang == "ur") else script
    for fam in PREFER[key]:
        if family_covers(fam, chars):
            return fam
    if not HAVE_FC:
        hit = _fonts.any_covering(chars)
        if hit:
            FONT_FILES[hit[0]] = hit[1]
            return hit[0]
        return None
    lang_q = {"bn": "bn", "ar": "ar", "ur": "ur", "en": "en"}[key]
    r = subprocess.run(["fc-list", f":lang={lang_q}", "family"], capture_output=True, text=True)
    for fam in sorted({l.split(",")[0].strip() for l in r.stdout.splitlines() if l.strip()}):
        if family_covers(fam, chars):
            return fam
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("captions"); ap.add_argument("out")
    ap.add_argument("--lang", choices=["bn", "ar", "ur", "en"], help="force the language (ur selects Nastaliq first)")
    ap.add_argument("--font-family", help="force this family; stops (exit 4) if it does not cover the characters used")
    ap.add_argument("--size", type=int, default=0, help="font size px at output resolution (default: 5%% of the short edge)")
    ap.add_argument("--grab", type=float, help="also write <out>.grab.png of the rendered frame at this time")
    ap.add_argument("--check-only", action="store_true", help="only check fonts + libass, do not render")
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
    scripts = detect_scripts(alltext)
    primary = a.lang or ("bn" if "bn" in scripts else "ar" if "ar" in scripts else "en")
    script_for_font = "ar" if primary in ("ar", "ur") else primary
    chars = "".join(ch for ch in alltext if detect_scripts(ch) & {script_for_font})
    if a.font_family:
        font = a.font_family if family_covers(a.font_family, chars or "A") else None
    else:
        font = pick_font(script_for_font, chars or "A", a.lang)
    print(f"scripts found: {sorted(scripts)}  | primary: {primary}")
    if not font:
        print(f"NO FONT covers the {script_for_font} characters used. {HELP_INSTALL.get(primary, '')}", file=sys.stderr)
        return 4
    if len(scripts) > 1 and "en" in scripts and primary != "en":
        # mixed text: the chosen font must also draw the Latin letters, else fall back to libass font substitution
        if not family_covers(font, "".join(ch for ch in alltext if re.match(r"[A-Za-z]", ch)) or "A"):
            print(f"note: '{font}' has no Latin letters; libass will substitute for them (check the grab).")
    print(f"font: {font}  (libass+harfbuzz present)")
    if a.check_only:
        return 0

    vs = [s for s in ffprobe_json(Path(a.video))["streams"] if s["codec_type"] == "video"][0]
    W, H = int(vs["width"]), int(vs["height"])
    size = a.size or max(28, round(min(W, H) * 0.05))
    portrait = H > W
    width = 28 if primary != "en" else 32
    margin_v = round(H * 400 / 1920) if portrait else round(H * 0.07)
    margin_lr = round(W * 0.07)
    tmp = Path(tempfile.mkdtemp(prefix="caps_"))
    # Write ASS ourselves with PlayRes = real output size, so every number below is in real pixels.
    # (ffmpeg's own SRT->ASS conversion uses a 384x288 canvas: sizes/margins there silently scale ~6.7x.)
    def ass_t(t: str) -> str:
        hh, mm, rest = t.split(":"); ss, ms = rest.split(",")
        return f"{int(hh)}:{mm}:{ss}.{int(ms)//10:02d}"
    def esc(x: str) -> str:
        return x.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")
    ass = tmp / "captions.ass"
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,{max(2, size // 18)},1,2,"
            f"{margin_lr},{margin_lr},{margin_v},1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    ass.write_text(head + "".join(f"Dialogue: 0,{ass_t(t0)},{ass_t(t1)},Default,,0,0,0,,{esc(wrap(tx, width))}\n"
                                  for t0, t1, tx in cues), encoding="utf-8")
    vf = "ass=captions.ass"
    if font in FONT_FILES:  # no fontconfig: give libass the exact file, by a relative path (no drive-letter escaping)
        (tmp / "fonts").mkdir(exist_ok=True)
        shutil.copy(FONT_FILES[font], tmp / "fonts" / FONT_FILES[font].name)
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

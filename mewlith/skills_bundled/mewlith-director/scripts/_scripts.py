"""Writing-system detection, Noto font map and caption line-breaking (stdlib only).

Used by burn_captions.py. Every script has: the Unicode ranges that identify it, the Noto family to
use (plus accepted alternates, e.g. the distro's "Noto Sans CJK SC"), the characters per caption
line that fit a 9:16 frame at the default size, and its direction. Noto is free (SIL OFL) and
covers all of these, so a single, named install instruction can be given when a font is missing.

Han characters are shared by Chinese, Japanese and Korean: pass a language hint (zh-Hans, zh-Hant,
ja, ko). Without one, kana means Japanese, hangul means Korean, otherwise Simplified Chinese.
"""
from __future__ import annotations

import re
import unicodedata

FONT_PAGE = "https://fonts.google.com/noto/specimen/{}"

# name -> (ranges, [font families, preferred first], chars per line, rtl, break-without-spaces)
SCRIPTS: dict[str, dict] = {
    "latin":      dict(ranges=[(0x0041, 0x024F), (0x1E00, 0x1EFF)], fonts=["Noto Sans", "DejaVu Sans", "Liberation Sans", "Arial"], cpl=32),
    "cyrillic":   dict(ranges=[(0x0400, 0x052F), (0x1C80, 0x1C8F)], fonts=["Noto Sans", "DejaVu Sans", "Liberation Sans"], cpl=30),
    "greek":      dict(ranges=[(0x0370, 0x03FF), (0x1F00, 0x1FFF)], fonts=["Noto Sans", "DejaVu Sans", "Liberation Sans"], cpl=30),
    "armenian":   dict(ranges=[(0x0530, 0x058F)], fonts=["Noto Sans Armenian"], cpl=30),
    "georgian":   dict(ranges=[(0x10A0, 0x10FF), (0x1C90, 0x1CBF)], fonts=["Noto Sans Georgian"], cpl=30),
    "hebrew":     dict(ranges=[(0x0590, 0x05FF), (0xFB1D, 0xFB4F)], fonts=["Noto Sans Hebrew", "Noto Serif Hebrew"], cpl=30, rtl=True),
    "arabic":     dict(ranges=[(0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)],
                       fonts=["Noto Naskh Arabic", "Noto Sans Arabic", "Amiri", "Cairo"], cpl=28, rtl=True),
    "urdu":       dict(ranges=[], fonts=["Noto Nastaliq Urdu", "Noto Naskh Arabic", "Noto Sans Arabic"], cpl=26, rtl=True),  # Arabic-script text read as Urdu
    "devanagari": dict(ranges=[(0x0900, 0x097F), (0xA8E0, 0xA8FF)], fonts=["Noto Sans Devanagari", "Hind", "Noto Serif Devanagari"], cpl=28),
    "bengali":    dict(ranges=[(0x0980, 0x09FF)], fonts=["Noto Sans Bengali", "Hind Siliguri", "Noto Serif Bengali", "Atma", "Kalpurush"], cpl=28),
    "sylheti":    dict(ranges=[(0xA800, 0xA82F)], fonts=["Noto Sans Syloti Nagri"], cpl=28),  # Syloti Nagri, the traditional Sylheti script
    "gurmukhi":   dict(ranges=[(0x0A00, 0x0A7F)], fonts=["Noto Sans Gurmukhi", "Noto Serif Gurmukhi"], cpl=28),
    "gujarati":   dict(ranges=[(0x0A80, 0x0AFF)], fonts=["Noto Sans Gujarati", "Noto Serif Gujarati"], cpl=28),
    "oriya":      dict(ranges=[(0x0B00, 0x0B7F)], fonts=["Noto Sans Oriya"], cpl=28),
    "tamil":      dict(ranges=[(0x0B80, 0x0BFF)], fonts=["Noto Sans Tamil", "Noto Serif Tamil"], cpl=26),
    "telugu":     dict(ranges=[(0x0C00, 0x0C7F)], fonts=["Noto Sans Telugu", "Noto Serif Telugu"], cpl=28),
    "kannada":    dict(ranges=[(0x0C80, 0x0CFF)], fonts=["Noto Sans Kannada", "Noto Serif Kannada"], cpl=28),
    "malayalam":  dict(ranges=[(0x0D00, 0x0D7F)], fonts=["Noto Sans Malayalam", "Noto Serif Malayalam"], cpl=26),
    "sinhala":    dict(ranges=[(0x0D80, 0x0DFF)], fonts=["Noto Sans Sinhala"], cpl=28),
    "thai":       dict(ranges=[(0x0E00, 0x0E7F)], fonts=["Noto Sans Thai", "Noto Serif Thai"], cpl=26, nospace=True),
    "lao":        dict(ranges=[(0x0E80, 0x0EFF)], fonts=["Noto Sans Lao"], cpl=26, nospace=True),
    "khmer":      dict(ranges=[(0x1780, 0x17FF), (0x19E0, 0x19FF)], fonts=["Noto Sans Khmer"], cpl=26, nospace=True),
    "myanmar":    dict(ranges=[(0x1000, 0x109F), (0xA9E0, 0xA9FF)], fonts=["Noto Sans Myanmar"], cpl=26, nospace=True),
    "tibetan":    dict(ranges=[(0x0F00, 0x0FFF)], fonts=["Noto Serif Tibetan", "Noto Sans Tibetan"], cpl=24),
    "ethiopic":   dict(ranges=[(0x1200, 0x139F), (0x2D80, 0x2DDF), (0xAB00, 0xAB2F)], fonts=["Noto Sans Ethiopic", "Noto Serif Ethiopic"], cpl=24),
    "hangul":     dict(ranges=[(0xAC00, 0xD7AF), (0x1100, 0x11FF), (0x3130, 0x318F)], fonts=["Noto Sans KR", "Noto Sans CJK KR", "Noto Serif CJK KR"], cpl=18, nospace=True),
    "kana":       dict(ranges=[(0x3040, 0x30FF), (0x31F0, 0x31FF), (0xFF66, 0xFF9F)], fonts=["Noto Sans JP", "Noto Sans CJK JP", "Noto Serif CJK JP"], cpl=16, nospace=True),
    "han":        dict(ranges=[(0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0x20000, 0x2A6DF), (0xF900, 0xFAFF), (0x3000, 0x303F), (0xFF00, 0xFFEF)],
                       fonts=["Noto Sans SC", "Noto Sans CJK SC", "Noto Serif CJK SC"], cpl=16, nospace=True),
}
HAN_BY_LANG = {
    "zh": ["Noto Sans SC", "Noto Sans CJK SC", "Noto Serif CJK SC"], "zh-hans": ["Noto Sans SC", "Noto Sans CJK SC", "Noto Serif CJK SC"],
    "zh-hant": ["Noto Sans TC", "Noto Sans CJK TC", "Noto Serif CJK TC"], "zh-tw": ["Noto Sans TC", "Noto Sans CJK TC"],
    "zh-hk": ["Noto Sans HK", "Noto Sans CJK HK", "Noto Sans TC"],
    "ja": ["Noto Sans JP", "Noto Sans CJK JP", "Noto Serif CJK JP"], "ko": ["Noto Sans KR", "Noto Sans CJK KR", "Noto Serif CJK KR"],
}
# Language codes (ISO 639-1/3 or BCP-47 prefixes) that force a script for ambiguous text.
LANG_SCRIPT = {"ur": "urdu", "ps": "arabic", "fa": "arabic", "ar": "arabic", "ku": "arabic", "sd": "arabic", "ug": "arabic",
               "bn": "bengali", "as": "bengali", "syl": "bengali", "hi": "devanagari", "mr": "devanagari", "ne": "devanagari", "sa": "devanagari",
               "he": "hebrew", "yi": "hebrew", "ru": "cyrillic", "uk": "cyrillic", "bg": "cyrillic", "sr": "cyrillic",
               "el": "greek", "ta": "tamil", "te": "telugu", "gu": "gujarati", "pa": "gurmukhi", "kn": "kannada", "ml": "malayalam",
               "si": "sinhala", "th": "thai", "lo": "lao", "km": "khmer", "my": "myanmar", "bo": "tibetan", "am": "ethiopic",
               "ti": "ethiopic", "hy": "armenian", "ka": "georgian", "ko": "hangul", "ja": "kana", "zh": "han", "en": "latin"}
CLOSERS = set("。、，．！？；：）」』】》〉”’%,.!?;:)]}»…‥ー〜～々ゝゞ")  # must not start a CJK line (kinsoku)
OPENERS = set("（「『【《〈“‘([{«")  # must not end a CJK line
ZWSP = "\u200b"


def _script_of(cp: int) -> str | None:
    for name, spec in SCRIPTS.items():
        for lo, hi in spec["ranges"]:
            if lo <= cp <= hi:
                return name
    return None


def detect(text: str, lang: str = "") -> dict[str, int]:
    """Count letters/marks per script. Digits, spaces and common punctuation are neutral. `lang` resolves
    Arabic-script (Urdu) and Han (Chinese/Japanese/Korean) ambiguity."""
    counts: dict[str, int] = {}
    for ch in text:
        cp = ord(ch)
        cat = unicodedata.category(ch)
        if cat[0] not in "LM" and not (0x3000 <= cp <= 0x303F or 0xFF00 <= cp <= 0xFFEF):
            continue
        s = _script_of(cp)
        if s is None:
            continue
        counts[s] = counts.get(s, 0) + 1
    base = (lang or "").lower().split("-")[0]
    if base == "ur":
        if "arabic" in counts:
            counts["urdu"] = counts.pop("arabic")
    return counts


def font_candidates(script: str, lang: str = "") -> list[str]:
    if script == "han":
        key = (lang or "").lower()
        if key in HAN_BY_LANG:
            return HAN_BY_LANG[key]
        if key.split("-")[0] in HAN_BY_LANG:
            return HAN_BY_LANG[key.split("-")[0]]
    return SCRIPTS[script]["fonts"]


def noto_install_hint(script: str, lang: str = "") -> str:
    fam = font_candidates(script, lang)
    noto = next((f for f in fam if f.startswith("Noto ") and "CJK" not in f), fam[0])
    return (f"Install the free font '{noto}' (SIL Open Font License): {FONT_PAGE.format(noto.replace(' ', '+'))}  "
            f"- then run this step again. On Linux the package is often called fonts-noto-* (e.g. fonts-noto-cjk).")


def is_rtl(script: str) -> bool:
    return bool(SCRIPTS[script].get("rtl"))


def lines_width(scripts: dict[str, int]) -> int:
    """Characters per caption line for a text: the tightest of the scripts it contains (weighted by use)."""
    if not scripts:
        return 32
    main = max(scripts, key=scripts.get)
    others = [s for s in scripts if s != "latin" and scripts[s] >= 0.15 * scripts[main]]
    return min([SCRIPTS[main]["cpl"], *[SCRIPTS[s]["cpl"] for s in others]])


def _width(ch: str) -> int:
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def wrap(text: str, width: int, max_lines: int = 2, nospace: bool = False) -> str:
    """Wrap to `max_lines`. Space-separated text breaks at spaces. Text without spaces (CJK, Thai, Lao,
    Khmer, Myanmar) breaks between characters, at a zero-width space if the author put one in, and
    never puts closing punctuation at a line start or opening punctuation at a line end. `width` is in
    characters for space-separated text and in full-width characters for CJK (a Latin letter counts half)."""
    text = " ".join(text.split())
    if not text:
        return ""
    unit = 2 if nospace else 1  # width units per "character" of `width`
    limit = width * unit
    tokens = _tokens(text, nospace)
    lines: list[str] = []
    cur, cur_w = "", 0
    for tok, w in tokens:
        joiner = 1 if (cur and not nospace and not cur.endswith(" ")) else 0
        if cur and cur_w + joiner + w > limit:
            if nospace and tok in CLOSERS:
                cur += tok; cur_w += w; continue
            if nospace and cur and cur[-1] in OPENERS:
                moved = cur[-1]; cur = cur[:-1]
                lines.append(cur.rstrip()); cur, cur_w = moved + tok, _width(moved) + w
                continue
            lines.append(cur.rstrip())
            cur, cur_w = tok, w
        else:
            cur += (" " if joiner else "") + tok
            cur_w += joiner + w
    if cur:
        lines.append(cur.rstrip())
    if len(lines) > max_lines:  # squeeze overflow into the last line rather than dropping words
        glue = "" if nospace else " "
        lines = lines[:max_lines - 1] + [glue.join(lines[max_lines - 1:])]
    return "\n".join(l.replace(ZWSP, "") for l in lines)


def _tokens(text: str, nospace: bool) -> list[tuple[str, int]]:
    if not nospace:
        return [(w, sum(_width(c) for c in w)) for w in text.split(" ")]
    out: list[tuple[str, int]] = []
    buf = ""
    for ch in text:
        if ch == ZWSP:
            continue
        if ch == " ":
            if buf:
                out.append((buf, sum(_width(c) for c in buf))); buf = ""
            out.append((" ", 1))
            continue
        if re.match(r"[A-Za-z0-9_'’\-]", ch):  # keep Latin words and numbers whole inside CJK text
            buf += ch
            continue
        if buf:
            out.append((buf, sum(_width(c) for c in buf))); buf = ""
        out.append((ch, _width(ch)))
    if buf:
        out.append((buf, sum(_width(c) for c in buf)))
    return out

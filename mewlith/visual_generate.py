"""Deterministic, local prompt-to-design generation for Visual Studio.

Layout 10's prompt bar posts a short description plus a design kind. This
module turns that into the *existing* editable canvas schema (the same spec
the editor, preview, save and export endpoints already speak): an
``artboard_only`` canvas whose every visible object is a native layer --
rect, text, icon or line -- and whose related layers share a ``group`` so
the editor moves them together.

There is no model call, no network and no randomness: the same
``(prompt, kind, variation)`` always produces byte-identical output, and a
different variation deterministically rotates the layout, palette and
decoration. Keyword hints in the prompt (a colour word, "shield", "coffee
shop" wording, a quoted name) steer the result; everything else is derived
from a SHA-256 of the inputs, never from ``hash()`` or the clock.

Honest limits: this is procedural composition from the native shape/icon
set, not generative imagery. A prompt asking for a photograph gets an
editable poster-style design carrying its wording, which the user can then
restyle, retype or drop a real photo onto. The original prompt is kept in
``spec["notes"]`` and ``spec["generated"]`` so nothing the user typed is
lost even when a glyph cannot be rendered by the bundled fonts.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

from mewlith.visual_foundation import VisualError, compile_scene
from mewlith.visual_renderer import quality

KINDS = ("logo", "image", "gif", "svg")
MAX_PROMPT = 500

# Canvas size per kind. GIF stays under the one-megapixel animation bound
# the preview/export paths enforce; logo and SVG are square marks.
SIZES = {"logo": (1080, 1080), "image": (1280, 720),
         "gif": (960, 540), "svg": (1080, 1080)}

# Curated palettes. Every ink/muted-on-background and ink-on-tone pairing
# clears the renderer's WCAG contrast gate, and ``on_accent`` clears it on
# the accent badge, so a generated spec passes preview/export unchanged.
# ``theme`` names an existing foundation theme; ``colours`` then pin the
# exact tokens so the design looks the same whichever theme is active.
PALETTES: tuple[dict[str, Any], ...] = (
    {"theme": "illustrated-workflow", "background": "#FAFAF6", "ink": "#22252C",
     "muted": "#4B5563", "accent": "#6350A4", "card": "#FFFFFF",
     "border": "#25252D", "on_accent": "#FFFFFF",
     "tones": ["#E8DBFA", "#D6E9FF", "#FFF1AA"]},
    {"theme": "editorial-light", "background": "#F7FAFF", "ink": "#172638",
     "muted": "#43576B", "accent": "#2563EB", "card": "#FFFFFF",
     "border": "#C7D6F2", "on_accent": "#FFFFFF",
     "tones": ["#DBEAFE", "#E0E7FF", "#FEF3C7"]},
    {"theme": "premium-tech", "background": "#0D1729", "ink": "#F8FAFC",
     "muted": "#C3D0E1", "accent": "#56B2FA", "card": "#19283E",
     "border": "#34465E", "on_accent": "#0D1729",
     "tones": ["#203D64", "#234E51", "#534267"]},
    {"theme": "commercial", "background": "#FBF7F0", "ink": "#2C2520",
     "muted": "#57493D", "accent": "#A65B42", "card": "#FFFFFF",
     "border": "#E6D8CB", "on_accent": "#FFFFFF",
     "tones": ["#F6E3D5", "#EDE1D1", "#F3E4B5"]},
    {"theme": "editorial-light", "background": "#F0FAF8", "ink": "#12312B",
     "muted": "#3D5A52", "accent": "#0F766E", "card": "#FFFFFF",
     "border": "#BFE0D8", "on_accent": "#FFFFFF",
     "tones": ["#CCEBE2", "#DDEED2", "#FEF3C7"]},
    {"theme": "premium-tech", "background": "#17130B", "ink": "#FFF7E0",
     "muted": "#E3D3A8", "accent": "#D9A441", "card": "#241C10",
     "border": "#57451F", "on_accent": "#17130B",
     "tones": ["#3A2E16", "#2E2412", "#4A3A18"]},
    {"theme": "commercial", "background": "#FFF7F8", "ink": "#331A22",
     "muted": "#6B4350", "accent": "#BE123C", "card": "#FFFFFF",
     "border": "#EBCBD4", "on_accent": "#FFFFFF",
     "tones": ["#FBE0E8", "#FDEBC8", "#E4E7FB"]},
    {"theme": "editorial-light", "background": "#FFFFFF", "ink": "#111111",
     "muted": "#444444", "accent": "#111111", "card": "#F3F4F6",
     "border": "#111111", "on_accent": "#FFFFFF",
     "tones": ["#E5E7EB", "#FEF3C7", "#DBEAFE"]},
)

# Colour words steer the palette; phrase checks come before single words so
# "black and gold" lands on the gold-on-dark palette, not plain dark.
_COLOUR_HINTS: tuple[tuple[tuple[str, ...], int], ...] = (
    (("black and white", "monochrome", "mono"), 7),
    (("gold", "golden"), 5),
    (("purple", "violet", "lavender"), 0),
    (("blue", "navy", "sky"), 1),
    (("dark", "black", "night", "midnight"), 2),
    (("orange", "terracotta", "warm", "autumn", "coffee"), 3),
    (("green", "teal", "mint", "nature", "leaf"), 4),
    (("pink", "rose", "red", "crimson"), 6),
)

# First matching keyword group wins, so "secure cloud" reads as a shield.
_ICON_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("shield", "security", "secure", "protect", "safety", "safe", "guard"), "shield"),
    (("lock", "private", "privacy", "password"), "lock"),
    (("idea", "creative", "brainstorm", "invention"), "idea"),
    (("light", "bright", "lamp", "energy"), "lightbulb"),
    (("growth", "grow", "sales", "revenue", "profit", "business"), "growth"),
    (("chart", "data", "analytics", "report", "statistics"), "chart"),
    (("team", "people", "community", "users", "customers", "family"), "users"),
    (("person", "profile", "portrait", "coach"), "person"),
    (("time", "clock", "fast", "schedule", "deadline"), "clock"),
    (("star", "premium", "award", "best", "bouncing"), "star"),
    (("target", "goal", "aim", "focus", "sale", "offer"), "target"),
    (("cloud", "server", "hosting", "storage"), "cloud"),
    (("code", "software", "app", "developer", "programming", "tech"), "code"),
    (("world", "globe", "travel", "global", "earth"), "globe"),
    (("photo", "image", "picture", "gallery", "camera", "mountain", "landscape"), "image"),
    (("document", "file", "paper", "invoice", "book"), "file"),
    (("folder", "organise", "organize", "archive"), "folder"),
    (("settings", "tool", "tools", "gear", "repair", "workshop"), "settings"),
    (("check", "done", "complete", "verified", "quality"), "check"),
    (("arrow", "next", "launch", "start", "opening", "forward"), "arrow"),
    (("sparkle", "magic", "new", "fresh", "bakery", "pet", "paw", "cat", "dog"), "sparkle"),
)
_DEFAULT_ICONS = ("sparkle", "star", "target", "idea", "shield", "growth")

# Leading instruction/descriptor words stripped before the title is taken,
# so "a bold poster for a coffee shop opening" headlines the coffee shop.
_LEAD_WORDS = {
    "please", "create", "make", "generate", "design", "draw", "build",
    "a", "an", "the", "for", "of", "with", "showing", "featuring",
    "logo", "image", "gif", "svg", "poster", "banner", "icon", "icons",
    "artwork", "illustration", "animation", "animated", "picture",
    "bold", "minimal", "clean", "modern", "simple", "beautiful",
    "bouncing", "colourful", "colorful", "bright", "dark", "light",
    "premium", "professional", "cute", "fun", "elegant", "stylish",
}
_STOP_WORDS = _LEAD_WORDS | {
    "and", "or", "to", "in", "on", "at", "by", "from", "that", "this",
    "it", "its", "is", "are", "be", "my", "our", "your", "me", "us",
    "called", "named", "announcing", "about", "into", "over", "under",
}
_GENERIC_SUBTITLE = {
    "logo": "Editable logo - every layer can move",
    "image": "Editable layered artwork",
    "gif": "Editable animated design",
    "svg": "Editable vector artwork",
}


def effective_variation(variation: Any, seed: Any) -> int:
    """Normalise the accepted variation shapes to one integer.

    The layout-10 frontend sends ``variation: bool`` plus an incrementing
    ``seed`` (Make it = base design, Variation = next seed). API callers may
    instead send ``variation`` as an integer or a numeric string directly.
    ``variation: false`` always means the base design, whatever seed a
    previous Variation click left behind.
    """
    if isinstance(variation, bool):
        if not variation:
            return 0
        return int(seed) if isinstance(seed, int) and seed > 0 else 1
    if variation is None:
        return int(seed) if isinstance(seed, int) else 0
    if isinstance(variation, int):
        number = variation
    else:
        text = str(variation).strip()
        if len(text) > 64:
            raise VisualError("variation must be at most 64 characters")
        if text.lstrip("-").isdigit():
            if not re.fullmatch(r"-?[0-9]+", text):
                raise VisualError("variation must be a valid ASCII integer")
            number = int(text)
        else:
            # A named variation ("alt", "b") is still deterministic.
            return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:4], "big") % 100_000
    if not -1_000_000 <= number <= 1_000_000:
        raise VisualError("numeric variation must be between -1000000 and 1000000")
    return number


def _clean_prompt(prompt: Any) -> str:
    if not isinstance(prompt, str):
        raise VisualError("prompt must be text")
    cleaned = " ".join(prompt.split())
    if not cleaned:
        raise VisualError("describe what to make first")
    if len(cleaned) > MAX_PROMPT:
        raise VisualError(f"prompt must be at most {MAX_PROMPT} characters")
    return cleaned


def _renderable(text: str) -> str:
    """Drop glyphs the bundled fonts cannot draw (emoji, symbols, RTL runs).

    The full original prompt survives in the spec notes/metadata; only the
    painted headline is filtered, because the renderer's quality gate
    refuses complex-script text it cannot shape rather than tofu-ing it.
    """
    kept = []
    for ch in text:
        if "\u0590" <= ch <= "\u08ff" or unicodedata.category(ch) in {"So", "Sk", "Cs"}:
            continue
        kept.append(ch)
    return " ".join("".join(kept).split())


def _title(prompt: str) -> str:
    quoted = re.search(r"[\"“]([^\"”]{2,60})[\"”]", prompt)
    named = re.search(r"(?i)\b(?:called|named)\s+(.+)$", prompt)
    if quoted:
        raw = quoted.group(1)
    elif named:
        raw = re.split(r"[.,;:!?]", named.group(1))[0]
    else:
        words = prompt.split()
        while words and re.sub(r"[^a-z]", "", words[0].lower()) in _LEAD_WORDS:
            words.pop(0)
        raw = " ".join(words) or prompt
        # "paw mark for a pet bakery" headlines the mark, not the bakery.
        raw = re.split(r"(?i)\s+(?:for|with|featuring|showing)\s+", raw)[0]
        raw = re.split(r"\s+[-|]\s+|[,;:]", raw)[0]
    raw = _renderable(raw).strip(" .-")
    words = raw.split()[:6]
    title = " ".join(words)
    while len(title) > 44 and len(words) > 1:
        words.pop()
        title = " ".join(words)
    if not title:
        return "New design"
    if title == title.lower():
        words = title.title().split()
        title = " ".join(w.lower() if i and w.lower() in
                         {"a", "an", "the", "for", "of", "and", "with"}
                         else w for i, w in enumerate(words))
    return title[:1].upper() + title[1:]


def _subtitle(prompt: str, title: str, kind: str) -> str:
    text = _renderable(prompt)
    # Paint the description, not the instruction: drop the same leading
    # "a bold poster for..." words the title extraction drops, and fall
    # back to the kind line when what remains just repeats the headline
    # (or when a quoted/named title already carries the prompt's point).
    words = text.split()
    while words and re.sub(r"[^a-z]", "", words[0].lower()) in _LEAD_WORDS:
        words.pop(0)
    text = " ".join(words)
    if (not text or text.lower() == title.lower() or len(text.split()) <= 2
            or re.search(r"[\"“]|\b(?:called|named)\b", prompt, re.I)):
        return _GENERIC_SUBTITLE[kind]
    # Two painted lines at most: the wide/GIF subtitle box is narrower (and
    # scaled down) than the square one. The full prompt stays in the notes.
    limit = 96 if kind in ("logo", "svg") else 78 if kind == "image" else 68
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
    return text[:1].upper() + text[1:]


def _chips(prompt: str) -> list[str]:
    chips: list[str] = []
    for word in re.findall(r"[A-Za-z][A-Za-z'-]{2,15}", prompt):
        low = word.lower()
        if low in _STOP_WORDS or low in {c.lower() for c in chips}:
            continue
        chips.append(word[:1].upper() + word[1:].lower())
        if len(chips) == 3:
            break
    for fallback in ("Editable", "Layered", "Movable"):
        if len(chips) >= 3:
            break
        if fallback not in chips:
            chips.append(fallback)
    return chips


def _monogram(title: str) -> str:
    letters = [w[0].upper() for w in re.findall(r"[A-Za-z0-9]+", title)]
    return "".join(letters[:2]) or "M"


def _pick(prompt_low: str, hints, fallback):
    for words, value in hints:
        if any(re.search(rf"\b{re.escape(w)}\b", prompt_low) for w in words):
            return value
    return fallback


# ------------------------------------------------------------------- elements
# Element dicts mirror visual_templates' builders, auto_* tags included, so
# theme switching and brand-kit application keep working on generated specs.

def _rect(group, x, y, w, h, fill, stroke=None, radius=18, auto_fill=None):
    e = {"type": "rect", "group": group, "x": round(x, 2), "y": round(y, 2),
         "w": round(w, 2), "h": round(h, 2), "fill": fill, "radius": round(radius, 2)}
    if stroke is not None:
        e["stroke"] = stroke
    if auto_fill:
        e["auto_fill"] = auto_fill
    return e


def _text(group, x, y, w, h, text, size, colour, bold=False, style_role=None):
    e = {"type": "text", "group": group, "x": round(x, 2), "y": round(y, 2),
         "w": round(w, 2), "h": round(h, 2), "text": text,
         "font_size": round(size, 2), "colour": colour, "bold": bold,
         "font": "default"}
    if style_role:
        e["style_role"] = style_role
    return e


def _icon(group, x, y, size, name, colour):
    return {"type": "icon", "group": group, "x": round(x, 2), "y": round(y, 2),
            "w": round(size, 2), "h": round(size, 2), "name": name, "colour": colour}


def _line(group, x1, y1, x2, y2, colour, width=4):
    return {"type": "line", "group": group, "x1": x1, "y1": y1, "x2": x2,
            "y2": y2, "colour": colour, "stroke_width": width}


def _centred_text(group, cx, y, max_w, h, text, size, colour, bold=False,
                  style_role=None):
    """Centre a single line by estimated glyph width; wrap if it is long."""
    est = len(text) * size * (0.60 if bold else 0.52)
    if est <= max_w:
        return _text(group, cx - est / 2, y, est + 16, h, text, size, colour,
                     bold, style_role)
    return _text(group, cx - max_w / 2, y, max_w, h, text, size, colour,
                 bold, style_role)


def _title_size(title: str, wide: bool) -> int:
    n = len(title)
    if wide:
        return 68 if n <= 14 else 58 if n <= 24 else 48 if n <= 36 else 40
    return 72 if n <= 14 else 60 if n <= 24 else 50 if n <= 36 else 42


def _mark(p, cx, cy, badge, icon_name, monogram, with_monogram=True):
    """Badge + icon (+ monogram chip), one movable ``mark`` group."""
    x, y = cx - badge / 2, cy - badge / 2
    parts = [_rect("mark", x, y, badge, badge, p["accent"],
                   radius=badge * 0.28, auto_fill="accent"),
             _icon("mark", cx - badge * 0.25, cy - badge * 0.25,
                   badge * 0.5, icon_name, p["on_accent"])]
    if with_monogram:
        chip_w, chip_h = badge * 0.34, badge * 0.24
        chip_x, chip_y = x + badge - chip_w * 0.72, y + badge - chip_h * 0.72
        parts.append(_rect("mark", chip_x, chip_y, chip_w, chip_h, p["card"],
                           p["border"], radius=chip_h * 0.32, auto_fill="card"))
        parts.append(_centred_text("mark", chip_x + chip_w / 2,
                                   chip_y + chip_h * 0.16, chip_w, chip_h * 0.8,
                                   monogram, badge * 0.11, p["ink"], bold=True))
    return parts


def _decor(p, w, h, digest: bytes):
    """Corner dots and a rule; positions nudge deterministically per seed."""
    nudge = [(digest[i] % 41) - 20 for i in range(4)]
    tones = p["tones"]
    return [
        _rect("decor", 70 + nudge[0], 84, 36, 36, tones[0], radius=18),
        _rect("decor", w - 126 + nudge[1], 120, 52, 52, tones[1], radius=26),
        _rect("decor", 96, h - 150 + nudge[2], 56, 56, tones[2], radius=28),
        _rect("decor", w - 140, h - 130 + nudge[3], 34, 34, p["accent"],
              radius=17, auto_fill="accent"),
        _line("decor", 70, h - 64, 210, h - 64, p["accent"], 5),
    ]


def _chip_row(p, chips, x, y, chip_w, chip_h, gap, size):
    parts = []
    for i, chip in enumerate(chips):
        cx = x + i * (chip_w + gap)
        parts.append(_rect("details", cx, y, chip_w, chip_h, p["tones"][i % 3],
                           radius=chip_h / 2))
        # Floor of 16 keeps the GIF-scaled size at the schema minimum (12).
        fit = max(16, min(size, (chip_w - 28) / max(1, len(chip) * 0.60)))
        parts.append(_centred_text("details", cx + chip_w / 2,
                                   y + chip_h * 0.24, chip_w - 16, chip_h * 0.6,
                                   chip, fit, p["ink"], bold=True))
    return parts


def _icon_tiles(p, chips, icons, x, y):
    """SVG kind: a small editable icon set instead of text chips."""
    parts = []
    for i, (chip, name) in enumerate(zip(chips, icons)):
        tx = x + i * 196
        parts.append(_rect("icon-set", tx, y, 172, 128, p["tones"][i % 3],
                           radius=26))
        parts.append(_icon("icon-set", tx + 59, y + 16, 54, name, p["ink"]))
        fit = max(13, min(19, 140 / max(1, len(chip) * 0.60)))
        parts.append(_centred_text("icon-set", tx + 86, y + 82, 156, 32,
                                   chip, fit, p["ink"], bold=True))
    return parts


def _square(p, kind, variant, title, subtitle, chips, icon_name, monogram,
            digest):
    w = h = 1080
    parts = [_rect("background", 0, 0, w, h, p["background"], radius=0,
                   auto_fill="background")]
    if variant == 2:  # panel first so decoration sits on it, not under it
        parts.append(_rect("panel", 90, 90, 900, 900, p["card"], p["border"],
                           radius=48, auto_fill="card"))
    parts += _decor(p, w, h, digest)
    size = _title_size(title, wide=False)
    if variant == 1:  # horizontal lockup: mark left, words right
        parts += _mark(p, 260, 450, 300, icon_name, monogram, kind == "logo")
        parts.append(_rect("headline", 462, 300, 84, 10, p["accent"],
                           radius=5, auto_fill="accent"))
        parts.append(_text("headline", 460, 330, 540, 180, title,
                           min(size, 64), p["ink"], bold=True,
                           style_role="heading"))
        parts.append(_text("headline", 462, 525, 510, 96, subtitle, 25,
                           p["muted"], style_role="body"))
        if kind == "svg":
            parts += _icon_tiles(p, chips, _tile_icons(icon_name), 462, 680)
        else:
            parts += _chip_row(p, chips, 462, 680, 168, 54, 16, 21)
        return parts
    parts += _mark(p, 540, 300, 300, icon_name, monogram, kind == "logo")
    parts.append(_centred_text("headline", 540, 500, 820, 160, title, size,
                               p["ink"], bold=True, style_role="heading"))
    parts.append(_rect("headline", 490, 672, 100, 10, p["accent"], radius=5,
                       auto_fill="accent"))
    parts.append(_centred_text("headline", 540, 702, 720, 84, subtitle, 26,
                               p["muted"], style_role="body"))
    if kind == "svg":
        parts += _icon_tiles(p, chips, _tile_icons(icon_name), 262, 828)
    else:
        parts += _chip_row(p, chips, 186, 836, 220, 56, 24, 24)
    return parts


def _tile_icons(icon_name: str) -> list[str]:
    others = [n for n in ("sparkle", "star", "check", "target") if n != icon_name]
    return [icon_name, others[0], others[1]]


def _wide(p, variant, title, subtitle, chips, icon_name, monogram, digest):
    """1280x720 composition; the GIF canvas scales it down afterwards."""
    w, h = 1280, 720
    parts = [_rect("background", 0, 0, w, h, p["background"], radius=0,
                   auto_fill="background")]
    if variant == 2:  # panel first so decoration sits on it, not under it
        parts.append(_rect("panel", 60, 60, 1160, 600, p["card"],
                           p["border"], radius=44, auto_fill="card"))
    parts += _decor(p, w, h, digest)
    size = _title_size(title, wide=True)
    if variant == 1:  # centred stack
        parts += _mark(p, 640, 180, 220, icon_name, monogram)
        parts.append(_centred_text("headline", 640, 322, 920, 140, title,
                                   size, p["ink"], bold=True,
                                   style_role="heading"))
        parts.append(_centred_text("headline", 640, 472, 820, 70, subtitle,
                                   25, p["muted"], style_role="body"))
        parts += _chip_row(p, chips, 356, 566, 180, 54, 18, 22)
        return parts
    if variant == 2:  # split panel (added above), mark left
        parts += _mark(p, 240, 360, 260, icon_name, monogram)
        parts.append(_rect("headline", 432, 168, 84, 10, p["accent"],
                           radius=5, auto_fill="accent"))
        parts.append(_text("headline", 430, 196, 720, 170, title, size,
                           p["ink"], bold=True, style_role="heading"))
        parts.append(_text("headline", 432, 382, 680, 84, subtitle, 25,
                           p["muted"], style_role="body"))
        parts += _chip_row(p, chips, 432, 500, 180, 54, 18, 22)
        return parts
    # variant 0: words left, mark panel right
    parts.append(_rect("headline", 82, 118, 84, 10, p["accent"], radius=5,
                       auto_fill="accent"))
    parts.append(_text("headline", 80, 146, 640, 180, title, size, p["ink"],
                       bold=True, style_role="heading"))
    parts.append(_text("headline", 82, 342, 590, 84, subtitle, 25,
                       p["muted"], style_role="body"))
    parts += _chip_row(p, chips, 80, 472, 180, 54, 18, 22)
    parts.append(_rect("mark", 790, 110, 410, 500, p["card"], p["border"],
                       radius=40, auto_fill="card"))
    parts += _mark(p, 995, 340, 250, icon_name, monogram)
    parts.append(_rect("decor", 850, 150, 30, 30, p["tones"][0], radius=15))
    parts.append(_rect("decor", 1110, 540, 38, 38, p["tones"][1], radius=19))
    return parts


def _scale(parts: list[dict], factor: float) -> list[dict]:
    if factor == 1.0:
        return parts
    for e in parts:
        for key in ("x", "y", "w", "h", "x1", "y1", "x2", "y2", "radius",
                    "font_size", "stroke_width"):
            if key in e:
                e[key] = round(e[key] * factor, 2)
    return parts


def _key(at, dx=0, dy=0, scale=1, opacity=1, easing="ease-in-out"):
    return {"at": at, "dx": dx, "dy": dy, "scale": scale, "opacity": opacity,
            "rotation": 0, "easing": easing}


def _animation() -> dict:
    """Group keyframes for the GIF kind; groups exist in every wide layout."""
    return {"effect": "keyframes", "frames": 24, "duration_ms": 90, "loop": 0,
            "tracks": [
                {"group": "mark", "keyframes": [
                    _key(0), _key(0.5, dy=-18, scale=1.04), _key(1)]},
                {"group": "headline", "keyframes": [
                    _key(0, dx=-24, opacity=0, easing="ease-out"),
                    _key(0.35, easing="linear"), _key(1)]},
                {"group": "details", "keyframes": [
                    _key(0, dy=24, opacity=0, easing="ease-out"),
                    _key(0.55, easing="linear"), _key(1)]},
                {"group": "decor", "keyframes": [
                    _key(0, scale=0.92, opacity=0.55),
                    _key(0.5, scale=1.08, opacity=1),
                    _key(1, scale=0.92, opacity=0.55)]},
            ]}


def _fit(spec: dict) -> None:
    """Shrink painted text until the renderer's own quality gate passes.

    Only overflow is repaired this way; a contrast or overlap finding would
    be a generator bug and is left for the caller to surface, not hidden.
    """
    for _ in range(10):
        findings = quality(compile_scene(spec))
        if not findings:
            return
        if not all("does not fit" in f or "overflows" in f for f in findings):
            raise VisualError("generated design failed quality checks: "
                              + "; ".join(findings[:3]))
        shrunk = False
        for e in spec["elements"]:
            if e["type"] == "text" and e["font_size"] > 12:
                e["font_size"] = max(12, round(e["font_size"] - 3, 2))
                shrunk = True
        if not shrunk:
            raise VisualError("generated text does not fit its boxes")


def generate_design(prompt: Any, kind: Any = "image", variation: Any = None,
                    seed: Any = None) -> dict[str, Any]:
    """Build one editable layered spec from a prompt. Deterministic.

    Returns the response envelope the layout-10 frontend unwraps:
    ``{name, spec, kind, variation, groups, editable, layered, message}``.
    Raises :class:`VisualError` for an empty/oversized prompt or unknown
    kind; the returned spec has already passed compile + quality gates.
    """
    cleaned = _clean_prompt(prompt)
    if kind not in KINDS:
        raise VisualError("kind must be logo, image, gif or svg")
    effective = effective_variation(variation, seed)
    # Layout/palette/icon rotate off the *base* digest plus the variation,
    # so Variation always visibly changes the composition instead of
    # re-rolling a hash that might land on the same layout. The full digest
    # (with variation) only nudges decoration placement.
    base = hashlib.sha256(f"{kind}\n{cleaned.casefold()}".encode("utf-8")).digest()
    digest = hashlib.sha256(
        f"{kind}\n{cleaned.casefold()}\n{effective}".encode("utf-8")).digest()
    low = cleaned.casefold()
    palette = PALETTES[_pick(low, _COLOUR_HINTS,
                            (base[0] + effective) % len(PALETTES))]
    icon_name = _pick(low, _ICON_HINTS,
                      _DEFAULT_ICONS[(base[1] + effective) % len(_DEFAULT_ICONS)])
    variant = (base[2] + effective) % 3
    title = _title(cleaned)
    subtitle = _subtitle(cleaned, title, kind)
    chips = _chips(cleaned)
    monogram = _monogram(title)
    width, height = SIZES[kind]
    if kind in ("logo", "svg"):
        elements = _square(palette, kind, variant, title, subtitle, chips,
                           icon_name, monogram, digest)
    else:
        elements = _scale(
            _wide(palette, variant, title, subtitle, chips, icon_name,
                  monogram, digest), width / 1280)
    spec: dict[str, Any] = {
        "schema": 1, "layout": "canvas", "artboard_only": True,
        "width": width, "height": height, "theme": palette["theme"],
        "colours": {k: palette[k] for k in
                    ("background", "ink", "muted", "accent", "card", "border")},
        "title": title, "subtitle": subtitle, "footer": "",
        "elements": elements,
        "notes": (f"Generated locally from the prompt: {cleaned} "
                  f"(kind={kind}, variation={effective}). Every element is "
                  "an editable layer; grouped parts move together."),
        "generated": {"kind": kind, "variation": effective,
                      "prompt": cleaned, "generator": "local-deterministic"},
    }
    if kind == "gif":
        spec["animation"] = _animation()
    _fit(spec)
    scene = compile_scene(spec)
    if kind == "gif":
        from mewlith.visual_motion import validate_keyframes
        validate_keyframes(scene, spec["animation"])
    groups: list[str] = []
    for e in elements:
        if e.get("group") and e["group"] not in groups:
            groups.append(e["group"])
    return {"name": title, "spec": spec, "kind": kind,
            "variation": effective, "groups": groups,
            "editable": True, "layered": True,
            "message": (f"Editable {kind} design generated locally; "
                        f"{len(elements)} layers in {len(groups)} movable "
                        "groups. Press Variation for another version.")}

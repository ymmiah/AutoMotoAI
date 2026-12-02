"""Template library and output-size presets for Visual Studio (Phase 4.1, G3).

Built-in starters are server-side spec builders: ``spec(theme)`` returns a
plain design spec for the named theme, exactly as the editor used to build
them client-side. The six original starters are ported with identical
geometry; the rest are new. Every builder must produce a spec that compiles
through :func:`mewlith.visual_foundation.compile_scene` and passes the
quality gates in every theme — see ``tests/test_visual_templates.py``.

User templates are stored as JSON under the Visual Studio artifacts
directory, namespaced ``user:<slug>``, and validated through the same scene
compiler as any spec before they are saved or listed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from mewlith import sandbox
from mewlith.visual_foundation import THEMES, VisualError, compile_scene
from mewlith.visual_renderer import quality

SIZE_PRESETS: dict[str, dict] = {
    "slide-16x9": {"id": "slide-16x9", "name": "Slide 16:9", "width": 1280, "height": 720},
    "social-post": {"id": "social-post", "name": "Social post (square)", "width": 1080, "height": 1080},
    "social-story": {"id": "social-story", "name": "Social story (9:16)", "width": 1080, "height": 1920},
    "flyer-a4": {"id": "flyer-a4", "name": "Flyer A4", "width": 794, "height": 1123},
    "banner": {"id": "banner", "name": "Banner (wide)", "width": 1600, "height": 400},
}

TEMPLATE_DIR = "artifacts/visual-studio"


def _tokens(theme: str) -> dict:
    if not isinstance(theme, str) or theme not in THEMES:
        raise VisualError("unknown theme: " + str(theme))
    return THEMES[theme]


def _preset_for(width: int, height: int) -> str:
    for preset in SIZE_PRESETS.values():
        if preset["width"] == width and preset["height"] == height:
            return preset["id"]
    return "custom"


# ------------------------------------------------------------------ element helpers
# Element dicts mirror the editor's own builders (auto_* tags included) so
# theme switching and brand-kit application keep working on template output.

def _rect(group, x, y, w, h, fill, stroke=None, radius=18, auto_fill=None,
          auto_stroke=None):
    e = {"type": "rect", "group": group, "x": x, "y": y, "w": w, "h": h,
         "fill": fill, "radius": radius}
    if stroke is not None:
        e["stroke"] = stroke
    if auto_fill:
        e["auto_fill"] = auto_fill
    if auto_stroke:
        e["auto_stroke"] = auto_stroke
    return e


def _text(group, x, y, w, h, text, size, colour, bold=False, font="default",
          style_role=None, auto_colour=None):
    e = {"type": "text", "group": group, "x": x, "y": y, "w": w, "h": h,
         "text": text, "font_size": size, "colour": colour, "bold": bold,
         "font": font}
    if style_role:
        e["style_role"] = style_role
    if auto_colour:
        e["auto_colour"] = auto_colour
    return e


def _icon(group, x, y, size, name, colour, auto_colour=None):
    e = {"type": "icon", "group": group, "x": x, "y": y, "w": size, "h": size,
         "name": name, "colour": colour}
    if auto_colour:
        e["auto_colour"] = auto_colour
    return e


def _line(group, x1, y1, x2, y2, colour, width=3, auto_colour=None,
          from_group=None, to_group=None):
    e = {"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2,
         "colour": colour, "stroke_width": width}
    if group:
        e["group"] = group
    if auto_colour:
        e["auto_colour"] = auto_colour
    if from_group:
        e["from_group"] = from_group
    if to_group:
        e["to_group"] = to_group
    return e


def _card(p, gid, x, y, w, h, title, body, icon, i, tone_mod=3):
    """One grouped card, identical to the editor's original makeCard."""
    return [
        _rect(gid, x, y, w, h, p["card"], p["border"], radius=23,
              auto_fill="card", auto_stroke="border"),
        _rect(gid, x + 20, y + 20, 79, 74, p["tones"][i % tone_mod], radius=18,
              auto_fill="tone" + str(i % tone_mod)),
        _icon(gid, x + 39, y + 35, 43, icon, p["ink"], auto_colour="ink"),
        _text(gid, x + 22, y + 110, w - 44, 46, title, 27, p["ink"], bold=True,
              style_role="heading", auto_colour="ink"),
        _text(gid, x + 22, y + 163, w - 44, 39, body, 18, p["muted"],
              style_role="body", auto_colour="muted"),
    ]


def _base(theme, layout, width, height, title, subtitle, elements,
          artboard_only=False):
    spec = {"layout": layout, "width": width, "height": height, "theme": theme,
            "title": title, "subtitle": subtitle, "elements": elements}
    if artboard_only:
        spec["artboard_only"] = True
    return spec


def _background(p, w, h):
    """Full-bleed background for artboard-only specs (no auto title strip)."""
    return _rect("background", 0, 0, w, h, p["background"], radius=0)


# ------------------------------------------------------------------ ported starters
# Geometry copied exactly from the editor's original template() builders.

def _tpl_workflow(theme):
    p = _tokens(theme)
    a = []
    cards = [("Receive", "Original document", "file"),
             ("Process", "Extract information", "idea"),
             ("Validate", "Check the evidence", "shield")]
    a.append(_line(None, 365, 393, 490, 393, p["ink"], 4, auto_colour="ink",
                   from_group="stage0", to_group="stage1"))
    a.append(_line(None, 790, 393, 915, 393, p["ink"], 4, auto_colour="ink",
                   from_group="stage1", to_group="stage2"))
    for i, (title, body, icon) in enumerate(cards):
        a += _card(p, "stage" + str(i), 65 + i * 425, 280, 300, 230,
                   title, body, icon, i)
    return _base(theme, "canvas", 1280, 720, "Intelligent processing workflow",
                 "From the original input to a verified result", a)


def _tpl_cards(theme):
    p = _tokens(theme)
    a = []
    cards = [("Design system", "Consistent visual language", "target"),
             ("Your assets", "Preserve original identity", "image"),
             ("Editable output", "Native shapes and text", "chart"),
             ("Animation", "Genuine animated GIF", "sparkle")]
    for i, (title, body, icon) in enumerate(cards):
        a += _card(p, "card" + str(i), 70 + (i % 2) * 575,
                   210 + (i // 2) * 220, 542, 205, title, body, icon, i)
    return _base(theme, "canvas", 1280, 720, "Four powerful capabilities",
                 "Design, preserve, validate and publish", a)


def _tpl_poster(theme):
    p = _tokens(theme)
    a = _card(p, "poster", 95, 250, 700, 275, "A more visual idea",
              "Give your message space to stand out.", "idea", 0)
    a.append(_rect("feature", 855, 250, 330, 290, p["tones"][1], radius=30,
                   auto_fill="tone1"))
    a.append(_icon("feature", 953, 335, 115, "sparkle", p["ink"],
                   auto_colour="ink"))
    return _base(theme, "canvas", 1280, 720, "Original editorial poster", "", a)


def _tpl_brand_launch(theme):
    p = _tokens(theme)
    a = _card(p, "story", 72, 254, 538, 248, "Our purpose",
              "A clear message that matters.", "target", 0)
    a += _card(p, "values", 669, 254, 538, 248, "Our promise",
               "Thoughtful details. Real value.", "sparkle", 1)
    return _base(theme, "canvas", 1280, 720, "A confident brand introduction",
                 "What we believe in, beautifully presented", a)


def _tpl_executive_brief(theme):
    p = _tokens(theme)
    a = _card(p, "outcome", 65, 275, 367, 238, "Outcomes",
              "Highlights that matter.", "chart", 0)
    a += _card(p, "evidence", 458, 275, 367, 238, "Evidence",
               "Measured and accountable.", "shield", 1)
    a += _card(p, "next", 851, 275, 367, 238, "Next steps",
               "Clear ownership and action.", "target", 2)
    return _base(theme, "canvas", 1280, 720, "Executive performance brief",
                 "The decisions, evidence and next actions", a)


def _tpl_blank(theme):
    # The original blank starter kept the default subtitle; keep it identical.
    return _base(theme, "canvas", 1280, 720, "Blank canvas",
                 "Original, editable components", [])


# ------------------------------------------------------------------ new diagrams

def _tpl_process_timeline(theme):
    return {"layout": "workflow", "width": 1280, "height": 720, "theme": theme,
            "title": "From brief to delivery",
            "subtitle": "Four steps, no surprises along the way",
            "nodes": [
                {"id": "brief", "title": "Brief", "text": "Agree the goal and the audience first.", "icon": "file"},
                {"id": "draft", "title": "Draft", "text": "A first version to react to, not a blank page.", "icon": "idea"},
                {"id": "review", "title": "Review", "text": "Check the evidence before anything ships.", "icon": "shield"},
                {"id": "deliver", "title": "Deliver", "text": "Export the finished, editable result.", "icon": "check"},
            ]}


def _tpl_roadmap(theme):
    return {"layout": "workflow", "width": 1280, "height": 720, "theme": theme,
            "title": "The year ahead",
            "subtitle": "Four quarters, each with one clear outcome",
            "nodes": [
                {"id": "q1", "title": "Q1 · Foundations", "text": "One source of truth for every visual choice.", "icon": "target"},
                {"id": "q2", "title": "Q2 · First impression", "text": "Typography, templates and built-in assets.", "icon": "sparkle"},
                {"id": "q3", "title": "Q3 · Depth", "text": "Versions, history and a higher editor ceiling.", "icon": "chart"},
                {"id": "q4", "title": "Q4 · Polish", "text": "Motion, print and the details that show care.", "icon": "star"},
            ]}


def _tpl_decision_tree(theme):
    p = _tokens(theme)
    # Compact heading-only root card: the standard card body would sit below
    # a card this short, so it is rebuilt with a single heading line.
    a = [_rect("root", 390, 205, 500, 110, p["card"], p["border"], radius=23,
               auto_fill="card", auto_stroke="border"),
         _text("root", 412, 222, 456, 46, "Start here", 27, p["ink"],
               bold=True, style_role="heading", auto_colour="ink"),
         _text("root", 412, 268, 456, 39, "Define the question clearly.", 18,
               p["muted"], style_role="body", auto_colour="muted")]
    a.append(_line(None, 490, 315, 320, 375, p["ink"], 3, auto_colour="ink",
                   from_group="root", to_group="yes"))
    a.append(_line(None, 790, 315, 960, 375, p["ink"], 3, auto_colour="ink",
                   from_group="root", to_group="no"))
    a += _card(p, "yes", 70, 375, 500, 205, "Yes — proceed",
               "The evidence supports it. Ship it.", "check", 1)
    a += _card(p, "no", 710, 375, 500, 205, "No — revisit",
               "Go back one step and change the brief.", "shield", 2)
    return _base(theme, "canvas", 1280, 720, "Which path do we take?",
                 "A simple decision tree", a)


def _tpl_cycle_loop(theme):
    p = _tokens(theme)
    a = []
    cards = [("Plan", "Decide what good looks like.", "target"),
             ("Make", "Build the first real version.", "sparkle"),
             ("Review", "Check it against the brief.", "shield"),
             ("Improve", "Keep what worked, fix the rest.", "chart")]
    positions = [(70, 205), (668, 205), (668, 435), (70, 435)]
    for i, (title, body, icon) in enumerate(cards):
        x, y = positions[i]
        a += _card(p, "step" + str(i), x, y, 542, 210, title, body, icon, i)
    a.append(_line(None, 612, 310, 668, 310, p["accent"], 4))
    a.append(_line(None, 939, 415, 939, 435, p["accent"], 4))
    a.append(_line(None, 668, 540, 612, 540, p["accent"], 4))
    a.append(_line(None, 341, 435, 341, 415, p["accent"], 4))
    return _base(theme, "canvas", 1280, 720, "Plan, make, review, improve",
                 "The loop every good design follows", a)


def _tpl_comparison(theme):
    p = _tokens(theme)
    a = [
        _rect("before", 70, 205, 542, 360, p["tones"][0], radius=22, auto_fill="tone0"),
        _text("before", 92, 225, 498, 46, "Before", 27, p["ink"], bold=True,
              style_role="heading", auto_colour="ink"),
        _text("before", 92, 290, 498, 40, "Six separate tools", 18, p["ink"], auto_colour="ink"),
        _text("before", 92, 345, 498, 40, "Files in three places", 18, p["ink"], auto_colour="ink"),
        _text("before", 92, 400, 498, 40, "Exports that cannot be edited", 18, p["ink"], auto_colour="ink"),
        _rect("after", 668, 205, 542, 360, p["tones"][1], radius=22, auto_fill="tone1"),
        _text("after", 690, 225, 498, 46, "After", 27, p["ink"], bold=True,
              style_role="heading", auto_colour="ink"),
        _text("after", 690, 290, 498, 40, "One local workspace", 18, p["ink"], auto_colour="ink"),
        _text("after", 690, 345, 498, 40, "Originals always preserved", 18, p["ink"], auto_colour="ink"),
        _text("after", 690, 400, 498, 40, "Editable PowerPoint and SVG", 18, p["ink"], auto_colour="ink"),
        _line(None, 640, 205, 640, 565, p["border"], 3),
    ]
    return _base(theme, "canvas", 1280, 720, "Before and after",
                 "The same work, with less friction", a)


def _tpl_funnel(theme):
    p = _tokens(theme)
    a = []
    stages = [("1 · Awareness · 12,400", 1040), ("2 · Interest · 3,100", 880),
              ("3 · Decision · 640", 720), ("4 · Purchase · 210", 560)]
    for i, (label, w) in enumerate(stages):
        x = (1280 - w) // 2
        y = 205 + i * 90
        a.append(_rect("stage" + str(i), x, y, w, 70, p["tones"][i], radius=18,
                       auto_fill="tone" + str(i)))
        a.append(_text("stage" + str(i), x + 20, y + 12, w - 40, 46, label,
                       24, p["ink"], bold=True, auto_colour="ink"))
    return _base(theme, "canvas", 1280, 720, "From first glance to purchase",
                 "Where people drop off, and where they stay", a)


def _tpl_org_chart(theme):
    p = _tokens(theme)
    a = [
        _rect("lead", 490, 200, 300, 96, p["card"], p["border"], radius=23,
              auto_fill="card", auto_stroke="border"),
        _text("lead", 510, 232, 260, 44, "Studio lead", 24, p["ink"], bold=True,
              style_role="heading", auto_colour="ink"),
        _line(None, 640, 296, 640, 340, p["ink"], 3, auto_colour="ink"),
        _line(None, 320, 340, 960, 340, p["ink"], 3, auto_colour="ink"),
        _line(None, 320, 340, 320, 360, p["ink"], 3, auto_colour="ink"),
        _line(None, 640, 340, 640, 360, p["ink"], 3, auto_colour="ink"),
        _line(None, 960, 340, 960, 360, p["ink"], 3, auto_colour="ink"),
    ]
    for i, (title, body, icon) in enumerate(
            [("Design", "The look and the layout.", "target"),
             ("Words", "The message, kept honest.", "file"),
             ("Motion", "Movement with a purpose.", "sparkle")]):
        a += _card(p, "team" + str(i), 70 + i * 370, 360, 400, 205,
                   title, body, icon, i)
    return _base(theme, "canvas", 1280, 720, "Who does what",
                 "One small team, three clear roles", a)


# ------------------------------------------------------------------ presentations

def _tpl_title_slide(theme):
    p = _tokens(theme)
    a = [
        _rect("band", 67, 300, 1146, 220, p["tones"][0], radius=30, auto_fill="tone0"),
        _icon("band", 595, 345, 120, "sparkle", p["ink"], auto_colour="ink"),
        _text("band", 117, 470, 1046, 40, "Design · Words · Motion — one team",
              24, p["ink"], auto_colour="ink"),
    ]
    return _base(theme, "canvas", 1280, 720, "A bold new chapter",
                 "Annual review · 2026", a)


def _tpl_agenda(theme):
    return {"layout": "cards", "width": 1280, "height": 720, "theme": theme,
            "title": "Today's agenda",
            "subtitle": "Ninety minutes, four conversations",
            "cards": [
                {"title": "Welcome", "text": "Where we are, and why we meet.", "icon": "users"},
                {"title": "Review", "text": "What the numbers actually say.", "icon": "chart"},
                {"title": "Decide", "text": "Three choices that need owners.", "icon": "check"},
                {"title": "Next steps", "text": "Who does what, and by when.", "icon": "arrow"},
            ]}


def _tpl_quote_slide(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1280, 720),
        _rect("bar", 67, 80, 110, 8, p["accent"], radius=4),
        _text("quote", 67, 140, 1000, 300,
              "Good design is honest. It does not hide the work behind it.",
              46, p["ink"], bold=True, font="serif"),
        _text("quote", 67, 470, 800, 40, "— Studio notes, 2026", 20,
              p["muted"], auto_colour="muted"),
        _icon("quote", 1100, 140, 90, "idea", p["accent"]),
    ]
    return _base(theme, "canvas", 1280, 720, "", "", a, artboard_only=True)


def _tpl_data_highlight(theme):
    p = _tokens(theme)
    a = []
    for i, (value, label) in enumerate(
            [("98%", "Client retention"), ("12 days", "Average delivery"),
             ("4.9 / 5", "Client rating")]):
        x = 65 + i * 393
        a.append(_rect("stat" + str(i), x, 300, 367, 220, p["tones"][i],
                       radius=22, auto_fill="tone" + str(i)))
        a.append(_text("stat" + str(i), x + 22, 330, 323, 90, value, 64,
                       p["ink"], bold=True, font="display", auto_colour="ink"))
        a.append(_text("stat" + str(i), x + 22, 430, 323, 50, label, 20,
                       p["ink"], auto_colour="ink"))
    return _base(theme, "canvas", 1280, 720, "The quarter in numbers",
                 "Measured, not guessed", a)


def _tpl_section_divider(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1280, 720),
        _rect("bar", 67, 240, 110, 8, p["accent"], radius=4),
        _text("part", 67, 280, 1100, 140, "Part two", 88, p["ink"], bold=True,
              font="display"),
        _text("part", 67, 440, 900, 50, "What we learned, and what changes next.",
              24, p["muted"], auto_colour="muted"),
    ]
    return _base(theme, "canvas", 1280, 720, "", "", a, artboard_only=True)


def _tpl_team_intro(theme):
    return {"layout": "cards", "width": 1280, "height": 720, "theme": theme,
            "title": "The people behind the work",
            "subtitle": "Small team, long memories",
            "cards": [
                {"title": "Amina · Design", "text": "The look, the layout, the details.", "icon": "person"},
                {"title": "Jonas · Words", "text": "Clear language, kept honest.", "icon": "users"},
                {"title": "Priya · Motion", "text": "Movement that earns its place.", "icon": "sparkle"},
            ]}


def _tpl_pricing_table(theme):
    return {"layout": "cards", "width": 1280, "height": 720, "theme": theme,
            "title": "Simple pricing, no surprises",
            "subtitle": "Every plan keeps your files on your machine",
            "cards": [
                {"title": "Starter · £9", "text": "One canvas, core exports, local only.", "icon": "check"},
                {"title": "Studio · £29", "text": "Templates, brand kits and motion.", "icon": "star"},
                {"title": "Team · £79", "text": "Shared kits and priority support.", "icon": "shield"},
            ]}


# ------------------------------------------------------------------ social

def _tpl_social_post(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1080, 1080),
        _rect("band", 0, 0, 1080, 460, p["tones"][0], radius=0, auto_fill="tone0"),
        _icon("band", 470, 120, 140, "sparkle", p["ink"], auto_colour="ink"),
        _text("post", 80, 500, 920, 180, "New collection", 72, p["ink"],
              bold=True, font="display"),
        _text("post", 80, 700, 920, 120,
              "Fresh work, made locally. See the full set in the studio.",
              24, p["muted"], auto_colour="muted"),
        _text("post", 80, 880, 920, 40, "Mewlith · Local-first design", 20,
              p["ink"], auto_colour="ink"),
    ]
    return _base(theme, "canvas", 1080, 1080, "", "", a, artboard_only=True)


def _tpl_social_story(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1080, 1920),
        _rect("band", 0, 0, 1080, 760, p["tones"][1], radius=0, auto_fill="tone1"),
        _icon("band", 450, 220, 180, "idea", p["ink"], auto_colour="ink"),
        _text("story", 80, 900, 920, 260, "Your story starts here", 84,
              p["ink"], bold=True, font="display"),
        _text("story", 80, 1200, 920, 200,
              "Three steps. One finished design. No uploads to the cloud.",
              28, p["muted"], auto_colour="muted"),
        _text("story", 80, 1500, 920, 60, "Open Visual Studio", 28, p["ink"],
              bold=True, auto_colour="ink"),
        _text("story", 80, 1700, 920, 40, "Mewlith · Local-first design", 20,
              p["muted"], auto_colour="muted"),
    ]
    return _base(theme, "canvas", 1080, 1920, "", "", a, artboard_only=True)


def _tpl_social_quote(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1080, 1080),
        _rect("bar", 80, 120, 110, 8, p["accent"], radius=4),
        _text("quote", 80, 200, 920, 420, "Make it simple, but significant.",
              54, p["ink"], bold=True, font="serif"),
        _text("quote", 80, 660, 920, 50, "— The studio motto", 22, p["muted"],
              auto_colour="muted"),
    ]
    return _base(theme, "canvas", 1080, 1080, "", "", a, artboard_only=True)


def _tpl_social_event(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1080, 1080),
        _rect("band", 0, 0, 1080, 380, p["tones"][2], radius=0, auto_fill="tone2"),
        _text("band", 80, 120, 920, 130, "14 MAR", 88, p["ink"], bold=True,
              font="display", auto_colour="ink"),
        _text("event", 80, 460, 920, 140, "Spring open studio", 56, p["ink"],
              bold=True, font="display"),
        _text("event", 80, 640, 920, 160,
              "Join us for an evening of new work, honest critique and cake.",
              26, p["muted"], auto_colour="muted"),
        _text("event", 80, 860, 920, 50, "6–9 pm · The Old Workshop · Free entry",
              22, p["muted"], auto_colour="muted"),
    ]
    return _base(theme, "canvas", 1080, 1080, "", "", a, artboard_only=True)


def _tpl_social_sale(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1080, 1080),
        _text("sale", 80, 180, 920, 220, "SALE", 88, p["ink"], bold=True,
              font="display"),
        _text("sale", 80, 440, 920, 90, "Up to 30% off prints", 40, p["ink"],
              bold=True),
        _text("sale", 80, 580, 920, 120,
              "This weekend only. Members get early access on Friday.",
              26, p["muted"], auto_colour="muted"),
        _rect("band", 0, 760, 1080, 320, p["tones"][3], radius=0, auto_fill="tone3"),
        _icon("band", 470, 830, 140, "star", p["ink"], auto_colour="ink"),
    ]
    return _base(theme, "canvas", 1080, 1080, "", "", a, artboard_only=True)


def _tpl_social_story_quote(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1080, 1920),
        _rect("bar", 80, 200, 110, 8, p["accent"], radius=4),
        _text("quote", 80, 300, 920, 500, "Less, but better.", 60, p["ink"],
              bold=True, font="serif"),
        _text("quote", 80, 860, 920, 50, "— Studio motto", 24, p["muted"],
              auto_colour="muted"),
        _icon("quote", 450, 1100, 180, "sparkle", p["accent"]),
        _rect("band", 0, 1400, 1080, 520, p["tones"][4], radius=0, auto_fill="tone4"),
        _text("band", 80, 1560, 920, 80, "New work every Friday.", 28,
              p["ink"], auto_colour="ink"),
    ]
    return _base(theme, "canvas", 1080, 1920, "", "", a, artboard_only=True)


# ------------------------------------------------------------------ posters

def _tpl_flyer_a4(theme):
    p = _tokens(theme)
    a = [
        _background(p, 794, 1123),
        _rect("band", 0, 0, 794, 300, p["tones"][0], radius=0, auto_fill="tone0"),
        _text("band", 56, 60, 682, 120, "Summer fair", 54, p["ink"], bold=True,
              font="display", auto_colour="ink"),
        _text("band", 56, 190, 682, 60, "Saturday 20 June · 10 am – 4 pm", 24,
              p["ink"], auto_colour="ink"),
        _text("flyer", 56, 360, 682, 150,
              "Stalls, music, food and games for the whole family. All welcome.",
              22, p["ink"], auto_colour="ink"),
    ]
    for i, (icon, label) in enumerate(
            [("users", "Local makers and artists"),
             ("image", "Live music all afternoon"),
             ("sparkle", "Food from twelve kitchens")]):
        y = 560 + i * 80
        a.append(_icon("row" + str(i), 56, y, 48, icon, p["accent"]))
        a.append(_text("row" + str(i), 120, y + 4, 618, 50, label, 20,
                       p["ink"], auto_colour="ink"))
    a.append(_text("flyer", 56, 1020, 682, 40, "The Old Workshop · Free entry",
                   18, p["muted"], auto_colour="muted"))
    return _base(theme, "canvas", 794, 1123, "", "", a, artboard_only=True)


def _tpl_event_poster(theme):
    p = _tokens(theme)
    a = [
        _background(p, 794, 1123),
        _rect("band", 0, 0, 794, 420, p["tones"][5], radius=0, auto_fill="tone5"),
        _text("band", 56, 80, 682, 130, "FRI 14", 88, p["ink"], bold=True,
              font="display", auto_colour="ink"),
        _text("band", 56, 230, 682, 110, "Open studio night", 48, p["ink"],
              bold=True, font="display", auto_colour="ink"),
        _text("poster", 56, 500, 682, 160,
              "New work on the walls, makers in the room, and an honest look at what we made this year.",
              24, p["ink"], auto_colour="ink"),
        _text("poster", 56, 700, 682, 50, "6–9 pm · The Old Workshop", 22,
              p["muted"], auto_colour="muted"),
        _text("poster", 56, 760, 682, 50, "Free entry · All welcome", 22,
              p["muted"], auto_colour="muted"),
        _icon("poster", 56, 880, 80, "sparkle", p["accent"]),
        _text("poster", 56, 1010, 682, 40, "mewlith.com", 18, p["muted"],
              auto_colour="muted"),
    ]
    return _base(theme, "canvas", 794, 1123, "", "", a, artboard_only=True)


def _tpl_banner(theme):
    p = _tokens(theme)
    a = [
        _rect("band", 83, 190, 900, 130, p["tones"][0], radius=18, auto_fill="tone0"),
        _text("band", 105, 225, 856, 60, "Free delivery this week", 24,
              p["ink"], bold=True, auto_colour="ink"),
        _icon("banner", 1100, 200, 110, "sparkle", p["accent"]),
        _text("banner", 1240, 235, 260, 50, "Shop now", 28, p["ink"],
              bold=True, auto_colour="ink"),
    ]
    return _base(theme, "canvas", 1600, 400, "New season collection",
                 "Fresh work, ready to share", a)


def _tpl_announcement_banner(theme):
    p = _tokens(theme)
    a = [
        _rect("band", 83, 190, 700, 130, p["tones"][1], radius=18, auto_fill="tone1"),
        _text("band", 105, 225, 656, 60, "Two roles open now", 24, p["ink"],
              bold=True, auto_colour="ink"),
        _icon("banner", 900, 200, 110, "users", p["accent"]),
        _text("banner", 1050, 235, 400, 50, "Apply by 30 June", 28, p["ink"],
              bold=True, auto_colour="ink"),
    ]
    return _base(theme, "canvas", 1600, 400, "We are hiring",
                 "Join a small team doing careful work", a)


# ------------------------------------------------------------------ brand

def _tpl_brand_values(theme):
    return {"layout": "cards", "width": 1280, "height": 720, "theme": theme,
            "title": "What we stand for",
            "subtitle": "Three values, kept in every piece of work",
            "cards": [
                {"title": "Honest", "text": "Say what is real, even when it is awkward.", "icon": "shield"},
                {"title": "Careful", "text": "Check before shipping, every single time.", "icon": "check"},
                {"title": "Local", "text": "Your work stays on your machine.", "icon": "lock"},
            ]}


def _tpl_brand_cover(theme):
    p = _tokens(theme)
    a = [
        _background(p, 1280, 720),
        _rect("bar", 67, 120, 110, 8, p["accent"], radius=4),
        _text("cover", 67, 170, 1100, 150, "Mewlith", 84, p["ink"], bold=True,
              font="display"),
        _text("cover", 67, 340, 1000, 60, "Build. Automate. Evolve.", 30,
              p["muted"], auto_colour="muted"),
        _rect("band", 67, 460, 1146, 140, p["tones"][2], radius=30, auto_fill="tone2"),
        _text("band", 117, 505, 1046, 50, "A local-first studio for careful work.",
              24, p["ink"], auto_colour="ink"),
    ]
    return _base(theme, "canvas", 1280, 720, "", "", a, artboard_only=True)


# ------------------------------------------------------------------ registry

def _entry(template_id, name, category, size, builder):
    return {"id": template_id, "name": name, "category": category,
            "size": size, "spec": builder}


TEMPLATES: dict[str, dict] = {
    e["id"]: e for e in [
        _entry("workflow", "Workflow", "diagrams", "slide-16x9", _tpl_workflow),
        _entry("process-timeline", "Process timeline", "diagrams", "slide-16x9", _tpl_process_timeline),
        _entry("decision-tree", "Decision tree", "diagrams", "slide-16x9", _tpl_decision_tree),
        _entry("cycle-loop", "Improvement loop", "diagrams", "slide-16x9", _tpl_cycle_loop),
        _entry("comparison", "Before / after", "diagrams", "slide-16x9", _tpl_comparison),
        _entry("roadmap", "Year roadmap", "diagrams", "slide-16x9", _tpl_roadmap),
        _entry("funnel", "Funnel", "diagrams", "slide-16x9", _tpl_funnel),
        _entry("org-chart", "Team chart", "diagrams", "slide-16x9", _tpl_org_chart),
        _entry("cards", "Feature cards", "presentations", "slide-16x9", _tpl_cards),
        _entry("executive-brief", "Executive brief", "presentations", "slide-16x9", _tpl_executive_brief),
        _entry("title-slide", "Title slide", "presentations", "slide-16x9", _tpl_title_slide),
        _entry("agenda", "Meeting agenda", "presentations", "slide-16x9", _tpl_agenda),
        _entry("quote-slide", "Quote slide", "presentations", "slide-16x9", _tpl_quote_slide),
        _entry("data-highlight", "Numbers highlight", "presentations", "slide-16x9", _tpl_data_highlight),
        _entry("section-divider", "Section divider", "presentations", "slide-16x9", _tpl_section_divider),
        _entry("team-intro", "Team introductions", "presentations", "slide-16x9", _tpl_team_intro),
        _entry("pricing-table", "Pricing table", "presentations", "slide-16x9", _tpl_pricing_table),
        _entry("blank", "Blank canvas", "presentations", "slide-16x9", _tpl_blank),
        _entry("social-post", "Social announcement", "social", "social-post", _tpl_social_post),
        _entry("social-story", "Social story", "social", "social-story", _tpl_social_story),
        _entry("social-quote", "Social quote", "social", "social-post", _tpl_social_quote),
        _entry("social-event", "Social event", "social", "social-post", _tpl_social_event),
        _entry("social-sale", "Social sale", "social", "social-post", _tpl_social_sale),
        _entry("social-story-quote", "Story quote", "social", "social-story", _tpl_social_story_quote),
        _entry("poster", "Editorial poster", "posters", "slide-16x9", _tpl_poster),
        _entry("flyer-a4", "Community flyer", "posters", "flyer-a4", _tpl_flyer_a4),
        _entry("event-poster", "Event poster", "posters", "flyer-a4", _tpl_event_poster),
        _entry("banner", "Season banner", "posters", "banner", _tpl_banner),
        _entry("announcement-banner", "Hiring banner", "posters", "banner", _tpl_announcement_banner),
        _entry("brand-launch", "Brand launch", "brand", "slide-16x9", _tpl_brand_launch),
        _entry("brand-values", "Brand values", "brand", "slide-16x9", _tpl_brand_values),
        _entry("brand-cover", "Brand cover", "brand", "slide-16x9", _tpl_brand_cover),
    ]
}


def template_spec(template_id: str, theme: str = "illustrated-workflow") -> dict:
    """Build the design spec for a built-in or user template id."""
    if isinstance(template_id, str) and template_id.startswith("user:"):
        return load_user_template(template_id)
    if not isinstance(template_id, str) or template_id not in TEMPLATES:
        raise VisualError("unknown template: " + str(template_id))
    return TEMPLATES[template_id]["spec"](theme)


def list_templates() -> list[dict]:
    """Metadata for /presets: built-ins first, then saved user templates."""
    builtins = [{"id": e["id"], "name": e["name"], "category": e["category"],
                 "size": e["size"]} for e in TEMPLATES.values()]
    return builtins + list_user_templates()


# ------------------------------------------------------------------ user templates

def _template_dir() -> Path:
    return sandbox.resolve(TEMPLATE_DIR, base=sandbox.default_root().resolve(),
                           allow_outside=False)


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", str(name).lower().strip()).strip("-")
    return (slug[:44].strip("-") or "template")


def _validate_template_spec(spec: Any) -> dict:
    """A user template must compile and pass the quality gates as any spec."""
    if not isinstance(spec, dict):
        raise VisualError("template spec must be a JSON object")
    scene = compile_scene(spec)
    findings = quality(scene)
    if findings:
        raise VisualError("template fails the visual quality check: " +
                          "; ".join(findings[:5]))
    return spec


def save_user_template(name: str, spec: dict) -> str:
    """Save a validated spec as a reusable template; returns its id."""
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise VisualError("template name must be 1 to 80 characters")
    _validate_template_spec(spec)
    folder = _template_dir()
    folder.mkdir(parents=True, exist_ok=True)
    slug = _slug(name)
    unique = slug
    counter = 2
    while (folder / f"template-{unique}.template.json").exists():
        unique = f"{slug}-{counter}"
        counter += 1
    target = folder / f"template-{unique}.template.json"
    payload = json.dumps(
        {"schema": 1, "name": name.strip(), "spec": spec,
         "size": _preset_for(int(spec.get("width", 1280)),
                             int(spec.get("height", 720)))},
        ensure_ascii=False, indent=2).encode("utf-8")
    with target.open("xb") as f:
        f.write(payload)
    return "user:" + unique


def list_user_templates() -> list[dict]:
    """Saved user templates, newest first; unreadable files are skipped."""
    folder = _template_dir()
    if not folder.is_dir():
        return []
    found = []
    for p in sorted(folder.glob("template-*.template.json"),
                    key=lambda q: q.stat().st_mtime, reverse=True):
        if p.is_symlink() or not p.is_file() or p.stat().st_size > 512 * 1024:
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if raw.get("schema") != 1 or not isinstance(raw.get("spec"), dict):
                continue
            _validate_template_spec(raw["spec"])
        except (OSError, ValueError):
            continue
        found.append({"id": "user:" + p.name[len("template-"):-len(".template.json")],
                      "name": str(raw.get("name", "Untitled template"))[:80],
                      "category": "user",
                      "size": str(raw.get("size", "custom"))})
    return found


def load_user_template(template_id: str) -> dict:
    """Return the saved spec for a user:<slug> id, validated on load."""
    slug = template_id[len("user:"):]
    if not re.fullmatch(r"[a-z0-9-]+", slug):
        raise VisualError("unknown template: " + template_id)
    target = _template_dir() / f"template-{slug}.template.json"
    try:
        if target.is_symlink() or not target.is_file():
            raise VisualError("unknown template: " + template_id)
        raw = json.loads(target.read_text(encoding="utf-8"))
        if raw.get("schema") != 1 or not isinstance(raw.get("spec"), dict):
            raise VisualError("saved template is invalid")
    except (OSError, ValueError) as exc:
        raise VisualError("saved template is invalid: " + str(exc)) from None
    return _validate_template_spec(raw["spec"])

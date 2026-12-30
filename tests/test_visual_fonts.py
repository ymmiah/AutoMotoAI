"""Tests for the Phase 4.1 font system (G1): registry, validation, renderers."""
from __future__ import annotations

import pytest
from PIL import ImageFont

from mewlith.visual_foundation import VisualError, compile_scene
from mewlith.visual_fonts import FONTS, default_font_id, font_for, raster_font
from mewlith.visual_renderer import raster, svg_string


def test_registry_has_the_minimum_set_with_required_keys():
    assert set(FONTS) == {"default", "serif", "mono", "display"}
    for font_id, entry in FONTS.items():
        assert entry["label"]
        assert entry["svg_family"]
        assert entry["pptx_family"]
        assert len(entry["raster"]) >= 2
        assert len(entry["raster_bold"]) >= 2
    assert default_font_id() == "default"


def test_font_for_rejects_unknown_ids():
    assert font_for("serif")["pptx_family"] == "Georgia"
    assert font_for("mono")["pptx_family"] == "Consolas"
    assert font_for("display")["pptx_family"] == "Calibri"
    for bad in ("comic", "", None, 42):
        with pytest.raises(VisualError):
            font_for(bad)


def test_every_font_resolves_to_a_real_truetype_file():
    # Each entry must resolve on this host without a download; the first
    # candidate is the intended face, the rest are fallbacks.
    for font_id in FONTS:
        for bold in (False, True):
            font = raster_font(font_id, 20, bold)
            assert isinstance(font, ImageFont.FreeTypeFont)
            larger = raster_font(font_id, 60, bold)
            assert larger.size == 60
            assert larger.getlength("Readable heading") > 2 * font.getlength("Readable heading")


def test_missing_installed_fonts_fallback_keeps_requested_size(monkeypatch):
    original = ImageFont.truetype

    def no_installed_fonts(file, *args, **kwargs):
        if isinstance(file, str):
            raise OSError("synthetic missing system font")
        return original(file, *args, **kwargs)

    monkeypatch.setattr(ImageFont, "truetype", no_installed_fonts)
    small = raster_font("display", 20, True)
    large = raster_font("display", 60, True)
    assert large.size == 60
    assert large.getlength("Readable heading") > 2 * small.getlength("Readable heading")


def test_canvas_text_accepts_a_font_and_defaults_without_one():
    base = {"layout": "canvas", "width": 1280, "height": 720,
            "theme": "editorial-light", "title": "Fonts",
            "elements": [
                {"type": "text", "x": 67, "y": 250, "w": 1100, "h": 80,
                 "text": "Serif heading", "font_size": 40, "font": "serif", "bold": True},
                {"type": "text", "x": 67, "y": 350, "w": 1100, "h": 80,
                 "text": "Plain heading", "font_size": 40},
            ]}
    scene = compile_scene(base)
    texts = [e for e in scene["elements"] if e["type"] == "text"
             and e.get("role") == "user-text"]
    assert texts[0]["font"] == "serif"
    assert texts[1]["font"] == "default"


def test_unknown_font_is_rejected_at_compile_time():
    spec = {"layout": "canvas", "width": 1280, "height": 720,
            "theme": "editorial-light", "title": "Fonts",
            "elements": [{"type": "text", "x": 67, "y": 250, "w": 1100,
                          "h": 80, "text": "Nope", "font_size": 40,
                          "font": "comic"}]}
    with pytest.raises(VisualError):
        compile_scene(spec)


def test_each_font_renders_and_svg_carries_its_family():
    for font_id, entry in FONTS.items():
        spec = {"layout": "canvas", "width": 1280, "height": 720,
                "theme": "editorial-light", "title": "Fonts",
                "elements": [{"type": "text", "x": 67, "y": 250, "w": 1100,
                              "h": 80, "text": "Sample " + font_id,
                              "font_size": 40, "font": font_id, "bold": True}]}
        scene = compile_scene(spec)
        assert raster(scene).size == (1280, 720)
        svg = svg_string(scene)
        assert entry["svg_family"].split(",")[0] in svg


def test_pptx_uses_the_registry_family(tmp_path):
    from pptx import Presentation
    from mewlith.visual_renderer import render
    spec = {"layout": "canvas", "width": 1280, "height": 720,
            "theme": "editorial-light", "title": "Fonts",
            "elements": [{"type": "text", "x": 67, "y": 250, "w": 1100,
                          "h": 80, "text": "Mono sample", "font_size": 40,
                          "font": "mono"}]}
    dest = tmp_path / "fonts.pptx"
    render(compile_scene(spec), dest)
    prs = Presentation(str(dest))
    names = {run.font.name for shape in prs.slides[0].shapes
             if shape.has_text_frame for p in shape.text_frame.paragraphs
             for run in p.runs}
    assert "Consolas" in names

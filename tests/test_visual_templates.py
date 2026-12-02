"""Tests for the Phase 4.1 template library and size presets (G3)."""
from __future__ import annotations

import pytest

from mewlith.visual_foundation import THEMES, VisualError, compile_scene
from mewlith.visual_renderer import quality, raster
from mewlith.visual_templates import (
    SIZE_PRESETS, TEMPLATES, list_templates, list_user_templates,
    load_user_template, save_user_template, template_spec)


def test_size_presets_match_the_contract():
    assert SIZE_PRESETS["slide-16x9"] == {"id": "slide-16x9", "name": "Slide 16:9",
                                          "width": 1280, "height": 720}
    assert SIZE_PRESETS["social-post"]["width"] == 1080
    assert SIZE_PRESETS["social-post"]["height"] == 1080
    assert SIZE_PRESETS["social-story"] == {"id": "social-story",
                                            "name": "Social story (9:16)",
                                            "width": 1080, "height": 1920}
    assert SIZE_PRESETS["flyer-a4"] == {"id": "flyer-a4", "name": "Flyer A4",
                                        "width": 794, "height": 1123}
    assert SIZE_PRESETS["banner"] == {"id": "banner", "name": "Banner (wide)",
                                      "width": 1600, "height": 400}
    for preset in SIZE_PRESETS.values():
        assert 640 <= preset["width"] <= 1920
        assert 400 <= preset["height"] <= 1920
        assert preset["width"] * preset["height"] <= 2_100_000


def test_library_has_dozens_of_starters_across_categories():
    assert len(TEMPLATES) >= 30
    categories = {e["category"] for e in TEMPLATES.values()}
    assert categories == {"diagrams", "presentations", "social", "posters", "brand"}
    for category in categories:
        assert sum(1 for e in TEMPLATES.values()
                   if e["category"] == category) >= 3
    for template_id, entry in TEMPLATES.items():
        assert entry["size"] in SIZE_PRESETS
        assert entry["name"]
        assert callable(entry["spec"])


def test_every_template_compiles_and_passes_quality_in_every_theme():
    for template_id, entry in TEMPLATES.items():
        for theme in THEMES:
            spec = entry["spec"](theme)
            scene = compile_scene(spec)
            assert quality(scene) == [], (template_id, theme)
            assert raster(scene).size == (spec["width"], spec["height"])


def test_ported_starters_keep_their_original_geometry():
    workflow = template_spec("workflow", "illustrated-workflow")
    stages = [e for e in workflow["elements"]
              if e.get("group", "").startswith("stage")]
    assert sorted({e["group"] for e in stages}) == ["stage0", "stage1", "stage2"]
    first_card = next(e for e in stages if e["type"] == "rect"
                      and e["w"] == 300 and e["h"] == 230)
    assert (first_card["x"], first_card["y"], first_card["w"], first_card["h"]) == (65, 280, 300, 230)
    cards = template_spec("cards", "illustrated-workflow")
    assert len({e["group"] for e in cards["elements"]}) == 4
    poster = template_spec("poster", "illustrated-workflow")
    feature = [e for e in poster["elements"] if e.get("group") == "feature"]
    assert len(feature) == 2  # tone panel + sparkle icon
    assert template_spec("blank", "illustrated-workflow")["elements"] == []
    assert template_spec("blank", "illustrated-workflow")["title"] == "Blank canvas"


def test_template_spec_rejects_unknown_ids_and_themes():
    with pytest.raises(VisualError):
        template_spec("no-such-template")
    with pytest.raises(VisualError):
        template_spec("workflow", "no-such-theme")


def _simple_spec():
    return {"layout": "canvas", "width": 1280, "height": 720,
            "theme": "editorial-light", "title": "My starter",
            "elements": [{"type": "text", "x": 67, "y": 250, "w": 1100,
                          "h": 80, "text": "Hello", "font_size": 40}]}


def test_user_template_round_trip():
    template_id = save_user_template("My starter", _simple_spec())
    assert template_id == "user:my-starter"
    listed = list_user_templates()
    assert [t["id"] for t in listed] == ["user:my-starter"]
    assert listed[0]["category"] == "user"
    assert listed[0]["size"] == "slide-16x9"
    assert load_user_template(template_id)["title"] == "My starter"
    assert template_spec(template_id)["title"] == "My starter"
    assert any(t["id"] == "user:my-starter" for t in list_templates())


def test_user_template_names_are_uniquified_not_overwritten():
    first = save_user_template("Same name", _simple_spec())
    second = save_user_template("Same name", _simple_spec())
    assert first == "user:same-name"
    assert second == "user:same-name-2"
    assert len(list_user_templates()) == 2


def test_user_template_rejects_invalid_specs():
    bad = _simple_spec()
    bad["elements"] = [{"type": "text", "x": 67, "y": 250, "w": 1100,
                        "h": 80, "text": "Nope", "font_size": 40,
                        "font": "comic"}]
    with pytest.raises(VisualError):
        save_user_template("Broken", bad)
    with pytest.raises(VisualError):
        save_user_template("", _simple_spec())
    with pytest.raises(VisualError):
        load_user_template("user:no-such-template")
    with pytest.raises(VisualError):
        load_user_template("user:../escape")

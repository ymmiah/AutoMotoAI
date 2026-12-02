"""Phase 4.1 export quality (G5 part 1): scale, DPI, transparent PNG, vector PDF.

Defaults stay today's behaviour (1x, 96 dpi, opaque, flattened raster PDF).
All new paths go through the same quality gates as the existing exports.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader

from mewlith import sandbox, server
from mewlith.visual_foundation import VisualError, compile_scene
from mewlith.visual_renderer import render

H = {"X-Mewlith-Token": server.SESSION_TOKEN}
URL = "/api/visual/studio"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("MEWLITH_MODE", raising=False)
    monkeypatch.setenv("MEWLITH_RATE_LIMIT", "10000")
    return TestClient(server.app)


def spec():
    return {
        "width": 800, "height": 500, "theme": "illustrated-workflow",
        "layout": "canvas", "title": "Visual Studio test",
        "subtitle": "Real editable scene",
        "elements": [
            {"type": "line", "x1": 290, "y1": 350, "x2": 510, "y2": 350,
             "colour": "#25252D", "stroke_width": 3},
            {"type": "rect", "x": 80, "y": 270, "w": 210, "h": 160,
             "fill": "#FFFFFF", "stroke": "#25252D"},
            {"type": "text", "x": 98, "y": 314, "w": 165, "h": 70,
             "text": "Receive", "font_size": 28, "colour": "#22252C", "bold": True},
            {"type": "rect", "x": 510, "y": 270, "w": 210, "h": 160,
             "fill": "#FFFFFF", "stroke": "#25252D"},
            {"type": "text", "x": 529, "y": 314, "w": 165, "h": 70,
             "text": "Verify", "font_size": 28, "colour": "#22252C", "bold": True},
        ],
    }


def scene():
    return compile_scene(spec())


def _exported(client, payload):
    r = client.post(URL + "/export", headers=H, json=payload)
    assert r.status_code == 200, r.text
    return sandbox.default_root() / r.json()["path"], r.json()


# --- renderer: scale and DPI ------------------------------------------------

def test_render_scale_two_png_has_doubled_dimensions_and_dpi_metadata(tmp_path):
    target = tmp_path / "scale2.png"
    render(scene(), target, scale=2, dpi=300)
    with Image.open(target) as im:
        assert im.size == (1600, 1000)
        assert im.mode == "RGB"
        assert im.info["dpi"] == pytest.approx((300, 300), abs=0.01)


def test_render_defaults_are_today_behaviour(tmp_path):
    target = tmp_path / "default.png"
    render(scene(), target)
    with Image.open(target) as im:
        assert im.size == (800, 500)
        assert im.mode == "RGB"
        assert im.info["dpi"] == pytest.approx((96, 96), abs=0.05)  # PNG stores px/m, so 96 reads back as 96.012


def test_render_jpg_carries_dpi_metadata(tmp_path):
    target = tmp_path / "photo.jpg"
    render(scene(), target, dpi=150)
    with Image.open(target) as im:
        assert im.size == (800, 500)
        assert im.info["dpi"] == pytest.approx((150, 150), abs=0.01)


# --- renderer: transparent PNG ----------------------------------------------

def test_render_transparent_png_has_alpha_and_no_background_fill(tmp_path):
    target = tmp_path / "transparent.png"
    render(scene(), target, transparent=True)
    with Image.open(target) as im:
        assert im.mode == "RGBA"
        assert im.size == (800, 500)
        assert im.getpixel((0, 0))[3] == 0  # canvas corner: no background fill
        assert im.getpixel((150, 300))[3] == 255  # inside the white card: opaque


# --- renderer: vector PDF ----------------------------------------------------

def test_render_vector_pdf_has_selectable_text(tmp_path):
    target = tmp_path / "vector.pdf"
    render(scene(), target, pdf_vector=True, dpi=150)
    reader = PdfReader(str(target))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    assert "Visual Studio test" in text
    assert "Receive" in text and "Verify" in text
    # Page size follows the DPI: 800 px at 150 dpi is 5.33 in wide.
    assert float(reader.pages[0].mediabox.width) == pytest.approx(800 * 72 / 150, abs=0.5)


def test_render_raster_pdf_has_no_selectable_text(tmp_path):
    target = tmp_path / "raster.pdf"
    render(scene(), target, dpi=300)
    reader = PdfReader(str(target))
    assert len(reader.pages) == 1
    assert not (reader.pages[0].extract_text() or "").strip()


# --- renderer: rejections ------------------------------------------------------

@pytest.mark.parametrize("kwargs", [
    {"scale": 0}, {"scale": 4}, {"dpi": 72}, {"dpi": 200},
    {"transparent": True}, {"pdf_vector": True},
])
def test_render_rejects_invalid_export_options(tmp_path, kwargs):
    # transparent/pdf_vector are tested here on a JPG target, where both
    # are rejected; scale/dpi are rejected for every format.
    with pytest.raises(VisualError):
        render(scene(), tmp_path / "bad.jpg", **kwargs)


def test_render_rejects_gif_over_one_megapixel_after_scaling(tmp_path):
    with pytest.raises(VisualError, match="megapixel"):
        render(scene(), tmp_path / "big.gif", scale=3,
               animation={"effect": "flow", "frames": 8, "duration_ms": 100, "loop": 0})


def test_render_scaled_gif_within_cap_works(tmp_path):
    target = tmp_path / "small.gif"
    render(scene(), target, scale=1,
           animation={"effect": "flow", "frames": 8, "duration_ms": 100, "loop": 0})
    with Image.open(target) as im:
        assert im.size == (800, 500)
        assert getattr(im, "n_frames", 1) >= 2


# --- API: presets and single-page export --------------------------------------

def test_presets_advertise_export_options(client):
    r = client.get(URL + "/presets", headers=H)
    assert r.status_code == 200
    assert r.json()["export_options"] == {
        "scales": [1, 2, 3], "dpis": [96, 150, 300],
        "transparent_png": True, "vector_pdf": True}


def test_api_export_scale_two_png(client):
    path, data = _exported(client, {"spec": spec(), "name": "Scaled",
                                    "format": "png", "scale": 2, "dpi": 300})
    assert data["export_options"] == {"scale": 2, "dpi": 300,
                                      "transparent": False, "pdf_vector": False}
    with Image.open(path) as im:
        assert im.size == (1600, 1000)
        assert im.info["dpi"] == pytest.approx((300, 300), abs=0.01)
    manifest = json.loads((sandbox.default_root() / data["manifest"]).read_text())
    assert manifest["export_options"]["scale"] == 2


def test_api_export_transparent_png(client):
    path, _ = _exported(client, {"spec": spec(), "name": "Clear",
                                 "format": "png", "transparent": True})
    with Image.open(path) as im:
        assert im.mode == "RGBA"
        assert im.getpixel((0, 0))[3] == 0


def test_api_export_vector_pdf_text_is_selectable(client):
    path, _ = _exported(client, {"spec": spec(), "name": "Vector",
                                 "format": "pdf", "pdf_vector": True})
    text = PdfReader(str(path)).pages[0].extract_text()
    assert "Receive" in text and "Verify" in text


@pytest.mark.parametrize("payload", [
    {"format": "png", "scale": 4},
    {"format": "png", "scale": 0},
    {"format": "png", "dpi": 200},
    {"format": "jpg", "transparent": True},
    {"format": "png", "pdf_vector": True},
    {"format": "pdf", "transparent": True},
])
def test_api_export_rejects_invalid_option_combinations(client, payload):
    r = client.post(URL + "/export", headers=H,
                    json={"spec": spec(), "name": "Bad", **payload})
    assert r.status_code == 422, r.text


def test_api_export_gif_rejects_scale_over_cap(client):
    r = client.post(URL + "/export", headers=H, json={
        "spec": spec(), "name": "Big", "format": "gif", "scale": 3,
        "animation": {"effect": "flow", "frames": 8, "duration_ms": 100, "loop": 0}})
    assert r.status_code == 422
    assert "megapixel" in r.text


# --- API: multi-page document export ------------------------------------------

def _page(index):
    return {"name": f"Slide {index}", "spec": {
        "layout": "canvas", "artboard_only": True,
        "width": 800, "height": 500, "theme": "editorial-light",
        "title": f"Source {index}",
        "elements": [{
            "type": "text", "x": 65, "y": 100, "w": 550, "h": 90,
            "text": f"Distinct editable content {index}",
            "font_size": 30, "colour": "#172638", "bold": True,
        }],
    }}


def test_api_document_export_vector_pdf(client):
    doc = {"name": "A real presentation",
           "pages": [_page(1), _page(2)]}
    r = client.post(URL + "/document/export", headers=H, json={
        **doc, "format": "pdf", "dpi": 150, "pdf_vector": True})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["export_options"] == {"dpi": 150, "pdf_vector": True}
    reader = PdfReader(str(sandbox.default_root() / data["path"]))
    assert len(reader.pages) == 2
    assert "Distinct editable content 1" in reader.pages[0].extract_text()
    assert "Distinct editable content 2" in reader.pages[1].extract_text()


def test_api_document_export_rejects_bad_dpi(client):
    doc = {"name": "A real presentation", "pages": [_page(1)]}
    r = client.post(URL + "/document/export", headers=H, json={
        **doc, "format": "pdf", "dpi": 200})
    assert r.status_code == 422

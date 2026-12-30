"""Layout-10 prompt generation: deterministic editable layered specs.

The endpoint is procedural and local (no model, no network, no files):
the same prompt/kind/variation must return the identical spec, every
returned spec must pass the same preview/save/export gates as a hand-made
canvas, and related layers must share a group so they move together.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageChops

from mewlith import sandbox, server
from mewlith.hosted import path_allowed
from mewlith.visual_foundation import compile_scene
from mewlith.visual_generate import SIZES, effective_variation, generate_design
from mewlith.visual_renderer import quality

H = {"X-Mewlith-Token": server.SESSION_TOKEN}
URL = "/api/visual/studio/generate"
PROMPT = "a minimal paw mark for a pet bakery"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("MEWLITH_MODE", raising=False)
    monkeypatch.setenv("MEWLITH_RATE_LIMIT", "10000")
    return TestClient(server.app)


def make(client, prompt=PROMPT, kind="image", **extra):
    r = client.post(URL, headers=H, json={"prompt": prompt, "kind": kind, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_generate_requires_auth_and_is_hosted_whitelisted(client):
    assert client.post(URL, json={"prompt": PROMPT, "kind": "logo"}).status_code == 403
    assert path_allowed("POST", URL)
    assert not path_allowed("GET", URL)
    assert not path_allowed("DELETE", URL)


@pytest.mark.parametrize("kind", ["logo", "image", "gif", "svg"])
def test_each_kind_returns_grouped_layered_spec_that_previews(client, kind):
    data = make(client, kind=kind)
    spec = data["spec"]
    assert data["kind"] == kind and data["editable"] and data["layered"]
    assert data["name"] == spec["title"] == "Paw Mark"
    assert spec["layout"] == "canvas" and spec["artboard_only"] is True
    assert (spec["width"], spec["height"]) == SIZES[kind]
    elements = spec["elements"]
    assert 10 <= len(elements) <= 40
    assert {e["type"] for e in elements} <= {"rect", "text", "icon", "line"}
    # Every layer belongs to a movable group; the envelope lists them all.
    assert all(e.get("group") for e in elements)
    assert data["groups"] == list(dict.fromkeys(e["group"] for e in elements))
    for group in ("background", "mark", "headline"):
        assert group in data["groups"]
    # Mark = badge + icon (+ monogram chip except on the SVG icon set).
    assert sum(1 for e in elements if e["group"] == "mark") >= 2
    assert sum(1 for e in elements if e["group"] == "headline") >= 2
    # The existing schema gates accept it unchanged.
    assert quality(compile_scene(spec)) == []
    preview = client.post("/api/visual/studio/preview", headers=H,
                          json={"spec": spec, "name": data["name"]})
    assert preview.status_code == 200, preview.text
    assert preview.json()["image"].startswith("data:image/png;base64,")


def test_generate_is_deterministic_and_variation_changes_the_design(client):
    base = make(client, kind="logo")
    assert make(client, kind="logo") == base
    # Frontend shape: variation=true with an incrementing seed.
    varied = make(client, kind="logo", variation=True, seed=1)
    assert varied["variation"] == 1 and varied["spec"] != base["spec"]
    assert make(client, kind="logo", variation=True, seed=1) == varied
    assert make(client, kind="logo", variation=True, seed=2)["spec"] != varied["spec"]
    # Make it again after variations returns the base design, seed or not.
    assert make(client, kind="logo", variation=False, seed=2) == base
    # Direct integer / numeric-string variation for API callers.
    assert make(client, kind="logo", variation=1)["spec"] == varied["spec"]
    assert make(client, kind="logo", variation="1")["spec"] == varied["spec"]


def test_effective_variation_normalisation():
    assert effective_variation(None, None) == 0
    assert effective_variation(False, 7) == 0
    assert effective_variation(True, None) == 1
    assert effective_variation(True, 4) == 4
    assert effective_variation(3, None) == 3
    assert effective_variation("-2", None) == -2
    assert effective_variation("alt", None) == effective_variation("alt", None)


def test_generate_rejects_bad_input(client):
    for body in ({"prompt": "", "kind": "logo"},
                 {"prompt": "   ", "kind": "logo"},
                 {"prompt": "x" * 501, "kind": "logo"},
                 {"prompt": PROMPT, "kind": "video"},
                 {"kind": "logo"}):
        assert client.post(URL, headers=H, json=body).status_code == 422, body


@pytest.mark.parametrize("variation", ["--1", "\u00b2", "1" * 5000, "1000001", 1000001, -1000001])
def test_invalid_variation_is_a_clean_client_error(client, variation):
    result = client.post(URL, headers=H, json={"prompt": PROMPT, "kind": "logo", "variation": variation})
    assert result.status_code == 422


def test_visual_generation_uses_expensive_rate_limit(client, monkeypatch):
    from mewlith.routes import _common

    monkeypatch.setattr(_common, "_HITS", {})
    monkeypatch.setenv("MEWLITH_RATE_LIMIT", "100")  # expensive bucket = 5 per minute
    for _ in range(5):
        assert client.post(URL, headers=H, json={"prompt": PROMPT, "kind": "logo"}).status_code == 200
    assert client.post(URL, headers=H, json={"prompt": PROMPT, "kind": "logo"}).status_code == 429


def test_generate_writes_no_files(client):
    root = sandbox.default_root()
    before = set(root.rglob("*")) if root.exists() else set()
    make(client, kind="gif")
    after = set(root.rglob("*")) if root.exists() else set()
    assert before == after


def test_keyword_steering_and_quoted_title(client):
    data = make(client, 'a violet shield logo called "Paw Shield"', kind="logo")
    spec = data["spec"]
    assert data["name"] == "Paw Shield"
    assert spec["colours"]["accent"] == "#6350A4"  # violet palette
    assert any(e["type"] == "icon" and e["name"] == "shield"
               for e in spec["elements"])
    assert spec["generated"]["prompt"] == 'a violet shield logo called "Paw Shield"'
    assert "Paw Shield" in spec["notes"]


def test_gif_kind_carries_keyframes_and_exports_a_real_animation(client):
    data = make(client, "a bouncing star announcing a sale", kind="gif")
    spec = data["spec"]
    assert spec["width"] * spec["height"] <= 1_000_000
    animation = spec["animation"]
    assert animation["effect"] == "keyframes"
    assert {t["group"] for t in animation["tracks"]} <= set(data["groups"])
    # The existing animation preview and GIF export accept it unchanged.
    preview = client.post("/api/visual/studio/animation-preview", headers=H,
                          json={"spec": spec})
    assert preview.status_code == 200, preview.text
    assert preview.json()["image"].startswith("data:image/gif;base64,")
    exported = client.post("/api/visual/studio/export", headers=H, json={
        "spec": spec, "name": data["name"], "format": "gif",
        "output_mode": "layered"})
    assert exported.status_code == 200, exported.text
    output = sandbox.default_root() / exported.json()["path"]
    with Image.open(output) as im:
        assert im.format == "GIF" and im.n_frames >= 8
        im.seek(0)
        first = im.convert("RGB")
        im.seek(im.n_frames // 2)
        assert ImageChops.difference(first, im.convert("RGB")).getbbox()
    # The layered draft reopens with groups and animation intact.
    loaded = client.get("/api/visual/studio/load", headers=H,
                        params={"path": exported.json()["draft"]})
    assert loaded.status_code == 200, loaded.text
    assert loaded.json()["spec"]["animation"] == animation
    assert {e.get("group") for e in loaded.json()["spec"]["elements"]} == \
        set(data["groups"])


def test_svg_and_png_exports_keep_editable_layers(client):
    data = make(client, "a clean mountain line icon set", kind="svg")
    assert "icon-set" in data["groups"]
    exported = client.post("/api/visual/studio/export", headers=H, json={
        "spec": data["spec"], "name": data["name"], "format": "svg",
        "output_mode": "layered"})
    assert exported.status_code == 200, exported.text
    svg = (sandbox.default_root() / exported.json()["path"]).read_bytes()
    assert b"<svg" in svg and b"Mountain" in svg
    loaded = client.get("/api/visual/studio/load", headers=H,
                        params={"path": exported.json()["draft"]})
    assert loaded.json()["spec"]["elements"] == data["spec"]["elements"]


@pytest.mark.parametrize("prompt", [
    "🎉🎉 party time 🎉",
    "شعار لمقهى عربي جميل",
    "Supercalifragilisticexpialidocious internationalisation consultancy "
    "extravaganza for everybody everywhere always",
    "dark premium shield for a security company with gold accents",
    "x",
])
def test_difficult_prompts_still_produce_valid_specs(client, prompt):
    for kind in ("logo", "image", "gif", "svg"):
        for variation in range(3):
            data = make(client, prompt, kind=kind, variation=variation)
            assert quality(compile_scene(data["spec"])) == []
            # The user's exact words survive in the spec metadata.
            assert data["spec"]["generated"]["prompt"] == prompt


def test_generator_module_rejects_unknown_kind():
    with pytest.raises(ValueError):
        generate_design(PROMPT, "video")
    with pytest.raises(ValueError):
        generate_design("  ", "logo")

"""Animated assistant orb in the chat: the setting, the bundled files and the hooks."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mewlith import help_guide, settings

STATIC = Path(__file__).resolve().parents[1] / "mewlith" / "web" / "static"
ORB_FILES = ("orb.js", "orb-logic.js", "orb.css", "orb-bridge.js", "particles.js", "touch-logic.js")
BANNED_NAME = "Chat" + "GPT"


def test_orb_setting_defaults_on_and_validates():
    assert settings.load()["orb_enabled"] is True
    assert settings.update({"orb_enabled": False})["orb_enabled"] is False
    assert settings.update({"orb_enabled": True})["orb_enabled"] is True
    for bad in ({"orb_enabled": "no"}, {"orb_enabled": 0}, {"orb_enabled": None}):
        with pytest.raises(settings.SettingsError):
            settings.update(bad)


def test_orb_setting_api_round_trip():
    from fastapi.testclient import TestClient

    from mewlith import server

    c = TestClient(server.app)
    headers = {"X-Mewlith-Token": server.SESSION_TOKEN}
    r = c.put("/api/settings", json={"orb_enabled": False}, headers=headers)
    assert r.status_code == 200, r.text
    assert c.get("/api/settings", headers=headers).json()["orb_enabled"] is False
    assert c.put("/api/settings", json={"orb_enabled": "off"}, headers=headers).status_code == 400


def test_orb_files_are_local_and_free():
    # No CDN, no library, nothing fetched at run time; never the banned product name.
    for name in ORB_FILES:
        text = (STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://", text), name
        assert BANNED_NAME not in text, name
        assert "import(" not in text or name == "orb-bridge.js", name


def test_orb_shares_the_intro_renderer():
    # One copy of the particle shapes, glow sprite and camera maths, used by both.
    intro = (STATIC / "intro.js").read_text(encoding="utf-8")
    orb = (STATIC / "orb.js").read_text(encoding="utf-8")
    for js in (intro, orb):
        assert 'from "./particles.js"' in js
        assert "function mat4LookAt" not in js and "const FS = `" not in js


def test_orb_is_lazy_and_off_under_automation():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    shell = (STATIC / "shell.js").read_text(encoding="utf-8")
    bridge = (STATIC / "orb-bridge.js").read_text(encoding="utf-8")
    assert 'from "./orb-bridge.js"' in app and 'from "./orb-bridge.js"' in shell
    assert '"./orb.js' not in app and "orb.js" not in shell  # only the bridge loads the orb
    assert "navigator.webdriver" in bridge and '"force"' in bridge
    # Hooked into the existing voice typing and read aloud, not a new microphone feature.
    assert 'type: "listen-start"' in shell and 'type: "speak-start"' in shell
    assert "getUserMedia" not in shell


def test_orb_mic_level_never_prompts():
    orb = (STATIC / "orb.js").read_text(encoding="utf-8")
    logic = (STATIC / "orb-logic.js").read_text(encoding="utf-8")
    assert 'permissions?.query({ name: "microphone" })' in orb
    assert 'opts.permission === "granted"' in logic


def test_help_guide_explains_the_orb():
    card = next(s for s in help_guide.SETTINGS if s["id"] == "orb")
    assert "Settings > Appearance" in card["text"] and "Mew" in card["text"]


def test_orb_touch_and_sound_share_one_set_of_numbers():
    # Gravity pull, spring back, tap ring and the sound bands: pure maths in touch-logic.js (unit-tested),
    # and the shaders are built from its TUNING, so the orb and the launch intro never drift apart.
    particles = (STATIC / "particles.js").read_text(encoding="utf-8")
    orb = (STATIC / "orb.js").read_text(encoding="utf-8")
    intro = (STATIC / "intro.js").read_text(encoding="utf-8")
    assert "export const glslTouch = (T)" in particles and "export const glslSound = (T)" in particles
    assert "glslTouch(T.TUNING)" in orb and "glslSound(T.TUNING)" in orb
    assert "glslSound(TL.TUNING)" in intro and "glslTouch" not in intro  # the intro keeps "tap anywhere to skip"
    assert "pointerdown" in intro and 'finish("skip")' in intro
    assert 'from "./particles.js"' in orb and "function mat4LookAt" not in orb
    logic = (STATIC / "touch-logic.js").read_text(encoding="utf-8")
    for name in ("pullOffset", "waveOffset", "stepSpring", "bandsFromBytes", "synthBands", "isTap"):
        assert f"function {name}" in logic
    assert "T.TUNING.waveSpeed" in orb and "T.TUNING.maxWaves" in orb  # the 2D orb and the shader read the same numbers


def test_orb_touch_respects_reduced_motion_and_scrolling():
    orb = (STATIC / "orb.js").read_text(encoding="utf-8")
    css = (STATIC / "orb.css").read_text(encoding="utf-8")
    # No listeners at all for the still, reduced-motion orb; the 2D fallback still reacts.
    assert 'm === "reduced" ? null : makeTouch(canvas)' in orb
    assert "flat.render(a, touch)" in orb and "scene.render(a, touch)" in orb
    # The big voice orb keeps its gesture; the small one in the message list lets the page scroll.
    assert re.search(r"\.orb-s\.orb-live \{[^}]*touch-action: none", css)
    assert re.search(r"\.orb-c\.orb-live \{[^}]*touch-action: pan-y", css)
    # A buzz only on a touch screen that has one, and never the mouse.
    assert 'st.kind === "touch" || st.kind === "pen"' in orb and "navigator.vibrate" in orb


def test_installer_finish_page_links_to_the_published_start_guide():
    # mewlith.com/START.html is a 404: the guide is published with the docs site.
    gen = (Path(__file__).resolve().parents[1] / "packaging" / "branding" / "generate.py").read_text(encoding="utf-8")
    hooks = (Path(__file__).resolve().parents[1] / "packaging" / "branding" / "out" / "installer-hooks.nsh").read_text(encoding="utf-8")
    url = "https://ymmiah.github.io/AutoMotoAI/START.html"
    assert f'START_GUIDE_URL = "{url}"' in gen
    assert f'!define MUI_FINISHPAGE_LINK_LOCATION "{url}"' in hooks
    assert "mewlith.com/START.html" not in gen + hooks

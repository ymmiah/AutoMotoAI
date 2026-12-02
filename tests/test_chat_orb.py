"""Animated assistant orb in the chat: the setting, the bundled files and the hooks."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mewlith import help_guide, settings

STATIC = Path(__file__).resolve().parents[1] / "mewlith" / "web" / "static"
ORB_FILES = ("orb.js", "orb-logic.js", "orb.css", "orb-bridge.js", "particles.js")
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

"""Launch intro + What's new: the data file, the settings it uses, and packaging.

The browser behaviour is covered by apps/desktop/test/intro.cjs and the pure
show/skip rules by apps/desktop/test/intro-logic.cjs; this file checks what the
Python side owns.
"""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest

from mewlith import __version__, help_guide, settings

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mewlith" / "web" / "static"
DATA = json.loads((STATIC / "whats-new.json").read_text(encoding="utf-8"))
VERSION_RE = re.compile(r"\d+\.\d+\.\d+(?:-beta\.\d+|b\d+)?(?:\+[0-9A-Za-z.]{1,16})?")
BANNED_NAME = "Chat" + "GPT"  # product rule: this name never appears in Mewlith text
ICONS = {"mew", "automoto", "palette", "layout", "wand", "touch", "sparkle", "gauge", "sidebar", "queue",
         "settings", "shield", "chip"}


def _cards():
    for rel in DATA["releases"]:
        yield from rel["cards"]


def test_whats_new_shape():
    assert DATA["schema"] == 1
    versions = [r["version"] for r in DATA["releases"]]
    assert len(versions) == len(set(versions))
    for v in versions:
        assert v == "unreleased" or VERSION_RE.fullmatch(v), v
    ids = [c["id"] for c in _cards()]
    assert len(ids) == len(set(ids))
    for rel in DATA["releases"]:
        assert 1 <= len(rel["cards"]) <= 8
        assert 0 < len(rel["title"]) <= 70
    for c in _cards():
        assert set(c) == {"id", "icon", "title", "body", "why"}, c
        assert c["icon"] in ICONS
        assert 0 < len(c["title"]) <= 60 and 0 < len(c["body"]) <= 240 and 0 < len(c["why"]) <= 160
        assert not re.search(r"[<>]", c["title"] + c["body"] + c["why"])


def test_icons_match_the_js_list():
    logic = (STATIC / "intro-logic.js").read_text(encoding="utf-8")
    listed = set(re.findall(r'"([a-z]+)"', re.search(r"WHATS_NEW_ICONS = Object\.freeze\(\[(.*?)\]\)", logic, re.S).group(1)))
    assert listed == ICONS
    intro = (STATIC / "intro.js").read_text(encoding="utf-8")
    for name in ICONS:
        assert re.search(rf"\b{name}: '", intro), f"intro.js has no drawing for icon {name}"


def _version_key(v):
    return re.sub(r"\+.*$", "", v.replace("-beta.", "b"))


def test_running_version_has_cards():
    have = {_version_key(r["version"]) for r in DATA["releases"]}
    assert _version_key(__version__) in have or "unreleased" in {r["version"] for r in DATA["releases"]}


def test_plain_words_and_honest_names():
    text = json.dumps(DATA)
    assert BANNED_NAME not in text
    # Plain words for non-technical users: no jargon in the cards themselves.
    for c in _cards():
        for word in ("CI", "PR", "API", "WebGL", "JSON", "llama.cpp", "KV cache"):
            assert not re.search(rf"\b{re.escape(word)}\b", c["body"] + c["why"]), (c["id"], word)


def test_intro_files_ship_in_the_wheel():
    patterns = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]["mewlith"]
    assert "web/static/*.json" in patterns
    for name in ("intro.js", "intro-logic.js", "intro.css", "whats-new.json"):
        assert (STATIC / name).is_file(), name


def test_intro_has_no_remote_assets():
    # Bundled locally: nothing is fetched from a CDN at run time, and the sting is synthesised.
    for name in ("intro.js", "intro-logic.js", "intro.css"):
        text = (STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://(?!www\.w3\.org/2000/svg)", text), name
        assert BANNED_NAME not in text


def test_intro_settings_defaults_and_validation():
    s = settings.load()
    assert s["intro_on_updates"] is True and s["intro_sound"] is True and s["intro_seen_version"] is None
    out = settings.update({"intro_on_updates": False, "intro_sound": False, "intro_seen_version": "5.6.1"})
    assert out["intro_on_updates"] is False and out["intro_sound"] is False and out["intro_seen_version"] == "5.6.1"
    assert settings.update({"intro_seen_version": "5.6.0-beta.3"})["intro_seen_version"] == "5.6.0-beta.3"
    assert settings.update({"intro_seen_version": "5.6.2b1"})["intro_seen_version"] == "5.6.2b1"
    assert settings.update({"intro_seen_version": None})["intro_seen_version"] is None
    for bad in ({"intro_on_updates": "yes"}, {"intro_sound": 1}, {"intro_seen_version": "<script>"},
                {"intro_seen_version": "v5"}, {"intro_seen_version": 5}):
        with pytest.raises(settings.SettingsError):
            settings.update(bad)


def test_settings_api_round_trip():
    from fastapi.testclient import TestClient

    from mewlith import server

    c = TestClient(server.app)
    headers = {"X-Mewlith-Token": server.SESSION_TOKEN}
    r = c.put("/api/settings", json={"intro_seen_version": "5.6.1", "intro_sound": False}, headers=headers)
    assert r.status_code == 200, r.text
    got = c.get("/api/settings", headers=headers).json()
    assert got["intro_seen_version"] == "5.6.1" and got["intro_sound"] is False and got["intro_on_updates"] is True
    assert r.json()["intro_seen_version"] == "5.6.1" and r.json()["intro_sound"] is False
    assert c.put("/api/settings", json={"intro_sound": "loud"}, headers=headers).status_code == 400


def test_help_guide_explains_the_intro():
    card = next(s for s in help_guide.SETTINGS if s["id"] == "intro")
    assert "Settings > Appearance" in card["text"] and "What's new" in card["text"]

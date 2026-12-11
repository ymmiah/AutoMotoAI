"""The first-launch disclaimer: one text file with a version, the API, and the installer licence page."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import __version__, disclaimer, server, settings

ROOT = Path(__file__).resolve().parents[1]
H = {"X-Mewlith-Token": server.SESSION_TOKEN}


@pytest.fixture
def client():
    return TestClient(server.app)


def test_text_is_versioned_plain_english_and_ascii():
    d = disclaimer.load()
    assert d["version"] >= 1
    t = d["text"]
    for must in ("AI output can be wrong", "not medical, legal, financial" if False else "medical, legal, financial",
                 "labelled", "provider", "stored on this device", "AGPL-3.0", "commercial licence", "https://ymmiah.com"):
        assert must in t, must
    assert "DRAFT" not in t and "<!--" not in t  # the review note stays in the source file only
    assert "lawyer" in disclaimer.PATH.read_text(encoding="utf-8")
    assert disclaimer.PATH.read_text(encoding="utf-8").isascii()
    assert disclaimer.plain_text().isascii()


def test_accept_records_the_version_and_a_put_cannot_fake_it(client):
    st = client.get("/api/disclaimer", headers=H).json()
    assert st["accepted"] is False and st["version"] == disclaimer.load()["version"]
    assert client.post("/api/disclaimer/accept", headers=H, json={"version": st["version"]}).status_code == 400
    assert client.post("/api/disclaimer/accept", headers=H, json={"agree": True, "version": 999}).status_code == 409
    client.put("/api/settings", headers=H, json={"disclaimer_accepted": {"version": st["version"]}})
    assert client.get("/api/disclaimer", headers=H).json()["accepted"] is False
    out = client.post("/api/disclaimer/accept", headers=H, json={"agree": True, "version": st["version"]}).json()
    assert out["accepted"] is True
    rec = settings.load()["disclaimer_accepted"]
    assert rec["version"] == st["version"] and rec["app_version"] == __version__ and rec["at"].endswith("Z")


def test_a_new_text_version_asks_again():
    d = disclaimer.load()
    assert disclaimer.status({"disclaimer_accepted": {"version": d["version"]}}, "x")["accepted"] is True
    assert disclaimer.status({"disclaimer_accepted": {"version": d["version"] - 1}}, "x")["accepted"] is False
    assert disclaimer.status({}, "x")["accepted"] is False


def test_installer_licence_page_starts_with_the_disclaimer():
    spec = importlib.util.spec_from_file_location("branding_generate", ROOT / "packaging/branding/generate.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    txt, _ = gen.license_texts()
    assert txt.index("BEFORE YOU USE MEWLITH") < txt.index("GNU Affero")
    assert "AI CAN BE WRONG" in txt


def test_web_dialog_and_wheel_ship_the_text():
    js = (ROOT / "mewlith/web/static/disclaimer.js").read_text(encoding="utf-8")
    assert "I agree" in js and "Continue" in js and "/api/disclaimer/accept" in js
    assert '"disclaimer.md"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")

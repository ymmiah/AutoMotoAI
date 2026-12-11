"""Settings > AI providers > Video & media and Models for this video: every pipeline stage, licence-gated choices,
per-project overrides, outside services through prompt packs, the optional AI label, and the endpoints."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mewlith import director_storyboard as sb, media_stages as ms, server, settings

API = "/api/director/storyboard"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("MEWLITH_WORKSPACE", str(tmp_path / "ws"))
    (tmp_path / "ws").mkdir()
    monkeypatch.setattr(ms, "detect", lambda: {"ollama": {"running": False}, "lmstudio": {"running": False},
                                               "comfyui": {"running": False}, "ffmpeg": {"running": True}})
    c = TestClient(server.app)
    c.headers.update({"X-Mewlith-Token": server.SESSION_TOKEN})
    return c


def test_every_pipeline_stage_and_every_known_backend_is_listed():
    assert list(ms.STAGES) == ["plan", "image", "video", "voice", "clone", "music", "sfx", "captions", "render", "brand", "label"]
    ids = {st: {o["id"] for o in ms.options(st)} for st in ms.STAGES if st != "plan"}
    assert {"flux", "sdxl", "flux-dev", "comfyui_local", "hf_zerogpu", "pollinations"} <= ids["image"]
    assert {"wan", "ltx-video", "cogvideox-5b", "hunyuanvideo", "kenburns", "comfyui_local"} <= ids["video"]
    assert {"kokoro", "canora", "piper", "parler", "own_recording", "elevenlabs"} <= ids["voice"]
    assert {"openvoice", "chatterbox", "none"} <= ids["clone"] and {"ace-step", "suno", "own_music"} <= ids["music"]
    assert {"stable-audio-open", "freesound_cc0"} <= ids["sfx"] and "whisper" in ids["captions"]
    assert ids["render"] == {"ffmpeg"} and ids["brand"] == {"brand_mark"} and ids["label"] == {"ai_label"}


def test_licence_gate_refuses_excluded_and_unwired_engines():
    for stage, bad in (("image", "flux-dev"), ("image", "sdxl"), ("video", "hunyuanvideo"), ("video", "ltx-video"),
                       ("clone", "xtts-v2"), ("music", "musicgen")):
        with pytest.raises(settings.SettingsError):
            settings.update({"media_engines": {stage: bad}})
    with pytest.raises(Exception):
        settings.update({"media_engines": {"render": "ffmpeg"}})  # nothing to choose
    with pytest.raises(Exception):
        settings.update({"media_engines": {"image": "evil"}})
    settings.update({"media_engines": {"image": "comfyui_local", "video": "kenburns"}})
    assert ms.chosen("image") == "comfyui_local" and ms.clip_method() == "kenburns"


def test_project_overrides_settings_and_defaults_are_free_and_local():
    assert ms.chosen("image") == "flux" and ms.chosen("plan") == "local" and ms.chosen("voice") == "auto"
    settings.update({"media_engines": {"video": "kenburns"}})
    assert ms.chosen("video", {"engines": {"video": "wan"}}) == "wan" and ms.clip_method({"engines": {"video": "wan"}}) == "i2v"
    assert ms.chosen("video", {"engines": None}) == "kenburns"
    rec = ms.recommended(gpu=False)
    assert rec["image"] == "flux" and rec["video"] == "kenburns" and ms.validate(rec) is not None


def test_ai_label_is_optional_and_on_by_default():
    assert ms.label_mode(None) == "start"
    settings.update({"media_label": "off"})
    assert ms.label_mode(None) == "off" and ms.label_mode({"ai_label": "default"}) == "off"
    assert ms.label_mode({"ai_label": "always"}) == "always"
    with pytest.raises(Exception):
        settings.update({"media_label": "maybe"})
    s = sb._clean_settings({"ai_label": "off"})
    assert s["ai_label"] == "off"
    assert sb._clean_settings({})["ai_label"] == "default"


def test_project_settings_validate_engines_and_brand():
    s = sb._clean_settings({"engines": {"image": "pollinations"}, "brand_text": "My Channel", "brand_corner": "tl"})
    assert s["engines"] == {"image": "pollinations"} and s["brand_text"] == "My Channel" and s["brand_corner"] == "tl"
    from fastapi import HTTPException

    for bad in ({"engines": {"image": "flux-dev"}}, {"brand_text": "x" * 61}, {"brand_text": "a\nb"}):
        with pytest.raises(HTTPException):
            sb._clean_settings(bad)


def test_catalog_and_test_endpoints(client):
    assert TestClient(server.app).post("/api/media/catalog", json={}).status_code in (401, 403)
    cat = client.post("/api/media/catalog", json={}).json()
    assert [s["id"] for s in cat["stages"]][0] == "plan" and cat["label"]["mode"] == "start"
    assert "EU AI Act" in cat["label"]["hint"] and "comfyui" in cat["hints"]
    r = client.post("/api/media/test", json={"stage": "image", "option": "flux-dev"}).json()
    assert r["ok"] is False and "Not allowed" in r["message"]
    assert client.post("/api/media/test", json={"stage": "render", "option": "ffmpeg"}).json()["ok"] is True
    assert client.post("/api/media/test", json={"stage": "image", "option": "nope"}).status_code == 404


def test_outside_service_uses_prompt_packs_not_local_generation(client, monkeypatch):
    r = client.post(API + "/projects", json={"name": "Media_Test", "aspect": "16:9", "lang": "en-GB"})
    proj = r.json()["project"]
    v = client.get(API + "/project", params={"project": proj}).json()
    st = {**v["settings"], "engines": {"image": "comfyui_local"}}
    put = client.put(API + "/project", json={"project": proj, "shotlist": v["shotlist"], "sha": v["sha"], "settings": st})
    assert put.status_code == 200, put.text
    made = client.post(API + "/visuals", json={"project": proj, "stage": "stills"})
    assert made.status_code == 409 and "ComfyUI" in made.json()["detail"]
    from mewlith import director

    monkeypatch.setattr(director, "prompt_pack", lambda *a, **k: "## Prompt\n\n    a fox at dawn")
    shot = v["shotlist"]["scenes"][0]["shots"][0]["shot_id"]
    pk = client.post(API + "/promptpack", json={"project": proj, "shot": shot, "kind": "image"})
    assert pk.status_code == 200 and "fox" in pk.json()["markdown"]

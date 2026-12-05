"""Director PR 3: the Storyboard screen's API (/api/director/storyboard/*).

Local-only and token-guarded, hosted mode 404s it, create/open/save with the shot list check and a
stale-SHA 409, the storyboard.json sidecar (settings, trims), media inside the project only, voices
and pronunciations, the render-busy 409, and engine warnings tidied out of messages. A real render
runs only when ffmpeg is installed.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import director_storyboard as sb, hosted, sandbox, server

API = "/api/director/storyboard"
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("MEWLITH_WORKSPACE", str(tmp_path / "ws"))
    (tmp_path / "ws").mkdir()
    c = TestClient(server.app)
    c.headers.update({"X-Mewlith-Token": server.SESSION_TOKEN})
    return c


def _create(client, name="Demo_Video") -> Path:
    r = client.post(API + "/projects", json={"name": name, "aspect": "16:9", "lang": "en-GB"})
    assert r.status_code == 200, r.text
    return Path(r.json()["project"])


def test_needs_token_and_this_computer(client):
    bare = TestClient(server.app)
    assert bare.get(API + "/status").status_code in (401, 403)
    lan = TestClient(server.app, client=("192.168.1.20", 50000))
    lan.headers.update({"X-Mewlith-Token": server.SESSION_TOKEN})
    assert lan.get(API + "/projects").status_code in (401, 403)


def test_hosted_mode_does_not_expose_it():
    for m, p in [("GET", API + "/status"), ("GET", API + "/project"), ("POST", API + "/render"),
                 ("GET", API + "/media"), ("PUT", API + "/project"), ("POST", API + "/preview")]:
        assert not hosted.path_allowed(m, p)


def test_status_lists_tier_platforms_and_tools(client):
    st = client.get(API + "/status").json()
    assert st["tier"]["tier"] in ("cpu", "gpu8", "gpu12", "gpu24")
    assert "youtube" in st["platforms"] and isinstance(st["ffmpeg"], bool)
    assert st["render"] == {} or "state" in st["render"]


def test_create_then_open_and_list(client):
    proj = _create(client)
    assert (proj / "script" / "shotlist.json").is_file()
    view = client.get(API + "/project", params={"project": str(proj)}).json()
    assert view["name"] == "Demo_Video" and len(view["shots"]) == 3
    first = view["shots"][0]
    assert first["id"] == "S01-01" and first["voice_state"] == "missing" and first["lines"][0]["key"] == "vo"
    assert view["settings"] == sb.DEFAULTS
    names = [p["name"] for p in client.get(API + "/projects").json()["projects"]]
    assert "Demo_Video" in names
    # the shot list path opens the same project
    again = client.get(API + "/project", params={"project": str(proj / "script" / "shotlist.json")}).json()
    assert again["project"] == view["project"]
    # a duplicate name is refused, and so is a name with a path in it
    assert client.post(API + "/projects", json={"name": "Demo_Video"}).status_code == 409
    assert client.post(API + "/projects", json={"name": "../escape"}).status_code == 422


def test_open_refuses_non_projects(client, tmp_path):
    plain = sandbox.default_root() / "just_a_folder"
    plain.mkdir(parents=True)
    r = client.get(API + "/project", params={"project": str(plain)})
    assert r.status_code == 404 and "not a Director project" in r.json()["detail"]


def test_save_validates_checks_sha_and_keeps_sidecar(client):
    proj = _create(client)
    view = client.get(API + "/project", params={"project": str(proj)}).json()
    sl = view["shotlist"]
    shots = sl["scenes"][0]["shots"]
    shots[0], shots[1] = shots[1], shots[0]  # reorder
    shots[0]["vo"]["text"] = "A changed line <img src=x onerror=alert(1)>"
    r = client.put(API + "/project", json={"project": str(proj), "shotlist": sl, "sha": view["sha"],
                                           "settings": {"duck_db": 9, "crossfade_s": 0.5, "glossary": "Mewlith\nMulith => Mewlith",
                                                        "music": "", "platform": "youtube", "captions": True, "ai_label": "always"},
                                           "trims": {"S01-01": 1.25}})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert [s["id"] for s in saved["shots"]][:2] == ["S01-02", "S01-01"]
    assert saved["settings"]["duck_db"] == 9 and saved["settings"]["platform"] == "youtube"
    side = json.loads((proj / "script" / "storyboard.json").read_text(encoding="utf-8"))
    assert side["trims"]["S01-01"]["in_s"] == 1.25
    assert (proj / "script" / "glossary.txt").read_text(encoding="utf-8").startswith("Mewlith")
    assert (proj / "script" / "shotlist.backup.json").is_file()
    on_disk = json.loads((proj / "script" / "shotlist.json").read_text(encoding="utf-8"))
    assert on_disk["scenes"][0]["shots"][0]["vo"]["text"].endswith("onerror=alert(1)>")  # stored as text, never run
    # the old SHA is now stale: someone else's change is not overwritten
    stale = client.put(API + "/project", json={"project": str(proj), "shotlist": sl, "sha": view["sha"]})
    assert stale.status_code == 409
    # an invalid shot list is refused with the check's own words and nothing changes on disk
    bad = json.loads(json.dumps(on_disk))
    bad["scenes"][0]["shots"][0]["duration_s"] = 99
    r = client.put(API + "/project", json={"project": str(proj), "shotlist": bad, "sha": saved["sha"]})
    assert r.status_code == 422 and "not saved" in r.json()["detail"]
    assert json.loads((proj / "script" / "shotlist.json").read_text(encoding="utf-8")) == on_disk
    # out-of-range numbers are kept in range; a music file outside the project or an unknown platform is refused
    r = client.put(API + "/project", json={"project": str(proj), "shotlist": on_disk, "sha": saved["sha"],
                                           "settings": {"duck_db": 99, "crossfade_s": -1}})
    assert r.status_code == 200 and r.json()["settings"]["duck_db"] == 30 and r.json()["settings"]["crossfade_s"] == 0
    sha = r.json()["sha"]
    for bad_settings in ({"music": "../../secret.wav"}, {"platform": "myspace"}):
        r = client.put(API + "/project", json={"project": str(proj), "shotlist": on_disk, "sha": sha, "settings": bad_settings})
        assert r.status_code == 422, bad_settings


def test_unknown_fields_are_refused(client):
    proj = _create(client)
    r = client.post(API + "/render", json={"project": str(proj), "cmd": "rm -rf /"})
    assert r.status_code == 422


def test_media_stays_inside_the_project(client, tmp_path):
    proj = _create(client)
    (proj / "gen" / "images").mkdir(parents=True, exist_ok=True)
    (proj / "gen" / "images" / "S01-01.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    ok = client.get(API + "/media", params={"project": str(proj), "file": "gen/images/S01-01.png"})
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert "sandbox" in ok.headers.get("content-security-policy", "")
    secret = tmp_path / "ws" / "secret.png"
    secret.write_bytes(b"x")
    for bad in ["../secret.png", "/etc/passwd", "gen/../../secret.png", "C:/Windows/win.ini", "script/shotlist.json"]:
        r = client.get(API + "/media", params={"project": str(proj), "file": bad})
        assert r.status_code in (403, 404, 415, 422), (bad, r.status_code)


def test_voices_come_from_voices_json(client):
    v = client.get(API + "/voices").json()
    assert "kokoro:bf_emma" in v["locales"]["en-GB"]["voices"]
    assert "bn" in v["locales"]


def test_pronunciations_add_list_and_remove(client):
    proj = _create(client)
    r = client.post(API + "/pronunciations", json={"action": "add", "word": "Siobhan", "say": "shi-VAWN",
                                                   "scope": "project", "project": str(proj)})
    assert r.status_code == 200, r.text
    lst = client.get(API + "/pronunciations", params={"project": str(proj)}).json()
    got = {e["word"]: e for e in lst["entries"]}
    assert got["Siobhan"]["scope"] == "project" and got["Mewlith"]["scope"] == "built-in"
    r = client.post(API + "/pronunciations", json={"action": "remove", "word": "Siobhan", "scope": "project", "project": str(proj)})
    assert r.status_code == 200
    lst = client.get(API + "/pronunciations", params={"project": str(proj)}).json()
    assert "Siobhan" not in {e["word"] for e in lst["entries"]}
    # a project word needs an open project
    r = client.post(API + "/pronunciations", json={"action": "add", "word": "X", "say": "eks", "scope": "project"})
    assert r.status_code == 422


def test_preview_refuses_bad_line_keys(client):
    proj = _create(client)
    r = client.post(API + "/preview", json={"project": str(proj), "shot": "S01-01", "key": "../x", "text": "Hi", "lang": "en-GB"})
    assert r.status_code == 422


def test_render_busy_is_409(client, monkeypatch):
    proj = _create(client)
    monkeypatch.setattr(sb.director, "ffmpeg_path", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(sb, "_RENDER", {"state": "running", "project": str(proj), "step": "cut"})
    r = client.post(API + "/render", json={"project": str(proj)})
    assert r.status_code == 409 and "already running" in r.json()["detail"]
    assert client.get(API + "/job").json()["render"]["step"] == "cut"


def test_render_without_ffmpeg_gives_install_steps(client, monkeypatch):
    proj = _create(client)
    monkeypatch.setattr(sb.director, "ffmpeg_path", lambda: None)
    r = client.post(API + "/render", json={"project": str(proj)})
    assert r.status_code == 424 and "ffmpeg" in r.json()["detail"].lower()


def test_render_cancel_when_idle(client):
    r = client.post(API + "/render/cancel", json={})
    assert r.status_code == 200 and r.json()["message"]


def test_tidy_drops_library_warnings():
    raw = ("OK a.wav\n/x/site-packages/torch/rnn.py:1012: UserWarning: dropout\n  super().__init__()\n"
           "C:\\py\\lib\\site-packages\\w.py:1: FutureWarning: old\n  W.apply()\nERROR: install parler")
    assert sb.tidy(raw) == "OK a.wav\nERROR: install parler"


def _tone(path: Path, seconds: float, colour: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=320x180:r=24:d={seconds}",
                    "-pix_fmt", "yuv420p", str(path)], check=True)  # noqa: S603,S607 - fixed test argv


@pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed on this runner")
def test_trimmed_clips_are_prepared_with_in_points(client):
    proj = _create(client)
    for sid, col in [("S01-01", "red"), ("S01-02", "green"), ("S01-03", "blue")]:
        _tone(proj / "gen" / "video" / f"{sid}.mp4", 4.0, col)
    view = client.get(API + "/project", params={"project": str(proj)}).json()
    r = client.put(API + "/project", json={"project": str(proj), "shotlist": view["shotlist"], "sha": view["sha"],
                                           "trims": {"S01-02": 1.0}})
    assert r.status_code == 200, r.text
    sl = json.loads((proj / "script" / "shotlist.json").read_text(encoding="utf-8"))
    clips, notes = sb._prepare_clips(proj, sl, sb._sidecar(proj))
    out = clips / "S01-02.mp4"
    assert out.is_file()
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, check=True).stdout.strip())  # noqa: S603,S607
    assert 2.5 < dur < 3.5  # 4 s clip, 1 s cut from the start
    assert (clips / "S01-01.mp4").is_file() and isinstance(notes, list)


def test_project_list_cards_have_thumb_length_and_shape(client):
    proj = _create(client, "Card_Video")
    (proj / "gen" / "images").mkdir(parents=True, exist_ok=True)
    (proj / "gen" / "images" / "S01-01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    card = next(p for p in client.get(API + "/projects").json()["projects"] if p["name"] == "Card_Video")
    assert card["shots"] == 3 and card["aspect"] == "16:9" and card["seconds"] > 0
    assert card["thumb"] == "gen/images/S01-01.png" and card["modified"] > 0


def test_recorded_line_length_is_read_from_the_wav(client):
    import wave
    proj = _create(client, "Wav_Video")
    (proj / "audio").mkdir(exist_ok=True)
    with wave.open(str(proj / "audio" / "S01-01_vo.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 12000)
    view = client.get(API + "/project", params={"project": str(proj)}).json()
    assert view["shots"][0]["assets"]["voice_s"] == 1.5
    assert view["shots"][1]["assets"]["voice_s"] is None


def test_quickstart_without_ai_uses_the_ideas_own_sentences(client, monkeypatch):
    monkeypatch.setattr(sb, "_draft_ai", lambda *a, **k: None)
    idea = "A fox wakes on the dunes. Waves roll in at sunrise. Coffee steams on a terrace."
    r = client.post(API + "/quickstart", json={"idea": idea, "aspect": "9:16", "lang": "en-GB", "voice": "kokoro:bf_emma", "seconds": 15})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["drafted_by"] == "template" and v["shotlist"]["aspect"] == "9:16"
    shots = [s for sc in v["shotlist"]["scenes"] for s in sc["shots"]]
    assert [s["vo"]["text"] for s in shots] == ["A fox wakes on the dunes.", "Waves roll in at sunrise.", "Coffee steams on a terrace."]
    assert all(s["vo"]["voice"] == "kokoro:bf_emma" and s["vo"]["lang"] == "en-GB" for s in shots)
    assert shots[-1]["transition_out"]["type"] == "cut"
    assert 10 <= sum(s["duration_s"] for s in shots) <= 20
    # a second video from the same idea gets its own folder
    again = client.post(API + "/quickstart", json={"idea": idea, "seconds": 15}).json()
    assert again["project"] != v["project"]


def test_quickstart_uses_a_valid_ai_draft_and_falls_back_on_a_bad_one(client, monkeypatch):
    good = {"title": "Dawn", "shots": [{"line": "First line.", "picture": "A fox on a dune", "motion": "slow push in"},
                                       {"line": "Second line.", "picture": "Waves at sunrise", "motion": "slow pan"}]}
    monkeypatch.setattr(sb, "_draft_ai", lambda *a, **k: good)
    v = client.post(API + "/quickstart", json={"idea": "Morning by the sea", "seconds": 15}).json()
    assert v["drafted_by"] == "ai" and v["shotlist"]["title"] == "Dawn"
    shots = [s for sc in v["shotlist"]["scenes"] for s in sc["shots"]]
    assert [s["vo"]["text"] for s in shots] == ["First line.", "Second line."]
    assert "fox" in shots[0]["image_prompt"].lower()


def test_quickstart_ai_text_is_never_trusted(monkeypatch):
    from mewlith import router

    class Ans:
        text = 'Sure! ```json\n{"title": "<b>T</b>", "shots": [{"line": "Hi there.", "picture": "p", "motion": "m"}, {"line": "x", "picture": "q", "motion": "n"}]}\n```'

    monkeypatch.setattr(router, "ask", lambda *a, **k: Ans())
    d = sb._draft_ai("idea", "en-GB", 2)
    assert d and len(d["shots"]) == 2 and d["shots"][0]["line"] == "Hi there."

    def boom(*a, **k):
        raise RuntimeError("no provider")

    monkeypatch.setattr(router, "ask", boom)
    assert sb._draft_ai("idea", "en-GB", 2) is None
    monkeypatch.setattr(router, "ask", lambda *a, **k: type("A", (), {"text": "not json at all"})())
    assert sb._draft_ai("idea", "en-GB", 2) is None


def test_quickstart_refuses_bad_input(client):
    assert client.post(API + "/quickstart", json={"idea": "x"}).status_code == 422
    assert client.post(API + "/quickstart", json={"idea": "A good idea", "seconds": 999}).status_code == 422
    assert client.post(API + "/quickstart", json={"idea": "A good idea", "run": "rm -rf /"}).status_code == 422


def test_easy_settings_are_stored_clean_and_old_files_still_load(client):
    proj = _create(client, "Easy_Settings")
    view = client.get(API + "/project", params={"project": str(proj)}).json()
    assert view["settings"]["caption_style"] == "classic" and view["settings"]["caption_size"] == "medium"
    body = {"project": str(proj), "shotlist": view["shotlist"], "sha": view["sha"],
            "settings": {**view["settings"], "caption_style": "box", "caption_size": "large", "duck_db": 18, "crossfade_s": 0.8,
                         "platform": "tiktok", "ai_label": "none"}}
    saved = client.put(API + "/project", json=body).json()["settings"]
    assert (saved["caption_style"], saved["caption_size"], saved["duck_db"], saved["crossfade_s"], saved["platform"], saved["ai_label"]) \
        == ("box", "large", 18.0, 0.8, "tiktok", "none")
    # unknown style/size values fall back to the defaults instead of being stored
    assert sb._clean_settings({"caption_style": "rainbow; rm -rf", "caption_size": "huge"})["caption_style"] == "classic"
    assert sb._clean_settings({"caption_size": "huge"})["caption_size"] == "medium"
    # a sidecar written before these options existed loads with the defaults
    side = proj / "script" / "storyboard.json"
    data = json.loads(side.read_text(encoding="utf-8"))
    for k in ("caption_style", "caption_size"):
        data["settings"].pop(k, None)
    side.write_text(json.dumps(data), encoding="utf-8")
    old = client.get(API + "/project", params={"project": str(proj)}).json()["settings"]
    assert old["caption_style"] == "classic" and old["caption_size"] == "medium" and old["duck_db"] == 18.0


def test_burn_captions_passes_style_and_size(monkeypatch, tmp_path):
    from mewlith import director
    seen = {}
    monkeypatch.setattr(director, "_need_ffmpeg", lambda: None)
    monkeypatch.setattr(director, "path", lambda p, **k: Path(p))
    monkeypatch.setattr(director, "_output", lambda out, *a: Path(out))
    monkeypatch.setattr(director, "_carry_timeline", lambda *a: None)
    monkeypatch.setattr(director, "_done", lambda code, text, what: text)
    srt = tmp_path / "a.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")

    def fake_run(script, args, timeout=None):
        seen["args"] = args
        return 0, "ok"

    monkeypatch.setattr(director, "run", fake_run)
    director.burn_captions("v.mp4", str(srt), str(tmp_path / "o.mp4"), style="box", scale=1.3)
    a = seen["args"]
    assert a[a.index("--style") + 1] == "box" and a[a.index("--scale") + 1] == "1.3"
    director.burn_captions("v.mp4", str(srt), str(tmp_path / "o.mp4"), scale=9)
    assert seen["args"][seen["args"].index("--scale") + 1] == "2.0"
    with pytest.raises(director.DirectorError):
        director.burn_captions("v.mp4", str(srt), str(tmp_path / "o.mp4"), style="neon")

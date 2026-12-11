"""Multi-language voice for Make a video: the language list, detection (prompt, script, light offline ID), per-line tags,
the Sylheti fallback, per-script caption fonts and honest engine coverage. Nothing here needs a model or the network."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import director, hosted, server, settings
from mewlith import director_storyboard as sb

SCRIPTS = Path(director.SCRIPTS)
sys.path.insert(0, str(SCRIPTS))
import _langs as L  # noqa: E402
import _scripts  # noqa: E402
import burn_captions as bc  # noqa: E402
import narrate  # noqa: E402

API = "/api/director/storyboard"
MIXED = ("আমি আজ ভালো আছি। Welcome to our shop, we have the best tea in town. তুমি কেমন আছো? "
         "Hello my friend, how are you today.")


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("MEWLITH_WORKSPACE", str(tmp_path / "ws"))
    (tmp_path / "ws").mkdir()
    c = TestClient(server.app)
    c.headers.update({"X-Mewlith-Token": server.SESSION_TOKEN})
    return c


# -- asked for in words -------------------------------------------------------------------------------
@pytest.mark.parametrize("prompt,want", [
    ("Make a video in Bangla and English about a calm morning", ["bn", "en-GB"]),
    ("Bangla and English video about my shop", ["bn", "en-GB"]),
    ("narration in Hindi, then Arabic", ["hi", "ar"]),
    ("voiceover in Egyptian Arabic and British English", ["ar-EG", "en-GB"]),
    ("Sylheti and Bangla greeting video", ["syl", "bn"]),
    ("বাংলা ও English এ ভিডিও", ["bn", "en-GB"]),
    ("Bangla and English", ["bn", "en-GB"]),
    ("A tour of Bangladesh in English", ["en-GB"]),
])
def test_languages_asked_for_in_the_prompt(prompt, want):
    assert L.from_prompt(prompt)["voice"] == want


@pytest.mark.parametrize("prompt", ["a Bengali tiger documentary", "French and German history", "a video about বাংলাদেশ",
                                    "Make a video about my English breakfast"])
def test_a_language_word_that_is_not_a_request_picks_nothing(prompt):
    assert L.from_prompt(prompt)["voice"] == []


def test_subtitle_languages_are_not_voice_languages():
    r = L.from_prompt("narration in Hindi with subtitles in English")
    assert r["voice"] == ["hi"] and r["subtitles"] == ["en-GB"]


# -- written in: script and a light offline ID ---------------------------------------------------------
def test_mixed_bangla_and_english_script_is_tagged_per_sentence():
    segs = L.tag_segments(MIXED, ["bn", "en-GB"])
    assert [s["lang"] for s in segs] == ["bn", "en-GB", "bn", "en-GB"]
    assert [s["how"] for s in segs][::2] == ["script", "script"]
    d = L.detect(MIXED)
    assert d["languages"] == ["bn", "en-GB"] and d["source"]["bn"] == "script"


def test_a_sentence_that_mixes_scripts_splits_at_the_change():
    parts = L.split_runs("আমি আজ ভালো আছি and we have the best tea today ধন্যবাদ সবাইকে")
    assert len(parts) == 3 and parts[1].startswith("and we have")
    assert L.split_runs("only english words here") == ["only english words here"]


def test_prompt_languages_come_first_and_romanised_bangla_is_flagged():
    d = L.detect("Make it in Bangla and English. ami tomake bhalobashi onek. The sea is calm today and the sun is rising.")
    assert d["languages"][:2] == ["bn", "en-GB"] and d["romanised"] is True
    rom = [s for s in d["segments"] if s.get("romanised")]
    assert rom and rom[0]["lang"] == "bn"


def test_every_non_latin_script_maps_to_its_language():
    for text, lang in [("नमस्ते दुनिया", "hi"), ("مرحبا بالعالم", "ar"), ("привет мир", "ru"), ("こんにちは", "ja"), ("안녕하세요", "ko"),
                       ("你好世界", "zh"), ("שלום עולם", "he"), ("ꠍꠤꠟꠐꠤ", "syl")]:
        assert L.detect_segment(text)["lang"] == lang, text
    assert L.detect_segment("اردو میں بات ہے ٹھیک ہے")["lang"] == "ur"
    assert L.detect_segment("Bonjour tout le monde, merci beaucoup")["lang"] == "fr-FR"


# -- honest coverage ---------------------------------------------------------------------------------------
def test_coverage_comes_from_the_catalogue_and_says_when_there_is_no_voice():
    bn = L.coverage("bn")
    assert bn["status"] == "local" and {e["id"] for e in bn["engines"]} == {"parler", "piper"} and bn["verified"]
    syl = L.coverage("syl")
    assert syl["status"] == "fallback" and syl["fallback"]["to"] == "bn" and not syl["engines"] and not syl["verified"]
    ta = L.coverage("ta")
    assert ta["status"] == "none" and not ta["engines"] and "Nothing is faked" in ta["note"]


def test_engine_table_lists_who_speaks_what_and_what_is_not_used():
    t = L.engine_table()
    by = {e["id"]: e for e in t["engines"]}
    assert "en-GB" in by["kokoro"]["languages"] and "bn" in by["parler"]["languages"] and "bn" in by["piper"]["languages"]
    assert "bn" not in by["kokoro"]["languages"]
    assert {r["id"] for r in t["refused"]} >= {"mms-tts"}
    assert {u["id"] for u in t["unverified"]} == {"xtts-v2", "edge-tts", "cloud-tts"}


def test_the_language_list_has_native_names_and_status():
    rows = {r["code"]: r for r in L.language_list()}
    assert rows["bn"]["native"] == "বাংলা" and rows["bn"]["script"] == "bengali"
    assert rows["syl"]["status"] == "fallback" and rows["en-GB"]["status"] == "local" and rows["ur"]["status"] == "none"


# -- Sylheti: a labelled Bangla fallback, never a pretend voice ------------------------------------------------
def test_sylheti_in_bangla_script_routes_to_a_bangla_voice_and_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(narrate, "_ready", lambda models, e, n: True)
    r = narrate.route({"lang": "syl", "text": "আমি ভালো আছি", "voice": ""}, None, "", tmp_path)
    assert r["locale"] == "bn" and r["engine"] in ("parler", "piper")
    assert r["fallback"]["from"] == "syl" and r["fallback"]["to"] == "bn" and "not Sylheti" in r["fallback"]["note"]


def test_sylheti_in_nagri_script_is_not_sent_to_a_bangla_voice(tmp_path):
    r = narrate.route({"lang": "syl", "text": "ꠍꠤꠟꠐꠤ", "voice": ""}, None, "", tmp_path)
    assert "other" in r and "Syloti Nagri" in r["other"]


def test_a_voice_is_only_put_on_lines_in_its_own_language():
    assert L.voice_ok_for("kokoro:bf_emma", "en-GB") and not L.voice_ok_for("kokoro:bf_emma", "bn")
    assert L.voice_ok_for("parler:Aditi", "bn")


# -- captions: the right font per script, per run ------------------------------------------------------------------
def test_captions_pick_the_bengali_font_and_tag_runs(monkeypatch):
    have = {"Noto Sans Bengali", "Noto Sans"}
    monkeypatch.setattr(bc, "family_covers", lambda fam, chars: fam in have)
    monkeypatch.setattr(bc, "HAVE_FC", True)
    pl = bc.plan("আমি ভালো আছি. See you soon my friend", "bn")
    assert pl["fonts"] == {"bengali": "Noto Sans Bengali", "latin": "Noto Sans"} and pl["primary"] == "bengali"
    line = bc.font_line("আমি Mewlith ভালোবাসি", pl["fonts"], "Noto Sans Bengali")
    assert "{\\fnNoto Sans}Mewlith" in line and line.endswith("{\\fnNoto Sans Bengali}")
    assert bc.font_line("Plain English", {"latin": "Noto Sans"}, "Noto Sans") == "Plain English"


def test_sylheti_nagri_has_a_script_and_a_named_free_font():
    assert _scripts.detect("ꠍꠤꠟꠐꠤ") == {"sylheti": 5}
    assert _scripts.font_candidates("sylheti") == ["Noto Sans Syloti Nagri"]
    assert "Noto+Sans+Syloti+Nagri" in _scripts.noto_install_hint("sylheti")


# -- the screen's API ------------------------------------------------------------------------------------------------
def test_languages_endpoint_and_detect_endpoint(client):
    j = client.get(API + "/languages").json()
    assert {r["code"] for r in j["languages"]} >= {"bn", "syl", "en-GB", "hi"} and j["engines"]["refused"]
    d = client.post(API + "/detect-languages", json={"text": "Make a video in Bangla and English. " + MIXED}).json()
    assert d["languages"][:2] == ["bn", "en-GB"] and d["names"]["bn"].startswith("Bangla")
    t = client.post(API + "/tag-lines", json={"text": "আমি ভালো\n\nHello there my friend, how are you", "selected": ["bn", "en-GB"]}).json()
    assert [x and x["lang"] for x in t["lines"]] == ["bn", None, "en-GB"]


def test_new_endpoints_are_local_only_and_not_hosted(client):
    for m, p in [("GET", API + "/languages"), ("POST", API + "/detect-languages"), ("POST", API + "/tag-lines")]:
        assert not hosted.path_allowed(m, p)
    assert TestClient(server.app).get(API + "/languages").status_code in (401, 403)


def test_quickstart_in_two_languages_without_an_ai_tags_every_line(client, monkeypatch):
    monkeypatch.setattr(sb, "_draft_ai", lambda *a, **k: None)
    r = client.post(API + "/quickstart", json={"idea": MIXED, "lang": "bn", "langs": ["bn", "en-GB"], "voice": "kokoro:bf_emma", "seconds": 15})
    assert r.status_code == 200, r.text
    v = r.json()
    shots = [s for sc in v["shotlist"]["scenes"] for s in sc["shots"]]
    assert [s["vo"]["lang"] for s in shots] == ["bn", "en-GB", "bn", "en-GB"]
    # the whole-video English voice goes on the English lines only (it would be refused on a Bangla line)
    assert [("voice" in s["vo"]) for s in shots] == [False, True, False, True]
    assert sorted(v["shotlist"]["languages"]) == ["bn", "en"] and v["languages_used"] == ["bn", "en-GB"]
    assert "No AI wrote this plan" in v["language_note"]


def test_quickstart_in_two_languages_with_an_ai_uses_its_tags_but_script_wins(client, monkeypatch):
    draft = {"title": "Tea", "shots": [{"line": "আমাদের দোকানে স্বাগতম।", "picture": "a tea shop", "lang": "en-GB"},
                                      {"line": "Welcome to our tea shop.", "picture": "a cup of tea", "lang": "en-GB"},
                                      {"line": "ধন্যবাদ সবাইকে।", "picture": "people waving", "lang": "bn"}]}
    monkeypatch.setattr(sb, "_draft_ai", lambda *a, **k: draft)
    v = client.post(API + "/quickstart", json={"idea": "tea shop in Bangla and English", "lang": "bn", "langs": ["bn", "en-GB"], "seconds": 15}).json()
    shots = [s for sc in v["shotlist"]["scenes"] for s in sc["shots"]]
    assert [s["vo"]["lang"] for s in shots] == ["bn", "en-GB", "bn"]  # the AI called the first line English; it is written in Bangla
    assert v["drafted_by"] == "ai" and "language_note" not in v


def test_quickstart_sylheti_is_labelled_a_fallback(client, monkeypatch):
    monkeypatch.setattr(sb, "_draft_ai", lambda *a, **k: None)
    v = client.post(API + "/quickstart", json={"idea": "আমি ভালো আছি। তুমি কেমন আছো?", "lang": "syl", "langs": ["syl"], "seconds": 10}).json()
    shots = [s for sc in v["shotlist"]["scenes"] for s in sc["shots"]]
    assert {s["vo"]["lang"] for s in shots} == {"syl"} and v["shotlist"]["languages"] == ["syl"]
    assert "standard Bangla" in v["fallback_note"]


def test_the_draft_prompt_names_every_language_and_the_old_single_language_call_still_works(monkeypatch):
    from mewlith import router

    seen = {}

    class Ans:
        text = '{"shots": [{"line": "a", "picture": "p", "lang": "bn"}, {"line": "b", "picture": "q", "lang": "en-GB"}]}'

    def ask(messages, **k):
        seen["m"] = messages[0]["content"]
        return Ans()

    monkeypatch.setattr(router, "ask", ask)
    d = sb._draft_ai("idea", "bn", 2, langs=["bn", "en-GB"])
    assert "bn, en-GB" in seen["m"] and "Bangla in Bangla script" in seen["m"] and d["shots"][1]["lang"] == "en-GB"
    sb._draft_ai("idea", "en-GB", 2)
    assert "Language for the spoken lines: en-GB." in seen["m"]


def test_the_default_languages_setting_is_validated():
    settings.update({"media_langs": ["bn", "en-GB"]})
    assert settings.load()["media_langs"] == ["bn", "en-GB"]
    for bad in (["not a code!"], "bn", [str(i) * 2 for i in range(9)], [1]):
        with pytest.raises(settings.SettingsError):
            settings.update({"media_langs": bad})
    settings.update({"media_langs": []})
    assert settings.load()["media_langs"] is None

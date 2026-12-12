"""Voice recommendation cards for picked languages: the ranking, the licence gates and the API shape.

Every claim on a card must trace to the catalogue (voices.json / engines.json / engine_registry.json):
the table test checks all 47 picker languages against the catalogue fields directly. Synthetic
candidates exercise the gates the catalogue has no example of (online voices, share-alike-only,
non-commercial). Nothing here needs a model or the network."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import director, server
from mewlith import director_storyboard as sb

SCRIPTS = Path(director.SCRIPTS)
sys.path.insert(0, str(SCRIPTS))
import _langs as L  # noqa: E402
import _recommend as Rec  # noqa: E402
import _registry as R  # noqa: E402
import _voices as V  # noqa: E402

API = "/api/director/storyboard"
DEFAULT = {"offline": False, "gpu": None, "installed": []}
ALL = Rec.recommend_all(DEFAULT)
CATALOGUE = V.catalogue()
SPEED_WORDS = re.compile(r"\b(fast|faster|fastest|speed|quick|quickly|rapid|rapidly)\b", re.I)
CARD_KEYS = {"status", "pick", "explanation", "justification", "alternatives", "refused", "unverified",
             "fallback", "nagri", "requires_explicit_choice", "copy_text", "checked"}
PICK_KEYS = {"engine", "engine_name", "voice", "voice_id", "licence", "licence_class", "size_bytes",
             "size_label", "offline", "installed", "gated", "credit", "software_missing"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("MEWLITH_WORKSPACE", str(tmp_path / "ws"))
    (tmp_path / "ws").mkdir()
    monkeypatch.setattr(sb, "_GPU_PROBE", {"gpu": None})  # deterministic; never probe the test machine
    c = TestClient(server.app)
    c.headers.update({"X-Mewlith-Token": server.SESSION_TOKEN})
    return c


def _catalogue_licence(engine: str, voice: str) -> tuple[str, str]:
    if engine == "kokoro":
        return V.kokoro_pins()["licence"], ""
    if engine == "piper":
        per_voice = CATALOGUE["engines"]["piper"]["voices"][voice]
        return per_voice["licence"], per_voice.get("verdict", "")
    return CATALOGUE["engines"][engine]["licence"], ""


def _assert_traces_to_catalogue(cand: dict) -> None:
    engine, voice = cand["engine"], cand["voice"]
    assert cand["voice_id"].split("#", 1)[0] == f"{engine}:{voice}"
    assert cand["engine_name"] == R.entry(engine)["name"]
    licence, verdict = _catalogue_licence(engine, voice)
    assert cand["licence"] == licence
    assert cand["licence_class"] == Rec.classify_licence(licence, verdict)
    assert cand["licence_class"] in ("permissive", "share_alike")  # never non-commercial
    assert cand["size_bytes"] == sum(int(meta["size"]) for _folder, files in V.folders(engine, voice)
                                     for meta in files.values())
    assert cand["size_label"] == Rec.size_label(cand["size_bytes"])
    assert cand["offline"] is True and cand["installed"] is False
    assert cand["gated"] is bool(CATALOGUE["engines"].get(engine, {}).get("gated"))
    if licence.lower().startswith("cc by"):
        assert cand["credit"] == V.credit(engine, voice)
    else:
        assert cand["credit"] is None
    assert cand["software_missing"] == V.missing_software(engine)


# -- the table: all 47 languages, every claim from the catalogue ---------------------------------------
def test_every_language_has_a_card_whose_claims_trace_to_the_catalogue():
    rows = L.language_list()
    assert len(rows) == 47 and set(ALL) == {row["code"] for row in rows}
    table = L.engine_table()
    for row in rows:
        code = row["code"]
        rec = ALL[code]
        assert set(rec) == CARD_KEYS, code
        assert rec["checked"] == L.CHECKED
        assert rec["refused"] == table["refused"] and rec["unverified"] == table["unverified"]
        assert rec["explanation"] and rec["explanation"] in rec["copy_text"]
        assert not SPEED_WORDS.search(json.dumps(rec, ensure_ascii=False)), code
        locale = CATALOGUE["locales"].get("bn" if code == "syl" else code) or {}
        allowed = set(locale.get("voices", []))
        candidates = ([rec["pick"]] if rec["pick"] else []) + rec["alternatives"]
        for cand in candidates:
            assert cand["voice_id"] in allowed, (code, cand["voice_id"])
            _assert_traces_to_catalogue({k: v for k, v in cand.items() if k != "reason"})
        for alt in rec["alternatives"]:
            assert set(alt) == PICK_KEYS | {"reason"} and alt["reason"]
        if rec["pick"]:
            assert set(rec["pick"]) == PICK_KEYS
        if code == "syl":
            assert rec["status"] == "fallback" and rec["pick"] == ALL["bn"]["pick"]
        elif allowed:
            assert rec["status"] == "recommended" and rec["pick"]["licence_class"] == "permissive"
            assert rec["requires_explicit_choice"] is False and rec["fallback"] is None and rec["nagri"] is None
        else:
            assert rec["status"] == "none" and rec["pick"] is None and rec["alternatives"] == []
            assert rec["explanation"].startswith("No voice available yet")
        if rec["pick"] and rec["pick"]["licence_class"] == "share_alike":
            assert rec["status"] == "choice" and rec["requires_explicit_choice"] is True


def test_expected_picks_with_the_default_machine():
    bn = ALL["bn"]
    assert bn["status"] == "recommended"
    assert (bn["pick"]["engine"], bn["pick"]["voice"]) == ("parler", "Aditi")
    assert bn["pick"]["gated"] is True and bn["pick"]["licence"] == "Apache-2.0"
    assert bn["pick"]["size_label"] == "3.8 GB"
    piper = next(a for a in bn["alternatives"] if a["voice_id"] == "piper:bn_BD-google-medium")
    assert piper["licence_class"] == "share_alike" and "share-alike" in piper["reason"].lower()
    assert bn["alternatives"][-1]["voice_id"] == "piper:bn_BD-google-medium"  # share-alike ranks last

    en = ALL["en-GB"]
    assert en["pick"]["voice_id"] == "kokoro:bf_emma" and en["pick"]["size_label"] == "328 MB"
    assert en["pick"]["credit"] is None
    alba = next(a for a in en["alternatives"] if a["voice_id"] == "piper:en_GB-alba-medium")
    assert "credit" in alba["reason"] and alba["credit"] == V.credit("piper", "en_GB-alba-medium")

    hi = ALL["hi"]
    assert hi["pick"]["voice_id"] == "kokoro:hf_alpha"
    assert {"parler:Divya", "parler:Rohit"} <= {a["voice_id"] for a in hi["alternatives"]}
    divya = next(a for a in hi["alternatives"] if a["voice_id"] == "parler:Divya")
    assert "gated" in divya["reason"]


def test_sylheti_fallback_and_nagri_wording_are_exact():
    syl = ALL["syl"]
    assert syl["explanation"] == "Sylheti has no open voice yet, so your lines are spoken in standard Bangla."
    assert syl["nagri"] == ("If your Sylheti text is in Syloti Nagri script, write it in Bangla script "
                            "or record it yourself.")
    assert syl["fallback"]["to"] == "bn" and syl["fallback"]["label"] == "Standard Bangla"
    assert syl["pick"] == ALL["bn"]["pick"] and syl["alternatives"] == ALL["bn"]["alternatives"]


def test_tamil_has_no_voice_and_says_what_was_refused():
    ta = ALL["ta"]
    assert ta["status"] == "none" and ta["pick"] is None
    assert ta["explanation"].startswith("No voice available yet")
    assert ta["justification"]
    assert {r["id"] for r in ta["refused"]} >= {"mms-tts", "habibi-tts"}
    assert all(r["why"] for r in ta["refused"])
    assert {u["id"] for u in ta["unverified"]} == {"xtts-v2", "edge-tts", "cloud-tts"}


def test_recommendations_are_deterministic():
    again = Rec.recommend_all(DEFAULT)
    assert json.dumps(again, sort_keys=True, ensure_ascii=False) == \
        json.dumps(ALL, sort_keys=True, ensure_ascii=False)
    assert Rec.recommend("bn", DEFAULT) == ALL["bn"]


def test_size_labels():
    assert Rec.size_label(327_737_997) == "328 MB"
    assert Rec.size_label(3_766_620_054) == "3.8 GB"
    assert Rec.size_label(76_789_071) == "77 MB"
    assert Rec.size_label(63_228_048) == "63 MB"


# -- the hard gates, with synthetic candidates -----------------------------------------------------------
def _synthetic(engine: str, voice: str, licence: str, size: int, index: int, **kw) -> dict:
    return Rec.build_candidate(engine, voice, licence, size, catalogue_index=index, **kw)


def test_non_commercial_is_never_recommended():
    nc = _synthetic("nc-tts", "nina", "CC-BY-NC-4.0", 10_000_000, 0)
    assert Rec.classify_licence("CC-BY-NC-SA-4.0") == "non_commercial"
    only = Rec.recommend_from_candidates("xx", "Testish", [nc], DEFAULT)
    assert only["status"] == "none" and only["pick"] is None
    ok = _synthetic("ok-tts", "ola", "Apache-2.0", 500_000_000, 1)
    mixed = Rec.recommend_from_candidates("xx", "Testish", [nc, ok], DEFAULT)
    assert mixed["pick"]["voice_id"] == "ok-tts:ola" and mixed["alternatives"] == []
    # A registry EXCLUDE / not-wired engine is refused even with a permissive-looking licence string.
    excluded = _synthetic("mms-tts", "ben", "Apache-2.0", 10_000_000, 0)
    assert Rec.recommend_from_candidates("xx", "Testish", [excluded], DEFAULT)["status"] == "none"


def test_share_alike_is_never_silent():
    sa = _synthetic("sa-tts", "sara", "CC BY-SA 4.0", 10_000_000, 0)
    only = Rec.recommend_from_candidates("xx", "Testish", [sa], DEFAULT)
    assert only["status"] == "choice" and only["requires_explicit_choice"] is True
    assert only["pick"]["voice_id"] == "sa-tts:sara"
    assert "share-alike" in only["explanation"] and "only if you choose it" in only["explanation"]
    ok = _synthetic("ok-tts", "ola", "Apache-2.0", 500_000_000, 1)
    mixed = Rec.recommend_from_candidates("xx", "Testish", [sa, ok], DEFAULT)
    assert mixed["status"] == "recommended" and mixed["pick"]["voice_id"] == "ok-tts:ola"
    assert mixed["requires_explicit_choice"] is False
    assert "share-alike" in mixed["alternatives"][0]["reason"].lower()


def test_offline_mode_removes_non_local_candidates():
    online = _synthetic("cloud-tts-x", "cora", "Apache-2.0", 1_000_000, 0, offline=False)
    local = _synthetic("ok-tts", "ola", "Apache-2.0", 500_000_000, 1)
    online_allowed = Rec.recommend_from_candidates("xx", "Testish", [online, local], DEFAULT)
    assert online_allowed["pick"]["voice_id"] == "ok-tts:ola"  # online is never the default
    assert "internet" in online_allowed["alternatives"][0]["reason"]
    offline = Rec.recommend_from_candidates("xx", "Testish", [online, local],
                                            {"offline": True, "gpu": None, "installed": []})
    assert offline["pick"]["voice_id"] == "ok-tts:ola" and offline["alternatives"] == []
    only_online = Rec.recommend_from_candidates("xx", "Testish", [online],
                                                {"offline": True, "gpu": None, "installed": []})
    assert only_online["status"] == "none" and only_online["pick"] is None


# -- machine effects -------------------------------------------------------------------------------------
def test_installed_voices_change_the_pick():
    by_engine = Rec.recommend("en-GB", {"offline": False, "gpu": None, "installed": ["piper"]})
    assert by_engine["pick"]["voice_id"] == "piper:en_GB-cori-high" and by_engine["pick"]["installed"] is True
    by_voice = Rec.recommend("en-GB", {"offline": False, "gpu": None, "installed": ["kokoro:bf_isabella"]})
    assert by_voice["pick"]["voice_id"] == "kokoro:bf_isabella"
    bn = Rec.recommend("bn", {"offline": False, "gpu": None, "installed": ["parler:Aditi"]})
    assert bn["pick"]["installed"] is True and "gated" not in bn["explanation"]
    assert any("Already installed" in fact for fact in bn["justification"])


def test_no_graphics_card_demotes_a_large_model():
    large = _synthetic("big-tts", "bella", "Apache-2.0", 2 * 1024 ** 3, 0)
    small = _synthetic("ok-tts", "ola", "Apache-2.0", 100_000_000, 1)
    no_gpu = Rec.recommend_from_candidates("xx", "Testish", [large, small],
                                           {"offline": False, "gpu": False, "installed": []})
    assert no_gpu["pick"]["voice_id"] == "ok-tts:ola"
    assert "large model" in no_gpu["alternatives"][0]["reason"]
    assert "no graphics card was found" in no_gpu["alternatives"][0]["reason"]
    unknown = Rec.recommend_from_candidates("xx", "Testish", [large, small], DEFAULT)
    assert unknown["pick"]["voice_id"] == "ok-tts:ola"
    assert "no graphics card was confirmed" in unknown["alternatives"][0]["reason"]
    with_gpu = Rec.recommend_from_candidates("xx", "Testish", [large, small],
                                             {"offline": False, "gpu": True, "installed": []})
    assert with_gpu["pick"]["voice_id"] == "big-tts:bella"  # catalogue order decides again


def test_smaller_download_wins_over_a_large_model():
    large = _synthetic("big-tts", "bella", "Apache-2.0", 2 * 1024 ** 3, 0)
    small = _synthetic("ok-tts", "ola", "Apache-2.0", 100_000_000, 1)
    rec = Rec.recommend_from_candidates("xx", "Testish", [large, small], DEFAULT)
    assert rec["pick"]["voice_id"] == "ok-tts:ola"
    assert "large model" in rec["alternatives"][0]["reason"]


def test_voice_must_fit_the_graphics_card():
    large = _synthetic("big-tts", "bella", "Apache-2.0", 3_766_620_054, 0)
    small = _synthetic("ok-tts", "ola", "Apache-2.0", 100_000_000, 1)
    fits = Rec.recommend_from_candidates("xx", "Testish", [large, small],
                                         {"offline": False, "gpu": True, "vram_gb": 8, "installed": []})
    assert fits["pick"]["voice_id"] == "big-tts:bella"  # 3.8 GB fits an 8 GB card
    assert any("fits this computer's graphics memory (8 GB)" in fact for fact in fits["justification"])
    tight = Rec.recommend_from_candidates("xx", "Testish", [large, small],
                                          {"offline": False, "gpu": True, "vram_gb": 2, "installed": []})
    assert tight["pick"]["voice_id"] == "ok-tts:ola"
    assert "does not fit" in tight["alternatives"][0]["reason"]
    # The licence gate outranks fit: Bangla still defaults to Parler on a 2 GB card, and says so.
    bn = Rec.recommend("bn", {"offline": False, "gpu": True, "vram_gb": 2, "installed": []})
    assert (bn["pick"]["engine"], bn["pick"]["voice"]) == ("parler", "Aditi")
    assert any("does not fit" in fact for fact in bn["justification"])


def test_catalogue_order_breaks_a_tie():
    first = _synthetic("ok-tts", "ola", "Apache-2.0", 328_000_000, 0)
    second = _synthetic("ok-tts", "pia", "Apache-2.0", 63_000_000, 1)
    rec = Rec.recommend_from_candidates("xx", "Testish", [second, first], DEFAULT)
    assert rec["pick"]["voice_id"] == "ok-tts:ola"
    assert "catalogue" in rec["alternatives"][0]["reason"]


def test_installed_voice_ids_reads_the_models_folder(tmp_path):
    assert Rec.installed_voice_ids(tmp_path / "missing") == []
    for folder, files in V.folders("piper", "en_GB-cori-high"):
        for rel, meta in files.items():
            path = tmp_path / folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as handle:
                handle.truncate(int(meta["size"]))
    installed = Rec.installed_voice_ids(tmp_path)
    assert "piper:en_GB-cori-high" in installed and "kokoro:bf_emma" not in installed


# -- the API -----------------------------------------------------------------------------------------------
def test_languages_endpoint_gains_a_recommendation_per_row(client):
    j = client.get(API + "/languages").json()
    assert set(j) == {"languages", "engines", "checked"}
    assert len(j["languages"]) == 47
    for row in j["languages"]:
        assert {"code", "name", "native", "script", "aliases", "status", "engines", "fallback",
                "note", "verified"} <= set(row)
        assert set(row["recommendation"]) == CARD_KEYS
    by_code = {row["code"]: row for row in j["languages"]}
    assert by_code["bn"]["recommendation"]["pick"]["voice_id"] == "parler:Aditi"
    assert by_code["en-GB"]["recommendation"]["pick"]["voice_id"] == "kokoro:bf_emma"
    assert by_code["syl"]["recommendation"]["status"] == "fallback"
    assert by_code["ta"]["recommendation"]["status"] == "none"


def test_languages_query_overrides_are_respected(client):
    j = client.get(API + "/languages", params={"installed": "piper"}).json()
    en = next(row for row in j["languages"] if row["code"] == "en-GB")
    assert en["recommendation"]["pick"]["voice_id"] == "piper:en_GB-cori-high"
    j = client.get(API + "/languages", params={"installed": "", "offline": "1", "gpu": "0"}).json()
    by_code = {row["code"]: row for row in j["languages"]}
    assert by_code["en-GB"]["recommendation"]["pick"]["voice_id"] == "kokoro:bf_emma"
    assert by_code["bn"]["recommendation"]["pick"]["voice_id"] == "parler:Aditi"
    assert any("Offline mode is on" in fact for fact in by_code["bn"]["recommendation"]["justification"])


def test_detect_languages_gains_recommendations_and_honours_the_machine(client):
    text = "Make a video in Bangla and English. আমি আজ ভালো আছি। Welcome to our shop."
    d = client.post(API + "/detect-languages", json={"text": text}).json()
    assert d["languages"][:2] == ["bn", "en-GB"] and d["names"]["bn"].startswith("Bangla")
    assert set(d["recommendations"]) == set(d["languages"])
    assert d["recommendations"]["bn"]["pick"]["voice_id"] == "parler:Aditi"
    assert d["recommendations"]["en-GB"]["pick"]["voice_id"] == "kokoro:bf_emma"
    d = client.post(API + "/detect-languages",
                    json={"text": text, "machine": {"installed": ["piper"], "offline": True, "gpu": False}}).json()
    assert d["recommendations"]["en-GB"]["pick"]["voice_id"] == "piper:en_GB-cori-high"
    assert d["recommendations"]["bn"]["pick"]["voice_id"] == "parler:Aditi"


def test_machine_probes_never_break_the_route(monkeypatch):
    from mewlith import director_engines, local_llm, settings

    def boom(*_args, **_kwargs):
        raise RuntimeError("probe failed")

    monkeypatch.setattr(sb, "_GPU_PROBE", {})
    monkeypatch.setattr(settings, "load", boom)
    monkeypatch.setattr(local_llm, "hardware", boom)
    monkeypatch.setattr(director_engines, "models_root", boom)
    assert sb._machine() == {"offline": False, "gpu": None, "vram_gb": None, "installed": []}
    assert sb._machine({"gpu": True, "installed": ["piper"]}) == \
        {"offline": False, "gpu": True, "vram_gb": None, "installed": ["piper"]}

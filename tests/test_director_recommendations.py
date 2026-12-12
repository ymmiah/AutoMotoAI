"""Voice recommendation cards for picked languages: the ranking, the licence gates and the API shape.

Every claim on a card must trace to the catalogue (voices.json / engines.json / engine_registry.json):
the table test checks all 47 picker languages against the catalogue fields directly. Synthetic
candidates exercise the gates the catalogue has no example of (online voices, share-alike-only,
non-commercial). Nothing here needs a model or the network."""
from __future__ import annotations

import json
import re
import sys
import copy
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
             "fallback", "nagri", "requires_explicit_choice", "named_default", "copy_text", "checked"}
PICK_KEYS = {"engine", "engine_name", "voice", "voice_id", "licence", "licence_class", "size_bytes",
             "size_label", "offline", "installed", "gated", "credit", "software_missing", "install_commands"}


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
        assert "copyable steps" not in json.dumps(rec, ensure_ascii=False), code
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
        assert rec["named_default"] is (code in Rec.NAMED_DEFAULTS or code == "syl" and "bn" in Rec.NAMED_DEFAULTS)


def test_expected_picks_with_the_default_machine():
    """Named defaults for Bangla and English (UK); every other language follows the strict ranking."""
    bn = ALL["bn"]
    assert bn["status"] == "recommended" and bn["named_default"] is True
    assert (bn["pick"]["engine"], bn["pick"]["voice"]) == ("parler", "Aditi")
    assert bn["pick"]["gated"] is True and bn["pick"]["licence"] == "Apache-2.0"
    assert bn["pick"]["size_label"] == "3.8 GB"
    piper = bn["alternatives"][0]  # the smaller share-alike alternative comes first
    assert piper["voice_id"] == "piper:bn_BD-google-medium" and piper["licence_class"] == "share_alike"
    assert piper["size_bytes"] < bn["pick"]["size_bytes"]
    assert "smaller download" in piper["reason"] and "chosen default" in piper["reason"]
    assert "share-alike" in piper["reason"] and "only if you choose it" in piper["reason"]

    en = ALL["en-GB"]
    assert en["named_default"] is True
    assert en["pick"]["voice_id"] == "kokoro:bf_emma" and en["pick"]["size_label"] == "328 MB"
    assert en["pick"]["credit"] is None
    assert en["alternatives"][0]["voice_id"] == "piper:en_GB-alba-medium" and en["alternatives"][0]["size_label"] == "63 MB"
    alba = en["alternatives"][0]
    assert "smaller download" in alba["reason"] and "chosen default" in alba["reason"]

    # No named default: the strict ranking decides (smaller download wins).
    hi = ALL["hi"]
    assert hi["named_default"] is False and hi["pick"]["voice_id"] == "kokoro:hf_alpha"  # 328 MB beats Parler 3.8 GB
    assert {"parler:Divya", "parler:Rohit"} <= {a["voice_id"] for a in hi["alternatives"]}
    divya = next(a for a in hi["alternatives"] if a["voice_id"] == "parler:Divya")
    assert "larger download" in divya["reason"]
    de = ALL["de-DE"]
    assert de["pick"]["voice_id"] == "piper:de_DE-thorsten-high" and de["pick"]["size_label"] == "114 MB"
    assert de["named_default"] is False
    assert "larger download" in next(a for a in de["alternatives"] if a["voice_id"] == "canora:lena")["reason"]
    assert ALL["ta"]["status"] == "none" and ALL["ta"]["pick"] is None


def test_named_defaults_pass_the_licence_gate_and_exist_in_the_catalogue():
    assert Rec.NAMED_DEFAULTS == {"bn": "parler:Aditi", "en-GB": "kokoro:bf_emma"}
    for code, vid in Rec.NAMED_DEFAULTS.items():
        assert vid in CATALOGUE["locales"][code]["voices"], code
        card = ALL[code]
        assert card["pick"]["voice_id"] == vid and card["pick"]["licence_class"] == "permissive"
        text = " ".join(card["justification"])
        assert "chosen default" in text
    assert "catalogue lists it first" in " ".join(ALL["bn"]["justification"])
    assert "Piper voices bn_BD-google-medium, 77 MB" in " ".join(ALL["bn"]["justification"])
    assert "share-alike" in " ".join(ALL["bn"]["justification"])
    assert "Piper voices en_GB-alba-medium, 63 MB" in " ".join(ALL["en-GB"]["justification"])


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


def test_size_labels_use_decimal_units_and_match_the_ranking_precision():
    assert Rec.size_label(327_737_997) == "328 MB"
    assert Rec.size_label(3_766_620_054) == "3.8 GB"
    assert Rec.size_label(76_789_071) == "77 MB"
    assert Rec.size_label(63_228_048) == "63 MB"
    assert Rec.size_label(999_999_999) == "1000 MB" or Rec.size_label(999_999_999).endswith("MB")
    assert Rec.size_label(1_000_000_000) == "1.0 GB"  # the same 1 GB line the ranking uses
    assert Rec.size_step(327_737_997) == Rec.size_step(327_738_007)  # both read "328 MB": equal
    assert Rec.size_step(63_228_268) == Rec.size_step(63_228_269)
    assert Rec.size_step(63_228_279) < Rec.size_step(327_738_002)


# -- the hard gates and the ranking rules, with synthetic candidates ------------------------------------
def _synthetic(engine: str, voice: str, licence: str, size: int, index: int, **kw) -> dict:
    return Rec.build_candidate(engine, voice, licence, size, catalogue_index=index, **kw)


def _pick(candidates, machine=DEFAULT, code="xx") -> dict:
    return Rec.recommend_from_candidates(code, "Testish", candidates, machine)


# Rule 1: licence is a hard gate
def test_rule1_non_commercial_is_never_recommended():
    nc = _synthetic("nc-tts", "nina", "CC-BY-NC-4.0", 10_000_000, 0)
    assert Rec.classify_licence("CC-BY-NC-SA-4.0") == "non_commercial"
    only = _pick([nc])
    assert only["status"] == "none" and only["pick"] is None
    ok = _synthetic("ok-tts", "ola", "Apache-2.0", 500_000_000, 1)
    mixed = _pick([nc, ok])
    assert mixed["pick"]["voice_id"] == "ok-tts:ola" and mixed["alternatives"] == []
    # A registry EXCLUDE / not-wired engine is refused even with a permissive-looking licence string.
    for engine in ("mms-tts", "habibi-tts"):
        excluded = _synthetic(engine, "ben", "Apache-2.0", 10_000_000, 0)
        assert _pick([excluded])["status"] == "none", engine
    # An unrecognised licence is also refused.
    assert _pick([_synthetic("ok-tts", "x", "All rights reserved", 10_000_000, 0)])["status"] == "none"


def test_rule1_a_named_default_still_has_to_pass_the_licence_gate(monkeypatch):
    monkeypatch.setattr(Rec, "NAMED_DEFAULTS", {"xx": "nc-tts:nina"})
    nc = _synthetic("nc-tts", "nina", "CC-BY-NC-4.0", 10_000_000, 0)
    ok = _synthetic("ok-tts", "ola", "Apache-2.0", 500_000_000, 1)
    rec = _pick([nc, ok])
    assert rec["pick"]["voice_id"] == "ok-tts:ola" and rec["named_default"] is False


def test_share_alike_has_no_ranking_tier_and_is_never_silent():
    sa_small = _synthetic("sa-tts", "sara", "CC BY-SA 4.0", 63_000_000, 1)
    ok_big = _synthetic("ok-tts", "ola", "Apache-2.0", 328_000_000, 0)
    # No tier: the smaller share-alike voice ranks first on size, and the card says it is your choice.
    rec = _pick([ok_big, sa_small])
    assert rec["pick"]["voice_id"] == "sa-tts:sara"
    assert rec["status"] == "choice" and rec["requires_explicit_choice"] is True
    assert "share-alike" in rec["explanation"] and "only if you choose it" in rec["explanation"]
    only = _pick([sa_small])
    assert only["status"] == "choice" and only["requires_explicit_choice"] is True
    # A share-alike voice that is larger ranks below a permissive one, for the size reason, and says so.
    sa_big = _synthetic("sa-tts", "sara", "CC BY-SA 4.0", 700_000_000, 1)
    mixed = _pick([sa_big, ok_big])
    assert mixed["status"] == "recommended" and mixed["pick"]["voice_id"] == "ok-tts:ola"
    reason = mixed["alternatives"][0]["reason"]
    assert "larger download" in reason and "share-alike" in reason.lower()


# Rule 2: offline beats online
def test_rule2_offline_beats_online_and_offline_mode_removes_online():
    online = _synthetic("cloud-tts-x", "cora", "Apache-2.0", 1_000_000, 0, offline=False)
    local = _synthetic("ok-tts", "ola", "Apache-2.0", 500_000_000, 1)
    online_allowed = _pick([online, local])
    assert online_allowed["pick"]["voice_id"] == "ok-tts:ola"  # online is never the default, even when smaller
    assert "internet" in online_allowed["alternatives"][0]["reason"]
    off = {"offline": True, "gpu": None, "installed": []}
    offline = _pick([online, local], off)
    assert offline["pick"]["voice_id"] == "ok-tts:ola" and offline["alternatives"] == []
    only_online = _pick([online], off)
    assert only_online["status"] == "none" and only_online["pick"] is None


# Rule 3: installed beats needs a download
def test_rule3_installed_beats_a_smaller_download():
    small = _synthetic("ok-tts", "ola", "Apache-2.0", 63_000_000, 0)
    big_installed = _synthetic("big-tts", "bella", "Apache-2.0", 328_000_000, 1)
    rec = _pick([small, big_installed], {"offline": False, "gpu": None, "installed": ["big-tts"]})
    assert rec["pick"]["voice_id"] == "big-tts:bella" and rec["pick"]["installed"] is True
    assert "not installed yet" in rec["alternatives"][0]["reason"]
    assert any("Already installed" in f for f in rec["justification"])


def test_rule3_gated_is_a_fact_not_a_ranking_factor():
    gated_small = _synthetic("g-tts", "gia", "Apache-2.0", 63_000_000, 1, gated=True,
                             gated_note="Hugging Face asks you to sign in once.")
    open_big = _synthetic("ok-tts", "ola", "Apache-2.0", 328_000_000, 0)
    rec = _pick([open_big, gated_small])
    assert rec["pick"]["voice_id"] == "g-tts:gia"  # smaller wins; being gated does not demote it
    assert any("sign in" in f for f in rec["justification"])


# Rule 4: smaller download wins, on actual size
def test_rule4_smaller_download_wins_even_between_small_voices():
    first = _synthetic("ok-tts", "ola", "Apache-2.0", 328_000_000, 0)
    second = _synthetic("ok-tts", "pia", "Apache-2.0", 63_000_000, 1)
    rec = _pick([first, second])
    assert rec["pick"]["voice_id"] == "ok-tts:pia"  # 63 MB beats 328 MB although listed later
    assert "larger download" in rec["alternatives"][0]["reason"]
    assert "328 MB against 63 MB" in rec["alternatives"][0]["reason"]


def test_rule4_there_is_no_one_gb_bucket():
    under = _synthetic("ok-tts", "ola", "Apache-2.0", 900_000_000, 1)
    over = _synthetic("big-tts", "bella", "Apache-2.0", 1_100_000_000, 0)
    gpu = {"offline": False, "gpu": True, "vram_gb": 8, "installed": []}
    assert _pick([over, under], gpu)["pick"]["voice_id"] == "ok-tts:ola"
    huge = _synthetic("ok-tts", "ola", "Apache-2.0", 3_000_000_000, 1)
    huger = _synthetic("big-tts", "bella", "Apache-2.0", 3_500_000_000, 0)
    assert _pick([huger, huge], gpu)["pick"]["voice_id"] == "ok-tts:ola"


def test_rule4_same_size_on_the_card_is_a_tie_decided_by_catalogue_order():
    a = _synthetic("ok-tts", "ola", "Apache-2.0", 327_738_007, 1)
    b = _synthetic("ok-tts", "pia", "Apache-2.0", 327_737_997, 2)  # 10 bytes smaller, both read "328 MB"
    c = _synthetic("ok-tts", "ria", "Apache-2.0", 327_737_000, 0)
    rec = _pick([a, b, c])
    assert rec["pick"]["voice_id"] == "ok-tts:ria"  # index 0 among equals
    assert "catalogue" in rec["alternatives"][0]["reason"]


# Rule 5: GPU fit, a separate step after size
def test_rule5_gpu_fit_only_decides_between_equal_sizes():
    fits = _synthetic("ok-tts", "ola", "Apache-2.0", 3_950_000_000, 1)       # reads 4.0 GB, fits a 4 GB card
    no_fit = _synthetic("big-tts", "bella", "Apache-2.0", 4_040_000_000, 0)  # reads 4.0 GB, does not
    tight = {"offline": False, "gpu": True, "vram_gb": 4, "installed": []}
    rec = _pick([no_fit, fits], tight)
    assert rec["pick"]["voice_id"] == "ok-tts:ola"
    assert "does not fit" in rec["alternatives"][0]["reason"]
    roomy = {"offline": False, "gpu": True, "vram_gb": 8, "installed": []}
    assert _pick([no_fit, fits], roomy)["pick"]["voice_id"] == "big-tts:bella"  # both fit: catalogue order
    # Size still beats fit: a smaller model that does not fit outranks a larger one that does.
    smaller = _synthetic("ok-tts", "ola", "Apache-2.0", 3_000_000_000, 1)
    bigger = _synthetic("big-tts", "bella", "Apache-2.0", 3_900_000_000, 0)
    assert _pick([bigger, smaller], {"offline": False, "gpu": True, "vram_gb": 2, "installed": []})["pick"]["voice_id"] == "ok-tts:ola"


def test_rule5_large_model_with_no_graphics_card_is_stated_honestly():
    large = _synthetic("big-tts", "bella", "Apache-2.0", 3_766_620_054, 0)
    no_gpu = _pick([large], {"offline": False, "gpu": False, "installed": []})
    assert any("No graphics card was found" in f for f in no_gpu["justification"])
    fits = _pick([large], {"offline": False, "gpu": True, "vram_gb": 8, "installed": []})
    assert any("fits this computer's graphics memory (8 GB)" in f for f in fits["justification"])
    tight = _pick([large], {"offline": False, "gpu": True, "vram_gb": 2, "installed": []})
    assert any("does not fit" in f for f in tight["justification"])
    # The licence gate and named default outrank fit: Bangla stays Parler on a 2 GB card, and says so.
    bn = Rec.recommend("bn", {"offline": False, "gpu": True, "vram_gb": 2, "installed": []})
    assert (bn["pick"]["engine"], bn["pick"]["voice"]) == ("parler", "Aditi")
    assert any("does not fit" in fact for fact in bn["justification"])


# Rule 6: catalogue order
def test_rule6_catalogue_order_breaks_an_exact_tie():
    first = _synthetic("ok-tts", "ola", "Apache-2.0", 328_000_000, 0)
    second = _synthetic("ok-tts", "pia", "Apache-2.0", 328_000_000, 1)
    rec = _pick([second, first])
    assert rec["pick"]["voice_id"] == "ok-tts:ola"
    assert "catalogue" in rec["alternatives"][0]["reason"]


# Named defaults
def test_named_default_loses_to_an_installed_voice_when_it_is_not_installed():
    en = Rec.recommend("en-GB", {"offline": False, "gpu": None, "installed": ["piper"]})
    assert en["pick"]["voice_id"] == "piper:en_GB-alba-medium" and en["pick"]["installed"] is True  # smallest installed
    assert en["named_default"] is False
    assert any("bf_emma is this project's chosen default" in f and "not installed" in f for f in en["justification"])
    one = Rec.recommend("en-GB", {"offline": False, "gpu": None, "installed": ["piper:en_GB-cori-high"]})
    assert one["pick"]["voice_id"] == "piper:en_GB-cori-high"
    both = Rec.recommend("en-GB", {"offline": False, "gpu": None, "installed": ["piper:en_GB-cori-high", "kokoro:bf_emma"]})
    assert both["pick"]["voice_id"] == "kokoro:bf_emma" and both["named_default"] is True
    bn = Rec.recommend("bn", {"offline": False, "gpu": None, "installed": ["piper:bn_BD-google-medium"]})
    assert bn["pick"]["voice_id"] == "piper:bn_BD-google-medium" and bn["status"] == "choice"
    bn2 = Rec.recommend("bn", {"offline": False, "gpu": None, "installed": ["parler:Aditi"]})
    assert bn2["pick"]["installed"] is True and bn2["named_default"] is True
    assert any("Already installed" in fact for fact in bn2["justification"])
    assert not any("sign in" in fact for fact in bn2["justification"])


def test_named_default_applies_to_the_sylheti_fallback_through_bangla():
    syl = Rec.recommend("syl", DEFAULT)
    assert syl["pick"]["voice_id"] == "parler:Aditi" and syl["named_default"] is True and syl["status"] == "fallback"


# Install commands and wording
def test_needs_parts_splits_words_from_copyable_commands():
    words, cmds = Rec.needs_parts('Indic Parler-TTS (python -m pip install "parler-tts==0.2.3" "protobuf>=7.36")')
    assert words == "Indic Parler-TTS"
    assert cmds == [{"label": "Install with pip", "command": 'python -m pip install "parler-tts==0.2.3" "protobuf>=7.36"'}]
    words, cmds = Rec.needs_parts('Piper (python -m pip install "piper-tts>=1.3,<2"; GPL-3.0, Mewlith runs it as its own program)')
    assert words == "Piper (GPL-3.0, Mewlith runs it as its own program)"
    assert [c["command"] for c in cmds] == ['python -m pip install "piper-tts>=1.3,<2"']
    words, cmds = Rec.needs_parts("the espeak-ng program (Windows: winget install --id eSpeak-NG.eSpeak-NG -e; "
                                  "macOS: brew install espeak-ng; Linux: your package manager's espeak-ng)")
    assert [c["command"] for c in cmds] == ["winget install --id eSpeak-NG.eSpeak-NG -e", "brew install espeak-ng"]
    assert [c["label"] for c in cmds] == ["Windows", "macOS"] and "package manager" in words
    assert Rec.needs_parts("") == ("", [])


def test_card_carries_install_commands_for_copy_buttons(monkeypatch):
    monkeypatch.setattr(V, "missing_software", lambda engine: {
        "parler": 'Indic Parler-TTS (python -m pip install "parler-tts==0.2.3" "protobuf>=7.36")',
        "kokoro": 'the kokoro package (python -m pip install "kokoro>=0.9.4,<1")'}.get(engine, ""))
    bn = Rec.recommend("bn", DEFAULT)
    assert [c["command"] for c in bn["pick"]["install_commands"]] == ['python -m pip install "parler-tts==0.2.3" "protobuf>=7.36"']
    text = " ".join(bn["justification"])
    assert "Also needs Indic Parler-TTS." in text and "pip install" not in text  # the command is a button, not prose
    assert "copyable steps" not in text and "Hugging Face asks you to sign in" in text
    assert 'python -m pip install "parler-tts==0.2.3"' in bn["copy_text"]
    en = Rec.recommend("en-GB", DEFAULT)
    assert [c["command"] for c in en["pick"]["install_commands"]] == ['python -m pip install "kokoro>=0.9.4,<1"']
    monkeypatch.setattr(V, "missing_software", lambda engine: "")
    assert Rec.recommend("bn", DEFAULT)["pick"]["install_commands"] == []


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


# -- robustness: a malformed catalogue never breaks the cards ---------------------------------------------
def _broken_catalogue(monkeypatch, mutate):
    data = copy.deepcopy(CATALOGUE)
    mutate(data)
    monkeypatch.setattr(V, "catalogue", lambda: data)
    return data


def test_a_missing_piper_voice_entry_leaves_only_that_voice_out(monkeypatch):
    _broken_catalogue(monkeypatch, lambda c: c["engines"]["piper"]["voices"].pop("en_GB-alba-medium"))
    cards = Rec.recommend_all(DEFAULT)
    assert len(cards) == 47
    en = cards["en-GB"]
    assert en["pick"]["voice_id"] == "kokoro:bf_emma"
    assert "piper:en_GB-alba-medium" not in {a["voice_id"] for a in en["alternatives"]}
    assert any("1 catalogue entry for this language could not be read and was left out." == f for f in en["justification"])


def test_a_missing_licence_or_unknown_engine_degrades_to_the_remaining_voices(monkeypatch):
    def mutate(c):
        c["engines"]["parler"].pop("licence")
        c["locales"]["en-GB"]["voices"].append("mystery:x")
    _broken_catalogue(monkeypatch, mutate)
    cards = Rec.recommend_all(DEFAULT)
    bn = cards["bn"]  # every Parler voice is left out; Piper bn_BD is what remains (share-alike, so your choice)
    assert bn["pick"]["voice_id"] == "piper:bn_BD-google-medium" and bn["status"] == "choice"
    assert any("could not be read" in f and "6 catalogue entries" in f for f in bn["justification"])
    assert cards["en-GB"]["pick"]["voice_id"] == "kokoro:bf_emma"
    assert any("1 catalogue entry" in f for f in cards["en-GB"]["justification"])


def test_a_size_that_is_missing_leaves_the_voice_out_and_a_language_with_nothing_left_says_so(monkeypatch):
    def mutate(c):
        for name in c["engines"]["piper"]["voices"]["ar_JO-clartts-medium"]["files"].values():
            name["size"] = None
    _broken_catalogue(monkeypatch, mutate)
    ar = Rec.recommend_all(DEFAULT)["ar"]
    assert ar["status"] == "none" and ar["pick"] is None
    assert ar["explanation"] == "No voice available yet for Arabic - Modern Standard (fusha)."
    assert any("could not be read" in f for f in ar["justification"])
    with pytest.raises((TypeError, ValueError)):
        Rec.build_candidate("ok-tts", "x", "Apache-2.0", None)  # type: ignore[arg-type]
    with pytest.raises((TypeError, ValueError)):
        Rec.build_candidate("ok-tts", "x", "Apache-2.0", 0)


def test_a_malformed_locale_entry_gets_a_no_voice_card(monkeypatch):
    def mutate(c):
        c["locales"]["hi"]["voices"] = 5
        c["locales"]["de-DE"].pop("voices")
    _broken_catalogue(monkeypatch, mutate)
    cards = Rec.recommend_all(DEFAULT)
    assert cards["hi"]["status"] == "none" and cards["hi"]["explanation"].startswith("No voice available yet")
    assert cards["de-DE"]["status"] == "none"
    assert L.coverage("hi")["engines"] == [] and Rec.installed_voice_ids(Path("/nonexistent")) == []
    assert cards["bn"]["pick"]["voice_id"] == "parler:Aditi"  # the others are untouched
    assert len(cards) == 47


def test_non_text_voice_ids_are_skipped(monkeypatch):
    _broken_catalogue(monkeypatch, lambda c: c["locales"]["hi"].update(voices=["", None, 5, "kokoro:hf_alpha"]))
    hi = Rec.recommend_all(DEFAULT)["hi"]
    assert hi["pick"]["voice_id"] == "kokoro:hf_alpha"
    assert any("3 catalogue entries" in f for f in hi["justification"])
    assert L.language_list()  # the plain language list copes with it too


def test_an_unreadable_catalogue_gives_no_cards_instead_of_raising(monkeypatch):
    def boom():
        raise RuntimeError("catalogue unreadable")
    monkeypatch.setattr(V, "catalogue", boom)
    assert Rec.recommend_all(DEFAULT) == {}


# -- the API -----------------------------------------------------------------------------------------------
MACHINE_KEYS = {"gpu", "vram_gb", "installed", "offline"}


def test_languages_endpoint_gains_a_recommendation_per_row_and_a_machine_block(client):
    j = client.get(API + "/languages").json()
    assert set(j) == {"languages", "engines", "checked", "machine"}
    assert set(j["machine"]) == MACHINE_KEYS
    assert j["machine"]["gpu"] is None and isinstance(j["machine"]["installed"], list)
    assert isinstance(j["machine"]["offline"], bool)
    assert len(j["languages"]) == 47
    for row in j["languages"]:
        assert {"code", "name", "native", "script", "aliases", "status", "engines", "fallback",
                "note", "verified"} <= set(row)
        assert set(row["recommendation"]) == CARD_KEYS
    by_code = {row["code"]: row for row in j["languages"]}
    assert by_code["bn"]["recommendation"]["pick"]["voice_id"] == "parler:Aditi"
    assert by_code["en-GB"]["recommendation"]["pick"]["voice_id"] == "kokoro:bf_emma"
    assert by_code["hi"]["recommendation"]["pick"]["voice_id"] == "kokoro:hf_alpha"
    assert by_code["de-DE"]["recommendation"]["pick"]["voice_id"] == "piper:de_DE-thorsten-high"
    assert by_code["syl"]["recommendation"]["status"] == "fallback"
    assert by_code["ta"]["recommendation"]["status"] == "none"


def test_languages_query_overrides_are_respected_and_reported_in_the_machine_block(client):
    j = client.get(API + "/languages", params={"installed": "piper"}).json()
    en = next(row for row in j["languages"] if row["code"] == "en-GB")
    assert en["recommendation"]["pick"]["voice_id"] == "piper:en_GB-alba-medium"
    assert j["machine"]["installed"] == ["piper"]
    j = client.get(API + "/languages", params={"installed": "", "offline": "1", "gpu": "0"}).json()
    assert j["machine"] == {"gpu": False, "vram_gb": None, "installed": [], "offline": True}
    by_code = {row["code"]: row for row in j["languages"]}
    assert by_code["en-GB"]["recommendation"]["pick"]["voice_id"] == "kokoro:bf_emma"
    assert by_code["bn"]["recommendation"]["pick"]["voice_id"] == "parler:Aditi"
    assert any("Offline mode is on" in fact for fact in by_code["bn"]["recommendation"]["justification"])
    j = client.get(API + "/languages", params={"gpu": "1", "vram_gb": "8"}).json()
    assert j["machine"]["gpu"] is True and j["machine"]["vram_gb"] == 8
    assert any("fits this computer's graphics memory (8 GB)" in f
               for f in next(r for r in j["languages"] if r["code"] == "bn")["recommendation"]["justification"])


def test_detect_languages_gains_recommendations_and_a_machine_block(client):
    text = "Make a video in Bangla and English. আমি আজ ভালো আছি। Welcome to our shop."
    d = client.post(API + "/detect-languages", json={"text": text}).json()
    assert d["languages"][:2] == ["bn", "en-GB"] and d["names"]["bn"].startswith("Bangla")
    assert set(d["recommendations"]) == set(d["languages"])
    assert set(d["machine"]) == MACHINE_KEYS
    assert d["recommendations"]["bn"]["pick"]["voice_id"] == "parler:Aditi"
    assert d["recommendations"]["en-GB"]["pick"]["voice_id"] == "kokoro:bf_emma"
    d = client.post(API + "/detect-languages",
                    json={"text": text, "machine": {"installed": ["piper"], "offline": True, "gpu": False,
                                                    "vram_gb": 6}}).json()
    assert d["machine"] == {"gpu": False, "vram_gb": 6.0, "installed": ["piper"], "offline": True}
    assert d["recommendations"]["en-GB"]["pick"]["voice_id"] == "piper:en_GB-alba-medium"
    # "piper" is installed, so the installed Piper Bangla voice beats the not-installed Parler default (rule 3);
    # it is share-alike, so the card says it is the person's choice.
    assert d["recommendations"]["bn"]["pick"]["voice_id"] == "piper:bn_BD-google-medium"
    assert d["recommendations"]["bn"]["status"] == "choice"


def test_languages_never_500_when_recommendations_fail(client, monkeypatch):
    def boom(_machine=None):
        raise RuntimeError("ranking failed")
    monkeypatch.setattr(Rec, "recommend_all", boom)
    r = client.get(API + "/languages")
    assert r.status_code == 200
    j = r.json()
    assert len(j["languages"]) == 47 and all("recommendation" not in row for row in j["languages"])  # coverage lines remain
    assert set(j["machine"]) == MACHINE_KEYS
    d = client.post(API + "/detect-languages", json={"text": "Make a video in Bangla"})
    assert d.status_code == 200 and d.json()["recommendations"] == {}


def test_languages_endpoint_survives_a_malformed_catalogue_entry(client, monkeypatch):
    data = copy.deepcopy(CATALOGUE)
    data["engines"]["piper"]["voices"].pop("en_GB-alba-medium")
    data["engines"]["parler"].pop("licence")
    monkeypatch.setattr(V, "catalogue", lambda: data)
    r = client.get(API + "/languages")
    assert r.status_code == 200
    by_code = {row["code"]: row for row in r.json()["languages"]}
    assert by_code["en-GB"]["recommendation"]["pick"]["voice_id"] == "kokoro:bf_emma"
    assert by_code["bn"]["recommendation"]["status"] == "choice"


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
    assert sb._machine_block(sb._machine({"gpu": True, "installed": ["piper", "piper"]})) == \
        {"gpu": True, "vram_gb": None, "installed": ["piper"], "offline": False}

"""Pronunciation lexicon: product words built in; each person's names live in their data folder."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "mewlith" / "skills_bundled" / "mewlith-director" / "scripts"
DATA = ROOT / "mewlith" / "skills_bundled" / "mewlith-director" / "data"
sys.path.insert(0, str(SCRIPT))


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Never touch the real ~/.mewlith folder."""
    home = tmp_path / "mewlith-data"
    home.mkdir()
    monkeypatch.setenv("MEWLITH_DATA_DIR", str(home))
    import importlib
    import _pronounce as P
    importlib.reload(P)
    return P, home


def test_bundled_defaults_are_only_product_words():
    shipped = (DATA / "pronunciations.json").read_text(encoding="utf-8")
    # A person's name must never be a built-in default (this feature is for every user).
    for personal in ("Yasin", "Mohammed", "Miah", "Maya", "YAH-seen"):
        assert personal not in shipped
    import _pronounce as P
    words = {e.key() for e in P.load()}  # bundled only: no user file in this test if we don't merge user
    # P.load() without extra files is bundled-only
    assert {"mewlith", "automoto", "mew", "mewlith.com"} <= words
    assert "yasin" not in words and "miah" not in words
    mew = next(e for e in P.load() if e.key() == "mewlith")
    assert "mjuːlɪθ" in (mew.ipa + mew.kokoro) and mew.respell.lower().startswith("mew")


def test_kokoro_gets_misaki_markup_and_piper_gets_a_respelling():
    import _pronounce as P
    lex = P.load()
    text = "This is Mewlith. Visit mewlith.com. AutoMoto is the agent, and Mew is the cat."
    k = P.apply(text, lex, engine="kokoro")
    assert "[Mewlith](/ˈmjuːlɪθ/)" in k
    assert "[Mewlith](/ˈmjuːlɪθ/) dot com" in k
    assert "[AutoMoto]" in k and "[Mew](/mjuː/)" in k
    r = P.apply(text, lex, engine="piper")
    assert "[Mewlith]" not in r and "Mew-lith" in r and "Auto-Moto" in r
    # original spelling is unchanged (captions use this)
    assert "Mewlith" in text and "AutoMoto" in text


def test_possessive_and_already_marked_text_are_left_in_one_piece():
    import _pronounce as P
    lex = P.load()
    assert P.apply("Mewlith's tools", lex, engine="kokoro") == "[Mewlith](/ˈmjuːlɪθ/)'s tools"
    already = "Keep [Mewlith](/ˈmjuːlɪθ/) as it is"
    assert P.apply(already, lex, engine="kokoro") == already


def test_user_list_lives_in_the_data_folder_not_the_repo(isolated, tmp_path):
    P, home = isolated
    e = P.add("Yasin Mohammed Miah", "YAH-seen moh-HAM-ed MEE-ah")
    assert e.respell.startswith("YAH-seen") or e.hint.startswith("YAH-seen")
    path = P.user_file()
    assert path == home / "director" / "pronunciations.json" and path.is_file()
    assert path.resolve().is_relative_to(home.resolve())
    assert "Yasin" not in (DATA / "pronunciations.json").read_text(encoding="utf-8")
    lex = P.lexicon()
    spoken = P.apply("Made by Yasin Mohammed Miah.", lex, engine="piper")
    assert "YAH-seen moh-HAM-ed MEE-ah" in spoken
    # IPA form for Kokoro
    P.add("Yasin", "/jɑːˈsiːn/")
    k = P.apply("Hello Yasin", P.lexicon(), engine="kokoro")
    assert k == "Hello [Yasin](/jɑːˈsiːn/)"
    assert P.remove("Yasin") is True
    assert P.apply("Hello Yasin", P.lexicon(), engine="kokoro") == "Hello Yasin"
    # cannot delete a built-in product word from the user list (it is not there)
    assert P.remove("Mewlith") is False


def test_project_file_overrides_the_user_list(isolated, tmp_path):
    P, home = isolated
    P.add("Mewlith", "MOO-lith")  # user override of a product word
    assert P.apply("Mewlith", P.lexicon(), engine="piper") == "MOO-lith"
    proj = tmp_path / "Ad" / "script"
    proj.mkdir(parents=True)
    sl = proj / "shotlist.json"
    sl.write_text("{}", encoding="utf-8")
    P.add("Mewlith", "Project-lith", scope="project", shotlist=sl)
    assert P.apply("Mewlith", P.lexicon(sl), engine="piper") == "Project-lith"
    # a --pronounce file wins over both
    extra = tmp_path / "extra.json"
    extra.write_text(json.dumps({"entries": [{"word": "Mewlith", "respell": "File-lith"}]}), encoding="utf-8")
    assert P.apply("Mewlith", P.lexicon(sl, extra), engine="piper") == "File-lith"


def test_suggests_capitalised_names_and_other_scripts(isolated):
    P, _ = isolated
    texts = [
        "Deadlines don't wait.",
        "Made by Yasin Mohammed Miah for Mewlith.",
        "হ্যালো, এটা আমার ভিডিও।",
        "The shop opens at nine.",
    ]
    rows = P.suggest(texts, P.lexicon())
    words = {r["word"] for r in rows}
    assert "Yasin Mohammed Miah" in words
    assert "Mewlith" not in words  # already built in
    assert "The" not in words and "Deadlines" not in words
    # Bangla words from the sample line should be offered
    assert any("আমার" in w or "ভিডিও" in w or "হ্যালো" in w for w in words)


def test_caption_glossary_keeps_the_original_spelling(isolated):
    P, _ = isolated
    P.add("Yasin", "YAH-seen")
    text = P.glossary_text(P.lexicon())
    assert "Mewlith" in text and "Mulith => Mewlith" in text
    assert "Yasin" in text
    import transcribe as T
    terms, fixes = T.read_glossary_text(text)
    words = [{"word": "Mulith"}, {"word": "Yasin"}]
    n = T.apply_glossary(words, terms, fixes)
    assert n >= 1 and words[0]["word"] == "Mewlith" and words[1]["word"] == "Yasin"


def test_cli_and_tools_are_wired():
    src = (SCRIPT / "pronounce.py").read_text(encoding="utf-8")
    assert "add" in src and "remove" in src and "suggest" in src and "test" in src
    nsrc = (SCRIPT / "narrate.py").read_text(encoding="utf-8")
    assert "pronounce(ln[\"text\"], lex, engine=e)" in nsrc
    from mewlith.director_studio_tools import STUDIO
    tools = {t.name: t for t in STUDIO.tools}
    assert tools["director_pronunciations"].level == "safe"
    assert tools["director_pronounce"].level == "risky"
    assert set(tools["director_pronounce"].parameters["properties"]["action"]["enum"]) == {"add", "remove", "test"}

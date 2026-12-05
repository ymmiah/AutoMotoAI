"""Director: voices by language AND accent (Kokoro, Canora, Piper, Indic Parler-TTS), plus the finishing fixes
found making a real ad: frame-accurate cross-fades, exact duck depth, the author's caption line breaks,
script-aligned captions with a brand glossary, the GPU->CPU caption fallback and distinct exit codes, and
an offline message that says where the switch is.

No model is downloaded: the engines are stand-ins on ``PYTHONPATH`` (tests/fixtures/director_fake_engines),
the pinned files are size-correct placeholders, and the catalogue's pins and licences are checked as data.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from mewlith import director, director_engines as eng, local_llm, sandbox
from mewlith.director_studio_tools import STUDIO
from mewlith.tools import ToolContext, ToolFailed

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "mewlith" / "skills_bundled" / director.SKILL
SCRIPTS = SKILL_DIR / "scripts"
FAKES = ROOT / "tests" / "fixtures" / "director_fake_engines"
FAKE_TORCH = ROOT / "tests" / "fixtures" / "director_fake_torch"
CTX = ToolContext()
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed on this runner")
sys.path.insert(0, str(SCRIPTS))
import _engines  # noqa: E402
import _voices as V  # noqa: E402
import burn_captions as bc  # noqa: E402
import transcribe as tr  # noqa: E402

ASKED = ["en-GB", "en-US", "bn", "hi", "ar", "ar-SA", "ar-EG", "ar-LEV", "ar-MA", "ar-IQ", "fr-FR", "fr-CA", "de-DE",
         "pl-PL", "ro-RO", "uk-UA", "es-ES", "es-419"]


def _tool(name: str):
    return {t.name: t for t in STUDIO.tools}[name].fn


def _ws() -> Path:
    root = sandbox.default_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _placeholder(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        fh.truncate(size)


def _events(log: Path) -> list[dict]:
    return [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


@pytest.fixture(scope="session")
def voice_models(tmp_path_factory) -> Path:
    """Size-correct placeholders: Kokoro (two voices), Piper (Romanian, Ukrainian, Arabic, British vctk), Indic Parler."""
    root = tmp_path_factory.mktemp("voice_models")
    k = eng.pins()["kokoro"]
    for rel, m in k["files"].items():
        _placeholder(root / k["id"] / rel, int(m["size"]))
    for v in ("bf_emma", "af_heart"):
        _placeholder(root / k["id"] / "voices" / f"{v}.pt", int(k["voices"][v]["size"]))
    cat = V.catalogue()["engines"]
    pv = cat["piper"]
    for name in ("ro_RO-mihai-medium", "uk_UA-tetiana-high", "ar_JO-clartts-medium", "en_GB-vctk-medium"):
        for rel, m in pv["voices"][name]["files"].items():
            dst = root / pv["id"] / rel
            if rel.endswith(".json"):  # piper reads the config: real JSON, padded to the pinned size
                body = json.dumps({"audio": {"sample_rate": 22050}, "num_speakers": 109 if "vctk" in name else 1}).encode()
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(body + b" " * (int(m["size"]) - len(body)))
            else:
                _placeholder(dst, int(m["size"]))
    par = cat["parler"]
    for rel, m in par["files"].items():
        _placeholder(root / par["id"] / rel, int(m["size"]))
    for rel, m in par["tokenizer"]["files"].items():
        _placeholder(root / par["tokenizer"]["id"] / rel, int(m["size"]))
    return root


@pytest.fixture
def voices_env(monkeypatch, voice_models, tmp_path):
    monkeypatch.delenv("MEWLITH_DIRECTOR_PYTHON", raising=False)
    monkeypatch.setenv("PYTHONPATH", str(FAKES) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    log = tmp_path / "engines.log"
    monkeypatch.setenv("FAKE_KOKORO_LOG", str(log))
    monkeypatch.setattr(eng, "models_root", lambda: voice_models)
    monkeypatch.setattr(eng, "_hw", lambda: {"ram_gb": 8, "physical_cores": 4, "gpu": None})
    return log


# -- the catalogue: pinned, licensed for commercial use, honest -----------------------------------------
def test_every_language_and_accent_asked_for_has_an_honest_status():
    locs = V.catalogue()["locales"]
    for code in ASKED:
        assert code in locs, code
        e = locs[code]
        assert e["status"] in ("local", "fallback"), code
        if e["status"] == "local":
            assert e["voices"], code
            for vid in e["voices"]:
                V.parse(vid)  # every listed voice resolves to a pinned stock voice
        else:  # no fake: a fallback accent lists no voice and says why
            assert not e["voices"] and e.get("note"), code
    for code in ("ar-SA", "ar-EG", "ar-LEV", "ar-MA", "ar-IQ", "fr-CA"):
        assert locs[code]["status"] == "fallback"
    for code in ("en-GB", "en-US", "bn", "hi", "ar", "fr-FR", "de-DE", "pl-PL", "ro-RO", "uk-UA", "es-ES", "es-419"):
        assert locs[code]["status"] == "local"
    al = V.catalogue()["aliases"]
    assert al["ar-eg"] == "ar-EG" and al["es-mx"] == "es-419" and al["bn-bd"] == "bn" and al["fr-ca"] == "fr-CA"


def test_every_voice_file_is_pinned_and_no_licence_is_non_commercial():
    c = V.catalogue()["engines"]
    every = []
    for m in c["canora"]["models"].values():
        assert m["repo"].startswith("empiriolabsai/canora-") and re.fullmatch(r"[0-9a-f]{40}", m["revision"])
        assert f"{m['g2p']}.py" in m["files"] and "LICENSE" in m["files"]
        every += list(m["files"].values())
    assert c["canora"]["licence"] == "Apache-2.0"
    assert re.fullmatch(r"[0-9a-f]{40}", c["piper"]["revision"])
    for name, v in c["piper"]["voices"].items():
        assert v["verdict"] in ("OK", "SHARE-ALIKE"), name
        assert not re.search(r"\bNC\b|non-?commercial", v["licence"], re.I), name
        assert any(f.endswith(".onnx") for f in v["files"]) and any(f.endswith(".onnx.json") for f in v["files"])
        every += list(v["files"].values())
    assert c["parler"]["licence"] == "Apache-2.0" and re.fullmatch(r"[0-9a-f]{40}", c["parler"]["revision"])
    every += list(c["parler"]["files"].values()) + list(c["parler"]["tokenizer"]["files"].values())
    for m in every:
        assert int(m["size"]) > 0
        assert re.fullmatch(r"[0-9a-f]{64}", m.get("sha256", "")) or re.fullmatch(r"[0-9a-f]{40}", m.get("git_sha1", ""))
    # the weights always carry a SHA-256 (git blob ids only for configs/tokenizers of the gated repo)
    weights = [m for code in c["canora"]["models"].values() for r, m in code["files"].items() if r.endswith((".pth", ".pt"))]
    weights += [m for v in c["piper"]["voices"].values() for r, m in v["files"].items() if r.endswith(".onnx")]
    weights += [c["parler"]["files"]["model.safetensors"]]
    assert weights and all("sha256" in m for m in weights)
    # excluded on purpose: non-commercial Hindi Piper voices and non-commercial-based Arabic dialect models
    names = V.names("piper")
    assert not {"hi_IN-pratham-medium", "hi_IN-priyamvada-medium"} & names
    raw = json.dumps(V.catalogue())
    assert "F5-TTS CC-BY-NC" in raw  # the reason is written down, not silently skipped


def test_models_section_documents_the_accent_table():
    md = (SKILL_DIR / "sections" / "models.md").read_text(encoding="utf-8")
    block = re.search(r"<!-- ACCENTS:begin -->\n(.*?)\n<!-- ACCENTS:end -->", md, re.S).group(1)
    assert block == V.table_md()  # regenerate with: python scripts/_voices.py
    for code in ASKED:
        assert f"`{code}`" in md, code
    assert "GPL-3.0" in md and "piper-tts" in md and "eSpeak NG" in md


def test_exit_codes_are_distinct():
    codes = [_engines.NOT_COVERED, _engines.NO_ENGINE, _engines.SCRIPT_MISMATCH, _engines.ENGINE_FAILED, 1, 2, 3, 4]
    assert len(set(codes)) == len(codes)
    assert (director.SCRIPT_MISMATCH, director.ENGINE_FAILED) == (_engines.SCRIPT_MISMATCH, _engines.ENGINE_FAILED)


# -- the accent picker and routing ------------------------------------------------------------------------
def test_accent_picker_lists_dialects_honestly():
    out = _tool("director_voices")(CTX, lang="ar")
    for code in ("`ar`", "`ar-SA`", "`ar-EG`", "`ar-LEV`", "`ar-MA`", "`ar-IQ`"):
        assert code in out
    assert "piper:ar_JO-clartts-medium" in out and out.count("- fallback") == 5
    full = _tool("director_voices")(CTX)
    assert "kokoro:bf_emma" in full and "piper:en_GB-alba-medium" in full and "canora:zofia" in full and "parler:Aditi" in full
    assert "share-alike: pick it yourself" in full  # the Bangladesh Piper voice is offered, never picked silently


@pytest.mark.parametrize("lang,text,voice,expect", [
    ("ro", "Bună ziua. Acesta este un test.", "", "ro_RO-mihai-medium.onnx"),
    ("uk-UA", "Добрий день.", "", "uk_UA-tetiana-high.onnx"),
    ("ar", "مرحبا بكم في مويليث.", "", "ar_JO-clartts-medium.onnx"),
    ("en-GB", "A northern voice, please.", "piper:en_GB-vctk-medium#12", "en_GB-vctk-medium.onnx"),
])
def test_piper_voices_speak_offline_as_their_own_program(voices_env, lang, text, voice, expect):
    ws = _ws()
    out = _tool("director_narrate")(CTX, out="audio/p.wav", text=text, lang=lang, voice=voice, credits="CREDITS.md")
    assert "OK" in out, out
    ev = [e for e in _events(voices_env) if e["event"] == "piper"]
    assert ev and ev[0]["model"] == expect and ev[0]["text"] == " ".join(text.split())
    if voice.endswith("#12"):
        assert ev[0]["speaker"] == 12
    with wave.open(str(ws / "audio" / "p.wav")) as w:
        assert w.getframerate() == 22050
    credits = (ws / "CREDITS.md").read_text(encoding="utf-8")
    assert "rhasspy/piper-voices" in credits and expect.replace(".onnx", "") in credits


def test_piper_speaker_out_of_range_is_refused(voices_env):
    with pytest.raises(ToolFailed, match="speakers #0 to #108"):
        _tool("director_narrate")(CTX, out="audio/x.wav", text="Hi", lang="en-GB", voice="piper:en_GB-vctk-medium#200")


def test_bangla_uses_indic_parler_when_set_up(voices_env):
    ws = _ws()
    out = _tool("director_narrate")(CTX, out="audio/bn.wav", text="আমার রিপোর্টটা শেষ করে দাও।", lang="bn-BD", speed=0.8)
    assert "OK" in out, out
    ev = [e for e in _events(voices_env) if e["event"] == "parler"]
    assert ev and "Aditi" in ev[0]["description"] and "slowly" in ev[0]["description"]
    assert ev[0]["text"] == "আমার রিপোর্টটা শেষ করে দাও।"
    with wave.open(str(ws / "audio" / "bn.wav")) as w:
        assert w.getframerate() == 44100


def test_a_voice_per_line_mixes_engines_in_one_shot(voices_env):
    ws = _ws()
    proj = ws / "Mixed"
    (proj / "script").mkdir(parents=True)
    sl = {"title": "Mixed", "aspect": "16:9", "fps": 24, "scenes": [{"scene_id": "S01", "shots": [{
        "shot_id": "S01-01", "duration_s": 5,
        "dialogue": [{"character": "host", "lang": "en-GB", "text": "Welcome.", "voice": "kokoro:bf_emma"},
                     {"character": "guest", "lang": "ro", "text": "Mulțumesc.", "voice": "piper:ro_RO-mihai-medium"}]}]}]}
    (proj / "script" / "shotlist.json").write_text(json.dumps(sl, ensure_ascii=False), encoding="utf-8")
    sb = {"characters": [{"id": "host", "voice": {"engine": "kokoro", "voice_id": "bm_george", "cloned": False}}]}
    (proj / "script" / "style_bible.json").write_text(json.dumps(sb), encoding="utf-8")
    ex = json.loads((SKILL_DIR / "templates" / "example_shotlist.json").read_text(encoding="utf-8"))
    line = next(sh for sc in ex["scenes"] for sh in sc["shots"] if sh.get("dialogue"))["dialogue"][0]
    line["voice"] = "kokoro:bm_george"  # a voice per dialogue line is part of the schema
    (proj / "script" / "example.json").write_text(json.dumps(ex, ensure_ascii=False), encoding="utf-8")
    assert _tool("director_validate_shotlist")(CTX, "Mixed/script/example.json").startswith("VALID")
    check = _tool("director_voice_options")(CTX, shotlist="Mixed/script/shotlist.json")
    assert "en-GB kokoro:bf_emma; ro-RO piper:ro_RO-mihai-medium" in check
    out = _tool("director_narrate")(CTX, shotlist="Mixed/script/shotlist.json")
    assert "OK" in out, out
    ev = _events(voices_env)
    assert any(e["event"] == "say" and e["voice"] == "bf_emma.pt" for e in ev)
    assert any(e["event"] == "piper" and e["model"] == "ro_RO-mihai-medium.onnx" for e in ev)
    with wave.open(str(proj / "audio" / "S01-01_vo.wav")) as w:
        assert w.getframerate() == 24000  # the 22.05 kHz line was resampled to the shot's rate
    # the style bible's character voice (object form) applies when the line names none
    sl["scenes"][0]["shots"][0]["dialogue"][0].pop("voice")
    (proj / "script" / "shotlist.json").write_text(json.dumps(sl, ensure_ascii=False), encoding="utf-8")
    plan = subprocess.run([sys.executable, str(SCRIPTS / "narrate.py"), "--models-dir", str(eng.models_root()), "--check",
                           "--shotlist", str(proj / "script" / "shotlist.json"), "--audio-dir", str(proj / "audio"),
                           "--style-bible", str(proj / "script" / "style_bible.json")],
                          capture_output=True, text=True, env={**os.environ}, timeout=60)
    assert "en-GB kokoro:bm_george" in plan.stdout, plan.stdout + plan.stderr


def test_kokoro_british_voice_on_an_american_line_keeps_its_accent(voices_env):
    _tool("director_narrate")(CTX, out="audio/a.wav", text="Schedule the tomato.", lang="en-US", voice="bf_emma")
    say = [e for e in _events(voices_env) if e["event"] == "say"]
    assert say[0]["lang_code"] == "b"  # British pronunciation rules follow the British voice


def test_accents_without_a_local_voice_are_never_faked(voices_env):
    out = _tool("director_narrate")(CTX, out="audio/eg.wav", text="إزيك؟ عامل إيه؟", lang="ar-EG")
    assert out.startswith("PARTLY DONE") and not (_ws() / "audio" / "eg.wav").exists()
    assert "```text\nإزيك؟ عامل إيه؟\n```" in out and "non-commercial at its base" in out
    # Polish is local with Canora, but not set up here: say how, and still never fake it
    out = _tool("director_narrate")(CTX, out="audio/pl.wav", text="Dzień dobry.", lang="pl")
    assert out.startswith("PARTLY DONE") and "director_models_download engine=canora" in out
    # an explicit MSA voice on an Egyptian line is the person's choice, so it is allowed
    out = _tool("director_narrate")(CTX, out="audio/eg2.wav", text="مرحبا", lang="ar-EG", voice="piper:ar_JO-clartts-medium")
    assert "OK" in out


def test_canora_runs_its_pinned_g2p_and_refuses_a_changed_one(monkeypatch, tmp_path):
    import narrate
    cat = V.catalogue()
    m = cat["engines"]["canora"]["models"]["pl"]
    root = tmp_path / m["id"]
    g2p = "class PolishG2P:\n    def __call__(self, text):\n        return 'dzjɛɲ dɔbrɨ ' * 2, None\n".encode("utf-8")
    m["files"]["g2p_pl.py"] = {"size": len(g2p), "sha256": hashlib.sha256(g2p).hexdigest()}
    for rel, meta in m["files"].items():
        if rel != "g2p_pl.py":
            _placeholder(root / rel, int(meta["size"]))
    (root / "g2p_pl.py").write_bytes(g2p)
    espeak = tmp_path / "espeak-ng"
    espeak.write_text("")
    monkeypatch.setattr(V, "catalogue", lambda: cat)
    monkeypatch.setenv("ESPEAK_NG_BIN", str(espeak))
    monkeypatch.setenv("FAKE_KOKORO_LOG", str(tmp_path / "k.log"))
    before = set(sys.modules)
    monkeypatch.syspath_prepend(str(FAKE_TORCH))
    monkeypatch.syspath_prepend(str(FAKES))
    try:
        out = narrate.Canora(tmp_path, "cpu", False).say("zofia", None, "Dzień dobry. To jest test.", 1.1)
        assert out and os.environ["ESPEAK_NG_BIN"] == str(espeak)
        ev = _events(tmp_path / "k.log")
        assert [e for e in ev if e["event"] == "phonemes"][0]["speed"] == 1.1
        (root / "g2p_pl.py").write_bytes(g2p.replace(b"dzj", b"XXX"))  # same size, different code
        with pytest.raises(SystemExit) as exc:
            narrate.Canora(tmp_path, "cpu", False).say("zofia", None, "Dzień dobry.", 1.0)
        assert exc.value.code == _engines.NO_ENGINE
    finally:
        for mod in set(sys.modules) - before:
            if mod.split(".")[0] in ("kokoro", "torch") or mod.startswith("canora_"):
                sys.modules.pop(mod, None)


# -- downloads: pinned, gated honestly, offline says where the switch is ------------------------------------
def test_voice_downloads_are_pinned_and_parler_is_handed_over(monkeypatch, tmp_path):
    monkeypatch.setattr(eng, "models_root", lambda: tmp_path)
    plan = eng.plan_download("piper", voices=["piper:ro_RO-mihai-medium"])
    rev = V.catalogue()["engines"]["piper"]["revision"]
    assert plan["repo"] == "rhasspy/piper-voices" and plan["revision"] == rev and len(plan["missing"]) == 2
    steps = eng.manual_steps("canora", voices=["zofia"])
    crev = V.catalogue()["engines"]["canora"]["models"]["pl"]["revision"]
    assert f"https://huggingface.co/empiriolabsai/canora-polish/resolve/{crev}/g2p_pl.py" in steps and "voices/zofia.pt" in steps
    assert "voices/jakub.pt" not in steps
    with pytest.raises(eng.EngineError, match="say which canora voices"):
        eng.plan_download("canora")
    with pytest.raises(eng.EngineError, match="no cloning"):
        eng.plan_download("piper", voices=["my_cloned_voice"])
    monkeypatch.setattr(local_llm, "offline", lambda: False)
    with pytest.raises(eng.EngineError, match="sign in") as exc:
        eng.download("parler")
    assert "hf download ai4bharat/indic-parler-tts" in str(exc.value) and "```powershell" in str(exc.value)


def test_offline_message_names_the_switch(monkeypatch, tmp_path):
    monkeypatch.setattr(eng, "models_root", lambda: tmp_path)
    monkeypatch.setattr(local_llm, "offline", lambda: True)
    monkeypatch.delenv("MEWLITH_OFFLINE", raising=False)
    monkeypatch.delenv("AUTOMOTO_OFFLINE", raising=False)
    with pytest.raises(eng.EngineError) as exc:
        eng.download("piper", voices=["ro_RO-mihai-medium"])
    msg = str(exc.value)
    assert "Settings > Offline AI > Offline only" in msg and "MEWLITH_OFFLINE=0" in msg and "```powershell" in msg
    monkeypatch.setenv("MEWLITH_OFFLINE", "1")
    with pytest.raises(eng.EngineError, match="MEWLITH_OFFLINE=1 in your .env"):
        eng.download("piper", voices=["ro_RO-mihai-medium"])


# -- captions: author's line breaks, script alignment, glossary, GPU fallback, exit codes -----------------------
def test_burned_captions_keep_the_authors_line_breaks():
    cues = bc.parse_cues("1\n00:00:01,000 --> 00:00:03,000\nRuns on your own PC,\nno cloud needed.\n\n"
                         "2\n00:00:03,100 --> 00:00:05,000\nOne line\n")
    assert cues[0][2] == "Runs on your own PC,\nno cloud needed."
    assert bc.layout_cue(cues[0][2], 32, False) == "Runs on your own PC,\nno cloud needed."
    assert bc.layout_cue(cues[0][2], 32, False, rewrap=True) == "Runs on your own PC, no cloud\nneeded."
    long = "This first line is far too long to keep as the author wrote it\nshort"
    assert bc.layout_cue(long, 32, False).count("\n") == 1 and "short" in bc.layout_cue(long, 32, False)


def test_script_alignment_spells_brand_words_and_keeps_hand_cues():
    heard = [{"start": 0.5 + i * 0.4, "end": 0.8 + i * 0.4, "word": w} for i, w in
             enumerate(["Meet", "Muleth,", "your", "own", "AI", "studio.", "It", "runs", "offline."])]
    script = "Meet Mewlith, / your own AI studio.\nIt runs offline."
    timed, unmatched = tr.align_to_script(heard, script.replace(" / ", " "), "en")
    assert [w["word"].strip() for w in timed][:2] == ["Meet", "Mewlith,"] and unmatched == ["Mewlith,"]
    cues = tr.hand_cues(timed, script)
    assert [c["text"] for c in cues] == ["Meet Mewlith,\nyour own AI studio.", "It runs offline."]
    assert cues[0]["start"] < cues[1]["start"] and cues[0]["end"] <= cues[1]["start"]


def test_glossary_fixes_near_misses_and_explicit_ones(tmp_path):
    g = tmp_path / "glossary.txt"
    g.write_text("# brand words\nMewlith\nAutoMoto\nVS Code\nemm lith => Mewlith\n", encoding="utf-8")
    terms, fixes = tr.read_glossary(g)
    assert terms[:3] == ["Mewlith", "AutoMoto", "VS Code"] and tr.glossary_prompt(terms).startswith("Glossary: Mewlith")
    words = [{"word": " Muleth,"}, {"word": " Automoto"}, {"word": " Mulberry"}, {"word": " emmlith"}, {"word": " Mellow"}]
    assert tr.apply_glossary(words, terms, fixes) == 3
    assert [w["word"] for w in words] == [" Mewlith,", " AutoMoto", " Mulberry", " Mewlith", " Mellow"]


def _run_transcribe(args: list[str], env: dict, models: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPTS / "transcribe.py"), *args, "--models-dir", str(models)],
                          capture_output=True, text=True, env=env, timeout=120)


@pytest.fixture
def whisper_models(tmp_path) -> Path:
    w = eng.pins()["whisper"]["sizes"]["tiny"]
    for rel, m in w["files"].items():
        _placeholder(tmp_path / "models" / w["id"] / rel, int(m["size"]))
    return tmp_path / "models"


def _tone_file(path: Path, seconds: float = 4.0) -> Path:
    import math
    import struct
    rate = 16000
    n = int(rate * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack(f"<{n}h", *(int(8000 * math.sin(2 * math.pi * 220 * i / rate)) for i in range(n))))
    return path


def test_captions_fall_back_to_the_cpu_and_use_the_glossary(tmp_path, whisper_models):
    media = _tone_file(tmp_path / "vo.wav")
    (tmp_path / "g.txt").write_text("Mewlith\n", encoding="utf-8")
    (tmp_path / "script.txt").write_text("Meet Mewlith, / your own studio.\nIt runs offline.\n", encoding="utf-8")
    log = tmp_path / "w.log"
    env = {**os.environ, "PYTHONPATH": str(FAKES), "FAKE_WHISPER_TEXT": "Meet Muleth, your own studio. It runs offline.",
           "FAKE_WHISPER_CUDA_FAIL": "1", "FAKE_WHISPER_LOG": str(log)}
    r = _run_transcribe([str(media), "--out-dir", str(tmp_path / "caps"), "--name", "ad", "--model", "tiny",
                         "--device", "cuda", "--glossary", str(tmp_path / "g.txt"),
                         "--align-script", str(tmp_path / "script.txt"), "--hand-cues"], env, whisper_models)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Running on the CPU instead" in r.stdout and "nvidia-cublas-cu12" in r.stdout
    calls = [json.loads(l) for l in log.read_text().splitlines()]
    assert [c["device"] for c in calls] == ["cuda", "cpu"] and calls[1]["compute_type"] == "int8"
    # User glossary plus the built-in product words (Mewlith, mewlith.com, AutoMoto, Mew).
    assert "Glossary: Mewlith" in calls[0]["initial_prompt"] and "Mewlith" in calls[0]["hotwords"]
    srt = (tmp_path / "caps" / "ad.srt").read_text(encoding="utf-8")
    assert "Meet Mewlith,\nyour own studio." in srt and "It runs offline." in srt
    rec = json.loads((tmp_path / "caps" / "ad.words.json").read_text(encoding="utf-8"))
    assert rec["device"] == "cpu" and rec["aligned_to_script"] and rec["glossary"]["fixed"] == 1


def test_transcribe_exit_codes_tell_mismatch_from_crash(tmp_path, whisper_models):
    media = _tone_file(tmp_path / "vo.wav")
    (tmp_path / "s.txt").write_text("Completely different words about something else entirely.", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(FAKES), "FAKE_WHISPER_TEXT": "hello there everyone"}
    base = [str(media), "--out-dir", str(tmp_path / "c"), "--name", "x", "--model", "tiny", "--device", "cpu"]
    r = _run_transcribe(base + ["--compare", str(tmp_path / "s.txt")], env, whisper_models)
    assert r.returncode == _engines.SCRIPT_MISMATCH and (tmp_path / "c" / "x.srt").is_file()
    r = _run_transcribe(base, {**env, "FAKE_WHISPER_CRASH": "1"}, whisper_models)
    assert r.returncode == _engines.ENGINE_FAILED and "not about the GPU" in r.stderr


def test_windows_cuda_dll_folders_are_added(monkeypatch, tmp_path):
    sp = tmp_path / "Lib" / "site-packages"
    for lib in ("cublas", "cudnn"):
        (sp / "nvidia" / lib / "bin").mkdir(parents=True)
    added: list[str] = []
    monkeypatch.setattr(tr.os, "name", "nt")
    monkeypatch.setattr(tr.os, "add_dll_directory", lambda d: added.append(d), raising=False)
    monkeypatch.setattr(tr.sys, "path", [str(sp)])
    monkeypatch.setenv("PATH", "C:\\Windows")
    found = tr.cuda_dll_dirs()
    assert [os.path.basename(os.path.dirname(f)) for f in found] == ["cublas", "cudnn"] and added == found
    assert os.environ["PATH"].startswith(found[0])


# -- picture and sound: frame-accurate fades, exact duck depth ---------------------------------------------
@needs_ffmpeg
def test_crossfades_are_frame_accurate(tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    for i in (1, 2, 3):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30", "-f", "lavfi",
                        "-i", f"sine=f={300 * i}:r=44100", "-t", "3", "-c:v", "libx264", "-c:a", "aac",
                        str(clips / f"S01-0{i}.mp4")], check=True)
    sl = {"title": "t", "aspect": "16:9", "fps": 24, "scenes": [{"scene_id": "S01", "shots": [
        {"shot_id": "S01-01", "duration_s": 2.37, "transition_out": {"type": "dissolve", "duration_s": 0.5}},
        {"shot_id": "S01-02", "duration_s": 1.71, "transition_out": {"type": "cut", "duration_s": 0}},
        {"shot_id": "S01-03", "duration_s": 2.04}]}]}
    (tmp_path / "sl.json").write_text(json.dumps(sl), encoding="utf-8")
    out = tmp_path / "rough.mp4"
    r = subprocess.run([sys.executable, str(SCRIPTS / "assemble.py"), str(tmp_path / "sl.json"), "--clips-dir", str(clips),
                        "--out", str(out)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    frames = int(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
                                 "stream=nb_read_frames", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
    assert frames == 57 + 41 + 49 - 12  # round(2.37*24) + round(1.71*24) + round(2.04*24) - one 12-frame dissolve
    tl = json.loads(Path(str(out) + ".timeline.json").read_text(encoding="utf-8"))
    assert [(t["start_frame"], t["end_frame"]) for t in tl] == [(0, 57), (45, 86), (86, 135)]
    assert tl[1]["start"] == round(45 / 24, 3)

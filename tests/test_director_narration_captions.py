"""Director mode phase 2: narration (Kokoro) and auto-captions (faster-whisper), local and pinned.

No model is ever downloaded here. The engines are replaced by stand-ins on ``PYTHONPATH``
(``tests/fixtures/director_fake_engines``) and the pinned model files are size-correct
placeholders, so these tests check everything Mewlith owns: the pins and licences, the
hardware-aware pick, the approval levels, offline behaviour, the download's checksum and host
rules, narration per shot, the honest fallback for languages Kokoro lacks (Bangla included),
captions sized for each writing system, the script check, the ducked mix at a platform loudness,
and the caption checks in QC, all on synthetic audio.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import shutil
import struct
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
CTX = ToolContext()
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed on this runner")
sys.path.insert(0, str(SCRIPTS))
import qc_check  # noqa: E402
import transcribe as tr  # noqa: E402


def _tool(name: str):
    return {t.name: t for t in STUDIO.tools}[name].fn


def _ws() -> Path:
    root = sandbox.default_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _tone(path: Path, seconds: float, freq: float = 440.0, rate: int = 48000, amp: float = 0.4,
          start: float = 0.0, length: float | None = None) -> Path:
    """Synthetic audio: a sine (optionally only between start and start+length), 16-bit mono."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(rate * seconds)
    lo, hi = int(rate * start), int(rate * (start + length)) if length else n
    frames = struct.pack(f"<{n}h", *(int(amp * 32767 * math.sin(2 * math.pi * freq * i / rate)) if lo <= i < hi else 0
                                      for i in range(n)))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(frames)
    return path


def _placeholder(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        fh.truncate(size)  # right size, no content: the stand-in engines never read it


@pytest.fixture(scope="session")
def fake_models(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("director_models")
    p = eng.pins()
    k = p["kokoro"]
    for rel, m in k["files"].items():
        _placeholder(root / k["id"] / rel, int(m["size"]))
    for v in ("af_heart", "bf_emma", "ef_dora", "hf_alpha"):
        _placeholder(root / k["id"] / "voices" / f"{v}.pt", int(k["voices"][v]["size"]))
    w = p["whisper"]["sizes"]["tiny"]
    for rel, m in w["files"].items():
        _placeholder(root / w["id"] / rel, int(m["size"]))
    return root


@pytest.fixture
def engines(monkeypatch, fake_models, tmp_path):
    """Stand-in engines on PYTHONPATH, the placeholder models, a CPU-only 8 GB computer."""
    monkeypatch.delenv("MEWLITH_DIRECTOR_PYTHON", raising=False)
    monkeypatch.setenv("PYTHONPATH", str(FAKES) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    log = tmp_path / "kokoro.log"
    monkeypatch.setenv("FAKE_KOKORO_LOG", str(log))
    monkeypatch.setattr(eng, "models_root", lambda: fake_models)
    monkeypatch.setattr(eng, "_hw", lambda: {"ram_gb": 3.5, "physical_cores": 2, "gpu": None})
    return log


def _events(log: Path) -> list[dict]:
    return [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


# -- pins and licences ------------------------------------------------------------------------------
def test_every_engine_file_is_pinned_to_a_revision_and_sha256_and_commercially_licensed():
    p = eng.pins()
    k = p["kokoro"]
    assert k["repo"] == "hexgrad/Kokoro-82M" and re.fullmatch(r"[0-9a-f]{40}", k["revision"])
    assert k["licence"] == "Apache-2.0" and "SIWIS" in k["credit"] and "Koniwa" in k["credit"]
    # the model card itself publishes this hash for kokoro-v1_0.pth
    assert k["files"]["kokoro-v1_0.pth"]["sha256"] == "496dba118d1a58f5f3db2efc88dbdc216e0483fc89fe6e47ee1f2c53f18ad1e4"
    every = list(k["files"].values()) + list(k["voices"].values())
    for size in eng.SIZES:
        w = p["whisper"]["sizes"][size]
        assert w["repo"] == f"Systran/faster-whisper-{size}" and w["licence"] == "MIT" and re.fullmatch(r"[0-9a-f]{40}", w["revision"])
        assert "model.bin" in w["files"] and "config.json" in w["files"]
        every += list(w["files"].values())
    assert all(re.fullmatch(r"[0-9a-f]{64}", m["sha256"]) and int(m["size"]) > 0 for m in every)
    for code, entry in k["languages"].items():  # each language's default voice exists and matches its language code
        assert entry["voice"] in k["voices"] and entry["voice"][0] == entry["code"], code
    allowed = ("Apache-2.0", "MIT", "BSD", "GPL-3.0")
    assert all(any(a in x["licence"] for a in allowed) for x in p["packages"])
    assert not any(re.search(r"\bNC\b|non-commercial", x["licence"], re.I) for x in p["packages"])


def test_models_section_lists_the_engines_with_licences_and_the_gpl_note():
    models = (SKILL_DIR / "sections" / "models.md").read_text(encoding="utf-8")
    assert "Systran/faster-whisper" in models and "f3ff3571" in models
    assert re.search(r"eSpeak NG.*GPL-3\.0", models) and "phonemizer-fork" in models


# -- hardware-aware defaults -------------------------------------------------------------------------
@pytest.mark.parametrize("hw,size,device", [
    ({"ram_gb": 3.5, "physical_cores": 2, "gpu": None}, "tiny", "cpu"),
    ({"ram_gb": 8, "physical_cores": 4, "gpu": None}, "base", "cpu"),
    ({"ram_gb": 32, "physical_cores": 12, "gpu": None}, "small", "cpu"),
    ({"ram_gb": 16, "physical_cores": 8, "gpu": {"kind": "apple", "vram_gb": None}}, "small", "cpu"),
    ({"ram_gb": 16, "physical_cores": 6, "gpu": {"kind": "nvidia", "vram_gb": 4}}, "small", "cuda"),
    ({"ram_gb": 32, "physical_cores": 8, "gpu": {"kind": "nvidia", "vram_gb": 8}}, "medium", "cuda"),
    ({"ram_gb": 64, "physical_cores": 16, "gpu": {"kind": "nvidia", "vram_gb": 24}}, "large-v3", "cuda"),
])
def test_cpu_only_computers_get_small_whisper_models(hw, size, device):
    r = eng.recommend(hw)["whisper"]
    assert (r["size"], r["device"]) == (size, device)
    if device == "cpu":
        assert r["compute_type"] == "int8" and size in ("tiny", "base", "small")


# -- tool levels: reads are free, writes and the download ask, offline hides only the download --------
def test_levels_and_offline():
    levels = {t.name: t.level for t in STUDIO.tools}
    assert levels["director_engines"] == levels["director_voice_options"] == "safe"
    assert levels["director_narrate"] == levels["director_transcribe"] == levels["director_models_download"] == "risky"
    assert STUDIO.online_only == ("director_models_download",)


def test_download_is_refused_offline_with_manual_steps(monkeypatch):
    monkeypatch.setattr(local_llm, "offline", lambda: True)
    with pytest.raises(ToolFailed, match="Offline mode is on"):
        _tool("director_models_download")(CTX, "whisper", "tiny")
    steps = eng.manual_steps("whisper", "tiny")
    rev = eng.pins()["whisper"]["sizes"]["tiny"]["revision"]
    assert f"https://huggingface.co/Systran/faster-whisper-tiny/resolve/{rev}/model.bin" in steps
    assert "```bash" in steps and "```powershell" in steps and "```text" in steps
    assert eng.pins()["whisper"]["sizes"]["tiny"]["files"]["model.bin"]["sha256"] in steps


def test_download_keeps_only_files_that_match_the_pin(monkeypatch, tmp_path):
    good, bad = b"pinned bytes", b"tampered!!!!"
    files = {"config.json": {"size": len(good), "sha256": hashlib.sha256(good).hexdigest()}}
    rev = "a" * 40
    p = eng.pins()
    p["whisper"]["sizes"]["tiny"] = {**p["whisper"]["sizes"]["tiny"], "repo": "Systran/faster-whisper-tiny", "revision": rev, "files": files}
    monkeypatch.setattr(eng, "pins", lambda: p)
    monkeypatch.setattr(eng, "models_root", lambda: tmp_path)
    monkeypatch.setattr(local_llm, "offline", lambda: False)
    seen: list[str] = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    payload = {"body": bad}

    def fake_open(req, timeout=60):
        seen.append(req.full_url)
        return Resp(payload["body"])

    monkeypatch.setattr(eng.urllib.request, "urlopen", fake_open)

    def wait():
        for t in list(eng.threading.enumerate()):
            if t.name.startswith("director-pull-"):
                t.join(10)

    eng._JOBS.clear()
    eng.download("whisper", "tiny"); wait()
    job = {j["job"]: j for j in eng.jobs()}["whisper:tiny"]
    assert job["state"] == "error" and "SHA-256" in job["error"]
    assert not (tmp_path / "faster-whisper-tiny" / "config.json").exists()
    assert not list(tmp_path.rglob("*.part"))
    payload["body"] = good
    eng.download("whisper", "tiny"); wait()
    assert {j["job"]: j for j in eng.jobs()}["whisper:tiny"]["state"] == "done"
    assert (tmp_path / "faster-whisper-tiny" / "config.json").read_bytes() == good
    assert seen and all(u == f"https://huggingface.co/Systran/faster-whisper-tiny/resolve/{rev}/config.json" for u in seen)
    with pytest.raises(eng.EngineError):
        eng._check_url("https://evil.example/Systran/faster-whisper-tiny/resolve/" + rev + "/config.json", "Systran/faster-whisper-tiny", rev)
    with pytest.raises(eng.EngineError):
        eng._url("Systran/faster-whisper-tiny", rev, "../../etc/passwd")
    with pytest.raises(eng.EngineError, match="no cloning"):
        eng.plan_download("kokoro", voices=["my_own_voice"])
    eng._JOBS.clear()


# -- engine report: copyable steps -------------------------------------------------------------------
def test_engines_report_has_the_pick_and_copyable_setup(engines):
    out = _tool("director_engines")(CTX)
    assert "Whisper **tiny** on cpu" in out
    assert "Kokoro-82M weights: downloaded" in out
    for fence in ("```bat", "```bash"):
        assert fence in out
    assert "kokoro>=0.9.4" in out and "faster-whisper>=1.1" in out and "#sha256=1932429db7" in out
    st = json.loads(_tool("director_status")(CTX))
    assert st["narration_captions"]["kokoro_weights"] is True and st["narration_captions"]["whisper_pick"] == "tiny"


# -- narration ------------------------------------------------------------------------------------
def test_narrate_text_offline_with_the_pinned_files(engines):
    ws = _ws()
    out = _tool("director_narrate")(CTX, out="audio/narration.wav", text="Hello from Mewlith.\nSecond line.", lang="en-GB")
    assert "OK" in out and "director_mix_audio" in out
    with wave.open(str(ws / "audio" / "narration.wav")) as w:
        assert w.getframerate() == 24000 and w.getnframes() > 24000 * 0.5
    ev = _events(engines)
    say = [e for e in ev if e["event"] == "say"]
    assert say and say[0]["lang_code"] == "b" and say[0]["voice"] == "bf_emma.pt"
    # Product words are rewritten for the voice (Misaki markup); captions keep the spelling.
    assert say[0]["text"] == "Hello from [Mewlith](/ˈmjuːlɪθ/).\nSecond line."
    assert all(e["offline"] == "1" for e in ev)


def test_narrate_shotlist_voices_covered_shots_and_hands_bangla_back_honestly(engines):
    ws = _ws()
    proj = ws / "Promo"
    (proj / "script").mkdir(parents=True)
    shutil.copy(SKILL_DIR / "templates" / "example_shotlist.json", proj / "script" / "shotlist.json")
    out = _tool("director_narrate")(CTX, shotlist="Promo/script/shotlist.json", credits="Promo/CREDITS.md")
    assert out.startswith("PARTLY DONE")
    assert (proj / "audio" / "S01-01_vo.wav").is_file() and (proj / "audio" / "S02-01_vo.wav").is_file()
    assert not (proj / "audio" / "S01-02_vo.wav").exists()  # Bangla: never faked
    assert "```text\n\nআমার রিপোর্টটা শেষ করে দাও।\n\n```" in out or "```text\nআমার রিপোর্টটা শেষ করে দাও।\n```" in out
    for name in ("Record it yourself", "Microsoft Azure AI Speech", "Google Cloud Text-to-Speech"):
        assert name in out
    assert "Kokoro demo on Hugging Face Spaces" not in out  # English-only demo is not offered for Bangla
    credits = (proj / "CREDITS.md").read_text(encoding="utf-8")
    assert "Kokoro-82M" in credits and "Apache-2.0" in credits and "af_heart" in credits


def test_voice_options_reads_only(engines):
    ws = _ws()
    before = sorted(p.name for p in ws.rglob("*"))
    bn = _tool("director_voice_options")(CTX, lang="bn", text="আমার রিপোর্টটা শেষ করে দাও।")
    assert "another route" in bn and "```text" in bn and ("Bengali" in bn or "bn" in bn)
    en = _tool("director_voice_options")(CTX, lang="en", text="-Dash first is fine.")
    assert en.startswith("All of this can be voiced locally")
    assert sorted(p.name for p in ws.rglob("*")) == before
    assert not _events(engines)  # --check never loads the engine


@pytest.mark.parametrize("voice", ["/home/me/my_voice.wav", "C:\\voices\\clone.wav", "clone:someone"])
def test_narration_never_clones(engines, voice):
    with pytest.raises(ToolFailed, match="no voice cloning"):
        _tool("director_narrate")(CTX, out="a.wav", text="Hi", lang="en", voice=voice)


def test_unknown_or_wrong_language_voice_is_refused(engines):
    with pytest.raises(ToolFailed, match="stock voice"):
        _tool("director_narrate")(CTX, out="a.wav", text="Hi", lang="en", voice="zz_nobody")
    with pytest.raises(ToolFailed, match="another language"):
        _tool("director_narrate")(CTX, out="a.wav", text="Hola", lang="es", voice="af_heart")


def test_missing_engine_or_models_say_how_to_fix(engines, monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHONPATH", "")
    out = _tool("director_narrate")(CTX, out="a.wav", text="Hi", lang="en")
    assert out.startswith("NOT READY") and "```bash" in out and not (_ws() / "a.wav").exists()
    monkeypatch.setenv("PYTHONPATH", str(FAKES))
    monkeypatch.setattr(eng, "models_root", lambda: tmp_path / "empty")
    out = _tool("director_transcribe")(CTX, str(_tone(_ws() / "s.wav", 1.0)))
    assert out.startswith("NOT READY") and "director_models_download" in out


# -- captions -----------------------------------------------------------------------------------
def test_transcribe_writes_srt_vtt_and_checks_the_script(engines, monkeypatch):
    ws = _ws()
    _tone(ws / "audio" / "vo.wav", 8.0)
    text = "Deadlines do not wait. Mewlith finishes the report while you sleep, in any language you need today."
    monkeypatch.setenv("FAKE_WHISPER_TEXT", text)
    (ws / "script.txt").write_text(text, encoding="utf-8")
    out = _tool("director_transcribe")(CTX, "audio/vo.wav", name="Promo", compare="script.txt")
    assert "PASS speech vs script" in out and "Picked Whisper tiny" in out
    srt = (ws / "captions" / "Promo.srt").read_text(encoding="utf-8")
    vtt = (ws / "captions" / "Promo.vtt").read_text(encoding="utf-8")
    assert vtt.startswith("WEBVTT") and "-->" in srt
    cues = qc_check.parse_cue_times(srt)
    assert len(cues) >= 2 and all(c[1] > c[0] for c in cues)
    assert all(cues[i][1] <= cues[i + 1][0] for i in range(len(cues) - 1))
    assert all(max(len(l) for l in c[2].split("\n")) <= 32 and c[2].count("\n") <= 1 for c in cues)
    assert qc_check.caption_checks(cues, 8.0)[0] in ("PASS", "WARN")
    words = json.loads((ws / "captions" / "Promo.words.json").read_text(encoding="utf-8"))
    assert words["model"] == "tiny" and words["device"] == "cpu" and words["script_check"]["level"] == "PASS"
    (ws / "wrong.txt").write_text("A completely different script about gardening and tomatoes.", encoding="utf-8")
    out = _tool("director_transcribe")(CTX, "audio/vo.wav", name="Promo2", compare="wrong.txt")
    assert "does not match the script" in out


def test_caption_cues_follow_the_writing_system():
    bn = [{"start": i * 0.4, "end": i * 0.4 + 0.35, "word": w} for i, w in enumerate(("আমার রিপোর্টটা শেষ করে দাও। " * 4).split())]
    cues = tr.cues_from_words(bn, "bn")
    assert all(max(len(l) for l in c["text"].split("\n")) <= 28 for c in cues)
    zh_chars = list("今天我们一起完成这个报告然后发布到网上让大家都能看到真的很好")
    zh = [{"start": i * 0.2, "end": i * 0.2 + 0.18, "word": ch} for i, ch in enumerate(zh_chars)]
    cues = tr.cues_from_words(zh, "zh")
    assert all(" " not in c["text"] for c in cues) and all(len(l) <= 16 for c in cues for l in c["text"].split("\n"))
    assert tr.ts(3661.5) == "01:01:01,500" and tr.ts(0.25, ".") == "00:00:00.250"
    assert tr.compare("hello world", "Hello, world!")["level"] == "PASS"
    assert tr.compare("你好世界", "你好，世界")["match"] == 1.0


def test_qc_caption_checks_find_real_problems():
    assert qc_check.caption_checks([(0, 2, "ok"), (1.5, 3, "overlap")], 5)[0] == "FAIL"
    assert qc_check.caption_checks([(0, 2, "ok"), (4, 9, "late")], 5)[0] == "FAIL"
    lvl, detail = qc_check.caption_checks([(0, 0.5, "This is far too much text to read in half a second")], 5)
    assert lvl == "WARN" and "characters/s" in detail and "0.7" in detail
    assert qc_check.caption_checks([(0, 2, "Fine."), (2.1, 4, "Also fine.")], 5)[0] == "PASS"


# -- mix: narration under music, ducked, at the platform loudness --------------------------------
def _rms_db(path: Path, t0: float, t1: float) -> float:
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t0), "-t", str(t1 - t0), "-i", str(path), "-ac", "1",
                        "-f", "s16le", "-acodec", "pcm_s16le", "-"], capture_output=True, check=True)
    n = len(r.stdout) // 2
    vals = struct.unpack(f"<{n}h", r.stdout[: n * 2])
    rms = math.sqrt(sum(v * v for v in vals) / max(1, n)) / 32768
    return 20 * math.log10(max(rms, 1e-9))


@needs_ffmpeg
def test_narration_mix_ducks_music_and_hits_the_platform_loudness():
    ws = _ws()
    _tone(ws / "audio" / "narration.wav", 6.0, freq=300, start=2.0, length=2.5)  # speech 2.5-5.0 s after the 0.5 s offset
    _tone(ws / "audio" / "music" / "M1.wav", 8.0, freq=110, amp=0.5)
    out = _tool("director_mix_audio")(CTX, out="audio/mix.wav", narration="audio/narration.wav", narration_at=0.5,
                                      music="audio/music/M1.wav", stems="audio/stems", platform="tiktok")
    assert "ducked=12 dB" in out and "tiktok loudness" in out
    assert not (ws / "audio" / "mix.premix.wav").exists()
    stem = ws / "audio" / "stems" / "music_ducked.wav"
    depth = _rms_db(stem, 1.6, 2.3) - _rms_db(stem, 3.2, 4.8)  # clear window after the 1.5 s fade-in
    assert 11.0 <= depth <= 13.0  # exactly the asked-for 12 dB under speech, whatever the voice level
    rec = json.loads((ws / "audio" / "mix.wav.ducking.json").read_text(encoding="utf-8"))
    assert rec["depth_db"] == 12 and rec["speech_spans"] and abs(rec["speech_spans"][0][0] - 2.5) < 0.1
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(ws / "audio" / "mix.wav"), "-af",
                        "loudnorm=I=-14:TP=-1:print_format=json", "-f", "null", "-"], capture_output=True, text=True)
    m = json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S).group(0))
    assert abs(float(m["input_i"]) + 14) <= 1.0


@needs_ffmpeg
def test_captions_feed_qc(engines, monkeypatch):
    ws = _ws()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x240:d=6", "-f", "lavfi",
                    "-i", "sine=f=300:d=6", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(ws / "v.mp4")], check=True)
    monkeypatch.setenv("FAKE_WHISPER_TEXT", "One short line. Then another one.")
    monkeypatch.setenv("FAKE_WHISPER_DURATION", "6")
    _tool("director_transcribe")(CTX, "v.mp4", name="v")
    out = _tool("director_qc")(CTX, "v.mp4", contact_sheet=False, captions="captions/v.srt", platform="youtube")
    assert re.search(r"(PASS|WARN)\s+captions", out)
    with pytest.raises(ToolFailed, match="srt or .vtt"):
        _tool("director_qc")(CTX, "v.mp4", captions="v.mp4")

"""Director mode phase 1: the bundled ``mewlith-director`` skill and its CPU-only studio tools.

Checks packaging, the skill index and sections, tool levels (reads free, writes ask, consent
register always asks), local-only / hosted / offline filtering, planner routing, path safety, the
graceful message when ffmpeg is missing, the consent gate, and - when ffmpeg is installed - a real
assemble -> colour -> mix -> loudness -> captions -> mark -> QC run on synthetic media.
The skill's own self-test runs with ``MEWLITH_DIRECTOR_SELFTEST=1`` (it needs Bangla and
Arabic fonts).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from mewlith import apps, director, hosted, planner, policy, sandbox, skills as skills_mod, tools as tools_mod
from mewlith import studio_registry as registry
from mewlith.director_studio_tools import STUDIO
from mewlith.tools import ToolContext, ToolFailed

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "mewlith" / "skills_bundled" / director.SKILL
CTX = ToolContext()
READS = {"director_status", "director_validate_shotlist", "director_consent_check", "director_consent_verify",
         "director_presets", "director_tts_voices", "director_prompt_pack", "director_engines", "director_voice_options",
         "director_voices", "director_visuals", "director_visuals_cancel", "director_pronunciations"}
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed on this runner")
BANNED_NAME = "Chat" + "GPT"


def _tool(name: str):
    return {t.name: t for t in STUDIO.tools}[name].fn


def _ws() -> Path:
    root = sandbox.default_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _wav(path: Path, freq_seed: int = 1, seconds: float = 1.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(16000 * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(bytes((i * freq_seed) % 256 for i in range(n * 2)))
    return path


# -- skill: bundled, packaged, index fits, sections load ----------------------------------
def test_skill_is_bundled_with_sections_and_fits_the_planner_budget():
    s = skills_mod.discover()[director.SKILL]
    assert s.bundled and s.meta.get("category") == "media"
    listed = set(re.findall(r"^- `([a-z0-9-]+)` - ", s.body(), re.M))
    assert listed == set(s.sections())
    assert {"stages", "safety", "prompts", "colour", "audio", "qc", "models", "hardware"} <= listed
    assert len(s.body()) < 3200  # planner.prompt_block injects at most 3500 characters
    text = tools_mod.load_skill(ToolContext(skills={director.SKILL: s}), director.SKILL, section="safety")
    assert "recorded consent" in text and "REFUSED is final" in text


def test_every_skill_file_ships_in_the_wheel():
    from tests.test_package_contents import _covered, _patterns

    pats = _patterns()
    files = [p.relative_to(ROOT / "mewlith").as_posix() for p in SKILL_DIR.rglob("*")
             if p.is_file() and "__pycache__" not in p.parts]
    assert any(f.endswith("scripts/assemble.py") for f in files)
    assert all(_covered(f, pats) for f in files), [f for f in files if not _covered(f, pats)]


def test_skill_text_is_generic_and_keeps_the_product_rules():
    blob = "\n".join(p.read_text(encoding="utf-8") for p in SKILL_DIR.rglob("*") if p.suffix in (".md", ".py", ".json", ".sh"))
    assert BANNED_NAME not in blob
    for word in ("D:\\Claude", "mcp__remote-devices__", "SendUserFile", "Claude desktop"):
        assert word not in blob, word
    models = (SKILL_DIR / "sections" / "models.md").read_text(encoding="utf-8")
    for excluded in ("XTTS-v2", "F5-TTS", "MusicGen", "HunyuanVideo"):
        assert re.search(rf"{re.escape(excluded)}.*\*\*EXCLUDE\*\*", models), excluded


def test_a_user_override_changes_the_text_but_never_the_code_that_runs(tmp_path):
    mine = tmp_path / director.SKILL
    (mine / "scripts").mkdir(parents=True)
    (mine / "SKILL.md").write_text("---\nname: mewlith-director\ndescription: mine\n---\nMy own steps.\n", encoding="utf-8")
    (mine / "scripts" / "validate_shotlist.py").write_text("raise SystemExit('override ran')\n", encoding="utf-8")
    found = skills_mod.discover(user_dir=tmp_path)[director.SKILL]
    assert not found.bundled and found.body() == "My own steps."
    assert "stages" in found.sections()  # bundled sections stay available
    assert director.SCRIPTS == skills_mod.BUNDLED / director.SKILL / "scripts"
    with pytest.raises(director.DirectorError, match="unknown"):
        director.run("../../tools.py", [])


# -- registry: levels, local-only, hosted, offline, planner ------------------------------
def test_reads_are_free_writes_ask_and_consent_register_always_asks(monkeypatch):
    tools = tools_mod.build()
    names = {t.name for t in STUDIO.tools}
    assert names <= set(tools)
    for name in names:
        assert tools[name].level == ("safe" if name in READS else "risky"), name
        assert tools[name].group == "studio:director"
        assert planner.human_step(name, {}) != "Working"
    assert "director_consent_register" in policy.ALWAYS_ASK
    monkeypatch.setattr(policy, "mode", lambda: "auto")
    monkeypatch.setattr(policy, "_csv", lambda n: names if n == "MEWLITH_AUTO_APPROVE" else set())
    assert policy.decide("director_consent_register", "risky", {}).action != policy.ALLOW


def test_local_only_never_hosted_and_still_there_offline(monkeypatch):
    names = {t.name for t in STUDIO.tools}
    assert not names & set(tools_mod.build(local_apps=False))
    assert not names & set(hosted.hosted_tools())
    assert names <= registry.hosted_blocked()
    monkeypatch.setenv("MEWLITH_OFFLINE", "1")
    registry.reset()
    offline = set(tools_mod.build())
    # only the pinned model download uses the network; everything else (narration and captions too) stays offline
    assert names - {"director_models_download"} <= offline and "director_models_download" not in offline
    registry.reset()


@pytest.mark.parametrize("goal", [
    "make a 30 second promo video for my bakery",
    "write a shot list and storyboard for a product film",
    "colour grade these clips with a teal orange look",
    "clone my voice for the narration",
])
def test_director_requests_pick_the_studio_and_skill(goal):
    assert "director" in planner.classify(goal)
    plan = planner.plan(goal, tools_mod.build(), skills=skills_mod.discover())
    assert "director_status" in plan.tools and director.SKILL in plan.skills


@pytest.mark.parametrize("goal,files", [
    ("trim the first 5 seconds", ["clip.mp4"]),
    ("convert this to mp3", ["talk.wav"]),
    ("make a promo GIF in my brand colours", []),
])
def test_plain_media_and_visual_requests_stay_where_they_were(goal, files):
    assert "director" not in planner.classify(goal, files)


# -- path safety and graceful failures ----------------------------------------------------
@pytest.mark.parametrize("raw", ["http://example.com/a.mp4", "file:///etc/passwd", "concat:a.mp4|b.mp4",
                                 "pipe:0", "-i", "../../outside.mp4", "~/.ssh/id_rsa"])
def test_urls_options_and_outside_paths_are_refused(raw):
    with pytest.raises(director.DirectorError):
        director.path(raw)


def test_outputs_never_overwrite_inputs():
    ws = _ws()
    src = _wav(ws / "a.wav")
    with pytest.raises(director.DirectorError, match="overwrite"):
        director._output("a.wav", src)


def test_missing_ffmpeg_gives_install_steps_and_reads_still_work(monkeypatch):
    monkeypatch.setattr(apps, "detect", lambda refresh=False: {"ffmpeg": None, "ffprobe": None})
    ws = _ws()
    (ws / "v.mp4").write_bytes(b"\x00")
    for fn, args in ((_tool("director_assemble"), ("s.json", ".", "o.mp4")),
                     (_tool("director_loudnorm"), ("v.mp4", "o.mp4")),
                     (_tool("director_qc"), ("v.mp4",))):
        with pytest.raises(ToolFailed, match="winget install Gyan.FFmpeg"):
            fn(CTX, *args)
    st = json.loads(_tool("director_status")(CTX))
    assert st["ready"]["assemble"] is False and st["ready"]["validate_shotlist"] is True
    assert "brew install ffmpeg" in st["help"]
    shutil.copy(SKILL_DIR / "templates" / "example_shotlist.json", ws / "shotlist.json")
    assert _tool("director_validate_shotlist")(CTX, "shotlist.json").startswith("VALID")


def test_missing_numpy_is_explained(monkeypatch):
    monkeypatch.setattr(director, "has_numpy", lambda: False)
    with pytest.raises(ToolFailed, match="numpy"):
        _tool("director_make_luts")(CTX, "luts")


# -- shot list, project, consent (no ffmpeg needed) ---------------------------------------
def test_validate_reports_every_error():
    ws = _ws()
    data = json.loads((SKILL_DIR / "templates" / "example_shotlist.json").read_text(encoding="utf-8"))
    shutil.copy(SKILL_DIR / "templates" / "example_style_bible.json", ws / "bible.json")
    bad_enum = json.loads(json.dumps(data))
    bad_enum["scenes"][0]["shots"][0]["camera"]["movement"] = "teleport"
    bad_meaning = json.loads(json.dumps(data))
    bad_meaning["scenes"][0]["shots"][0]["characters"] = ["ghost"]
    bad_meaning["scenes"][0]["shots"][0]["sfx"][0]["at_s"] = 99
    (ws / "bad_enum.json").write_text(json.dumps(bad_enum), encoding="utf-8")
    (ws / "bad_meaning.json").write_text(json.dumps(bad_meaning), encoding="utf-8")
    out = _tool("director_validate_shotlist")(CTX, "bad_enum.json", "bible.json")
    assert out.startswith("INVALID") and "teleport" in out
    out = _tool("director_validate_shotlist")(CTX, "bad_meaning.json", "bible.json")
    assert out.startswith("INVALID") and "ghost" in out and "2 problem" in out


def test_init_project_makes_folders_and_starter_files():
    out = _tool("director_init_project")(CTX, "Promo_1", "videos")
    proj = _ws() / "videos" / "Promo_1"
    for sub in ("script", "consent", "gen/video", "audio/music", "luts", "edit", "captions", "exports"):
        assert (proj / sub).is_dir(), sub
    assert (proj / "PROJECT_LOG.md").is_file() and (proj / "CREDITS.md").is_file()
    assert (proj / "script" / "shotlist.example.json").is_file() and "Starter files" in out
    with pytest.raises(ToolFailed):
        _tool("director_init_project")(CTX, "../escape")


def test_consent_gate_register_check_log_and_refusals():
    ws = _ws()
    proj = ws / "P"
    proj.mkdir()
    check, register = _tool("director_consent_check"), _tool("director_consent_register")
    stmt, ref, other = _wav(ws / "in/statement.wav", 3), _wav(ws / "in/ref.wav", 5), _wav(ws / "in/other.wav", 7)

    out = check(CTX, "P", "Yasin", "in/ref.wav")
    assert "REFUSED" in out
    assert not (proj / "consent").exists()  # a check never writes

    with pytest.raises(ToolFailed, match="relationship"):
        register(CTX, "P", "Someone Famous", "public-figure", "in/statement.wav", "in/ref.wav", "ads")
    out = register(CTX, "P", "Yasin", "self", "in/statement.wav", "in/statement.wav", "promo narration")
    assert "REFUSED" in out  # statement and reference must be separate recordings
    out = register(CTX, "P", "Yasin", "self", str(stmt), str(ref), "promo narration", "2099-01-01")
    assert "REGISTERED" in out
    copy = next((proj / "consent").glob("*/reference_voice.wav"))
    assert "ALLOWED" in check(CTX, "P", "Yasin", sandbox.rel(copy))
    assert "REFUSED" in check(CTX, "P", "Yasin", sandbox.rel(other))
    assert "REFUSED" in check(CTX, "P", "Someone Else", sandbox.rel(copy))

    clip = _wav(ws / "P/audio/clone.wav", 9)
    log = _tool("director_consent_log_output")
    assert "REFUSED" in log(CTX, "P", "Yasin", sandbox.rel(clip), "chatterbox", False)
    assert "LOGGED" in log(CTX, "P", "Yasin", sandbox.rel(clip), "chatterbox", True)
    assert "CHAIN OK" in _tool("director_consent_verify")(CTX, "P")

    path = proj / "consent" / "CONSENT_LOG.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace("promo narration", "anything at all")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert "CHAIN BROKEN" in _tool("director_consent_verify")(CTX, "P")
    assert "REFUSED" in check(CTX, "P", "Yasin", sandbox.rel(copy))  # a tampered log refuses everything


# -- real run on synthetic media -----------------------------------------------------------
def _ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def _probe(path: Path) -> dict:
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    return json.loads(out)


@needs_ffmpeg
def test_full_finishing_chain_on_synthetic_media():
    ws = _ws()
    shutil.copy(SKILL_DIR / "templates" / "example_shotlist.json", ws / "shotlist.json")
    clips, audio = ws / "clips", ws / "audio"
    (audio / "music").mkdir(parents=True)
    clips.mkdir()
    _ff("-f", "lavfi", "-i", "testsrc2=s=720x1280:r=24:d=5", "-f", "lavfi", "-i", "sine=f=440:d=5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clips / "S01-01.mp4"))
    _ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=5,hue=h=60", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(clips / "S01-02.mp4"))
    _ff("-f", "lavfi", "-i", "gradients=s=1024x1024:d=1", "-frames:v", "1", str(clips / "S02-01.png"))
    for shot, freq, dur in (("S01-01", 220, 4), ("S01-02", 330, 5), ("S02-01", 440, 4)):
        _ff("-f", "lavfi", "-i", f"sine=f={freq}:d={dur}", "-af", "volume=0.4", str(audio / f"{shot}_vo.wav"))
    _ff("-f", "lavfi", "-i", "anoisesrc=d=0.6:c=pink:a=0.5", str(audio / "S01-01_sfx1.wav"))
    _ff("-f", "lavfi", "-i", "anoisesrc=d=0.6:c=white:a=0.3", str(audio / "S01-02_sfx1.wav"))
    _ff("-f", "lavfi", "-i", "sine=f=110:d=6", "-af", "volume=0.5", str(audio / "music" / "M1.wav"))

    out = _tool("director_assemble")(CTX, "shotlist.json", "clips", "edit/rough.mp4")
    assert "edit/rough.mp4.timeline.json" in out
    info = _probe(ws / "edit" / "rough.mp4")
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1080, 1920) and abs(float(info["format"]["duration"]) - 14.5) < 0.3

    if director.has_numpy():
        assert "teal-orange" in _tool("director_make_luts")(CTX, "luts") or (ws / "luts" / "teal-orange.cube").is_file()
        assert (ws / "luts" / "mewlith-brand.cube").is_file()
        _tool("director_colour_match")(CTX, "clips/S01-01.mp4", ["clips/S01-02.mp4"], "match", True)
        report = json.loads((ws / "match" / "report.json").read_text(encoding="utf-8"))
        assert report  # before/after distances per clip

    _tool("director_mix_audio")(CTX, "shotlist.json", "edit/rough.mp4.timeline.json", "audio", "audio/mix.wav",
                                "audio/music/M1.wav", "audio/stems")
    assert abs(float(_probe(ws / "audio" / "mix.wav")["format"]["duration"]) - 14.5) < 0.3
    _tool("director_assemble")(CTX, "shotlist.json", "clips", "edit/final.mp4", "audio/mix.wav")
    ln = _tool("director_loudnorm")(CTX, "edit/final.mp4", "edit/final_ln.mp4", "social")
    assert (ws / "edit" / "final_ln.mp4").is_file() and "PASS" in ln

    (ws / "captions").mkdir()
    (ws / "captions" / "en.srt").write_text("1\n00:00:00,500 --> 00:00:03,000\nHello from Mewlith\n", encoding="utf-8")
    try:
        _tool("director_burn_captions")(CTX, "edit/final_ln.mp4", "captions/en.srt", "edit/captioned.mp4", "en")
        captioned = "edit/captioned.mp4"
    except ToolFailed as exc:  # a runner without fonts or libass: the tool must say why
        assert re.search(r"font|libass", str(exc), re.I), exc
        captioned = "edit/final_ln.mp4"
    _tool("director_brand_mark")(CTX, captioned, "exports/Demo_Final.mp4", "My Studio")
    qc = _tool("director_qc")(CTX, "exports/Demo_Final.mp4", "shotlist.json", False)
    assert qc.startswith("QC PASS"), qc
    assert (ws / "exports" / "Demo_Final.mp4.qc.md").is_file()


@pytest.mark.skipif(os.environ.get("MEWLITH_DIRECTOR_SELFTEST") != "1" or sys.platform == "win32" or not HAVE_FFMPEG,
                    reason="set MEWLITH_DIRECTOR_SELFTEST=1 (needs bash, ffmpeg, numpy, Bangla + Arabic fonts)")
def test_skill_selftest_all_checks_pass(tmp_path):
    proc = subprocess.run(["bash", str(SKILL_DIR / "scripts" / "selftest.sh"), str(tmp_path / "w")],
                          capture_output=True, text=True, timeout=900,
                          env={**os.environ, "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")])})
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-2000:]
    m = re.search(r"RESULT: (\d+) passed, 0 failed", proc.stdout)
    assert m and int(m.group(1)) >= 60, proc.stdout[-1500:]


def test_fonts_are_found_and_checked_without_fontconfig():
    # Windows and macOS have no fc-list: captions and the mark read the font files directly.
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    try:
        import _fonts
    finally:
        sys.path.pop(0)
    files = _fonts.font_files()
    if not files:
        pytest.skip("no system fonts on this runner")
    hit = _fonts.any_covering("Hi")
    assert hit is not None
    family, path = hit
    assert path.is_file() and _fonts.find(family, "Hi") is not None
    assert _fonts.find(family, "\U0010fff0") is None  # a private-use code point no font draws

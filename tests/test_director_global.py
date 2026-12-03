"""Director mode for everyone: scripts and fonts, the person's own brand mark, platform presets,
voice coverage per language, provider fallback (prompt pack + import), AI labelling, neutral wording.

Tests that need ffmpeg, libass, or a particular font skip cleanly when it is missing.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from mewlith import director, sandbox
from mewlith.director_studio_tools import STUDIO
from mewlith.tools import ToolContext, ToolFailed

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "mewlith" / "skills_bundled" / director.SKILL
SCRIPTS = SKILL_DIR / "scripts"
DATA = SKILL_DIR / "data"
CTX = ToolContext()
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed on this runner")

sys.path.insert(0, str(SCRIPTS))
import _scripts as S  # noqa: E402
import burn_captions as BC  # noqa: E402
import prompt_pack as PP  # noqa: E402
import tts_voices as TV  # noqa: E402


def _tool(name: str):
    return {t.name: t for t in STUDIO.tools}[name].fn


def _ws() -> Path:
    root = sandbox.default_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _mp4(path: Path, size: str = "1280x720", rate: int = 24, seconds: int = 3, audio: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={size}:r={rate}:d={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=d={seconds}", "-shortest", "-c:a", "aac"]
    subprocess.run([*cmd, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def _probe(path: Path) -> dict:
    return json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                                     capture_output=True, text=True, check=True).stdout)


def _project(name: str = "Demo") -> Path:
    ws = _ws()
    _tool("director_init_project")(CTX, name, ".")
    proj = ws / name
    (proj / "script").mkdir(exist_ok=True)
    (proj / "script" / "shotlist.json").write_text((SKILL_DIR / "templates" / "example_shotlist.json").read_text(encoding="utf-8"), encoding="utf-8")
    (proj / "script" / "style_bible.json").write_text((SKILL_DIR / "templates" / "example_style_bible.json").read_text(encoding="utf-8"), encoding="utf-8")
    return proj


# -- scripts: detection, fonts, wrapping, direction ---------------------------------------------
SAMPLES = [
    ("Hello world", "", "latin"), ("Привет, мир", "", "cyrillic"), ("Γειά σου κόσμε", "", "greek"),
    ("مرحبا بالعالم", "", "arabic"), ("مرحبا بالعالم", "ur", "urdu"), ("שלום עולם", "", "hebrew"),
    ("नमस्ते दुनिया", "", "devanagari"), ("আমি বাংলায় গান গাই", "", "bengali"), ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "", "gurmukhi"),
    ("નમસ્તે દુનિયા", "", "gujarati"), ("வணக்கம் உலகம்", "", "tamil"), ("నమస్కారం ప్రపంచం", "", "telugu"),
    ("ಹಲೋ ಜಗತ್ತು", "", "kannada"), ("നമസ്കാരം ലോകം", "", "malayalam"), ("สวัสดีชาวโลก", "", "thai"),
    ("你好，世界", "zh-Hans", "han"), ("こんにちは世界", "", "kana"), ("안녕하세요 세계", "", "hangul"),
    ("ሰላም ዓለም", "", "ethiopic"), ("Բարեւ աշխարհ", "", "armenian"), ("გამარჯობა მსოფლიო", "", "georgian"),
    ("សួស្តីពិភពលោក", "", "khmer"),
]


@pytest.mark.parametrize("text,lang,script", SAMPLES)
def test_script_detection_across_the_worlds_scripts(text, lang, script):
    counts = S.detect(text, lang)
    assert max(counts, key=counts.get) == script, counts


def test_every_script_has_a_noto_font_and_an_install_message_that_names_it():
    for name, spec in S.SCRIPTS.items():
        assert spec["fonts"], name
        hint = S.noto_install_hint(name, "zh-Hant" if name == "han" else "")
        assert "Noto" in hint and "fonts.google.com/noto" in hint, (name, hint)
    assert "Noto Sans TC" in S.noto_install_hint("han", "zh-Hant")
    assert "Noto Sans JP" in S.noto_install_hint("han", "ja")
    assert S.is_rtl("arabic") and S.is_rtl("hebrew") and S.is_rtl("urdu") and not S.is_rtl("thai")


def test_cjk_wraps_at_about_16_characters_without_spaces_and_keeps_punctuation_off_line_starts():
    text = "这是一个很长的中文字幕句子，用来测试没有空格的换行效果。"
    lines = S.wrap(text, 16, nospace=True).split("\n")
    assert len(lines) == 2 and len(lines[0]) <= 16
    assert "".join(lines) == text
    assert all(line[0] not in S.CLOSERS for line in lines)
    # a closing mark that would land at a line start stays on the previous line
    tight = S.wrap("一二三四五六七八九十一二三四五六。", 16, nospace=True).split("\n")
    assert tight[0].endswith("。") or len(tight) == 1
    assert S.lines_width({"han": 10}) == 16 and S.lines_width({"latin": 10}) == 32
    assert S.lines_width({"bengali": 10, "latin": 8}) == 28


def test_wrap_keeps_latin_words_and_never_drops_text():
    long = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen"
    out = S.wrap(long, 20, max_lines=2)
    assert out.count("\n") == 1 and " ".join(out.split()) == long
    assert S.wrap("ข้อความ​ภาษาไทย​ยาวมากๆ", 8, nospace=True).replace("\n", "") == "ข้อความภาษาไทยยาวมากๆ"


def test_no_covering_font_stops_with_the_noto_font_named(monkeypatch):
    monkeypatch.setattr(BC, "family_covers", lambda family, chars: False)
    monkeypatch.setattr(BC._fonts, "any_covering", lambda chars: None)
    monkeypatch.setattr(BC, "HAVE_FC", False)
    pl = BC.plan("আমি বাংলায় গান গাই", "bn")
    assert pl["primary"] == "bengali" and pl["fonts"]["bengali"] is None
    assert "Noto Sans Bengali" in S.noto_install_hint("bengali")


@pytest.mark.parametrize("text,lang,script", [s for s in SAMPLES if s[2] in {"arabic", "bengali", "thai", "han", "devanagari", "hebrew", "cyrillic"}])
def test_plan_picks_a_real_font_when_one_is_installed_else_skips(text, lang, script):
    pl = BC.plan(text, lang)
    if pl["fonts"].get(pl["primary"]) is None:
        pytest.skip(f"no installed font covers {script} on this runner")
    assert pl["primary"] == script and pl["rtl"] == S.is_rtl(script)


@needs_ffmpeg
@pytest.mark.parametrize("name,text,lang", [("ar", "مرحبا بالعالم 2026", "ar"), ("zh", "你好，世界。这是一个测试。", "zh-Hans"), ("th", "สวัสดีชาวโลก", "th")])
def test_burn_captions_in_other_scripts(name, text, lang):
    conf = subprocess.run(["ffmpeg", "-hide_banner", "-buildconf"], capture_output=True, text=True).stdout
    if "--enable-libass" not in conf or "--enable-libharfbuzz" not in conf:
        pytest.skip("this ffmpeg has no libass + harfbuzz")
    pl = BC.plan(text, lang)
    if pl["fonts"].get(pl["primary"]) is None:
        pytest.skip(f"no installed font covers {name} on this runner")
    ws = _ws()
    _mp4(ws / "c" / "in.mp4", "540x960", 25, 2, audio=False)
    (ws / "c" / f"{name}.srt").write_text(f"1\n00:00:00,000 --> 00:00:01,500\n{text}\n", encoding="utf-8")
    out = _tool("director_burn_captions")(CTX, "c/in.mp4", f"c/{name}.srt", f"c/{name}.mp4", lang, "", 0.5)
    assert (ws / "c" / f"{name}.mp4").is_file() and (ws / "c" / f"{name}.mp4.grab.png").is_file(), out


def test_caption_language_code_is_validated_not_an_enum():
    for ok in ("ar", "ur", "zh-Hans", "pt-BR", "fil"):
        assert director._lang(ok) == ok
    for bad in ("", "x", "en; rm -rf", "../a", "english language code"):
        with pytest.raises(director.DirectorError):
            director._lang(bad)


# -- the brand mark belongs to the person: off by default ---------------------------------------
@needs_ffmpeg
def test_brand_mark_is_off_by_default_and_writes_nothing():
    ws = _ws()
    _mp4(ws / "b" / "in.mp4", "540x960", 25, 2)
    out = _tool("director_brand_mark")(CTX, "b/in.mp4", "b/out.mp4")
    assert out.startswith("SKIPPED") and not (ws / "b" / "out.mp4").exists()


@needs_ffmpeg
def test_brand_mark_text_in_any_script_and_logo_and_config():
    if not (shutil.which("fc-list") or True):
        pytest.skip("no fonts")
    ws = _ws()
    _mp4(ws / "b" / "in.mp4", "540x960", 25, 2)
    try:
        from PIL import Image
    except ImportError:
        pytest.skip("Pillow not installed")
    Image.new("RGBA", (120, 60), (255, 80, 0, 255)).save(ws / "b" / "logo.png")
    (ws / "b" / "brand.json").write_text(json.dumps({"text": "My Studio", "logo": "logo.png", "position": "tr", "opacity": 0.6}), encoding="utf-8")
    out = _tool("director_brand_mark")(CTX, "b/in.mp4", "b/out.mp4", "", "", "", "b/brand.json")
    assert "OK" in out and "logo" in out and (ws / "b" / "out.mp4").is_file()
    assert _probe(ws / "b" / "out.mp4")["streams"][0]["width"] == 540
    with pytest.raises(ToolFailed):
        _tool("director_brand_mark")(CTX, "b/in.mp4", "b/o2.mp4", "x", "nowhere")
    with pytest.raises(ToolFailed):
        _tool("director_brand_mark")(CTX, "b/in.mp4", "b/o2.mp4", "x\x00y")


def test_init_project_brand_config_only_when_asked():
    ws = _ws()
    _tool("director_init_project")(CTX, "NoMark", ".")
    assert not (ws / "NoMark" / "brand.json").exists()
    assert "Y.M.M" not in (ws / "NoMark" / "CREDITS.md").read_text(encoding="utf-8")
    _tool("director_init_project")(CTX, "WithMark", ".", "Étude Studio", "", "br", 0.5)
    cfg = json.loads((ws / "WithMark" / "brand.json").read_text(encoding="utf-8"))
    assert cfg == {"position": "br", "opacity": 0.5, "text": "Étude Studio"}


def test_nothing_personal_is_baked_into_the_generic_skill_or_tools():
    offenders = []
    for base in (SKILL_DIR, *[ROOT / "mewlith" / n for n in ("director.py", "director_studio_tools.py")]):
        files = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file() and p.suffix in {".py", ".md", ".json", ".sh", ".tsv"}]
        for f in files:
            t = f.read_text(encoding="utf-8", errors="ignore")
            if re.search(r"Y\.M\.M|yasin|\bscripture\b", t, re.I):
                offenders.append(f.name)
    assert offenders == []  # the author credit lives in the standalone skill only; religious text rule is generic


# -- presets: worldwide loudness and aspect -----------------------------------------------------
def test_presets_cover_the_worlds_platforms_and_broadcast_standards():
    d = json.loads((DATA / "presets.json").read_text(encoding="utf-8"))
    for p in ("youtube", "tiktok", "douyin", "instagram", "facebook", "x", "linkedin", "whatsapp_status", "bilibili",
              "kuaishou", "vk", "broadcast_eu", "broadcast_us", "broadcast_jp"):
        assert p in d["platforms"], p
        assert d["platforms"][p]["loudness_source"] in {"official", "reported", "assumed"}
        assert d["platforms"][p]["aspect"] in {"9:16", "16:9", "1:1", "4:5"}
    l = d["loudness"]
    assert (l["ebu_r128"]["lufs"], l["ebu_r128"]["tp"]) == (-23.0, -1.0)
    assert (l["atsc_a85"]["lufs"], l["atsc_a85"]["tp"]) == (-24.0, -2.0)
    assert l["social"]["source"] == "assumed" and d["platforms"]["youtube"]["loudness_source"] == "reported"
    assert d["loudness_aliases"]["broadcast"] == "ebu_r128"
    assert set(director.platforms()) == set(d["platforms"])
    assert "ebu_r128" in director.loudness_presets() and "broadcast" in director.loudness_presets()


def test_presets_tool_reads_and_names_sources():
    out = _tool("director_presets")(CTX)
    assert "official" in out and "reported" in out and "assumed" in out and "bilibili" in out
    assert '"aspect": "9:16"' in _tool("director_presets")(CTX, "TikTok")
    with pytest.raises(ToolFailed):
        _tool("director_presets")(CTX, "nowhere")
    with pytest.raises(ToolFailed):
        _tool("director_presets")(CTX, "../etc")


@needs_ffmpeg
def test_loudnorm_by_platform_and_new_broadcast_preset():
    ws = _ws()
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=4,volume=0.3", "-ar", "48000", str(ws / "t.wav")], check=True)
    out = _tool("director_loudnorm")(CTX, "t.wav", "t_eu.wav", "social", 0, "broadcast_eu")
    assert "-23.0 LUFS" in out and "PASS" in out
    out = _tool("director_loudnorm")(CTX, "t.wav", "t_us.wav", "atsc_a85")
    assert "-24.0 LUFS" in out and "-2.0 dBTP" in out
    with pytest.raises(ToolFailed):
        _tool("director_loudnorm")(CTX, "t.wav", "t_x.wav", "social", 0, "nowhere")
    with pytest.raises(ToolFailed):
        _tool("director_loudnorm")(CTX, "t.wav", "t_y.wav", "loud")


# -- voices per language ------------------------------------------------------------------------
def _piper_rows():
    lines = [l for l in (DATA / "piper_voices.tsv").read_text(encoding="utf-8").splitlines() if not l.startswith("#")]
    return list(csv.DictReader(lines, delimiter="\t"))


def test_piper_voices_have_per_voice_licence_verdicts_and_no_blanket_ok():
    rows = _piper_rows()
    assert len(rows) == 190
    assert {r["verdict"] for r in rows} == {"OK", "SHARE-ALIKE", "UNVERIFIED", "EXCLUDE"}
    for r in rows:
        lic = r["licence_text"].lower()
        if re.search(r"by-nc|non-?commercial|not licensed for commercial", lic):
            assert r["verdict"] == "EXCLUDE", r["voice"]
        if r["verdict"] == "OK":
            assert not re.search(r"sharealike|by-sa|nc|gpl", lic), r["voice"]
    assert next(r for r in rows if r["voice"] == "bn_BD-google-medium")["verdict"] == "SHARE-ALIKE"


def test_voice_coverage_is_honest_per_language():
    assert TV.coverage("hi")["default_voice_available"] and TV.coverage("hi")["kokoro"] == "h"
    bn = TV.coverage("bn")
    assert not bn["default_voice_available"] and "SHARE-ALIKE" in bn["advice"] and "records" in bn["advice"]
    ur = TV.coverage("ur")
    assert not ur["default_voice_available"] and "subtitles" in ur["advice"]
    assert not TV.coverage("zz")["default_voice_available"] and "subtitles" in TV.coverage("zz")["advice"]
    assert TV.coverage("pt_BR")["default_voice_available"]
    assert "Language: bn" in _tool("director_tts_voices")(CTX, "bn")
    with pytest.raises(ToolFailed):
        _tool("director_tts_voices")(CTX, "../x")


def test_models_md_coverage_table_matches_the_data():
    text = (SKILL_DIR / "sections" / "models.md").read_text(encoding="utf-8")
    block = re.search(r"<!-- TABLE:begin -->\n(.*?)\n<!-- TABLE:end -->", text, re.S).group(1)
    assert block == TV.table_md()
    assert "HunyuanVideo" in text and "cannot be a worldwide default" in text and "the person decides" in text


# -- providers: data, docs in sync, no lock-in --------------------------------------------------
def test_providers_data_is_complete_sourced_and_the_doc_is_in_sync():
    d = json.loads((DATA / "providers.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["checked"]) and "change" in d["note"]
    ids = [p["id"] for p in d["providers"]]
    assert len(ids) == len(set(ids)) and len(ids) >= 15
    for p in d["providers"]:
        assert p["cost"] in d["cost_labels"], p["id"]
        assert p["source"].startswith("https://") and p["url"].startswith("https://"), p["id"]
        assert set(p["kinds"]) <= set(director.KINDS) and p["kinds"], p["id"]
        assert p["free_plan_commercial"] in {"yes", "no", "check"}, p["id"]
        assert p["commercial"] and p["free_note"] and p["regions"], p["id"]
        assert 0 < len(p["free_short"]) <= 90 and 0 < len(p["commercial_short"]) <= 100, p["id"]  # compact line in the chat pack
        assert not any("key" in k.lower() or "token" in k.lower() for k in p), p["id"]
    gone = {x["id"] for x in d["not_available"]}
    assert {"sora", "udio"} <= gone and not gone & set(ids)
    assert any(p["cost"] in ("local", "free") for p in d["providers"])
    for kind in director.KINDS:
        assert len([p for p in d["providers"] if kind in p["kinds"]]) >= 2, kind  # never one tool
    r = subprocess.run([sys.executable, str(SCRIPTS / "providers_md.py"), "--check"])
    assert r.returncode == 0, "sections/providers.md is out of date: run scripts/providers_md.py"


def test_prompt_pack_has_copy_blocks_free_first_options_and_variants():
    ws = _ws()
    proj = _project("PackDemo")
    before = sorted(p.name for p in proj.rglob("*"))
    out = _tool("director_prompt_pack")(CTX, "PackDemo/script/shotlist.json", "S01-01", "image", "PackDemo/script/style_bible.json")
    assert sorted(p.name for p in proj.rglob("*")) == before  # read-only
    assert out.count("```") % 2 == 0 and out.count("```text") >= 3
    assert re.search(r"```text\n(?:[^\n]+\n)+```", out)
    assert "Negative prompt" in out and "seed 1001" in out and "--ar 9:16 --seed 1001 --no extra fingers" in out
    assert "(1080x1920)" in out and "checked 2026-12-03" in out and "change" in out
    names = re.findall(r"^- \*\*(.+?)\*\* - (.+?)\.", out, re.M)
    costs = [c for _, c in names]
    rank = {"free (your own computer)": 0, "free": 1, "free tier with limits": 2, "paid": 3}
    order = [rank[c] for c in costs]
    assert order == sorted(order) and order[0] <= 1 and 3 in order  # free first, paid last, several to choose from
    assert len(names) >= 5 and "Sora" in out and "closed" in out
    for kind, shot in (("video", "S01-01"), ("image", "S01-01"), ("voice", "S01-02"), ("music", "S01-01"), ("sfx", "S01-01")):
        whole = _tool("director_prompt_pack")(CTX, "PackDemo/script/shotlist.json", shot, kind, "PackDemo/script/style_bible.json")
        assert len(whole) < 7000 and "[…truncated…]" not in whole and "## When you have the file" in whole, kind  # tool output cap is 8000
    video = _tool("director_prompt_pack")(CTX, "PackDemo/script/shotlist.json", "S01-01", "video", "PackDemo/script/style_bible.json")
    assert "30 fps" in video and "Midjourney" not in video.split("## Where")[0]
    voice = _tool("director_prompt_pack")(CTX, "PackDemo/script/shotlist.json", "S01-02", "voice", "PackDemo/script/style_bible.json")
    assert "আমার রিপোর্টটা শেষ করে দাও।" in voice and "share-alike" in voice.lower() and "captions/subtitles only" in voice.lower()
    with pytest.raises(ToolFailed):
        _tool("director_prompt_pack")(CTX, "PackDemo/script/shotlist.json", "S09-09", "video")
    with pytest.raises(ToolFailed):
        _tool("director_prompt_pack")(CTX, "PackDemo/script/shotlist.json", "S01-01", "poem")


def test_prompt_pack_output_gets_the_apps_copy_buttons():
    app = (ROOT / "mewlith" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert '$$("pre > code", div)' in app and "copyButton({ getText: () => code.textContent" in app  # fenced blocks -> copy button


def test_no_provider_is_contacted_and_no_keys_are_read_by_the_new_scripts():
    for name in ("prompt_pack.py", "import_asset.py", "providers_md.py", "tts_voices.py", "presets.py", "ai_label.py"):
        t = (SCRIPTS / name).read_text(encoding="utf-8")
        assert not re.search(r"urllib|requests|http\.client|socket|urlopen|os\.environ|getenv", t), name
    assert "api_key" not in (DATA / "providers.json").read_text(encoding="utf-8").lower()


# -- import: validate, conform, register ---------------------------------------------------------
def test_import_tool_asks_first_and_prompt_pack_does_not():
    levels = {t.name: t.level for t in STUDIO.tools}
    assert levels["director_import_asset"] == "risky" and levels["director_ai_label"] == "risky"
    assert levels["director_prompt_pack"] == "safe" and levels["director_presets"] == "safe"


@needs_ffmpeg
def test_import_video_conforms_registers_and_flags_free_plan_terms():
    ws = _ws()
    proj = _project("ImpDemo")
    clip = _mp4(ws / "dl" / "clip.mp4", "1280x720", 24, 3)
    dry = _tool("director_import_asset")(CTX, "ImpDemo", "S01-01", "dl/clip.mp4", "video", "luma", "free", True,
                                          "script/shotlist.json", 1, "M1", True)
    assert "DRY RUN" in dry and not (proj / "gen" / "video" / "S01-01.mp4").exists()
    out = _tool("director_import_asset")(CTX, "ImpDemo", "S01-01", "dl/clip.mp4", "video", "luma", "free")
    assert "OK imported video" in out and "NOT cleared for commercial use" in out and "cropped" in out
    v = next(s for s in _probe(proj / "gen" / "video" / "S01-01.mp4")["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"], v["r_frame_rate"]) == (1080, 1920, "30/1")
    sl = json.loads((proj / "script" / "shotlist.json").read_text(encoding="utf-8"))
    shot = sl["scenes"][0]["shots"][0]
    assert shot["source"] == "footage" and shot["footage"]["file"] == "gen/video/S01-01.mp4"
    a = shot["assets"][0]
    assert (a["provider"], a["plan"], a["ai_generated"], a["commercial_cleared"]) == ("Luma Dream Machine", "free", True, "no")
    assert len(a["sha256"]) == 64 and (proj / "script" / "shotlist.json.bak").is_file()
    assert (proj / "assets" / "imports.json").is_file() and any((proj / "assets" / "imported").iterdir())
    credits = (proj / "CREDITS.md").read_text(encoding="utf-8")
    assert "S01-01 (video): AI-generated - Luma Dream Machine, free plan" in credits and "commercial use: no" in credits
    assert subprocess.run([sys.executable, str(SCRIPTS / "validate_shotlist.py"), str(proj / "script" / "shotlist.json")]).returncode == 0
    assert clip.is_file()  # the person's file is never moved or changed


@needs_ffmpeg
def test_import_voice_image_and_music_land_where_the_pipeline_looks():
    ws = _ws()
    proj = _project("ImpDemo2")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=2:r=22050", str(ws / "dl2.wav")], check=True)
    out = _tool("director_import_asset")(CTX, "ImpDemo2", "S01-02", "dl2.wav", "voice", "ElevenLabs (voice and sound effects)", "paid")
    assert "resampled" in out and "elevenlabs" not in out.lower().split("warning")[0]
    assert int(_probe(proj / "audio" / "S01-02_vo.wav")["streams"][0]["sample_rate"]) == 48000
    _tool("director_import_asset")(CTX, "ImpDemo2", "S01-02", "dl2.wav", "music", "suno", "paid", True, "script/shotlist.json", 1, "M2")
    assert (proj / "audio" / "music" / "M2.wav").is_file()
    try:
        from PIL import Image
    except ImportError:
        pytest.skip("Pillow not installed")
    Image.new("RGB", (800, 800), (10, 120, 200)).save(ws / "still.png")
    _tool("director_import_asset")(CTX, "ImpDemo2", "S02-01", "still.png", "image", "leonardo", "free", False)
    assert (proj / "gen" / "video" / "S02-01.png").is_file() and (proj / "gen" / "images" / "S02-01.png").is_file()
    assert "made by the person (not AI)" in (proj / "CREDITS.md").read_text(encoding="utf-8")


@needs_ffmpeg
def test_import_refuses_unsafe_or_wrong_input():
    ws = _ws()
    _project("ImpDemo3")
    _mp4(ws / "ok.mp4", "320x240", 25, 2)
    (ws / "note.txt").write_text("x", encoding="utf-8")
    bad = [
        ("ImpDemo3", "S01-01", "https://example.com/a.mp4", "video"),
        ("ImpDemo3", "S01-01", "-rf", "video"),
        ("ImpDemo3", "S01-01", "note.txt", "video"),
        ("ImpDemo3", "S01-01", "ok.mp4", "voice"),
        ("ImpDemo3", "../S01", "ok.mp4", "video"),
        ("ImpDemo3", "S07-07", "ok.mp4", "video"),
        ("Nowhere", "S01-01", "ok.mp4", "video"),
    ]
    for proj, shot, f, kind in bad:
        with pytest.raises(ToolFailed):
            _tool("director_import_asset")(CTX, proj, shot, f, kind)
    for sl in ("../other.json", "/etc/passwd", "C:/x.json"):
        with pytest.raises(ToolFailed):
            _tool("director_import_asset")(CTX, "ImpDemo3", "S01-01", "ok.mp4", "video", "x", "free", True, sl)
    with pytest.raises(ToolFailed):
        _tool("director_import_asset")(CTX, "ImpDemo3", "S01-01", "ok.mp4", "video", "x", "gratis")


# -- AI label ----------------------------------------------------------------------------------
@needs_ffmpeg
def test_ai_label_metadata_and_visible_label_and_credits():
    ws = _ws()
    _mp4(ws / "l" / "in.mp4", "540x960", 25, 3)
    out = _tool("director_ai_label")(CTX, "l/in.mp4", "l/meta.mp4", "none", 3.0, "", "", "", "voice cloned with consent", "l/CREDITS.md")
    assert "metadata only" in out
    tags = _probe(ws / "l" / "meta.mp4")["format"]["tags"]
    assert tags["ai_generated"] == "true" and "AI-generated" in tags["comment"] and "voice cloned with consent" in tags["ai_disclosure"]
    assert "AI-generated label applied" in (ws / "l" / "CREDITS.md").read_text(encoding="utf-8")
    assert _probe(ws / "l" / "meta.mp4")["streams"][0]["codec_name"] == "h264"
    try:
        out = _tool("director_ai_label")(CTX, "l/in.mp4", "l/vis.mp4", "start", 1.0, "AI generated", "")
    except ToolFailed as exc:
        pytest.skip(f"no usable font for the label on this runner: {exc}")
    assert "on-screen label" in out and (ws / "l" / "vis.mp4").is_file()
    with pytest.raises(ToolFailed):
        _tool("director_ai_label")(CTX, "l/in.mp4", "l/in.mp4", "none")
    with pytest.raises(ToolFailed):
        _tool("director_ai_label")(CTX, "l/in.mp4", "l/z.mp4", "sometimes")


# -- generic religious-text rule and legal wording -----------------------------------------------
def test_religious_text_rule_is_generic_in_schema_validator_and_docs():
    sys.path.insert(0, str(SCRIPTS))
    import validate_shotlist as V
    sl = json.loads((SKILL_DIR / "templates" / "example_shotlist.json").read_text(encoding="utf-8"))
    schema = json.loads((SKILL_DIR / "schema" / "shotlist.schema.json").read_text(encoding="utf-8"))
    line = sl["scenes"][0]["shots"][1]["dialogue"][0]
    line["religious_text"] = {"ref": "Psalm 23:1", "user_supplied": True}
    errs: list[str] = []
    V.check(sl, schema, schema, "$", errs)
    assert errs == [] and V.semantic(sl, None, 600) == []
    line["religious_text"]["user_supplied"] = False
    errs = []
    V.check(sl, schema, schema, "$", errs)
    assert errs
    line["religious_text"] = {"ref": "x y", "user_supplied": True}
    del line["religious_text"]
    line["scripture"] = {"ref": "x y", "user_supplied": True}
    errs = []
    V.check(sl, schema, schema, "$", errs)
    assert errs  # the old name is gone
    safety = (SKILL_DIR / "sections" / "safety.md").read_text(encoding="utf-8")
    for faith in ("Qur'an", "Bible", "Torah", "Vedas", "Guru Granth Sahib", "Tripitaka"):
        assert faith in safety


def test_legal_section_cites_verified_sources_and_is_not_legal_advice():
    legal = (SKILL_DIR / "sections" / "legal.md").read_text(encoding="utf-8")
    for needle in ("Art. 50", "2 Aug 2026", "GB 45438-2025", "1 Sep 2025", "ELVIS", "AB 2602", "not legal advice",
                   "https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-50", "gov.cn", "justia.com", "leginfo.legislature.ca.gov"):
        assert needle in legal, needle
    assert "label AI-generated media by default" in legal.lower() or "Label AI-generated media by default" in legal
    safety = (SKILL_DIR / "sections" / "safety.md").read_text(encoding="utf-8")
    assert "Label AI-generated media" in safety and "Never lock the person in" in safety


def test_new_sections_are_listed_in_the_skill_index():
    body = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    for sec in ("legal", "languages", "delivery", "providers"):
        assert f"- `{sec}` - " in body and (SKILL_DIR / "sections" / f"{sec}.md").is_file()


def test_package_data_ships_the_data_files():
    toml = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"skills_bundled/*/data/*"' in toml
    for f in ("presets.json", "providers.json", "piper_voices.tsv"):
        assert (DATA / f).is_file()

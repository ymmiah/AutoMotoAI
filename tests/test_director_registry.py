"""Director R1: the engine plug-in registry and the licence gate in code.

``data/engine_registry.json`` lists every engine with its licence verdict; ``scripts/_registry.py`` enforces it
for runs and downloads. These tests keep the manifest sound, keep it in step with the pinned catalogues and the
licence table, prove EXCLUDE / COND are refused, prove the legacy switch changes nothing, and register a fixture
engine from a manifest alone. No model is downloaded; the voice engines are the stand-ins in tests/fixtures.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from mewlith import director, director_engines as eng
from mewlith.director_studio_tools import STUDIO
from mewlith.tools import ToolContext, ToolFailed

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "mewlith" / "skills_bundled" / director.SKILL
SCRIPTS = SKILL_DIR / "scripts"
DATA = SKILL_DIR / "data"
FAKES = ROOT / "tests" / "fixtures" / "director_fake_engines"
sys.path.insert(0, str(SCRIPTS))
import _registry as R  # noqa: E402
import _voices as V  # noqa: E402

REG = json.loads((DATA / "engine_registry.json").read_text(encoding="utf-8"))
ACTIVE = {"kokoro", "canora", "piper", "parler", "whisper", "flux", "wan"}


def _load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


# -- the manifest is sound and complete ------------------------------------------------------------------
def test_manifest_validates_and_cli_prints_the_table():
    assert R.validate() == []
    out = subprocess.run([sys.executable, str(SCRIPTS / "_registry.py")], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0 and "| `kokoro` Kokoro-82M" in out.stdout, out.stdout + out.stderr


def test_every_pinned_engine_has_an_active_entry_whose_licence_matches_its_catalogue():
    pinned = {"kokoro": _load("engines.json")["kokoro"], "whisper": _load("engines.json")["whisper"],
              **{k: v for k, v in _load("voices.json")["engines"].items()},
              **{k: _load("visual_models.json")[k] for k in ("flux", "wan")}}
    assert set(pinned) == ACTIVE == set(R.engines(status="active")) - set(R.engines(kind="planner"))
    for eid, cat in pinned.items():
        e = R.entry(eid)
        assert e["verdict"] == "INCLUDE" and e["status"] == "active", eid
        f, _, key = e["pins"].partition("#")
        node = _load(f)
        for part in key.split("."):
            node = node[part]
        assert node is not None, eid
        if eid != "piper":  # Piper: the engine is GPL (subprocess), each voice has its own licence
            assert e["licence"] == cat["licence"], eid
    assert R.entry("piper")["run"] == "subprocess"


def test_every_exclude_in_the_licence_table_is_exclude_in_code():
    models = (SKILL_DIR / "sections" / "models.md").read_text(encoding="utf-8")
    for eid, name in {"xtts-v2": "XTTS-v2", "f5-tts": "F5-TTS", "musicgen": "MusicGen", "hunyuanvideo": "HunyuanVideo",
                      "mms-tts": "MMS-TTS", "mmaudio": "MMAudio", "audioldm2": "AudioLDM2", "habibi-tts": "Habibi-TTS",
                      "flux-dev": "FLUX.1-dev"}.items():
        assert re.search(rf"{re.escape(name)}.*\*\*EXCLUDE\*\*", models), name
        assert R.entry(eid)["verdict"] == "EXCLUDE", eid
    for eid in ("ltx-video", "stable-audio-open", "cogvideox-5b", "sdxl"):
        assert R.entry(eid)["verdict"] == "COND" and R.entry(eid)["conditions"], eid


def test_licence_table_in_models_md_is_in_sync():
    text = (SKILL_DIR / "sections" / "models.md").read_text(encoding="utf-8")
    block = re.search(r"<!-- REGISTRY:begin -->\n(.*?)\n<!-- REGISTRY:end -->", text, re.S).group(1)
    assert block == R.table_md()


def test_validate_catches_unsafe_manifests():
    bad = json.loads(json.dumps(REG))
    bad["engines"]["musicgen"]["verdict"] = "INCLUDE"  # non-commercial can never be allowed
    bad["engines"]["kokoro"].pop("adapter")
    bad["engines"]["piper"]["run"] = "in-process"  # GPL engine linked into the app
    bad["engines"]["ltx-video"].pop("conditions")
    problems = "\n".join(R.validate(bad))
    for frag in ("'musicgen': a non-commercial licence must be EXCLUDE", "'kokoro': an active engine needs adapter",
                 "'piper': a share-alike/GPL engine must run as its own program", "'ltx-video': COND needs the conditions"):
        assert frag in problems, problems


# -- the gate ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("eid", ["xtts-v2", "f5-tts", "musicgen", "hunyuanvideo", "mmaudio", "flux-dev"])
def test_gate_refuses_exclude_even_when_conditions_are_accepted(eid):
    with pytest.raises(R.LicenceRefused, match="EXCLUDE"):
        R.check(eid, accept_conditions=True)
    assert not R.allowed(eid, accept_conditions=True)


def test_gate_refuses_cond_by_default_unknown_and_unwired_engines():
    with pytest.raises(R.LicenceRefused, match="COND.*never the silent default"):
        R.check("ltx-video")
    with pytest.raises(R.LicenceRefused, match="not-wired"):  # accepted, but no adapter ships yet
        R.check("ltx-video", accept_conditions=True)
    with pytest.raises(R.LicenceRefused, match="not in the engine registry"):
        R.check("some-new-model")
    with pytest.raises(R.LicenceRefused, match="retired"):
        R.check("chatterbox")
    for eid in ACTIVE:
        assert R.check(eid)["verdict"] == "INCLUDE"


def test_downloads_are_gated():
    for eid in ("xtts-v2", "ltx-video", "nonsense", "chatterbox"):
        with pytest.raises(eng.EngineError, match="licence gate"):
            eng.plan_download(eid)
    tool = {t.name: t for t in STUDIO.tools}["director_models_download"].fn
    with pytest.raises((ToolFailed, eng.EngineError), match="licence gate"):
        tool(ToolContext(), engine="musicgen")
    assert "Licence gate:" in eng.status_markdown() and "kokoro INCLUDE" in eng.status_markdown()


def test_consent_log_only_for_registered_clone_engines(tmp_path):
    assert R.clone_engines() == ("chatterbox", "openvoice")
    with pytest.raises(director.DirectorError, match="chatterbox or openvoice"):
        director.consent_log_output("P", "Sam", "x.wav", "xtts-v2", True)
    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"RIFF")
    out = subprocess.run([sys.executable, str(SCRIPTS / "consent_gate.py"), "log-output", "--project", str(tmp_path),
                          "--speaker", "Sam", "--output", str(clip), "--engine", "xtts-v2", "--watermarked", "yes"],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 3  # refused (no consent first, then never for an EXCLUDE engine)


def test_narration_refuses_an_exclude_engine_voice_with_the_reason(tmp_path):
    out = subprocess.run([sys.executable, str(SCRIPTS / "narrate.py"), "--models-dir", str(tmp_path), "--check",
                          "--text", "Hello", "--lang", "en-GB", "--out", str(tmp_path / "a.wav"), "--voice", "xtts-v2:anna"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode != 0 and "licence gate" in out.stderr and "EXCLUDE" in out.stderr, out.stdout + out.stderr


def test_visual_engines_refused_by_the_gate_are_never_ready(monkeypatch):
    import make_visuals as MV

    monkeypatch.setattr(R, "check", lambda eid, *a, **k: (_ for _ in ()).throw(R.LicenceRefused(f"{eid} refused")))
    assert MV.model_problems(_load("visual_models.json"), Path("/nonexistent"), "wan", "Q4_K_M")[0].startswith("licence gate")


# -- share-alike, legacy parity, and a new engine from a manifest alone -----------------------------------
def test_share_alike_piper_voice_is_never_the_silent_default():
    cat = V.catalogue()
    sa = [n for n, v in cat["engines"]["piper"]["voices"].items() if v["verdict"] != "OK"]
    assert "bn_BD-google-medium" in sa
    for n in sa:
        assert R.voice_verdict("piper", n, cat) != "OK"
    assert R.voice_verdict("kokoro", "bf_emma") == "OK"


_ROUTE_ALL = r"""
import json, sys, tempfile
sys.path.insert(0, sys.argv[1])
import narrate as N, _voices as V, _registry as R
models = __import__("pathlib").Path(tempfile.mkdtemp())
out = {"mode": R.mode(), "engines": list(V.ENGINES), "routes": {}}
for code in V.catalogue()["locales"]:
    r = N.route({"lang": code, "text": "x"}, None, "", models)
    out["routes"][code] = r
print(json.dumps(out, sort_keys=True))
"""


def _routes(mode: str) -> dict:
    env = {**os.environ}
    env.pop("MEWLITH_ENGINE_REGISTRY", None)
    if mode:
        env["MEWLITH_ENGINE_REGISTRY"] = mode
    out = subprocess.run([sys.executable, "-c", _ROUTE_ALL, str(SCRIPTS)], capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_legacy_switch_gives_identical_engines_and_default_routes_for_every_locale():
    new, old = _routes(""), _routes("legacy")
    assert (new["mode"], old["mode"]) == ("registry", "legacy")
    assert new["engines"] == old["engines"] == ["kokoro", "canora", "piper", "parler"]
    assert new["routes"] == old["routes"] and len(new["routes"]) >= 18


def test_app_engine_lists_match_legacy(monkeypatch):
    assert eng.ENGINES == eng.LEGACY_ENGINES and eng.VISUAL_ENGINES == eng.LEGACY_VISUAL_ENGINES
    monkeypatch.setenv("MEWLITH_ENGINE_REGISTRY", "legacy")
    assert eng._active() == (eng.LEGACY_ENGINES, eng.LEGACY_VISUAL_ENGINES)


def test_registry_and_legacy_resolve_the_same_adapter_classes():
    import narrate as N

    for eid, cls in N.ENGINE_CLASSES.items():
        assert R.resolve(eid) is cls, eid
        assert N.engine_class(eid) is cls


def test_a_fixture_engine_registers_from_a_manifest_alone(tmp_path, monkeypatch):
    """A new engine is one manifest entry plus one adapter: no change to the gate, the dispatcher or the app."""
    (tmp_path / "fixture_tts.py").write_text("class Echo:\n    def say(self, name, speaker, text, speed):\n"
                                             "        return [0.0] * len(text)\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    reg = json.loads(json.dumps(REG))
    reg["engines"]["echo"] = {"kind": "tts", "name": "Echo (test fixture)", "licence": "MIT", "licence_source": "tests",
                              "verdict": "INCLUDE", "status": "active", "run": "in-process",
                              "pins": "voices.json#engines.kokoro", "adapter": "fixture_tts:Echo"}
    reg["engines"]["echo-nc"] = {**reg["engines"]["echo"], "licence": "CC-BY-NC-4.0", "verdict": "EXCLUDE",
                                 "status": "not-wired", "reason": "Non-commercial."}
    assert R.validate(reg) == []
    assert "echo" in R.engines("tts", reg=reg) and "echo" not in R.engines("tts")
    cls = R.resolve("echo", reg=reg)
    assert cls().say("x", None, "hey", 1.0) == [0.0, 0.0, 0.0]
    with pytest.raises(R.LicenceRefused, match="EXCLUDE"):
        R.resolve("echo-nc", reg=reg)
    assert "| `echo` Echo (test fixture) | tts | MIT | **INCLUDE** | active |" in R.table_md(reg)


def _kokoro_placeholders(root: Path) -> None:
    k = eng.pins()["kokoro"]
    for rel, m in list(k["files"].items()) + [("voices/bf_emma.pt", k["voices"]["bf_emma"])]:
        p = root / k["id"] / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("wb") as fh:
            fh.truncate(int(m["size"]))


@pytest.mark.parametrize("mode", ["", "legacy"])
def test_narration_runs_the_same_in_both_modes_with_stand_in_engines(tmp_path, mode):
    _kokoro_placeholders(tmp_path / "models")
    log = tmp_path / "engines.log"
    env = {**os.environ, "PYTHONPATH": str(FAKES), "FAKE_KOKORO_LOG": str(log)}
    env.pop("MEWLITH_ENGINE_REGISTRY", None)
    if mode:
        env["MEWLITH_ENGINE_REGISTRY"] = mode
    out = subprocess.run([sys.executable, str(SCRIPTS / "narrate.py"), "--models-dir", str(tmp_path / "models"), "--text",
                          "Hello there.", "--lang", "en-GB", "--out", str(tmp_path / "a.wav"), "--voice", "bf_emma"],
                         capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    said = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if '"say"' in x]
    assert said and said[0]["voice"] == "bf_emma.pt" and (tmp_path / "a.wav").is_file()


def test_the_built_in_video_planner_is_licence_gated_and_matches_the_offline_catalogue():
    from mewlith import gguf_runtime

    assert R.engines(kind="planner") == ("qwen3-4b",)
    e = R.entry("qwen3-4b")
    assert e["verdict"] == "INCLUDE" and e["status"] == "active" and R.licence_class(e["licence"]) == "permissive"
    model = gguf_runtime.by_id("qwen3-4b")
    assert model is not None and model.license == e["licence"] and model.repo in e["licence_source"]
    assert model.download_gb < 4  # fits an 8 GB graphics card with room for the context
    assert R.check("qwen3-4b")["verdict"] == "INCLUDE"
    assert "qwen3-4b" not in eng.ENGINES  # not a media engine: downloaded by the offline runtime

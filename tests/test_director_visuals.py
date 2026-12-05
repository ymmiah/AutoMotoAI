"""Director: pictures and motion for every shot on the person's own computer - FLUX.1-schnell stills, Wan2.2
TI2V-5B image-to-video per clip (GGUF for 8 GB GPUs), Ken Burns / parallax on CPU-only computers, the hardware
tiers, 'regenerate this clip' with every take kept, and pinned, approval-gated, offline-aware downloads.

No model is downloaded: torch / diffusers / transformers are stand-ins on PYTHONPATH
(tests/fixtures/director_fake_visuals) and the model folders are placeholders checked against a small copy of
the catalogue. Clips are real videos made with ffmpeg, so frame counts are checked for real.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mewlith import director, director_engines as eng, director_visuals as dv, local_llm, sandbox
from mewlith.director_studio_tools import STUDIO
from mewlith.tools import ToolContext

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "mewlith" / "skills_bundled" / director.SKILL
SCRIPT = SKILL_DIR / "scripts" / "make_visuals.py"
FAKES = ROOT / "tests" / "fixtures" / "director_fake_visuals"
CTX = ToolContext()
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed on this runner")


def _tool(name: str):
    return {t.name: t for t in STUDIO.tools}[name].fn


def _frames(p: Path) -> int:
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", str(p)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def _shotlist(proj: Path, shots: list[dict], aspect: str = "16:9", fps: int = 24) -> Path:
    base = {"camera": {"shot_size": "MS", "angle": "eye", "lens_mm": 35, "movement": "dolly_in"}, "action": "A violet orb glows",
            "transition_out": {"type": "cut", "duration_s": 0}, "image_prompt": "a glowing violet orb on a desk", "seed": 42,
            "source": "generate", "duration_s": 2}
    sl = {"title": "T", "aspect": aspect, "fps": fps, "scenes": [{"scene_id": "S01", "shots": [{**base, **s} for s in shots]}]}
    p = proj / "script" / "shotlist.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sl), encoding="utf-8")
    return p


def _small_catalogue(tmp: Path) -> Path:
    """The real catalogue with every file 16 bytes, so placeholders stay tiny on every runner."""
    cat = eng.visual_models()
    for m in (cat["flux"], cat["wan"]):
        for part in [m["base"], *m["quants"].values()]:
            for meta in part["files"].values():
                meta["size"] = 16
    p = tmp / "visual_models.json"
    p.write_text(json.dumps(cat), encoding="utf-8")
    return p


def _models(root: Path, cat: Path, quants: dict[str, str]) -> None:
    c = json.loads(cat.read_text(encoding="utf-8"))
    for engine, q in quants.items():
        for part in (c[engine]["base"], c[engine]["quants"][q]):
            for rel in part["files"]:
                f = root / part["id"] / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b"0" * 16)


def _run(sl: Path, models: Path, cat: Path, *args: str, gpu_gb: float = 0, log: Path | None = None, **env: str):
    e = {**os.environ, "PYTHONPATH": str(FAKES), "FAKE_CUDA_GB": str(gpu_gb), **env}
    if log:
        e["FAKE_VISUALS_LOG"] = str(log)
    return subprocess.run([sys.executable, str(SCRIPT), str(sl), "--models-dir", str(models), "--catalogue", str(cat), *args],
                          capture_output=True, text=True, env=e, timeout=300)


def _events(log: Path) -> list[dict]:
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


# -- catalogue: licences and pins ---------------------------------------------------------------------
def test_catalogue_is_apache_and_every_file_is_pinned():
    cat = eng.visual_models()
    assert cat["flux"]["licence"] == cat["wan"]["licence"] == "Apache-2.0"
    for m in (cat["flux"], cat["wan"]):
        for part in [m["base"], *m["quants"].values()]:
            assert re.fullmatch(r"[0-9a-f]{40}", part["revision"])
            for rel, meta in part["files"].items():
                assert int(meta["size"]) > 0
                if part.get("gated"):
                    assert re.fullmatch(r"[0-9a-f]{64}", meta.get("sha256", "")) or re.fullmatch(r"[0-9a-f]{40}", meta["git_sha1"])
                else:  # files Mewlith fetches itself are SHA-256 checked
                    assert re.fullmatch(r"[0-9a-f]{64}", meta["sha256"]), rel
            weights = [r for r in part["files"] if r.endswith((".safetensors", ".gguf"))]
            assert all("sha256" in part["files"][r] for r in weights)
    assert cat["flux"]["base"]["gated"] and not cat["wan"]["base"]["gated"]
    assert set(cat["wan"]["quants"]) == {"Q4_K_M", "Q8_0"} and set(cat["flux"]["quants"]) == {"Q4_K_S", "Q8_0"}
    m = cat["measured"][0]
    assert "RTX 5060" in m["gpu"] and m["frames"] == 49 and m["peak_vram_gb"] < 8
    assert "FramePack" not in json.dumps(cat)  # its licence excludes the UK, EU and South Korea


@pytest.mark.parametrize("hw, tier, wan", [
    ({}, "cpu", None),
    ({"gpu": {"kind": "apple", "vram_gb": 32}}, "cpu", None),
    ({"gpu": {"kind": "nvidia", "vram_gb": 4}}, "cpu", None),
    ({"gpu": {"kind": "nvidia", "vram_gb": 7.96}}, "gpu8", "Q4_K_M"),
    ({"gpu": {"kind": "nvidia", "vram_gb": 16}}, "gpu12", "Q8_0"),
    ({"gpu": {"kind": "nvidia", "vram_gb": 24}}, "gpu24", "Q8_0"),
])
def test_the_tier_follows_the_gpu(hw, tier, wan):
    p = dv.pick(hw)
    assert p["tier"] == tier and p["quants"]["wan"] == wan
    assert p["quants"]["flux"] == (None if tier == "cpu" else "Q4_K_S" if tier == "gpu8" else "Q8_0")


# -- downloads: pinned, approval-gated tool, gated base handed over, offline says where the switch is ------
def test_wan_download_is_pinned_and_flux_base_is_handed_over(monkeypatch, tmp_path):
    monkeypatch.setattr(eng, "models_root", lambda: tmp_path)
    monkeypatch.setattr(eng, "_hw", lambda: {"gpu": {"kind": "nvidia", "vram_gb": 8}})
    plan = eng.plan_download("wan")
    assert plan["size"] == "Q4_K_M" and "Wan2.2-TI2V-5B-Q4_K_M.gguf" in plan["missing"]
    assert "Wan2.2-TI2V-5B-Q8_0.gguf" not in plan["missing"] and plan["bytes"] > 10e9
    fetched: list[str] = []
    monkeypatch.setattr(eng, "_fetch", lambda url, dest, sha, size, *a: fetched.append(url))
    monkeypatch.setattr(local_llm, "offline", lambda: False)
    job = eng.download("flux", "Q4_K_S")
    assert "sign in" in job["message"] and "hf download black-forest-labs/FLUX.1-schnell" in job["message"]
    for _ in range(100):
        if eng._JOBS[job["job"]]["state"] != "downloading":
            break
        time.sleep(0.02)
    assert fetched and all("/city96/FLUX.1-schnell-gguf/resolve/" in u for u in fetched)
    with pytest.raises(eng.EngineError, match="Q4_K_M, Q8_0"):
        eng.plan_download("wan", "Q2_K")
    monkeypatch.setattr(local_llm, "offline", lambda: True)
    with pytest.raises(eng.EngineError) as exc:
        eng.download("wan", "Q4_K_M")
    assert "Offline mode is on" in str(exc.value) and "curl.exe" in str(exc.value) and "Wan2.2-TI2V-5B-Q4_K_M.gguf" in str(exc.value)


def test_tools_are_registered_with_the_right_approval():
    tools = {t.name: t for t in STUDIO.tools}
    assert tools["director_visuals"].level == "safe"
    assert tools["director_make_visuals"].level == tools["director_regenerate_clip"].level == "risky"
    assert tools["director_models_download"].level == "risky"
    assert "wan" in json.dumps(tools["director_models_download"].parameters)


# -- the plan: which method each shot gets, and why -------------------------------------------------------
def test_plan_on_a_cpu_computer_is_ken_burns_and_asks_for_pictures(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01"}, {"shot_id": "S01-02", "source": "graphics"}])
    cat = _small_catalogue(tmp_path)
    r = _run(sl, tmp_path / "models", cat, "--stage", "plan")
    assert r.returncode == 5, r.stdout + r.stderr
    assert "Tier: cpu" in r.stdout and "S01-01: picture NEEDED, motion kenburns" in r.stdout
    assert "S01-02: graphics - made in the edit" in r.stdout
    rep = json.loads((proj / "gen" / "visuals.json").read_text(encoding="utf-8"))
    assert rep["shots"][0]["why_no_still"] == "this computer's tier has no local image model"


def test_plan_on_an_8gb_gpu_without_models_says_what_is_missing(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01"}])
    r = _run(sl, tmp_path / "models", _small_catalogue(tmp_path), "--stage", "plan", gpu_gb=8)
    assert "Tier: gpu8" in r.stdout and "image-to-video not available: Wan2.2 model files missing" in r.stdout


# -- the CPU fallback: Ken Burns from your own picture, exact frames, regenerate and take history ------------
@needs_ffmpeg
def test_ken_burns_regenerate_and_put_an_old_take_back(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01", "duration_s": 1.5, "camera": {"shot_size": "WS", "angle": "eye", "lens_mm": 24,
                                                                               "movement": "pan"}}], fps=25)
    still = proj / "gen" / "video" / "S01-01.png"  # an imported picture (director_import_asset puts it here)
    still.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360", "-frames:v", "1", str(still)], check=True)
    cat, models = _small_catalogue(tmp_path), tmp_path / "models"
    r = _run(sl, models, cat, "--stage", "clips")
    assert r.returncode == 0, r.stdout + r.stderr
    clip = proj / "gen" / "video" / "S01-01.mp4"
    assert _frames(clip) == 38  # round(1.5 s x 25 fps), frame-exact
    side = json.loads(clip.with_suffix(".json").read_text(encoding="utf-8"))
    assert side["method"] == "kenburns" and side["move"] == "pan" and side["ai_generated"] is False
    first = clip.read_bytes()
    r = _run(sl, models, cat, "--stage", "clips")
    assert "nothing to make" in r.stdout and clip.read_bytes() == first  # done shots are skipped
    r = _run(sl, models, cat, "--stage", "clips", "--shots", "S01-01", "--regenerate")
    assert r.returncode == 0, r.stderr
    kept = proj / "gen" / "video" / "versions" / "S01-01.v1.mp4"
    assert kept.read_bytes() == first and (proj / "gen" / "video" / "versions" / "S01-01.v1.json").is_file()
    r = _run(sl, models, cat, "--shots", "S01-01", "--use-version", "1")
    assert r.returncode == 0 and clip.read_bytes() == first
    assert (proj / "gen" / "video" / "versions" / "S01-01.v2.mp4").is_file()  # the take it replaced is kept too
    r = _run(sl, models, cat, "--shots", "S01-01,S01-02", "--seed", "5")
    assert r.returncode == 2 and "unknown shot" in r.stderr


@pytest.mark.parametrize("move", ["dolly_in", "dolly_out", "pan", "tilt", "orbit", "hold"])
def test_every_camera_move_has_an_eased_ken_burns(move):
    sys.path.insert(0, str(SCRIPT.parent))
    import make_visuals as mv
    vf = mv.kenburns_filter(move, 1920, 1080, 24, 48)
    assert "zoompan=" in vf and "s=1920x1080" in vf and "d=1" in vf
    assert ("3-2*" in vf) == (move != "hold")  # smoothstep easing on every move
    assert mv.wan_frames(2, 49) == 49 and mv.wan_frames(4, 49) == 49 and mv.wan_frames(5, 121) == 121 and mv.wan_frames(0.3, 121) == 9


# -- the GPU path: FLUX.1-schnell stills, Wan2.2 image-to-video, fitted to the shot ---------------------------
@needs_ffmpeg
def test_8gb_gpu_makes_stills_then_image_to_video_per_clip(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01", "duration_s": 3}, {"shot_id": "S01-02", "duration_s": 2, "motion": "kenburns"}])
    cat, models, log = _small_catalogue(tmp_path), tmp_path / "models", tmp_path / "ev.jsonl"
    _models(models, cat, {"flux": "Q4_K_S", "wan": "Q4_K_M"})
    r = _run(sl, models, cat, "--stage", "all", gpu_gb=8, log=log)
    assert r.returncode == 0, r.stdout + r.stderr
    ev = _events(log)
    stills = [e for e in ev if e["event"] == "still"]
    assert [e["seed"] for e in stills] == [42, 42] and stills[0]["size"] == "1280x704" and stills[0]["steps"] == 4
    i2v = [e for e in ev if e["event"] == "i2v"]
    # the whole 3 s shot is made (73 frames) at the 8 GB draft size, in chained 49-frame segments: never slowed down to fit
    assert [e["frames"] for e in i2v] == [49, 25] and i2v[0]["size"] == "832x480" and i2v[0]["vae"] == "bfloat16"
    assert {"event": "gguf", "file": "Wan2.2-TI2V-5B-Q4_K_M.gguf"} in ev and {"event": "gguf", "file": "flux1-schnell-Q4_K_S.gguf"} in ev
    assert {"event": "placement", "pipe": "WanImageToVideoPipeline", "how": "to:cuda"} in ev  # 8 GB free: all on the GPU
    assert {"event": "placement", "pipe": "FluxPipeline", "how": "model_offload"} in ev
    clip = proj / "gen" / "video" / "S01-01.mp4"
    assert _frames(clip) == 72  # exactly the shot, at normal speed
    side = json.loads(clip.with_suffix(".json").read_text(encoding="utf-8"))
    assert side["method"] == "i2v" and side["slowed"] == 1.0 and side["held_s"] == 0 and side["licence"] == "Apache-2.0"
    assert "Wan2.2" in side["credit"] and side["segments"] == 2
    assert side["motion_score"] >= side["motion_min"] == 8.0 and side["low_motion"] is False and len(side["motion_tries"]) == 1
    assert side["prompt"].startswith("A violet orb glows") and "moves clearly" in side["prompt"]
    assert json.loads((proj / "gen" / "video" / "S01-02.json").read_text(encoding="utf-8"))["method"] == "kenburns"
    assert json.loads((proj / "gen" / "images" / "S01-01.json").read_text(encoding="utf-8"))["method"] == "flux"
    assert "PROGRESS S01-01 clip-step 40/40" in r.stdout and "MOTION S01-01 try 1" in r.stdout
    # regenerate one clip with a new prompt: new seed, previous take kept
    r = _run(sl, models, cat, "--stage", "clips", "--shots", "S01-01", "--regenerate", "--prompt", "orb spins faster",
             gpu_gb=8, log=log, FAKE_CUDA_FREE_GB="5")
    assert r.returncode == 0, r.stderr
    again = [e for e in _events(log) if e["event"] == "i2v"][2:]  # 5 GB free: 2 chained segments (seed + segment number)
    assert [e["seed"] for e in again] == [1042, 1043] and [e["frames"] for e in again] == [49, 25]
    assert (proj / "gen" / "video" / "versions" / "S01-01.v1.mp4").is_file()
    assert json.loads(clip.with_suffix(".json").read_text(encoding="utf-8"))["prompt"] == "orb spins faster"
    assert not list((proj / "gen" / "video").glob("*.try*.mp4"))  # spare takes are cleaned up
    assert [e for e in _events(log) if e["event"] == "placement"][-1]["how"] == "model_offload"  # less free memory


@needs_ffmpeg
def test_a_frozen_clip_is_made_again_with_a_stronger_prompt_then_marked_low_motion(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01", "duration_s": 2}])
    cat, models, log = _small_catalogue(tmp_path), tmp_path / "models", tmp_path / "ev.jsonl"
    _models(models, cat, {"flux": "Q4_K_S", "wan": "Q4_K_M"})
    r = _run(sl, models, cat, "--stage", "all", gpu_gb=8, log=log, FAKE_I2V_STILL="1")
    assert r.returncode == 0, r.stdout + r.stderr
    i2v = [e for e in _events(log) if e["event"] == "i2v"]
    assert [e["seed"] for e in i2v] == [42, 42 + 7919, 42 + 2 * 7919]  # first take + 2 retries, each a new seed
    side = json.loads((proj / "gen" / "video" / "S01-01.json").read_text(encoding="utf-8"))
    assert side["low_motion"] is True and side["motion_score"] < 8 and len(side["motion_tries"]) == 3
    assert [t["boosted"] for t in side["motion_tries"]] == [False, True, True]
    assert "LOW MOTION" in r.stdout and not list((proj / "gen" / "video").glob("*.try*.mp4"))
    r = _run(sl, models, cat, "--stage", "clips", "--regenerate", "--motion-retries", "0", gpu_gb=8, log=log, FAKE_I2V_STILL="1")
    assert r.returncode == 0 and len([e for e in _events(log) if e["event"] == "i2v"]) == 4  # no retries asked for


@needs_ffmpeg
def test_a_long_shot_is_made_in_segments_chained_from_the_last_frame(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01", "duration_s": 6}])
    cat, models, log = _small_catalogue(tmp_path), tmp_path / "models", tmp_path / "ev.jsonl"
    _models(models, cat, {"flux": "Q4_K_S", "wan": "Q4_K_M"})
    r = _run(sl, models, cat, "--stage", "all", "--segment-frames", "121", gpu_gb=8, log=log)
    assert r.returncode == 0, r.stdout + r.stderr
    assert [e["frames"] for e in _events(log) if e["event"] == "i2v"] == [121, 25]  # 145 frames, 6 s
    clip = proj / "gen" / "video" / "S01-01.mp4"
    side = json.loads(clip.with_suffix(".json").read_text(encoding="utf-8"))
    assert side["segments"] == 2 and side["frames"] == 145 and side["slowed"] == 1.0 and _frames(clip) == 144
    sys.path.insert(0, str(SCRIPT.parent))
    import make_visuals as mv
    for total in (49, 121, 122, 145, 241, 300):
        segs = mv.split_frames(total, 121)
        assert all((n - 1) % 4 == 0 and n <= 121 for n in segs) and sum(segs) - len(segs) + 1 >= total


@needs_ffmpeg
def test_little_free_video_memory_makes_shorter_chained_segments(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01", "duration_s": 4.35}])
    cat, models, log = _small_catalogue(tmp_path), tmp_path / "models", tmp_path / "ev.jsonl"
    _models(models, cat, {"flux": "Q4_K_S", "wan": "Q4_K_M"})
    r = _run(sl, models, cat, "--stage", "all", gpu_gb=8, log=log, FAKE_CUDA_FREE_GB="3.3")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Only 3.3 GB of video memory is free" in r.stdout
    assert [e["frames"] for e in _events(log) if e["event"] == "i2v"] == [49, 49, 9]  # 105 frames in 3 chained segments
    side = json.loads((proj / "gen" / "video" / "S01-01.json").read_text(encoding="utf-8"))
    assert side["segments"] == 3 and side["frames"] == 105 and side["slowed"] == 1.0
    log.unlink()
    r = _run(sl, models, cat, "--stage", "clips", "--regenerate", "--segment-frames", "121", gpu_gb=8, log=log, FAKE_CUDA_FREE_GB="3.3")
    assert [e["frames"] for e in _events(log) if e["event"] == "i2v"] == [105]  # an explicit size wins


@needs_ffmpeg
def test_a_failed_image_to_video_falls_back_to_ken_burns(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01"}])
    cat, models = _small_catalogue(tmp_path), tmp_path / "models"
    _models(models, cat, {"flux": "Q4_K_S", "wan": "Q4_K_M"})
    r = _run(sl, models, cat, "--stage", "all", gpu_gb=8, FAKE_I2V_FAIL="1")
    assert r.returncode == 8 and "image-to-video failed" in r.stdout
    side = json.loads((proj / "gen" / "video" / "S01-01.json").read_text(encoding="utf-8"))
    assert side["method"] == "kenburns" and _frames(proj / "gen" / "video" / "S01-01.mp4") == 48


# -- the app tools: background job, progress, regenerate one shot -------------------------------------------
@needs_ffmpeg
def test_make_visuals_tool_runs_in_the_background_and_regenerates_one_shot(monkeypatch):
    monkeypatch.setattr(eng, "_hw", lambda: {"ram_gb": 16})
    monkeypatch.setenv("MEWLITH_DIRECTOR_VISUAL_PYTHON", sys.executable)
    ws = sandbox.default_root()
    ws.mkdir(parents=True, exist_ok=True)
    proj = ws / "Vis"
    _shotlist(proj, [{"shot_id": "S01-01"}])
    still = proj / "gen" / "video" / "S01-01.png"
    still.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=violet:s=320x180", "-frames:v", "1", str(still)], check=True)
    info = _tool("director_visuals")(CTX, shotlist="Vis/script/shotlist.json")
    assert "Tier: **cpu**" in info and "S01-01: picture gen/video/S01-01.png, motion kenburns" in info

    def wait():
        for _ in range(600):
            if dv.job().get("state") != "running":
                return dv.job()
            time.sleep(0.05)
        raise AssertionError("job did not finish")

    out = _tool("director_make_visuals")(CTX, shotlist="Vis/script/shotlist.json", stage="clips")
    assert "Started in the background" in out
    assert wait()["state"] == "done"
    assert (proj / "gen" / "video" / "S01-01.mp4").is_file()
    out = _tool("director_regenerate_clip")(CTX, shotlist="Vis/script/shotlist.json", shot="S01-01", seed=7)
    assert "previous take is kept" in out and wait()["state"] == "done"
    assert (proj / "gen" / "video" / "versions" / "S01-01.v1.mp4").is_file()
    assert "Stopped" not in _tool("director_visuals_cancel")(CTX)


@needs_ffmpeg
def test_low_free_memory_streams_flux_and_size_makes_a_faster_draft(tmp_path):
    proj = tmp_path / "Ad"
    sl = _shotlist(proj, [{"shot_id": "S01-01", "duration_s": 2}])
    cat, models, log = _small_catalogue(tmp_path), tmp_path / "models", tmp_path / "ev.jsonl"
    _models(models, cat, {"flux": "Q4_K_S", "wan": "Q4_K_M"})
    r = _run(sl, models, cat, "--stage", "all", "--size", "832x480", gpu_gb=8, log=log, FAKE_CUDA_FREE_GB="2")
    assert r.returncode == 0, r.stdout + r.stderr
    ev = _events(log)
    assert {"event": "placement", "pipe": "FluxPipeline", "how": "group_offload"} in ev  # no room: stream blocks, no spill
    assert [e for e in ev if e["event"] == "i2v"][0]["size"] == "832x480"
    assert [e for e in ev if e["event"] == "still"][0]["size"] == "1280x704"  # stills keep full size
    assert "PROGRESS S01-01 still-step 4/4" in r.stdout
    side = json.loads((proj / "gen" / "images" / "S01-01.json").read_text(encoding="utf-8"))
    assert side["placement"] == "group offload"
    assert _frames(proj / "gen" / "video" / "S01-01.mp4") == 48
    for bad in ("810x480", "100x100", "big"):
        r = _run(sl, models, cat, "--stage", "clips", "--size", bad, gpu_gb=8, log=log)
        assert r.returncode == 2 and "--size" in r.stderr


def test_a_numpy_last_frame_becomes_a_pil_image_for_the_next_segment():
    """numpy arrays also have .resize(), so the chain must test for dtype: the pipeline wants PIL (found on a real run)."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("PIL")
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_visuals_under_test", SCRIPT)
    mv = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec.loader.exec_module(mv)
    finally:
        sys.path.pop(0)
    from PIL import Image
    out = mv._to_pil(np.zeros((8, 8, 3), dtype="float32"))
    assert isinstance(out, Image.Image) and out.size == (8, 8)
    assert mv._to_pil(out) is out

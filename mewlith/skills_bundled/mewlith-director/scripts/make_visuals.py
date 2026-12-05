#!/usr/bin/env python3
"""Pictures and motion for every shot, made on this computer: stills (FLUX.1-schnell) and per-clip
image-to-video (Wan2.2 TI2V-5B), with Ken Burns / parallax motion as the CPU-only fallback.

Stages (each skips shots that are already done, unless --regenerate):
  plan    which method each shot gets on this computer, and why (writes gen/visuals.json; no model loaded)
  stills  gen/images/<shot>.png for 'generate' shots with no picture yet (FLUX.1-schnell, local GPU)
  clips   gen/video/<shot>.mp4: image-to-video (Wan2.2 TI2V-5B) on an NVIDIA GPU, else Ken Burns from the still
  all     stills, then clips

Hardware tiers (--tier auto picks from the GPU): cpu (Ken Burns, pictures from you or the copy-ready prompts),
gpu8 (6-11 GB: Q4 GGUF models at 832x480), gpu12 and gpu24 (Q8 at 1280x704). Every clip is made as long as its shot:
up to 121 frames (5 s) per segment, and longer shots are chained segment by segment from the last frame. Clips are
never slowed down (that is what made motion look frozen); a clip that still comes up short holds its last frame.
Motion check: every image-to-video take is scored (motion_check.py: subject motion with the camera move taken out).
Below --motion-min (default 8) it is made again with a stronger motion prompt and a new seed, up to --motion-retries
times (default 2); the best take is kept and marked low_motion in its sidecar when none passes.
Regenerate one clip: --shots S01-02 --regenerate [--seed N] [--prompt "..."] [--method kenburns|i2v]. The
previous take is kept in gen/video/versions/ (and gen/images/versions/); --use-version N puts an old take back.

Never downloads anything: models are read from --models-dir with Hugging Face's offline switches on (the app's
approval-gated, SHA-256-pinned download puts them there). Every take writes a sidecar <shot>.json (method,
model, seed, prompt, timings) for the credits and the AI label.

Exit codes: 0 done, 2 bad input, 5 some shots still need a picture (copy-ready prompts printed),
6 a requested engine or model is missing (steps printed), 8 the engine failed (Ken Burns was used instead).

Usage: make_visuals.py script/shotlist.json --stage plan|stills|clips|all [--project DIR] [--models-dir DIR]
       [--shots S01-01,S01-02] [--tier auto|cpu|gpu8|gpu12|gpu24] [--method auto|i2v|kenburns]
       [--regenerate] [--seed N] [--prompt TEXT] [--max-frames N] [--steps N] [--size WxH] [--use-version N] [--json]
--size makes smaller, faster draft clips (e.g. 832x480; multiples of 32), still fitted to the shot.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ASPECTS, all_shots, die, load_json, run  # noqa: E402
import _registry as R  # noqa: E402
from _engines import ENGINE_FAILED, NO_ENGINE, NOT_COVERED, check_files, offline_env  # noqa: E402
import motion_check  # noqa: E402

CATALOGUE = Path(__file__).resolve().parent.parent / "data" / "visual_models.json"
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
STILL_SIZE = {"16:9": (1280, 704), "9:16": (704, 1280), "1:1": (1024, 1024), "4:5": (896, 1120)}
MOVE_WORDS = {"static": "locked-off camera, subtle natural motion", "pan": "slow pan", "tilt": "slow tilt", "dolly_in": "slow push-in",
              "dolly_out": "slow pull-back", "truck": "slow sideways tracking move", "pedestal": "slow vertical rise",
              "handheld": "subtle handheld", "orbit": "slow orbit around the subject", "zoom_in": "slow zoom in",
              "zoom_out": "slow zoom out", "crane": "slow crane up", "tracking": "tracking shot following the subject"}
PACKAGES = ("torch", "diffusers", "transformers", "gguf", "accelerate", "sentencepiece")


def log(*a: object) -> None:
    print(*a, flush=True)


def progress(shot: str, stage: str, i: int, n: int) -> None:
    log(f"PROGRESS {shot} {stage} {i}/{n}")


# -- hardware and readiness -----------------------------------------------------------------------
def tier_for(vram_gb: float) -> str:
    if vram_gb >= 20:
        return "gpu24"
    if vram_gb >= 12:
        return "gpu12"
    if vram_gb >= 6:
        return "gpu8"
    return "cpu"


def detect() -> dict:
    """GPU facts from PyTorch when it is installed with CUDA; otherwise CPU only."""
    if importlib.util.find_spec("torch") is None:
        return {"gpu": None, "vram_gb": 0.0, "free_gb": 0.0, "why": "PyTorch is not installed in this Python"}
    import torch
    if not torch.cuda.is_available():
        return {"gpu": None, "vram_gb": 0.0, "free_gb": 0.0, "why": "no NVIDIA GPU visible to PyTorch (CUDA)"}
    p = torch.cuda.get_device_properties(0)
    free = torch.cuda.mem_get_info()[0] if hasattr(torch.cuda, "mem_get_info") else p.total_memory
    return {"gpu": p.name, "vram_gb": round(p.total_memory / 2**30, 2), "free_gb": round(free / 2**30, 2), "why": ""}


def packages_missing() -> list[str]:
    return [m for m in PACKAGES if importlib.util.find_spec(m) is None]


def model_problems(cat: dict, models: Path, key: str, quant: str) -> list[str]:
    try:
        R.check(key)  # licence gate (data/engine_registry.json): a refused engine is never "ready"
    except R.LicenceRefused as exc:
        return [f"licence gate: {exc}"]
    m = cat[key]
    bad = check_files(models / m["base"]["id"], m["base"]["files"])
    q = m["quants"][quant]
    bad += check_files(models / q["id"], q["files"])
    return bad


# -- shots, pictures, takes -------------------------------------------------------------------------
def find_still(proj: Path, sid: str) -> Path | None:
    for d in ("gen/video", "gen/images"):
        for ext in IMG_EXT:
            p = proj / d / f"{sid}{ext}"
            if p.is_file():
                return p
    return None


def clip_path(proj: Path, sid: str) -> Path:
    return proj / "gen" / "video" / f"{sid}.mp4"


def next_version(folder: Path, sid: str) -> int:
    return 1 + max([int(p.stem.rsplit(".v", 1)[1]) for p in folder.glob(f"{sid}.v*.*") if p.stem.rsplit(".v", 1)[-1].isdigit()] or [0])


def archive(path: Path) -> int:
    """Move the current take (and its sidecar) to versions/<shot>.vN.*; returns N (0 if there was nothing)."""
    if not path.is_file():
        return 0
    vdir = path.parent / "versions"
    vdir.mkdir(parents=True, exist_ok=True)
    n = next_version(vdir, path.stem)
    path.replace(vdir / f"{path.stem}.v{n}{path.suffix}")
    side = path.with_suffix(".json")
    if side.is_file():
        side.replace(vdir / f"{path.stem}.v{n}.json")
    return n


def take_seed(shot: dict, version: int, explicit: int | None) -> int:
    if explicit is not None:
        return int(explicit)
    return int(shot.get("seed", 0)) + 1000 * version


def still_prompt(shot: dict, style: str) -> str:
    return ", ".join(x for x in [shot.get("image_prompt") or shot["action"], style] if x)


MOTION_WORDS = "natural continuous movement, the subject moves clearly and visibly from the first frame to the last"
MOTION_BOOST = ("strong clearly visible motion throughout, the subject keeps moving: walking, stepping, turning, "
                "hair and fur moving in the wind, nothing stays still")


def video_prompt(shot: dict, boost: int = 0) -> str:
    """Subject action first (what moves, and how), then the camera move, then the general motion words.
    boost 1+ (a retry after a low motion score) adds a stronger motion instruction."""
    cam = shot.get("camera", {}).get("movement", "static")
    parts = [shot.get("video_prompt", ""), shot["action"], MOVE_WORDS.get(cam, ""), MOTION_WORDS]
    if boost:
        parts.insert(0, MOTION_BOOST)
    return ", ".join(x for x in parts if x)


def style_of(proj: Path) -> str:
    sb = proj / "script" / "style_bible.json"
    if not sb.is_file():
        return ""
    d = load_json(sb)
    return "; ".join(x for x in [d.get("visual_style", ""), f"lighting: {d['lighting']}" if d.get("lighting") else ""] if x)


def plan(sl: dict, proj: Path, cat: dict, models: Path, tier: str, a: argparse.Namespace) -> list[dict]:
    t = cat["tiers"][tier]
    want = set(a.shots or [])
    miss_pkgs = packages_missing()
    flux_q = (t.get("stills") or {}).get("quant")
    wan_q = (t.get("i2v") or {}).get("quant")
    flux_bad = model_problems(cat, models, "flux", flux_q) if flux_q else ["no local stills on this tier"]
    wan_bad = model_problems(cat, models, "wan", wan_q) if wan_q else ["no image-to-video on this tier"]
    rows = []
    for sh in all_shots(sl):
        sid = sh["shot_id"]
        if want and sid not in want:
            continue
        row = {"shot_id": sid, "source": sh["source"], "duration_s": sh["duration_s"]}
        if sh["source"] != "generate":
            row.update(method="edit", why="footage and graphics shots are cut and titled in the edit (assemble, brand kit)")
            rows.append(row)
            continue
        still = find_still(proj, sid)
        motion = a.method if a.method != "auto" else sh.get("motion", "auto")
        if motion == "auto":
            motion = "i2v" if t["motion"] == "i2v" else "kenburns"
        i2v_ready = tier != "cpu" and not wan_bad and not miss_pkgs
        if motion == "i2v" and not i2v_ready:
            why_not = ("this computer's tier has no image-to-video" if tier == "cpu" else
                       "Python packages missing: " + ", ".join(miss_pkgs) if miss_pkgs else "Wan2.2 model files missing: " + "; ".join(wan_bad[:3]))
            row["i2v_unavailable"] = why_not
            motion = "kenburns" if a.method != "i2v" else "i2v"
        stills_ready = bool(flux_q) and not flux_bad and not miss_pkgs
        row.update(still=str(still.relative_to(proj)) if still else None, motion=motion,
                   still_from="yours" if still else ("flux" if stills_ready else "needed"),
                   done=clip_path(proj, sid).is_file())
        if not still and not stills_ready:
            row["why_no_still"] = ("this computer's tier has no local image model" if not flux_q else
                                   "Python packages missing: " + ", ".join(miss_pkgs) if miss_pkgs else
                                   "FLUX.1-schnell files missing: " + "; ".join(flux_bad[:3]))
        rows.append(row)
    return rows


# -- engines --------------------------------------------------------------------------------------
class Flux:
    """FLUX.1-schnell: GGUF transformer on the GPU, both text encoders on the CPU once for all prompts."""

    def __init__(self, cat: dict, models: Path, tier: dict, free_gb: float = 0.0) -> None:
        self.cat, self.models, self.t, self.free_gb = cat["flux"], models, tier["stills"], free_gb

    def make(self, jobs: list[dict]) -> None:
        import torch
        from diffusers import FluxPipeline, FluxTransformer2DModel, GGUFQuantizationConfig
        base = self.models / self.cat["base"]["id"]
        q = self.cat["quants"][self.t["quant"]]
        gguf = self.models / q["id"] / next(iter(q["files"]))
        t0 = time.time()
        pipe = FluxPipeline.from_pretrained(str(base), transformer=None, torch_dtype=torch.bfloat16, local_files_only=True)  # nosec B615 - local pinned folder
        embeds = []
        with torch.no_grad():
            for j in jobs:
                pe, pooled, _ids = pipe.encode_prompt(prompt=j["prompt"], prompt_2=j["prompt"], device="cpu",
                                                      max_sequence_length=self.cat["max_sequence_length"])
                embeds.append((pe, pooled))
        pipe.text_encoder = pipe.text_encoder_2 = None
        tr = FluxTransformer2DModel.from_single_file(str(gguf), quantization_config=GGUFQuantizationConfig(compute_dtype=torch.bfloat16),
                                                     config=str(base), subfolder="transformer", torch_dtype=torch.bfloat16)
        pipe.transformer = tr
        # Model offload moves the whole transformer onto the GPU; when it plus working memory does not fit (an 8 GB
        # card with the 6.8 GB Q4 file), Windows spills into shared memory and a still takes many minutes. Then
        # stream the blocks instead (group offload): slower per step than "all on the GPU", far faster than a spill.
        model_gb = int(q["files"][next(iter(q["files"]))]["size"]) / 2**30
        if self.t["offload"] == "none":
            placement = "all on GPU"
            pipe.to("cuda")
        elif self.free_gb >= model_gb + 2.5:
            placement = "model offload"
            pipe.enable_model_cpu_offload()
        else:
            # Block-by-block group offload (GGUF weights cannot use accelerate's sequential offload).
            placement = "group offload"
            pipe.transformer.enable_group_offload(onload_device=torch.device("cuda"), offload_device=torch.device("cpu"),
                                                  offload_type="block_level", num_blocks_per_group=1)
            pipe.vae.to("cuda")
        load_s = round(time.time() - t0, 1)
        for n, (j, (pe, pooled)) in enumerate(zip(jobs, embeds), 1):
            progress(j["shot_id"], "still", n, len(jobs))
            t1 = time.time()
            def cb(_p, i, _t, kw, j=j):
                progress(j["shot_id"], "still-step", i + 1, self.cat["steps"])
                return kw

            img = pipe(prompt_embeds=pe.to("cuda", torch.bfloat16), pooled_prompt_embeds=pooled.to("cuda", torch.bfloat16),
                       width=j["width"], height=j["height"], num_inference_steps=self.cat["steps"],
                       guidance_scale=self.cat["guidance_scale"], generator=torch.Generator("cpu").manual_seed(j["seed"]),
                       callback_on_step_end=cb).images[0]
            img.save(j["out"])
            j["result"] = {"method": "flux", "model": f"{self.cat['name']} {self.t['quant']} GGUF", "seed": j["seed"],
                           "prompt": j["prompt"], "seconds": round(time.time() - t1, 1), "load_s": load_s, "placement": placement,
                           "credit": self.cat["credit"], "licence": self.cat["licence"], "ai_generated": True}


class Wan:
    """Wan2.2 TI2V-5B image-to-video: UMT5 text encoder on the CPU once, GGUF transformer and VAE on the GPU
    (all on the GPU when it has room, else model offload). Prompt embeddings are moved to the GPU before the
    call (the transformer casts the time embedding to the text embedding's device)."""

    def __init__(self, cat: dict, models: Path, tier: dict, free_gb: float, seg_override: int = 0) -> None:
        self.cat, self.models, self.t, self.free_gb, self.seg_override = cat["wan"], models, tier["i2v"], free_gb, seg_override

    def make(self, jobs: list[dict]) -> None:
        import torch
        from diffusers import AutoencoderKLWan, GGUFQuantizationConfig, WanImageToVideoPipeline, WanTransformer3DModel
        from diffusers.utils import export_to_video, load_image
        from transformers import AutoTokenizer, UMT5EncoderModel
        base = self.models / self.cat["base"]["id"]
        q = self.cat["quants"][self.t["quant"]]
        gguf = self.models / q["id"] / next(iter(q["files"]))
        t0 = time.time()
        tok = AutoTokenizer.from_pretrained(str(base), subfolder="tokenizer", local_files_only=True)  # nosec B615 - local pinned folder
        te = UMT5EncoderModel.from_pretrained(str(base), subfolder="text_encoder", torch_dtype=torch.bfloat16, local_files_only=True)  # nosec B615

        def enc(text: str):
            ids = tok([text], padding="max_length", max_length=512, truncation=True, add_special_tokens=True,
                      return_attention_mask=True, return_tensors="pt")
            with torch.no_grad():
                h = te(ids.input_ids, ids.attention_mask).last_hidden_state
            n = int(ids.attention_mask.sum())
            h = h[:, :n]
            return torch.cat([h, h.new_zeros(1, 512 - n, h.size(2))], 1)

        neg = enc(self.cat["negative_prompt"])
        embeds = [[enc(p) for p in j["prompts"]] for j in jobs]
        del te
        enc_s = round(time.time() - t0, 1)
        vae_dtype = torch.bfloat16 if self.t["vae"] == "bfloat16" else torch.float32
        tr = WanTransformer3DModel.from_single_file(str(gguf), quantization_config=GGUFQuantizationConfig(compute_dtype=torch.bfloat16),
                                                    config=str(base), subfolder="transformer", torch_dtype=torch.bfloat16)
        vae = AutoencoderKLWan.from_pretrained(str(base), subfolder="vae", torch_dtype=vae_dtype, local_files_only=True)  # nosec B615
        pipe = WanImageToVideoPipeline.from_pretrained(str(base), transformer=tr, vae=vae, text_encoder=None, tokenizer=None,  # nosec B615
                                                       image_encoder=None, image_processor=None, torch_dtype=torch.bfloat16,
                                                       local_files_only=True)
        placement = "all on GPU" if self.free_gb >= float(self.t["all_on_gpu_free_gb"]) else "model offload"
        if placement == "all on GPU":
            pipe.to("cuda")
        else:
            pipe.enable_model_cpu_offload()
        if hasattr(pipe.vae, "enable_tiling"):
            pipe.vae.enable_tiling()
        seg_cap = int(self.seg_override or self.t.get("segment_frames") or self.cat.get("segment_frames", 121))
        if not self.seg_override and self.free_gb and self.free_gb < float(self.t.get("long_segment_free_gb", 5.5)):
            # little free video memory (other programs hold it): a long segment would spill into system memory and run
            # 40x slower (measured: 686 s per step at 105 frames with 3.3 GB free). Shorter segments, chained.
            seg_cap = min(seg_cap, 49)
            log(f"Only {self.free_gb} GB of video memory is free: making clips in chained segments of at most {seg_cap} frames")
        for n, (j, pes) in enumerate(zip(jobs, embeds), 1):
            progress(j["shot_id"], "clip", n, len(jobs))
            tries, best = [], None
            for attempt in range(1 + max(0, int(j.get("retries", 0)))):
                t1, steps_at = time.time(), []
                if hasattr(torch.cuda, "reset_peak_memory_stats"):
                    torch.cuda.reset_peak_memory_stats()
                w, h = j["width"], j["height"]
                seed = j["seed"] + 7919 * attempt
                pe = pes[min(attempt, len(pes) - 1)]
                image = load_image(j["image"]).resize((w, h))
                frames: list = []
                segs = split_frames(j["frames"], seg_cap)
                for k, nf in enumerate(segs):
                    def cb(_p, i, _t, kw, j=j, steps_at=steps_at, k=k):
                        steps_at.append(time.time())
                        progress(j["shot_id"], "clip-step", k * j["steps"] + i + 1, j["steps"] * len(segs))
                        return kw
                    out = pipe(image=image, prompt_embeds=pe.to("cuda", torch.bfloat16),
                               negative_prompt_embeds=neg.to("cuda", torch.bfloat16), height=h, width=w, num_frames=nf,
                               num_inference_steps=j["steps"], guidance_scale=self.cat["guidance_scale"],
                               generator=torch.Generator("cpu").manual_seed(seed + k), callback_on_step_end=cb).frames[0]
                    frames += list(out if not frames else out[1:])  # the next segment starts on this one's last frame
                    image = _to_pil(out[-1])  # numpy frames have .resize() too, so test the type, not the attribute
                raw = Path(j["raw"]).with_name(f"{j['shot_id']}.try{attempt}.mp4")
                export_to_video(frames, str(raw), fps=self.cat["fps"])
                try:
                    ms = motion_check.score(str(raw))
                except (RuntimeError, OSError) as exc:
                    ms = {"score": None, "error": str(exc)[:200]}
                rec = {"attempt": attempt + 1, "seed": seed, "motion_score": ms.get("score"), "frames": len(frames),
                       "segments": len(segs), "seconds": round(time.time() - t1, 1), "boosted": attempt > 0,
                       "s_per_step": round((steps_at[-1] - steps_at[0]) / (len(steps_at) - 1), 2) if len(steps_at) > 2 else None,
                       "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2) if hasattr(torch.cuda, "max_memory_allocated") else None,
                       "raw": str(raw)}
                tries.append(rec)
                log(f"MOTION {j['shot_id']} try {attempt + 1}: score {rec['motion_score']} (need {j['motion_min']})")
                if best is None or (rec["motion_score"] or 0) > (best["motion_score"] or 0):
                    best = rec
                if rec["motion_score"] is None or rec["motion_score"] >= j["motion_min"]:
                    break
            for r in tries:
                if r is not best:
                    Path(r["raw"]).unlink(missing_ok=True)
            shutil.move(best["raw"], j["raw"])
            j["result"] = {"method": "i2v", "model": f"{self.cat['name']} {self.t['quant']} GGUF", "placement": placement,
                           "seed": best["seed"], "prompt": j["prompts"][min(best["attempt"] - 1, len(j["prompts"]) - 1)],
                           "frames": best["frames"], "segments": best["segments"], "size": f"{j['width']}x{j['height']}",
                           "steps": j["steps"], "seconds": round(sum(r["seconds"] for r in tries), 1), "text_encoder_s": enc_s,
                           "s_per_step": best["s_per_step"], "peak_vram_gb": best["peak_vram_gb"],
                           "motion_score": best["motion_score"], "motion_min": j["motion_min"],
                           "low_motion": best["motion_score"] is not None and best["motion_score"] < j["motion_min"],
                           "motion_tries": [{k: r[k] for k in ("attempt", "seed", "motion_score", "boosted", "seconds")} for r in tries],
                           "credit": self.cat["credit"], "licence": self.cat["licence"], "ai_generated": True}


def _to_pil(frame):
    if not hasattr(frame, "dtype"):  # already a PIL image (numpy arrays have .resize() too, so test for dtype)
        return frame
    from PIL import Image
    import numpy as np
    arr = np.asarray(frame)
    if arr.dtype != np.uint8:
        arr = (np.clip(arr, 0, 1) * 255).astype("uint8")
    return Image.fromarray(arr)


def split_frames(total: int, cap: int) -> list[int]:
    """Segments (each 4n+1 frames, at most cap) that chain to `total` frames: each later segment repeats the previous
    one's last frame as its first, so the sum is total + (segments - 1)."""
    cap = max(5, ((int(cap) - 1) // 4) * 4 + 1)
    if total <= cap:
        return [total]
    segs, left = [], total
    while left > 0:
        if not segs:
            nf = min(cap, left)
            left -= nf
        else:
            nf = min(cap, left + 1)
            nf = max(5, 4 * -(-(nf - 1) // 4) + 1)
            nf = min(nf, cap)
            left -= nf - 1
        segs.append(nf)
    return segs


# -- ffmpeg motion ----------------------------------------------------------------------------------
def kenburns_filter(move: str, w: int, h: int, fps: int, frames: int) -> str:
    """Eased Ken Burns / parallax-style move on a still, chosen from the shot's camera movement."""
    n1 = max(1, frames - 1)
    t = f"(on/{n1})"
    e = f"({t}*{t}*(3-2*{t}))"  # smoothstep easing
    cx, cy = "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    if move in ("dolly_out", "zoom_out"):
        z, x, y = f"1.15-0.15*{e}", cx, cy
    elif move in ("pan", "truck", "tracking"):
        z, x, y = "1.12", f"(iw-iw/zoom)*{e}", cy
    elif move in ("tilt", "pedestal", "crane"):
        z, x, y = "1.12", cx, f"(ih-ih/zoom)*(1-{e})"
    elif move in ("orbit", "handheld"):
        z, x, y = f"1.06+0.06*{e}", f"(iw-iw/zoom)*(0.35+0.3*{e})", cy
    elif move == "hold":
        z, x, y = "1.0", cx, cy
    else:  # static, dolly_in, zoom_in: slow push-in
        z, x, y = f"1+0.12*{e}", cx, cy
    return (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
            f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={w}x{h}:fps={fps},setsar=1,format=yuv420p")


def kenburns(still: Path, out: Path, move: str, w: int, h: int, fps: int, frames: int) -> None:
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(fps), "-i", still,
         "-vf", kenburns_filter(move, w, h, fps, frames), "-frames:v", str(frames), "-an",
         "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(fps), out])


def fit_clip(raw: Path, out: Path, fps: int, frames: int, src_fps: int, src_frames: int, allow_slow: bool = False) -> float:
    """Fill the shot at normal speed (a clip that is short holds its last frame). Slowing down (up to 2x,
    frame-blended) only with allow_slow: it smears motion until a walking animal looks frozen. Returns the slow-down."""
    want, have = frames / fps, src_frames / src_fps
    factor = min(2.0, max(1.0, want / have)) if allow_slow else 1.0
    vf = f"setpts={factor:.4f}*PTS"
    vf += f",minterpolate=fps={fps}:mi_mode=blend" if factor > 1.05 else f",fps={fps}"
    vf += f",tpad=stop_mode=clone:stop_duration={want + 1:.3f},trim=end_frame={frames},setpts=PTS-STARTPTS,format=yuv420p"
    run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-vf", vf, "-frames:v", str(frames), "-an",
         "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(fps), out])
    return round(factor, 3)


def parse_size(text: str) -> tuple[int, int]:
    """WxH for Wan: both sides multiples of 32, 256 to 1280."""
    try:
        w, h = (int(x) for x in text.lower().split("x"))
    except ValueError:
        die("--size: WxH, e.g. 832x480")
    if not all(256 <= v <= 1280 and v % 32 == 0 for v in (w, h)):
        die("--size: each side 256 to 1280 and a multiple of 32 (e.g. 832x480, 1280x704)")
    return w, h


def wan_frames(duration_s: float, cap: int) -> int:
    """Frames for the whole shot at 24 fps, rounded UP to Wan's 4n+1. cap only limits a user's --max-frames; long
    shots are made in chained segments (split_frames), not cut short or slowed down."""
    want = max(5, round(duration_s * 24) + 1)
    n = 4 * -(-(want - 1) // 4) + 1
    return n if n <= cap else ((int(cap) - 1) // 4) * 4 + 1


# -- stages -----------------------------------------------------------------------------------------
def write_side(path: Path, data: dict) -> None:
    data = {**data, "made": time.strftime("%Y-%m-%d %H:%M:%S")}
    path.with_suffix(".json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def copy_prompts(rows: list[dict], shotlist: Path) -> None:
    for r in rows:
        log(f"\n{r['shot_id']} needs a picture ({r.get('why_no_still', '')}). Free-first options and the copy-ready prompt: "
            f"prompt_pack.py {shotlist} --shot {r['shot_id']} --kind image  (then import_asset.py puts the file in place)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shotlist")
    ap.add_argument("--stage", choices=["plan", "stills", "clips", "all"], default="plan")
    ap.add_argument("--project", default="")
    ap.add_argument("--models-dir", default="")
    ap.add_argument("--catalogue", default=str(CATALOGUE), help=argparse.SUPPRESS)
    ap.add_argument("--shots", default="")
    ap.add_argument("--tier", choices=["auto", "cpu", "gpu8", "gpu12", "gpu24"], default="auto")
    ap.add_argument("--method", choices=["auto", "i2v", "kenburns"], default="auto")
    ap.add_argument("--regenerate", action="store_true")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--prompt", default="")
    ap.add_argument("--max-frames", type=int, default=0, help="limit the frames of a clip (default: the whole shot)")
    ap.add_argument("--segment-frames", type=int, default=0, help="frames per generated segment (default: 121, or 49 when little video memory is free)")
    ap.add_argument("--motion-min", type=float, default=motion_check.THRESHOLD, help="motion score a take must reach")
    ap.add_argument("--motion-retries", type=int, default=2, help="new takes (stronger motion prompt, new seed) when below")
    ap.add_argument("--allow-slow", action="store_true", help="old behaviour: slow a short clip down (up to 2x) to fill the shot")
    ap.add_argument("--steps", type=int, default=0)
    ap.add_argument("--size", default="", help="clip size WxH for faster drafts, e.g. 832x480 (multiples of 32)")
    ap.add_argument("--use-version", type=int, default=0)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    offline_env()
    slp = Path(a.shotlist)
    sl = load_json(slp)
    proj = Path(a.project) if a.project else slp.resolve().parent.parent
    models = Path(a.models_dir) if a.models_dir else proj / "models"
    cat = load_json(Path(a.catalogue))
    a.shots = [s.strip() for s in a.shots.split(",") if s.strip()]
    known = {sh["shot_id"]: sh for sh in all_shots(sl)}
    unknown = [s for s in a.shots if s not in known]
    if unknown:
        die(f"unknown shot(s): {', '.join(unknown)}")
    if (a.prompt or a.seed is not None or a.use_version) and len(a.shots) != 1:
        die("--prompt, --seed and --use-version apply to one shot: give exactly one in --shots")
    a.size_wh = parse_size(a.size) if a.size else None
    if a.use_version:
        return use_version(proj, a.shots[0], a.use_version)
    hw = detect()
    tier = a.tier if a.tier != "auto" else tier_for(hw["vram_gb"])
    t = cat["tiers"][tier]
    rows = plan(sl, proj, cat, models, tier, a)
    report = {"tier": tier, "tier_label": t["label"], "tier_why": t["why"], "hardware": hw, "shots": rows}
    (proj / "gen").mkdir(parents=True, exist_ok=True)
    (proj / "gen" / "visuals.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    if a.stage == "plan":
        if a.json:
            log(json.dumps(report, indent=1, ensure_ascii=False))
        else:
            log(f"Tier: {tier} - {t['label']}. {t['why']}" + (f" ({hw['gpu']}, {hw['vram_gb']} GB, {hw['free_gb']} GB free)" if hw["gpu"] else f" ({hw['why']})"))
            for r in rows:
                if r.get("method") == "edit":
                    log(f"  {r['shot_id']}: {r['source']} - made in the edit")
                    continue
                extra = (f"; image-to-video not available: {r['i2v_unavailable']}" if r.get("i2v_unavailable") else "") + \
                        (f"; no picture: {r['why_no_still']}" if r.get("why_no_still") else "")
                log(f"  {r['shot_id']}: picture {r['still'] or ('FLUX.1-schnell' if r['still_from'] == 'flux' else 'NEEDED')}, "
                    f"motion {r['motion']}{' (done)' if r['done'] else ''}{extra}")
        return NOT_COVERED if any(r.get("still_from") == "needed" and not r.get("done") for r in rows) else 0
    code = 0
    gen_rows = [r for r in rows if r.get("method") != "edit"]
    if a.stage in ("stills", "all"):
        code = max(code, do_stills(gen_rows, known, proj, cat, models, t, sl, slp, a))
    if a.stage in ("clips", "all"):
        rows = plan(sl, proj, cat, models, tier, a)  # pictures may have been made just now
        code = max(code, do_clips([r for r in rows if r.get("method") != "edit"], known, proj, cat, models, t, sl, hw, a))
    return code


def do_stills(rows, known, proj, cat, models, t, sl, slp, a) -> int:
    todo = [r for r in rows if (a.regenerate or not r["still"]) and (r["still_from"] != "needed" or a.regenerate)]
    needed = [r for r in rows if r["still_from"] == "needed" and not r["done"]]
    if a.regenerate and t.get("stills") is None:
        log("This computer has no local image model; regenerate the picture with the copy-ready prompts instead.")
        copy_prompts([{**r, "why_no_still": "CPU-only tier"} for r in rows], slp)
        return NOT_COVERED
    if not todo:
        if needed:
            copy_prompts(needed, slp)
            return NOT_COVERED
        log("Stills: nothing to make (every shot has a picture).")
        return 0
    if packages_missing() or model_problems(cat, models, "flux", t["stills"]["quant"]):
        log("FLUX.1-schnell is not ready here: " + "; ".join((["packages: " + ", ".join(packages_missing())] if packages_missing() else [])
                                                         + model_problems(cat, models, "flux", t["stills"]["quant"])[:3]))
        copy_prompts(todo, slp)
        return NO_ENGINE
    style = style_of(proj)
    w, h = STILL_SIZE.get(sl.get("aspect", "16:9"), (1280, 704))
    jobs = []
    for r in todo:
        sh = known[r["shot_id"]]
        out = proj / "gen" / "images" / f"{r['shot_id']}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        version = archive(out) if a.regenerate else 0
        jobs.append({"shot_id": r["shot_id"], "out": str(out), "width": w, "height": h,
                     "prompt": a.prompt or still_prompt(sh, style), "seed": take_seed(sh, version, a.seed)})
    try:
        Flux(cat, models, t, float(detect().get("free_gb") or 0)).make(jobs)
    except Exception as exc:  # noqa: BLE001 - reported, nothing half-written
        log(f"ERROR: FLUX.1-schnell failed: {type(exc).__name__}: {str(exc)[:300]}")
        copy_prompts(todo, slp)
        return ENGINE_FAILED
    for j in jobs:
        write_side(Path(j["out"]), j["result"])
        log(f"OK still {j['shot_id']} -> {Path(j['out']).relative_to(proj)} (seed {j['seed']}, {j['result']['seconds']}s)")
    if needed:
        copy_prompts([r for r in needed if r not in todo], slp)
    return 0


def do_clips(rows, known, proj, cat, models, t, sl, hw, a) -> int:
    fps = int(sl.get("fps", 24))
    W, H = ASPECTS.get(sl.get("aspect", "16:9"), (1920, 1080))
    code = 0
    todo = [r for r in rows if a.regenerate or not r["done"]]
    i2v, kb = [], []
    for r in todo:
        if not r["still"]:
            log(f"SKIP {r['shot_id']}: no picture yet (make stills first, or import one)")
            code = max(code, NOT_COVERED)
            continue
        (i2v if r["motion"] == "i2v" else kb).append(r)
    if i2v and (t.get("i2v") is None or packages_missing() or model_problems(cat, models, "wan", t["i2v"]["quant"])):
        if a.method == "i2v":
            log("Image-to-video is not ready here: " + (r.get("i2v_unavailable") or "tier") + ". Making Ken Burns motion instead.")
            code = max(code, NO_ENGINE)
        kb, i2v = kb + i2v, []
    jobs = []
    for r in i2v:
        sh = known[r["shot_id"]]
        out = clip_path(proj, r["shot_id"])
        out.parent.mkdir(parents=True, exist_ok=True)
        version = archive(out) if out.is_file() else 0
        sizes = t["i2v"].get("size") or cat["wan"]["sizes"]
        sw, shh = a.size_wh or sizes.get(sl.get("aspect"), sizes["16:9" if W >= H else "9:16"])
        cap = a.max_frames or 100000  # the whole shot, in chained segments
        raw = proj / "gen" / "work" / f"{r['shot_id']}.wan.mp4"
        raw.parent.mkdir(parents=True, exist_ok=True)
        jobs.append({"shot_id": r["shot_id"], "image": str(proj / r["still"]), "raw": str(raw), "out": out,
                     "prompts": [a.prompt] + ([a.prompt + ", " + MOTION_BOOST] if a.motion_retries > 0 else []) if a.prompt
                     else [video_prompt(sh)] + ([video_prompt(sh, boost=1)] if a.motion_retries > 0 else []),
                     "seed": take_seed(sh, version, a.seed), "width": sw, "height": shh,
                     "frames": wan_frames(float(sh["duration_s"]), cap), "retries": a.motion_retries,
                     "motion_min": float(sh.get("motion_min") or a.motion_min),
                     "steps": a.steps or t["i2v"]["steps"], "duration_s": float(sh["duration_s"])})
    if jobs:
        try:
            Wan(cat, models, t, float(hw.get("free_gb") or 0), a.segment_frames).make(jobs)
        except Exception as exc:  # noqa: BLE001 - fall back to Ken Burns for the shots not done
            log(f"ERROR: image-to-video failed: {type(exc).__name__}: {str(exc)[:300]}. Making Ken Burns motion for the remaining shots instead.")
            code = max(code, ENGINE_FAILED)
        for j in jobs:
            if "result" not in j:
                kb.append(next(r for r in i2v if r["shot_id"] == j["shot_id"]))
                continue
            frames = round(j["duration_s"] * fps)
            got = int(j["result"]["frames"])
            slow = fit_clip(Path(j["raw"]), j["out"], fps, frames, cat["wan"]["fps"], got, a.allow_slow)
            held = round(max(0.0, frames / fps - got * slow / cat["wan"]["fps"]), 2)
            write_side(j["out"], {**j["result"], "slowed": slow, "held_s": held, "shot_frames": frames, "fps": fps, "still": j["image"]})
            Path(j["raw"]).unlink(missing_ok=True)
            log(f"OK clip {j['shot_id']} -> {j['out'].relative_to(proj)} (image-to-video, seed {j['seed']}, {j['result']['seconds']}s"
                + (f", slowed x{slow}" if slow > 1 else "") + f", motion {j['result']['motion_score']}"
                + (" LOW MOTION" if j["result"]["low_motion"] else "") + ")")
    for r in kb:
        sh = known[r["shot_id"]]
        out = clip_path(proj, r["shot_id"])
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.is_file():
            archive(out)
        move = "hold" if sh.get("motion") == "still" else sh.get("camera", {}).get("movement", "static")
        frames = round(float(sh["duration_s"]) * fps)
        t1 = time.time()
        progress(r["shot_id"], "kenburns", 1, 1)
        kenburns(proj / r["still"], out, move, W, H, fps, frames)
        write_side(out, {"method": "kenburns", "move": move, "still": r["still"], "frames": frames, "fps": fps,
                         "seconds": round(time.time() - t1, 1), "ai_generated": False,
                         **({"note": r["i2v_unavailable"]} if r.get("i2v_unavailable") else {})})
        log(f"OK clip {r['shot_id']} -> {out.relative_to(proj)} (Ken Burns {move}, {frames} frames)")
    if not todo:
        log("Clips: nothing to make (every shot has a clip; use --regenerate for a new take).")
    return code


def use_version(proj: Path, sid: str, n: int) -> int:
    vdir = proj / "gen" / "video" / "versions"
    src = vdir / f"{sid}.v{n}.mp4"
    if not src.is_file():
        have = sorted(p.name for p in vdir.glob(f"{sid}.v*.mp4")) if vdir.is_dir() else []
        die(f"no take {n} for {sid}" + (f"; takes kept: {', '.join(have)}" if have else ""))
    cur = clip_path(proj, sid)
    archive(cur)
    shutil.copy2(src, cur)
    side = vdir / f"{sid}.v{n}.json"
    if side.is_file():
        shutil.copy2(side, cur.with_suffix(".json"))
    log(f"OK {sid}: take {n} is the current clip again (the one it replaced is kept in versions/)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

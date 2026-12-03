#!/usr/bin/env python3
"""Run the IMAGE jobs from jobs.jsonl with FLUX.1-schnell via diffusers (local GPU).

NOT RUN on the authoring box (no GPU, no weights). The call follows the FLUX.1-schnell model card:
FluxPipeline, guidance_scale=0.0, num_inference_steps=4, max_sequence_length=256, seeded CPU generator.
Needs: pip install -U diffusers transformers accelerate sentencepiece protobuf torch ; accept the (auto-approved)
gate at https://huggingface.co/black-forest-labs/FLUX.1-schnell and `hf auth login`.
Low VRAM: --offload (enable_model_cpu_offload) or --sequential (slowest, least VRAM).
Character consistency: same seed + same character description in every prompt (done by gen_jobs.py); reference-image
conditioning needs ComfyUI / an IP-Adapter workflow - see reference/models.md.

Usage: run_flux_jobs.py gen/jobs.jsonl [--offload|--sequential] [--only S01-01] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jobs"); ap.add_argument("--offload", action="store_true"); ap.add_argument("--sequential", action="store_true")
    ap.add_argument("--only"); ap.add_argument("--use-text-only", action="store_true", help="also run shots that have reference images, text-only"); ap.add_argument("--skip-existing", action="store_true"); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    jobs = [j for j in map(json.loads, Path(a.jobs).read_text(encoding="utf-8").splitlines()) if j["kind"] == "image"]
    ref_jobs = [j for j in jobs if j.get("needs_reference_model")]
    if ref_jobs and not a.use_text_only:
        print("NOTE: shots with character reference images: text-only FLUX.1-schnell does NOT hold identity from a reference. "
              "Use a reference-conditioned model (FLUX.2-klein-4B / Qwen-Image-Edit, see reference/models.md) for these, or pass --use-text-only "
              "to accept description+seed consistency only.", file=sys.stderr)
        jobs = [j for j in jobs if not j.get("needs_reference_model")]
    if a.only:
        jobs = [j for j in jobs if j["shot_id"] == a.only]
    if a.dry_run:
        for j in jobs: print(f"[dry-run] {j['shot_id']} seed={j['seed']} {j['width']}x{j['height']} steps={j['steps']} -> {j['out']}\n    {j['prompt'][:140]}...")
        return 0
    try:
        import torch
        from diffusers import FluxPipeline
    except ImportError as e:
        print(f"missing dependency: {e}. See the docstring for the install line.", file=sys.stderr); return 2
    pipe = FluxPipeline.from_pretrained("black-forest-labs/FLUX.1-schnell", torch_dtype=torch.bfloat16)
    if a.sequential: pipe.enable_sequential_cpu_offload()
    elif a.offload or not torch.cuda.is_available(): pipe.enable_model_cpu_offload()
    else: pipe.to("cuda")
    for j in jobs:
        out = Path(j["out"])
        if a.skip_existing and out.exists(): continue
        out.parent.mkdir(parents=True, exist_ok=True)
        img = pipe(j["prompt"], guidance_scale=j["guidance_scale"], num_inference_steps=j["steps"], width=j["width"], height=j["height"],
                   max_sequence_length=256, generator=torch.Generator("cpu").manual_seed(int(j["seed"]))).images[0]
        img.save(out); print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Turn shot list + style bible into generation jobs (no GPU needed to run this planner).

Writes <outdir>/jobs.jsonl and <outdir>/wan_commands.sh :
  * one IMAGE job per 'generate' shot (graphics/footage shots are skipped; FLUX.1-schnell settings; prompt = style + character look + shot + camera words)
  * one VIDEO job per 'generate' shot (Wan2.2-TI2V-5B image-to-video, official generate.py command)
Sizes: images are multiples of 16 (FLUX); video sizes are the ones Wan2.2 TI2V-5B officially supports
(704*1280, 1280*704 - see reference/models.md). Clips are capped at 121 frames (5 s @ 24 fps); longer shots are
flagged to split. Then run: run_flux_jobs.py (images, local GPU) and bash wan_commands.sh (video, local GPU) -
or use ComfyUI / a hosted free Space with the same prompts and seeds (reference/hardware.md).

Usage: gen_jobs.py shotlist.json --style-bible style_bible.json --outdir gen/ [--wan-dir /path/to/Wan2.2]
"""
from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import all_shots, load_json  # noqa: E402

IMG_SIZE = {"9:16": (864, 1536), "16:9": (1536, 864), "1:1": (1024, 1024), "4:5": (896, 1120)}
WAN_SIZE = {"9:16": "704*1280", "16:9": "1280*704"}   # ti2v-5B supported sizes; 1:1 / 4:5 -> make 16:9 or 9:16 then crop
SHOT = {"ECU": "extreme close-up", "CU": "close-up", "MCU": "medium close-up", "MS": "medium shot", "MWS": "medium wide shot",
        "WS": "wide shot", "EWS": "extreme wide shot"}
MOVE = {"static": "locked-off camera", "pan": "slow pan", "tilt": "slow tilt", "dolly_in": "slow dolly in", "dolly_out": "slow dolly out",
        "truck": "lateral tracking move", "pedestal": "vertical pedestal move", "handheld": "subtle handheld", "orbit": "slow orbit around the subject",
        "zoom_in": "slow zoom in", "zoom_out": "slow zoom out", "crane": "crane up", "tracking": "tracking shot following the subject"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shotlist"); ap.add_argument("--style-bible", required=True); ap.add_argument("--outdir", default="gen")
    ap.add_argument("--project-root", default=".", help="folder the style bible's ref_images paths are relative to")
    ap.add_argument("--wan-dir", default="./Wan2.2"); ap.add_argument("--ckpt", default="./Wan2.2-TI2V-5B")
    a = ap.parse_args()
    sl, sb = load_json(Path(a.shotlist)), load_json(Path(a.style_bible))
    chars = {c["id"]: c for c in sb.get("characters", [])}
    out = Path(a.outdir); (out / "images").mkdir(parents=True, exist_ok=True); (out / "video").mkdir(parents=True, exist_ok=True)
    w, h = IMG_SIZE[sl["aspect"]]
    jobs, cmds, warns = [], ["#!/usr/bin/env bash", "set -euo pipefail", f"cd {shlex.quote(a.wan_dir)}"], []
    style = f"{sb['visual_style']}; lighting: {sb.get('lighting', '')}; palette: {', '.join(sb.get('palette', []))}"
    views = ["front view portrait, shoulders up, looking at camera", "three-quarter view portrait, shoulders up, slight smile",
             "full-body standing view, neutral pose"]
    for c in sb.get("characters", []):   # character reference sheet: made first, then used as the identity anchor
        for n, ref in enumerate(c.get("ref_images", [])):
            if (Path(a.project_root) / ref).exists():
                continue
            jobs.append({"kind": "image", "shot_id": f"char-{c['id']}-{n+1}", "model": "black-forest-labs/FLUX.1-schnell",
                         "prompt": f"{c['description']}, wearing {c.get('wardrobe', 'plain clothes')}, {views[n % len(views)]}, plain neutral grey background, even soft studio light, {sb['visual_style']}",
                         "negative_note": sb.get("negative_prompt", ""), "seed": int(c["seed"]) + n, "width": 1024, "height": 1024,
                         "steps": 4, "guidance_scale": 0.0, "ref_images": [], "needs_reference_model": False,
                         "out": str(Path(a.project_root) / ref)})
    for sh in all_shots(sl):
        if sh["source"] in ("footage", "graphics"):   # real footage / Remotion + brand-kit graphics: never AI-drawn logos or text
            continue
        cam = sh["camera"]
        who = "; ".join(f"{chars[c]['name'] if 'name' in chars[c] else c}: {chars[c]['description']}, wearing {chars[c].get('wardrobe', 'as before')}"
                        for c in sh.get("characters", []) if c in chars)
        prompt = ", ".join(x for x in [sh["image_prompt"], who, f"{SHOT[cam['shot_size']]}, {cam['lens_mm']}mm lens, {cam['angle'].replace('_', ' ')} angle", style] if x)
        seed = sh["seed"]
        refs = [r for c in sh.get("characters", []) if c in chars for r in chars[c].get("ref_images", [])] + sh.get("refs", [])
        img = out / "images" / f"{sh['shot_id']}.png"
        jobs.append({"kind": "image", "shot_id": sh["shot_id"], "model": "black-forest-labs/FLUX.1-schnell", "prompt": prompt,
                     "negative_note": sb.get("negative_prompt", ""), "seed": seed, "width": w, "height": h,
                     "steps": 4, "guidance_scale": 0.0, "ref_images": refs,
                     "needs_reference_model": bool(refs), "out": str(img)})
        if sh["source"] == "generate":
            frames = min(((round(sh["duration_s"] * 24) + 3) // 4) * 4 + 1, 121)
            if sh["duration_s"] * 24 > 121:
                warns.append(f"{sh['shot_id']}: {sh['duration_s']}s > 5s clip cap - split the shot or chain last-frame -> next I2V")
            vprompt = f"{sh.get('video_prompt', '')}, {MOVE[cam['movement']]}, {sh['action']}"
            clip = out / "video" / f"{sh['shot_id']}.mp4"
            jobs.append({"kind": "video", "shot_id": sh["shot_id"], "model": "Wan-AI/Wan2.2-TI2V-5B", "image": str(img),
                         "prompt": vprompt, "seed": sh["seed"], "frames": frames, "fps": 24, "size": WAN_SIZE.get(sl["aspect"], "1280*704"), "out": str(clip)})
            size = WAN_SIZE.get(sl["aspect"], "1280*704")
            cmds.append(f"python generate.py --task ti2v-5B --size '{size}' --ckpt_dir {shlex.quote(a.ckpt)} --offload_model True "
                        f"--convert_model_dtype --t5_cpu --frame_num {frames} --base_seed {sh['seed']} "
                        f"--image {shlex.quote(str(img.resolve()))} --prompt {shlex.quote(vprompt)} --save_file {shlex.quote(str(clip.resolve()))}")
    (out / "jobs.jsonl").write_text("".join(json.dumps(j, ensure_ascii=False) + "\n" for j in jobs), encoding="utf-8")
    (out / "wan_commands.sh").write_text("\n".join(cmds) + "\n", encoding="utf-8")
    n_i = sum(j["kind"] == "image" for j in jobs); n_v = len(jobs) - n_i
    print(f"{n_i} image job(s), {n_v} video job(s) -> {out}/jobs.jsonl, {out}/wan_commands.sh")
    for wmsg in warns: print("WARNING:", wmsg)
    if sl["aspect"] in ("1:1", "4:5"): print("NOTE: Wan TI2V-5B has no 1:1/4:5 size; video is made 16:9 - crop in the edit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

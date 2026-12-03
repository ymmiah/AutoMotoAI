#!/usr/bin/env python3
"""Shot matching: make every shot's colour statistics follow one hero/reference shot.

Method (Reinhard-style transfer in CIE Lab): sample frames of the reference and of each shot, then
  Lab' = (Lab - mean_shot) * clamp(std_ref / std_shot) + mean_ref        (per channel)
and bake the result into a 3D .cube LUT per shot (so it is applied by ffmpeg lut3d, no re-grading
by hand). Safety rails: std ratio clamped to 0.7-1.4, --strength blends back toward the original,
skin-coloured pixels keep their own hue/chroma (--skin-protect), L can be left alone (--keep-luma).

Usage:
  colour_match.py --ref hero.mp4 --clips a.mp4 b.mp4 c.mp4 --outdir match/ [--apply] [--strength 0.8]
Outputs: match/<clip>.cube, [match/<clip>.matched.mp4 with --apply], match/report.json
(report = mean Lab distance to the reference BEFORE and AFTER, per clip).
Needs ffmpeg + numpy.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from _colour import identity_grid, lab_to_rgb, rgb_to_lab, skin_weight, write_cube  # noqa: E402
from _common import die, need, run  # noqa: E402


def sample_frames(path: Path, n: int = 12, width: int = 160) -> np.ndarray:
    """Return (N, H, W, 3) float RGB 0..1 frames, evenly spread over the clip."""
    probe = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path])
    dur = max(float(probe.stdout.strip() or 1), 0.1)
    fps = max(n / dur, 0.05)
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={fps:.4f},scale={width}:-2",
                        "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        die(f"could not read frames from {path}: {r.stderr.decode()[-300:]}")
    vp = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
              path]).stdout.strip().split(",")
    ow, oh = int(vp[0]), int(vp[1])
    h = int(round(oh * width / ow / 2) * 2)
    frame_bytes = width * h * 3
    cnt = len(r.stdout) // frame_bytes
    return np.frombuffer(r.stdout[:cnt * frame_bytes], np.uint8).reshape(cnt, h, width, 3).astype(np.float64) / 255


def lab_stats(frames: np.ndarray):
    lab = rgb_to_lab(frames.reshape(-1, 3))
    return lab.mean(0), lab.std(0) + 1e-6


def mean_distance(frames: np.ndarray, ref_mean, ref_std) -> float:
    m, s = lab_stats(frames)
    return float(np.linalg.norm(m - ref_mean) + 0.5 * np.linalg.norm(s - ref_std))


def build_lut(src_stats, ref_stats, size, strength, skin_protect, keep_luma) -> np.ndarray:
    (ms, ss), (mr, sr) = src_stats, ref_stats
    ratio = np.clip(sr / ss, 0.7, 1.4)
    grid = identity_grid(size)
    lab = rgb_to_lab(grid)
    new = (lab - ms) * ratio + mr
    if keep_luma:
        new[:, 0] = lab[:, 0]
    new[:, 0] = np.clip(new[:, 0], 0, 100)
    out = lab_to_rgb(new)
    w = (skin_weight(grid) * skin_protect)[:, None]
    lab_o = rgb_to_lab(out)
    lab_o[:, 1:] = lab_o[:, 1:] * (1 - w) + lab[:, 1:] * w
    out = lab_to_rgb(lab_o)
    return np.clip(grid + strength * (out - grid), 0, 1)


def apply_lut(src: Path, cube: Path, dst: Path) -> None:
    # Run next to the .cube and name it relatively: a Windows drive letter ("C:") would break filter parsing.
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(Path(src).resolve()), "-vf",
                        f"lut3d=file='{cube.name}':interp=tetrahedral", "-c:v", "libx264", "-crf", "16",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", str(Path(dst).resolve())],
                       cwd=cube.resolve().parent, capture_output=True, text=True)
    if r.returncode != 0:
        die("ffmpeg failed applying " + cube.name + ":\n" + r.stderr[-500:])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", required=True, help="hero shot everything is matched to")
    ap.add_argument("--clips", nargs="+", required=True)
    ap.add_argument("--outdir", default="match")
    ap.add_argument("--strength", type=float, default=0.85)
    ap.add_argument("--skin-protect", type=float, default=0.7)
    ap.add_argument("--keep-luma", action="store_true", help="match colour only, leave brightness/contrast alone")
    ap.add_argument("--size", type=int, default=33, choices=[17, 33, 65])
    ap.add_argument("--apply", action="store_true", help="also render <clip>.matched.mp4 through the LUT")
    a = ap.parse_args()
    need("ffmpeg"); need("ffprobe")
    out = Path(a.outdir); out.mkdir(parents=True, exist_ok=True)

    ref_frames = sample_frames(Path(a.ref))
    ref_stats = lab_stats(ref_frames)
    report = {"reference": a.ref, "strength": a.strength, "clips": []}
    for c in map(Path, a.clips):
        fr = sample_frames(c)
        st = lab_stats(fr)
        before = mean_distance(fr, *ref_stats)
        lut = build_lut(st, ref_stats, a.size, a.strength, a.skin_protect, a.keep_luma)
        cube = out / f"{c.stem}.cube"
        write_cube(cube, lut, a.size, f"match {c.stem} -> {Path(a.ref).stem}")
        # predicted "after": push the sampled pixels through the same transform
        px = fr.reshape(-1, 3)
        idx = np.clip(np.rint(px * (a.size - 1)).astype(int), 0, a.size - 1)
        mapped = lut.reshape(a.size, a.size, a.size, 3)[idx[:, 2], idx[:, 1], idx[:, 0]]
        after = mean_distance(mapped.reshape(fr.shape), *ref_stats)
        entry = {"clip": str(c), "distance_before": round(before, 2), "distance_after": round(after, 2), "lut": str(cube)}
        if a.apply:
            dst = out / f"{c.stem}.matched.mp4"
            apply_lut(c, cube, dst)
            entry["matched_file"] = str(dst)
            entry["distance_after_rendered"] = round(mean_distance(sample_frames(dst), *ref_stats), 2)
        report["clips"].append(entry)
        print(f"{c.name}: distance to reference {before:.1f} -> {entry.get('distance_after_rendered', after):.1f}")
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

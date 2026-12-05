#!/usr/bin/env python3
"""How much a clip actually moves: a motion score with the camera move taken out.

The clip is decoded small (128x72 grey, 6 frames a second). For each pair of neighbouring frames, 8x8 blocks are
matched to sub-pixel accuracy (only blocks with texture both ways and one clear best match), the camera (zoom plus
shift: push-in, pan, tilt) is fitted to all block motions by least squares, and what is left over is subject motion;
its 90th percentile counts, so one animal walking counts even when most of the picture is still. The score is the
mean over the clip, times 10 (0 = frozen; under 2 = a still picture under a camera move or drifting steam; about 6-7
= mist drifting and a subject barely shifting; 8+ = something clearly moving: a walking animal, breaking waves).
A Ken Burns move on a still scores low on purpose: it is camera, not subject motion.

Usage: motion_check.py clip.mp4 [--threshold 8] [--start S] [--dur S] [--json]
Exit 0 = moves enough, 3 = low motion, 1 = cannot read the clip.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

W, H, FPS = 128, 72, 6
THRESHOLD = 8.0


def frames(path: str, start: float = 0.0, dur: float = 0.0) -> list[bytes]:
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{dur:.3f}"] if dur else [])
    cmd += ["-i", path, "-vf", f"fps={FPS},scale={W}:{H}:flags=area,gblur=sigma=0.8,format=gray", "-f", "rawvideo", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=300)  # nosec B603 - fixed args, no shell
    if r.returncode != 0:
        raise RuntimeError((r.stderr or b"").decode("utf-8", "replace")[-300:])
    n = W * H
    return [r.stdout[i:i + n] for i in range(0, len(r.stdout) - n + 1, n)]


BLOCK, R = 8, 3  # block size and search radius in pixels


def _vectors(a: bytes, b: bytes) -> list[tuple[float, float, float, float]]:
    """Block matching: (x, y, dx, dy) for every reliable 8x8 block of A (texture in both directions, one clear best
    match), by the smallest SAD in B within +-3 px."""
    out = []
    for by in range(R, H - BLOCK - R + 1, BLOCK):
        for bx in range(R, W - BLOCK - R + 1, BLOCK):
            px = [a[(by + y) * W + bx + x] for y in range(BLOCK) for x in range(BLOCK)]
            gx = sum(abs(px[y * BLOCK + x + 1] - px[y * BLOCK + x]) for y in range(BLOCK) for x in range(BLOCK - 1))
            gy = sum(abs(px[(y + 1) * BLOCK + x] - px[y * BLOCK + x]) for y in range(BLOCK - 1) for x in range(BLOCK))
            if min(gx, gy) < 3 * BLOCK * (BLOCK - 1):  # flat, or lines in one direction only: motion is ambiguous
                continue
            sads = {}
            for dy in range(-R, R + 1):
                for dx in range(-R, R + 1):
                    sad = 0
                    for y in range(BLOCK):
                        row = (by + y + dy) * W + bx + dx
                        k = y * BLOCK
                        for x in range(BLOCK):
                            sad += abs(px[k + x] - b[row + x])
                    sads[(dx, dy)] = sad
            bv = min(sads, key=lambda d: (sads[d], abs(d[0]) + abs(d[1])))
            far = [v for d, v in sads.items() if max(abs(d[0] - bv[0]), abs(d[1] - bv[1])) >= 2]
            if far and min(far) < sads[bv] * 1.25 + 64:  # another, distant match is nearly as good: not reliable
                continue
            def sub(c0: float, cm: float | None, cp: float | None) -> float:  # parabola through 3 SADs -> sub-pixel
                if cm is None or cp is None:
                    return 0.0
                den = cm - 2 * c0 + cp
                return max(-0.5, min(0.5, (cm - cp) / (2 * den))) if den > 0 else 0.0
            c0 = sads[bv]
            fx = sub(c0, sads.get((bv[0] - 1, bv[1])), sads.get((bv[0] + 1, bv[1])))
            fy = sub(c0, sads.get((bv[0], bv[1] - 1)), sads.get((bv[0], bv[1] + 1)))
            out.append((bx + BLOCK / 2, by + BLOCK / 2, bv[0] + fx, bv[1] + fy))
    return out


def pair_motion(a: bytes, b: bytes) -> float:
    """Subject motion between two frames: fit the camera (zoom + shift) to all block motions by least squares, and
    return the 90th percentile of what the camera does not explain (in pixels at 128 wide), so a walking animal
    counts and a push-in over a busy forest does not."""
    v = _vectors(a, b)
    if len(v) < 4:
        return 0.0
    cx, cy = W / 2, H / 2
    # model: dx = s*(x-cx) + tx ; dy = s*(y-cy) + ty  (s = zoom - 1)
    sxx = sum((x - cx) ** 2 + (y - cy) ** 2 for x, y, _, _ in v)
    n = len(v)
    mx = sum(x - cx for x, _, _, _ in v) / n
    my = sum(y - cy for _, y, _, _ in v) / n
    tdx = sum(d for _, _, d, _ in v) / n
    tdy = sum(d for _, _, _, d in v) / n
    num = sum((x - cx - mx) * (dx - tdx) + (y - cy - my) * (dy - tdy) for x, y, dx, dy in v)
    den = sxx - n * (mx * mx + my * my)
    sc = num / den if den > 1e-9 else 0.0
    tx, ty = tdx - sc * mx, tdy - sc * my
    res = sorted(((dx - sc * (x - cx) - tx) ** 2 + (dy - sc * (y - cy) - ty) ** 2) ** 0.5 for x, y, dx, dy in v)
    return res[int(len(res) * 0.9)]


def score(path: str, start: float = 0.0, dur: float = 0.0) -> dict:
    fr = frames(path, start, dur)
    if len(fr) < 3:
        return {"score": 0.0, "frames": len(fr), "frozen_share": 1.0}
    vals = sorted(pair_motion(a, b) for a, b in zip(fr, fr[1:]))
    med = sum(vals) / len(vals) * 10
    frozen = sum(1 for v in vals if v < 0.1) / len(vals)
    return {"score": round(med, 2), "p90": round(vals[int(len(vals) * 0.9)] * 10, 2), "frames": len(fr), "frozen_share": round(frozen, 2)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("clip")
    ap.add_argument("--threshold", type=float, default=THRESHOLD)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--dur", type=float, default=0.0)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    try:
        r = score(a.clip, a.start, a.dur)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"cannot read {a.clip}: {exc}", file=sys.stderr)
        return 1
    r["low_motion"] = r["score"] < a.threshold
    r["threshold"] = a.threshold
    print(json.dumps(r) if a.json else f"motion {r['score']} (threshold {a.threshold}){' LOW MOTION' if r['low_motion'] else ''}")
    return 3 if r["low_motion"] else 0


if __name__ == "__main__":
    sys.exit(main())

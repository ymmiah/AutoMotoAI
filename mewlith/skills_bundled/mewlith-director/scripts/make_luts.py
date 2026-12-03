#!/usr/bin/env python3
"""Generate named colour-look 3D LUTs (.cube) with numpy. No external LUT files, no licences.

Looks (display-referred Rec.709/sRGB in -> out):
  teal-orange, warm-documentary, cool-tech, mewlith-brand, clean-commercial, neutral-s-curve, identity
Each look is a small parametric grade: gain/offset/gamma, soft S-curve contrast, shadow/highlight
tints, saturation, black lift, highlight roll-off - then SKIN PROTECTION: for skin-coloured pixels
the hue/chroma of the original is blended back (luma/contrast still follow the look).

Usage:
  make_luts.py --out luts/                       # write all looks, 33^3
  make_luts.py --out luts/ --look mewlith-brand --strength 0.7
  make_luts.py --out luts/ --name my_look --custom '{"sat":1.15,"gain":[1.02,1,0.97],"contrast":0.3}'
  make_luts.py --report                           # print skin-tone hue shift per look (QC of the LUTs)
Apply:  ffmpeg -i in.mp4 -vf "lut3d=file=luts/mewlith-brand.cube:interp=tetrahedral" -c:a copy out.mp4
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from _colour import identity_grid, lab_to_rgb, rgb_to_lab, skin_weight, write_cube  # noqa: E402

REC709_Y = np.array([0.2126, 0.7152, 0.0722])

DEFAULT = dict(gain=[1, 1, 1], offset=[0, 0, 0], gamma=1.0, contrast=0.0, shadow_tint=[0, 0, 0],
               highlight_tint=[0, 0, 0], sat=1.0, black_lift=0.0, rolloff=0.0, skin_protect=0.8)

LOOKS: dict[str, dict] = {
    "identity": {},
    "neutral-s-curve": dict(contrast=0.25, skin_protect=0.7),
    "teal-orange": dict(contrast=0.35, sat=1.08, shadow_tint=[-0.045, 0.02, 0.05],
                        highlight_tint=[0.05, 0.02, -0.045], skin_protect=0.97, rolloff=0.15),
    "warm-documentary": dict(gain=[1.03, 1.0, 0.95], shadow_tint=[0.012, 0.0, -0.006], contrast=-0.10,
                             sat=0.92, black_lift=0.015, rolloff=0.2, skin_protect=0.6),
    "cool-tech": dict(gain=[0.96, 1.0, 1.05], shadow_tint=[-0.01, 0.0, 0.03], highlight_tint=[-0.01, 0.01, 0.025],
                      contrast=0.3, sat=0.9, skin_protect=0.85),
    # Mewlith brand: Midnight #0D1117 / violet #8B5CF6 shadows, a hint of Mew blue #4DC7FF in the highlights.
    "mewlith-brand": dict(shadow_tint=[0.02, 0.0, 0.06], highlight_tint=[-0.005, 0.012, 0.028], contrast=0.25,
                          sat=1.04, black_lift=0.01, rolloff=0.1, skin_protect=0.85),
    "clean-commercial": dict(contrast=0.2, sat=1.10, rolloff=0.2, skin_protect=0.7),
}


def smoothstep(y):
    return y * y * (3 - 2 * y)


def apply_look(rgb: np.ndarray, p: dict, strength: float = 1.0) -> np.ndarray:
    p = {**DEFAULT, **p}
    x = np.clip(rgb, 0, 1)
    y = np.clip(x * np.array(p["gain"]) + np.array(p["offset"]), 0, 1) ** (1.0 / p["gamma"])
    y = y + p["contrast"] * (smoothstep(y) - y)
    luma = (y @ REC709_Y)[..., None]
    y = y + np.array(p["shadow_tint"]) * (1 - luma) ** 2 + np.array(p["highlight_tint"]) * luma ** 2
    luma = (y @ REC709_Y)[..., None]
    y = luma + (y - luma) * p["sat"]
    if p["black_lift"]:
        y = p["black_lift"] + y * (1 - p["black_lift"])
    if p["rolloff"]:
        t = 1 - 0.5 * p["rolloff"]  # knee: rolloff 0 = none, 0.5 = starts at 0.75
        knee = np.clip(y, 0, None)
        y = np.where(knee > t, t + (1 - t) * np.tanh((knee - t) / (1 - t)), y)
    y = np.clip(y, 0, 1)
    if p["skin_protect"] > 0:
        w = (skin_weight(x) * p["skin_protect"])[..., None]
        lab_y, lab_x = rgb_to_lab(y), rgb_to_lab(x)
        lab_y[..., 1:] = lab_y[..., 1:] * (1 - w) + lab_x[..., 1:] * w   # keep original skin hue/chroma
        y = lab_to_rgb(lab_y)
    return np.clip(x + strength * (y - x), 0, 1)


def hue_deg(rgb):
    lab = rgb_to_lab(rgb)
    return np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360


def skin_report(look: str, params: dict) -> dict:
    skin = np.array([[255, 224, 200], [224, 172, 140], [198, 134, 100], [141, 85, 60], [90, 55, 40]]) / 255
    out = apply_look(skin, params)
    dh = (hue_deg(out) - hue_deg(skin) + 180) % 360 - 180
    return {"look": look, "max_skin_hue_shift_deg": float(np.abs(dh).max()),
            "skin_hue_shifts_deg": [round(float(v), 1) for v in dh]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="luts")
    ap.add_argument("--look", default="all", help="name or 'all'")
    ap.add_argument("--size", type=int, default=33, choices=[17, 33, 65])
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--name", help="name for --custom")
    ap.add_argument("--custom", help="JSON of look parameters (see DEFAULT keys)")
    ap.add_argument("--report", action="store_true", help="print skin-tone hue shift per look and exit")
    a = ap.parse_args()

    looks = dict(LOOKS)
    if a.custom:
        if not a.name:
            print("--custom needs --name", file=sys.stderr); return 2
        bad = set(json.loads(a.custom)) - set(DEFAULT)
        if bad:
            print(f"unknown parameter(s): {sorted(bad)}; valid: {sorted(DEFAULT)}", file=sys.stderr); return 2
        looks = {a.name: json.loads(a.custom)}
    elif a.look != "all":
        if a.look not in LOOKS:
            print(f"unknown look '{a.look}'. Available: {', '.join(LOOKS)}", file=sys.stderr); return 2
        looks = {a.look: LOOKS[a.look]}

    if a.report:
        for n, p in looks.items():
            r = skin_report(n, {**DEFAULT, **p})
            print(f"{n:18s} max skin hue shift {r['max_skin_hue_shift_deg']:5.1f} deg  {r['skin_hue_shifts_deg']}")
        return 0

    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    grid = identity_grid(a.size)
    for n, p in looks.items():
        res = apply_look(grid, p, a.strength)
        path = out / f"{n}.cube"
        write_cube(path, res, a.size, f"{n} (strength {a.strength})")
        print(f"wrote {path}  ({a.size}^3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

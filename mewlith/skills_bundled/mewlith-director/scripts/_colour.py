"""Colour maths shared by make_luts.py and colour_match.py (numpy only).

All LUTs are 3D .cube files in *display-referred sRGB / Rec.709-gamma* space: input and output
are 0..1 gamma-encoded RGB, exactly what ffmpeg's lut3d filter feeds them for normal SDR video.
.cube ordering: red varies fastest, then green, then blue.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

D65 = np.array([0.95047, 1.0, 1.08883])
M_RGB2XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                      [0.2126729, 0.7151522, 0.0721750],
                      [0.0193339, 0.1191920, 0.9503041]])
M_XYZ2RGB = np.linalg.inv(M_RGB2XYZ)


def srgb_to_lin(c):
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(c):
    c = np.clip(np.asarray(c, dtype=np.float64), 0, None)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def rgb_to_lab(rgb):
    xyz = (srgb_to_lin(rgb) @ M_RGB2XYZ.T) / D65
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def lab_to_rgb(lab):
    lab = np.asarray(lab, dtype=np.float64)
    fy = (lab[..., 0] + 16) / 116
    fx, fz = fy + lab[..., 1] / 500, fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], axis=-1)
    xyz = np.where(f ** 3 > 216 / 24389, f ** 3, (116 * f - 16) / (24389 / 27)) * D65
    return np.clip(lin_to_srgb(xyz @ M_XYZ2RGB.T), 0, 1)


def rgb_to_hsv(rgb):
    rgb = np.asarray(rgb, dtype=np.float64)
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    h = np.zeros_like(mx)
    m = d > 1e-9
    h = np.where(m & (mx == r), ((g - b) / np.where(m, d, 1)) % 6, h)
    h = np.where(m & (mx == g), (b - r) / np.where(m, d, 1) + 2, h)
    h = np.where(m & (mx == b), (r - g) / np.where(m, d, 1) + 4, h)
    s = np.where(mx > 1e-9, d / np.where(mx > 1e-9, mx, 1), 0)
    return np.stack([h * 60 % 360, s, mx], axis=-1)


def skin_weight(rgb):
    """Soft 0..1 mask for skin-like colours (hue 8-38 deg, moderate saturation, not dark)."""
    h, s, v = (x for x in np.moveaxis(rgb_to_hsv(rgb), -1, 0))
    dist = np.where(h < 8, 8 - h, np.where(h > 38, h - 38, 0.0))
    dist = np.where(h > 180, (360 - h) + 8, dist)  # wrap-around: reds near 360 deg are 8+ deg from the band
    hue = np.clip(1 - dist / 14, 0, 1)
    sat = np.clip(1 - np.maximum(0.12 - s, 0) / 0.08, 0, 1) * np.clip(1 - np.maximum(s - 0.75, 0) / 0.15, 0, 1)
    val = np.clip((v - 0.18) / 0.15, 0, 1)
    return hue * sat * val


def identity_grid(size: int):
    ax = np.linspace(0, 1, size)
    b, g, r = np.meshgrid(ax, ax, ax, indexing="ij")  # b slowest, r fastest
    return np.stack([r, g, b], axis=-1).reshape(-1, 3)


def write_cube(path, rgb_out, size: int, title: str):
    path = Path(path)
    lines = [f'TITLE "{title}"', f"LUT_3D_SIZE {size}", "DOMAIN_MIN 0.0 0.0 0.0", "DOMAIN_MAX 1.0 1.0 1.0", ""]
    lines += [f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in np.clip(rgb_out, 0, 1)]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def read_cube(path):
    size, rows = None, []
    for ln in Path(path).read_text().splitlines():
        ln = ln.strip()
        if not ln or ln.startswith(("#", "TITLE", "DOMAIN")):
            continue
        if ln.startswith("LUT_3D_SIZE"):
            size = int(ln.split()[1]); continue
        rows.append([float(x) for x in ln.split()])
    arr = np.array(rows)
    if size is None or arr.shape != (size ** 3, 3):
        raise ValueError(f"bad .cube file {path}")
    return size, arr

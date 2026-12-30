"""Font registry for Visual Studio output (Phase 4.1, G1).

Local-first only: every entry resolves from fonts already installed on the
host (DejaVu / Liberation / Noto families, all present in the standard Linux
font packages) with a graceful fallback chain per entry, so a font id always
resolves to a real typeface and never to an invented one. No downloads, no
CDN, no webfonts. The SVG family strings fall back to widely available
system fonts (Arial, Georgia, Consolas) on Windows/macOS, and the slides
family names are standard Office fonts.
"""
from __future__ import annotations

from mewlith.visual_foundation import VisualError

FONTS: dict[str, dict] = {
    "default": {
        "label": "Default (DejaVu Sans)",
        "svg_family": "DejaVu Sans, Arial, sans-serif",
        "pptx_family": "Aptos",
        "raster": ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf", "arial.ttf"],
        "raster_bold": ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf"],
    },
    "serif": {
        "label": "Serif (DejaVu Serif)",
        "svg_family": "DejaVu Serif, Liberation Serif, Georgia, serif",
        "pptx_family": "Georgia",
        "raster": ["DejaVuSerif.ttf", "LiberationSerif-Regular.ttf", "Georgia.ttf", "georgia.ttf"],
        "raster_bold": ["DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf", "Georgia Bold.ttf", "georgiab.ttf"],
    },
    "mono": {
        "label": "Monospace (DejaVu Sans Mono)",
        "svg_family": "DejaVu Sans Mono, Liberation Mono, monospace",
        "pptx_family": "Consolas",
        "raster": ["DejaVuSansMono.ttf", "LiberationMono-Regular.ttf", "Courier New.ttf", "consola.ttf", "cour.ttf"],
        "raster_bold": ["DejaVuSansMono-Bold.ttf", "LiberationMono-Bold.ttf", "Courier New Bold.ttf", "consolab.ttf", "courbd.ttf"],
    },
    "display": {
        "label": "Display (Noto Sans Display)",
        "svg_family": "Noto Sans Display, Noto Sans, DejaVu Sans, sans-serif",
        "pptx_family": "Calibri",
        "raster": ["NotoSansDisplay-Regular.ttf", "NotoSans-Regular.ttf",
                   "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "calibri.ttf", "arial.ttf"],
        "raster_bold": ["NotoSansDisplay-Bold.ttf", "NotoSans-Bold.ttf",
                        "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "calibrib.ttf", "arialbd.ttf"],
    },
}


def font_for(font_id: str) -> dict:
    """Return the registry entry for a font id; unknown ids are an error."""
    if not isinstance(font_id, str) or font_id not in FONTS:
        raise VisualError(f"unknown font: {font_id}")
    return FONTS[font_id]


def default_font_id() -> str:
    return "default"


def raster_font(font_id: str, size: float, bold: bool = False):
    """Resolve a PIL font for a registry id, trying each candidate in order.

    Falls back to Pillow's scalable default at the requested size only when
    no candidate file can be opened; a fixed tiny font would mislead the
    layout validator and make exports unreadable.
    """
    from PIL import ImageFont
    entry = font_for(font_id)
    names = entry["raster_bold"] if bold else entry["raster"]
    requested_size = max(8, round(float(size)))
    for name in names:
        try:
            return ImageFont.truetype(name, requested_size)
        except OSError:
            continue
    return ImageFont.load_default(size=requested_size)

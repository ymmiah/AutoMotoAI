"""Build mewlith/web/static/icons.js from the Lucide icon set (ISC licence).

Usage (needs the ``lucide-static`` npm package unpacked somewhere; nothing is downloaded by this script):

    npm pack lucide-static@1.87.0 && tar xzf lucide-static-1.87.0.tgz
    python scripts/icons/build_icons.py package/icons

Every Mewlith icon name maps to one Lucide icon below. Closed shapes (rect, circle, ellipse, polygon and paths
that end in ``z``) get ``class="ic-duo"`` so the Electric Violet theme can tint them as a duotone; the other themes
only change the stroke weight (see ``.svg`` rules in static/refresh.css). The licence text is in
third_party/lucide/LICENSE and THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

LUCIDE_VERSION = "1.87.0"

# Mewlith name -> Lucide name. Keep names stable: the UI, tests/test_icons.py and studio code use them.
MAP: dict[str, str] = {
    "plus": "plus", "search": "search", "x": "x", "menu": "menu", "panel": "panel-right",
    "bolt": "zap", "chat": "message-circle", "activity": "activity", "brain": "brain", "clock": "clock",
    "user": "user", "lock": "lock", "book": "book-open", "wrench": "wrench", "settings": "settings",
    "send": "send-horizontal", "enter": "corner-down-left", "stop": "square", "clip": "paperclip",
    "trash": "trash-2", "edit": "square-pen", "pencil": "pencil", "play": "play", "pause": "pause",
    "copy": "copy", "check": "check", "chev": "chevron-right", "chev_down": "chevron-down", "up": "chevron-up",
    "down": "chevron-down", "arrow_up": "arrow-up", "sun": "sun", "moon": "moon", "monitor": "monitor",
    "key": "key-round", "link": "link", "globe": "globe", "file": "file-text", "eye": "eye", "archive": "archive",
    "folder": "folder", "terminal": "terminal", "shield": "shield-check", "alert": "triangle-alert",
    "sparkle": "sparkles", "upload": "upload", "download": "download", "sheet": "sheet", "slides": "presentation",
    "image": "image", "monitorShot": "monitor-smartphone", "refresh": "refresh-cw", "cpu": "cpu", "plug": "plug",
    "info": "info", "code": "code-xml", "more": "ellipsis", "mic": "mic", "volume": "volume-2",
    "back": "arrow-left", "forward": "arrow-right", "sidebar": "panel-left", "grid": "layout-grid",
    "history": "history", "library": "library", "folder_plus": "folder-plus", "pin": "pin",
    "external": "external-link", "source": "file-code", "list": "list", "zoom_in": "zoom-in",
    # added in the 5.6.2 UI refresh (toasts, dialogs, recommendations, palette)
    "ok_circle": "circle-check", "bad_circle": "circle-x", "warn_circle": "circle-alert", "bell": "bell",
    "keyboard": "keyboard", "command": "command", "home": "house", "star": "star", "rocket": "rocket",
    "cloud": "cloud", "server": "server", "gauge": "gauge", "sliders": "sliders-horizontal", "bot": "bot",
    "scale": "scale", "mail": "mail", "branch": "git-branch", "disk": "hard-drive", "memory": "memory-stick",
    "help": "circle-help", "idea": "lightbulb", "badge": "badge-check", "users": "users", "chart": "chart-column",
    "target": "target", "arrow_out": "arrow-up-right",
}

_EL = re.compile(r"<(path|circle|rect|line|polyline|polygon|ellipse)\b([^>]*?)/?>", re.S)


def shapes(svg: str) -> str:
    out = []
    for tag, attrs in _EL.findall(svg):
        attrs = " ".join(attrs.split())
        closed = tag in {"rect", "circle", "ellipse", "polygon"} or (
            tag == "path" and re.search(r'd="[^"]*[zZ]\s*"', attrs) is not None)
        out.append(f'<{tag} {attrs}{" class=\"ic-duo\"" if closed else ""}/>')
    return "".join(out)


def build(icons_dir: Path) -> str:
    rows = []
    for name, lucide in MAP.items():
        svg = (icons_dir / f"{lucide}.svg").read_text(encoding="utf-8")
        body = shapes(svg).replace("'", "\\'")
        rows.append(f"  {name}: '{body}',")
    return "\n".join(rows)


def main() -> int:
    icons_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "package/icons")
    target = Path(__file__).resolve().parents[2] / "mewlith" / "web" / "static" / "icons.js"
    src = target.read_text(encoding="utf-8")
    head, rest = src.split("const P = {\n", 1)
    _, tail = rest.split("\n};", 1)
    target.write_text(head + "const P = {\n" + build(icons_dir) + "\n};" + tail, encoding="utf-8")
    print(f"wrote {len(MAP)} icons to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

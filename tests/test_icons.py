"""Every icon name the web UI asks for must exist in the icon set, so the "info" fallback never shows silently.

Regression for 5.6.2-beta.1: many buttons (back/forward, sidebar, studios, history, library, more, mic, send,
Developer) drew as the same circled "i" because an older cached ``icons.js`` lacked those names. See also
tests/test_static_assets.py, which covers the stale-cache half of the bug.
"""
from __future__ import annotations

import re
from pathlib import Path

import mewlith

WEB = Path(mewlith.__file__).parent / "web"
STATIC = WEB / "static"

_STR = re.compile(r"""["'`]([A-Za-z][A-Za-z0-9_]*)["'`]""")


def icon_names() -> set[str]:
    src = (STATIC / "icons.js").read_text(encoding="utf-8")
    block = src.split("const P = {", 1)[1].split("\n};", 1)[0]
    return set(re.findall(r"^\s+([A-Za-z_0-9]+):\s*'", block, re.M))


def _first_arg(text: str, start: int) -> str:
    """Text of the first argument of the call whose '(' is just before ``start``."""
    depth, i = 1, start
    while i < len(text) and depth:
        c = text[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                break
        elif c == "," and depth == 1:
            break
        i += 1
    return text[start:i]


def referenced_icons() -> dict[str, set[str]]:
    used: dict[str, set[str]] = {}

    def add(name: str, where: str) -> None:
        used.setdefault(name, set()).add(where)

    files = [f for f in list(STATIC.glob("*.js")) + list(WEB.glob("*.html")) if f.name != "icons.js"]
    for f in files:
        t = f.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"(?<![\w.$])icon\(", t):                      # icon("x") / icon(c ? "a" : "b")
            arg = _first_arg(t, m.end())
            arg = re.sub(r"""[=!]==?\s*["'`][^"'`]*["'`]""", "", arg)   # drop comparison operands: kind === "dir"
            for s in _STR.findall(arg):
                add(s, f.name)
        for m in re.finditer(r"""data-icon=\\?["']([A-Za-z_0-9]+)""", t):   # <span data-icon="x">
            add(m.group(1), f.name)
        for m in re.finditer(r"""dataset\.icon\s*=\s*["']([A-Za-z_0-9]+)""", t):
            add(m.group(1), f.name)
        for m in re.finditer(r"""\bicon:\s*["']([A-Za-z_0-9]+)["']""", t):  # {label, icon: "x"} menu items
            add(m.group(1), f.name)
    # name -> icon maps inside icons.js and app.js
    icons_src = (STATIC / "icons.js").read_text(encoding="utf-8")
    tool_block = icons_src.split("export const TOOL_ICONS = {", 1)[1].split("};", 1)[0]
    for v in re.findall(r":\s*\"([A-Za-z_0-9]+)\"", tool_block):
        add(v, "icons.js TOOL_ICONS")
    app_src = (STATIC / "app.js").read_text(encoding="utf-8")
    cap = re.search(r"const CAP_ICONS = \{(.*?)\};", app_src, re.S)
    if cap:
        for v in re.findall(r":\s*\"([A-Za-z_0-9]+)\"", cap.group(1)):
            add(v, "app.js CAP_ICONS")
    return used


def test_the_icon_set_is_found():
    names = icon_names()
    assert len(names) > 50 and {"info", "mic", "arrow_up", "sidebar", "history"} <= names


def test_every_icon_the_ui_references_exists():
    names = icon_names()
    missing = {n: sorted(w) for n, w in referenced_icons().items() if n not in names}
    assert not missing, f"icon names used by the UI but missing from static/icons.js (they would draw as 'info'): {missing}"


def test_the_scanner_sees_the_ones_that_broke_in_5_6_2_beta_1():
    used = referenced_icons()
    for n in ("back", "forward", "sidebar", "grid", "history", "library", "more", "mic", "arrow_up", "code",
              "chev_down", "folder_plus", "source", "volume"):
        assert n in used, f"scanner no longer finds '{n}'; keep it in step with how the UI names icons"


def test_unknown_icons_warn_instead_of_hiding():
    src = (STATIC / "icons.js").read_text(encoding="utf-8")
    assert "console.warn" in src and "data-missing-icon" in src

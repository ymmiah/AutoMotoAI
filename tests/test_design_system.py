"""MEW-01 design system regression checks.

Native Mewlith design only: shared ui-kit primitives, no native browser
dialogs, no gradient buttons/banners/popups, and a ratcheting !important
budget. These are source checks (like test_copy_buttons.py) so they run on
every OS in the normal pytest matrix, with no workflow file needed.
"""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "mewlith" / "web"
STATIC = WEB / "static"

# Measured 2026-12-18 after MEW-01: 10, down from 77 on main a0f4437.
# The remainder is the canonical set only: the global [hidden] guard and
# reduced-motion overrides that must beat later sheets. This budget may only
# ever go down; lower it when you remove overrides, never raise it.
IMPORTANT_BUDGET = 10


def _strip_js_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", text)


def _strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def test_no_native_browser_dialogs():
    offenders = []
    pattern = re.compile(r"(?<![\w$.])(?:window\.)?(alert|confirm|prompt)\s*\(")
    for js in sorted(STATIC.glob("*.js")):
        text = _strip_js_comments(js.read_text(encoding="utf-8"))
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            offenders.append(f"{js.name}:{line} {match.group(0)}")
    assert offenders == [], "Use mwConfirm/mwPrompt/mwDialog from ui-kit.js:\n" + "\n".join(offenders)


def test_ui_kit_primitives_exist_and_are_safe():
    js = (STATIC / "ui-kit.js").read_text(encoding="utf-8")
    for name in ("mwDialog", "mwConfirm", "mwPrompt", "mwToast", "mwCopyBtn", "mwToolbar", "mwButton", "mwBanner"):
        assert f"export function {name}" in js, name
    # DOM is built with createElement/textContent only: no markup sinks.
    assert "innerHTML" not in js
    assert "createElement" in js and "textContent" in js
    # Clipboard goes through the shared copy.js fallback (WebView2-safe).
    assert 'from "./copy.js"' in js and "copyText" in js and "looksSecret" in js
    css = (STATIC / "ui-kit.css").read_text(encoding="utf-8")
    assert "gradient(" not in _strip_css_comments(css)
    assert "!important" not in css
    assert "1px solid var(--border" in css


def test_tokens_map_onto_existing_themes():
    tokens = (STATIC / "tokens.css").read_text(encoding="utf-8")
    # Canonical names alias the theme variables; themes stay in app.css.
    assert "--bg: #0D1117" in tokens
    for alias in ("--surface: var(--panel)", "--border: var(--line)",
                  "--ink: var(--text)", "--ink-muted: var(--dim)", "--err: var(--bad)"):
        assert alias in tokens, alias
    assert "[data-theme" not in tokens
    assert "!important" not in tokens
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.index("/static/tokens.css?v=") < html.index("/static/app.css?v=")
    # refresh.css must stay the last own stylesheet (test_static_assets).
    assert html.index("/static/ui-kit.css?v=") < html.index("/static/refresh.css?v=")


def test_no_gradient_buttons_banners_or_popups():
    selector_hint = re.compile(
        r"(btn|button|banner|popup|modal|toast|dialog|menu|chip|avatar|logo|disc|mwp-)", re.I)
    offenders = []
    for css_file in sorted(STATIC.glob("*.css")):
        css = _strip_css_comments(css_file.read_text(encoding="utf-8"))
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if "gradient(" in body and selector_hint.search(selector):
                # Intentional artwork only, by selector: intro sheen/mask,
                # orb halo/mask, storyboard transition/look thumbnails.
                art = {
                    "intro.css": (".mi-brand::after",),
                    "orb.css": (".orb-stage-glow",),
                    "director-storyboard.css": (".ed-txicon", ".ed-lookth", ".tx-"),
                }
                if any(sel.strip().startswith(p) for p in art.get(css_file.name, ())):
                    continue
                offenders.append(f"{css_file.name}: {selector.strip()[:80]}")
    assert offenders == [], "Gradient control surfaces:\n" + "\n".join(offenders)


def test_important_budget_only_shrinks():
    counts = {}
    for css_file in sorted(STATIC.glob("*.css")):
        n = _strip_css_comments(css_file.read_text(encoding="utf-8")).count("!important")
        if n:
            counts[css_file.name] = n
    assert counts.get("tokens.css", 0) == 0
    assert counts.get("ui-kit.css", 0) == 0
    total = sum(counts.values())
    assert total <= IMPORTANT_BUDGET, (
        f"!important grew to {total} (budget {IMPORTANT_BUDGET}): {counts}. "
        "Fix specificity instead, or remove another override.")

"""Phase 4.1 accessibility + responsive pass (G13/G17): static guards.

These assert the shipped CSS/JS actually carries the touch, keyboard,
scrim and breakpoint behaviour, so a later edit cannot silently drop it.
Browser behaviour (real touch, real key presses) is verified with the
Playwright screenshots in ~/workspace/phase4-verify-c/.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_CSS = (ROOT / "mewlith/web/static/app.css").read_text(encoding="utf-8")
APP_JS = (ROOT / "mewlith/web/static/app.js").read_text(encoding="utf-8")
VS_JS = (ROOT / "mewlith/web/static/visual-studio.js").read_text(encoding="utf-8")


def test_touch_reveals_hover_only_actions():
    assert "Phase 4.1 (G13/G17)" in APP_CSS
    assert "@media (pointer: coarse)" in APP_CSS
    assert ".msg.bot .msg-actions { opacity: 1; }" in APP_CSS
    assert ".conv .acts { display: flex; }" in APP_CSS


def test_info_panel_overlay_has_scrim_and_dismissal():
    assert ".info-scrim" in APP_CSS
    assert "syncInfoScrim" in APP_JS
    assert 'infoScrim.addEventListener("click"' in APP_JS
    assert 'e.key === "Escape"' in APP_JS


def test_intermediate_breakpoint_for_thread_and_composer():
    assert "@media (min-width: 761px) and (max-width: 1100px)" in APP_CSS
    assert ".chat .thread { max-width: 680px; }" in APP_CSS
    assert ".chat .composer { max-width: 680px; }" in APP_CSS


def test_narrow_widths_keep_a_theme_affordance():
    assert "#quickTheme { display: inline-grid;" in APP_CSS


def test_theme_and_layout_segs_have_arrow_key_behaviour():
    assert 'segArrowKeys("#themeSeg")' in APP_JS
    assert 'segArrowKeys("#layoutSeg")' in APP_JS
    assert '"ArrowRight", "ArrowDown"' in APP_JS
    assert 'e.key === "Home"' in APP_JS


def test_export_ui_exposes_scale_dpi_transparent_and_vector():
    assert 'id="vsScale"' in VS_JS
    assert 'id="vsDpi"' in VS_JS
    assert 'id="vsTransparent"' in VS_JS
    assert 'id="vsVectorPdf"' in VS_JS
    assert "syncExportOptions" in VS_JS
    assert "pdf_vector:opts.pdf_vector" in VS_JS

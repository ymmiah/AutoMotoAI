"""Release file names and the "Which file do I need?" table (scripts/ci/release_notes.py)."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts/ci/release_notes.py")
rn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rn)


def test_names_beta_and_stable():
    n = rn.names("5.6.0-beta.4")
    assert n["setup"] == "Mewlith-Setup-5.6.0-beta.4-Windows-x64.exe"
    assert n["msi"] == "Mewlith-5.6.0-beta.4-Windows-x64.msi"
    assert n["macos_arm64"] == "Mewlith-5.6.0-beta.4-macOS-arm64.dmg"
    assert n["macos_x64"] == "Mewlith-5.6.0-beta.4-macOS-x64.dmg"
    assert n["vsix"] == "Mewlith-5.6.0-beta.4-VSCode.vsix"
    assert n["wheel"] == "mewlith-5.6.0b4-py3-none-any.whl"
    assert rn.names("5.7.0")["sdist"] == "mewlith-5.7.0.tar.gz"
    for v in n.values():
        assert " " not in v  # GitHub would turn spaces into dots


def test_kind_old_and_new_names():
    assert rn.kind("Mewlith_5.6.0-beta.3_x64-setup.exe") == "setup"
    assert rn.kind("Mewlith-Setup-5.6.0-beta.4-Windows-x64.exe") == "setup"
    assert rn.kind("Mewlith-Setup-5.6.0-beta.4-Windows-x64.exe.sig") == "updater"
    assert rn.kind("latest.json") == "updater"
    assert rn.kind("mewlith-5.5.0.vsix") == "vsix"
    assert rn.kind("mewlith-5.5.0.tar.gz") == "sdist"
    assert rn.kind("SHA256SUMS.txt") == "sums"
    assert rn.kind("Mewlith-5.6.2-macOS-arm64.dmg") == "macos_arm64"
    assert rn.kind("Mewlith-5.6.2-macOS-x64.dmg") == "macos_x64"


def test_table_and_checksums():
    files = [{"name": x, "size": 1, "digest": "ab" * 32} for x in rn.names("5.6.0-beta.4").values()]
    files.append({"name": "Mewlith-Setup-5.6.0-beta.4-Windows-x64.exe.sig", "size": 1, "digest": "cd" * 32})
    t = rn.table("o/r", "v5.6.0-beta.4", files)
    assert t.startswith("## Which file do I need?")
    assert "[Get it from Microsoft](https://apps.microsoft.com/detail/9N9J7FLSSFG8)" in t
    assert t.index("Get it from Microsoft") < t.index("Advanced")
    assert "May show a SmartScreen warning until signed." in t
    assert "releases/download/v5.6.0-beta.4/Mewlith-Setup-5.6.0-beta.4-Windows-x64.exe" in t
    assert "Windows-x64.msi" in t and "VSCode.vsix" in t and "pip install" in t
    assert "macOS-arm64.dmg" in t and "macOS-x64.dmg" in t
    assert "right-click → Open" in t
    assert "**Linux** (AppImage, x64)" in t and "Linux-amd64.deb" in t and "Linux-x86_64.rpm" in t
    assert "**Phone or tablet** (Android and iOS apps: under development)" in t
    assert "**Mac, Linux, phone or tablet**" not in t
    assert "https://ymmiah.github.io/AutoMotoAI/START.html" in t
    assert "mewlith.com/START.html" not in t
    c = rn.checksums(files)
    assert "ab" * 32 + "  Mewlith-5.6.0-beta.4-Windows-x64.msi" in c
    assert ".sig" not in c


def test_table_without_windows_app():
    t = rn.table("o/r", "v5.5.0", [{"name": "mewlith-5.5.0-py3-none-any.whl", "size": 1, "digest": ""}])
    assert "[Get it from Microsoft](https://apps.microsoft.com/detail/9N9J7FLSSFG8)" in t
    assert "no Windows app in this version" in t
    assert "Advanced" not in t
    assert "**Mac, Linux, phone or tablet**" in t
    assert "macOS-arm64.dmg" not in t


def test_changelog_section_found():
    text = rn.changelog("5.6.0-beta.3")
    assert text and "CHANGELOG" not in text[:40]


def test_branding_text_files_up_to_date():
    """installer-hooks.nsh and LICENSE-installer.txt come from brand.py."""
    import subprocess
    import sys

    import pytest

    pytest.importorskip("PIL")
    r = subprocess.run([sys.executable, "packaging/branding/generate.py", "--check"], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_start_here_link_matches_docs_site():
    """The 'pick your device' link must be the published docs page, not mewlith.com/START.html (404)."""
    mkdocs = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    site = None
    for line in mkdocs.splitlines():
        if line.startswith("site_url:"):
            site = line.split(":", 1)[1].strip().strip("\"'").rstrip("/")
            break
    assert site == rn.DOCS_SITE
    files = [{"name": x, "size": 1, "digest": "ab" * 32} for x in rn.names("5.6.0-beta.4").values()]
    t = rn.table("o/r", "v5.6.0-beta.4", files)
    assert f"[Start here: pick your device]({site}/START.html)" in t


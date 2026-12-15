"""Packaging inventory pins (docs/INSTALLED-FEATURES.md, PR #204).

Mewlith Doctor was advertised (README, START, CHANGELOG 5.7.0) but no desktop
package contained it: tauri.conf.json bundled only scripts/install.ps1 and
nothing referenced scripts/doctor/. These tests pin the fix (Doctor files as
Tauri resources, NSIS Start-menu shortcut, MSIX staging, Windows smoke check)
and the gaps the inventory still reports as Missing, so the document cannot
silently drift from the configuration.
"""

from __future__ import annotations

import json
import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCTOR_FILES = [
    "Mewlith Doctor.cmd",
    "Mewlith Doctor.command",
    "Mewlith Doctor.sh",
    "mewlith-doctor.ps1",
    "mewlith-doctor.sh",
    "mewlith_doctor.py",
]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _tauri() -> dict:
    return json.loads(_read("apps/desktop/src-tauri/tauri.conf.json"))


def test_doctor_files_are_bundled_as_tauri_resources() -> None:
    resources = _tauri()["bundle"]["resources"]
    for name in DOCTOR_FILES:
        src = f"../../../scripts/doctor/{name}"
        assert resources.get(src) == f"resources/doctor/{name}", name
        assert (ROOT / "scripts" / "doctor" / name).is_file(), name


def test_doctor_launchers_find_their_siblings_in_the_bundle() -> None:
    # The .cmd launcher runs mewlith_doctor.py beside it and falls back to
    # mewlith-doctor.ps1 beside it; the .sh/.command launchers run
    # mewlith-doctor.sh beside them. Bundling must keep all of them in one
    # folder, or an installed Doctor would try to download itself.
    targets = set(_tauri()["bundle"]["resources"].values())
    for name in DOCTOR_FILES:
        assert f"resources/doctor/{name}" in targets
    assert "mewlith_doctor.py" in _read("scripts/doctor/Mewlith Doctor.cmd")
    assert "mewlith-doctor.sh" in _read("scripts/doctor/Mewlith Doctor.sh")


def test_nsis_installer_creates_and_removes_doctor_shortcut() -> None:
    hooks = _read("packaging/branding/out/installer-hooks.nsh")
    assert 'CreateShortcut "$SMPROGRAMS\\$AppStartMenuFolder\\Mewlith Doctor.lnk"' in hooks
    assert '"$INSTDIR\\resources\\doctor\\Mewlith Doctor.cmd"' in hooks
    assert "!macro NSIS_HOOK_PREUNINSTALL" in hooks
    assert 'Delete "$SMPROGRAMS\\$AppStartMenuFolder\\Mewlith Doctor.lnk"' in hooks
    # The generated file and its generator must agree (edit generate.py, re-run).
    generator = _read("packaging/branding/generate.py")
    assert "Mewlith Doctor.lnk" in generator
    assert "NSIS_HOOK_PREUNINSTALL" in generator


def test_msix_package_stages_and_verifies_doctor_files() -> None:
    pack = _read("scripts/ci/pack-msix.ps1")
    for name in DOCTOR_FILES:
        assert name in pack, name
    assert "resources\\doctor\\Mewlith Doctor.cmd" in pack  # unpack verification list
    assert "resources\\doctor\\mewlith_doctor.py" in pack


def test_msix_identity_and_single_application_unchanged() -> None:
    msix = _read("packaging/msstore/msix.py")
    assert 'APP_ID = "AutoMotoAI"' in msix  # Store identity: never renamed
    assert msix.count("<Application ") == 1  # no second tile for the .cmd launcher


def test_windows_smoke_checks_doctor_after_install() -> None:
    smoke = _read("scripts/ci/smoke-windows.ps1")
    assert "resources\\doctor" in smoke
    assert "Mewlith Doctor.lnk" in smoke


def test_vscode_doctor_command_has_a_handler() -> None:
    pkg = json.loads(_read("apps/vscode/package.json"))
    commands = [c["command"] for c in pkg["contributes"]["commands"]]
    assert "mewlith.doctor" in commands
    assert 'reg("mewlith.doctor"' in _read("apps/vscode/src/extension.ts")
    assert "/api/local/doctor" in _read("apps/vscode/src/client.ts")


def test_wix_msi_has_doctor_start_menu_shortcut() -> None:
    wxs = _read("apps/desktop/src-tauri/wix/main.wxs")
    assert 'Id="DoctorShortcut"' in wxs
    assert r"resources\doctor\Mewlith Doctor.cmd" in wxs
    assert '<ComponentRef Id="DoctorShortcut" />' in wxs


def test_packaging_configs_parse() -> None:
    json.loads(_read("apps/desktop/src-tauri/tauri.conf.json"))
    json.loads(_read("apps/vscode/package.json"))
    tomllib.loads(_read("apps/desktop/src-tauri/Cargo.toml"))
    # WiX template: strip Handlebars placeholders, then it must be valid XML.
    wxs = re.sub(r"\{\{[^}]*\}\}", "placeholder", _read("apps/desktop/src-tauri/wix/main.wxs"))
    wxs = re.sub(r"<\?[^>]*\?>", "", wxs)  # WiX preprocessor directives
    ET.fromstring(wxs)


def test_inventory_doc_matches_packaging_facts() -> None:
    doc = _read("docs/INSTALLED-FEATURES.md")
    for platform in ("NSIS", "WiX", "MSIX", "Linux", "macOS", "VS Code"):
        assert platform in doc, platform
    # The gaps that are still real must stay labelled Missing, not present.
    assert "no second Start tile" in doc
    assert "Run Offline AI Doctor" in doc
    assert "Unverified" in doc
    # And the fix must be described where it exists.
    assert "resources/doctor" in doc
    assert "Start-menu shortcut" in doc

"""Desktop update: channel, SHA256SUMS, installer names, install-kind rules, and copyable commands."""
from __future__ import annotations

from pathlib import Path

from mewlith import desktop_update as du

ROOT = Path(__file__).resolve().parents[1]
PS = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
SH = (ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")


def test_channel_follows_the_app_version():
    assert du.channel_of("5.6.1") == "stable"
    assert du.channel_of("v5.6.1") == "stable"
    assert du.channel_of("5.6.2-beta.1") == "beta"
    assert du.channel_of("5.6.2b1") == "beta"


def test_pick_release_respects_the_channel():
    releases = [
        {"tag_name": "v5.6.2-beta.2", "prerelease": True, "draft": False},
        {"tag_name": "v5.6.1", "prerelease": False, "draft": False},
        {"tag_name": "v5.6.0-beta.3", "prerelease": True, "draft": False},
        {"tag_name": "v5.6.0", "prerelease": False, "draft": False},
    ]
    assert du.pick_release(releases, "beta")["tag_name"] == "v5.6.2-beta.2"
    assert du.pick_release(releases, "stable")["tag_name"] == "v5.6.1"
    assert du.pick_release([releases[0]], "stable") is None
    assert du.pick_release([releases[1]], "beta") is None


def test_sha256sums_are_parsed_and_the_installer_name_matches_the_release():
    text = (
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  "
        "Mewlith-Setup-5.6.2-beta.2-Windows-x64.exe\n"
        "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb *"
        "Mewlith-5.6.2-beta.2-Windows-x64.msi\n"
        "# comment\n"
    )
    sums = du.parse_sha256sums(text)
    setup = du.installer_filename("5.6.2-beta.2", "setup")
    msi = du.installer_filename("v5.6.2-beta.2", "msi")
    assert setup == "Mewlith-Setup-5.6.2-beta.2-Windows-x64.exe"
    assert du.expected_digest(sums, setup) == "a" * 64
    assert du.expected_digest(sums, msi) == "b" * 64
    assert du.sums_url("v5.6.2-beta.2").endswith("/v5.6.2-beta.2/SHA256SUMS.txt")


def test_store_and_winget_copies_must_not_self_update():
    assert du.detect_kind(is_msix=True, winget_present=True, exe_path=r"C:\a\Mewlith.exe") == "msix"
    assert not du.can_self_update("msix")
    assert du.detect_kind(
        winget_present=True, exe_path=r"C:\Users\x\AppData\Local\Mewlith\Mewlith.exe",
        localappdata=r"C:\Users\x\AppData\Local",
    ) == "winget"
    assert not du.can_self_update("winget")
    assert du.detect_kind(
        exe_path=r"C:\Users\x\AppData\Local\Mewlith\Mewlith.exe",
        localappdata=r"C:\Users\x\AppData\Local",
    ) == "nsis"
    assert du.can_self_update("nsis")
    assert du.detect_kind(
        exe_path=r"C:\Program Files\Mewlith\Mewlith.exe",
        program_files=[r"C:\Program Files"],
    ) == "msi"
    assert du.can_self_update("msi")
    assert du.detect_kind(exe_path=r"D:\Portable\Mewlith.exe") == "portable"
    assert du.can_self_update("portable")


def test_copyable_commands_download_then_run_and_never_pipe_into_iex():
    ps = du.powershell_update_command("beta")
    assert "install.ps1" in ps and "-UpdateDesktop" in ps and "-Channel beta" in ps
    assert "Invoke-WebRequest" in ps and "-OutFile" in ps
    assert "| iex" not in ps.lower() and "|iex" not in ps.lower()
    sh = du.bash_update_command()
    assert "install.sh" in sh and "curl" in sh and "bash /tmp/mewlith-install.sh" in sh
    assert du.winget_command("stable") == "winget upgrade --id ymmiah.Mewlith"
    assert "AutoMotoAI.Beta" in du.winget_command("beta")


def test_install_ps1_updates_the_desktop_app_with_a_checksum():
    assert "-UpdateDesktop" in PS
    assert "SHA256SUMS.txt" in PS
    assert "Get-FileHash" in PS
    assert "Get-AuthenticodeSignature" in PS
    assert "/S" in PS  # silent NSIS
    assert "msiexec" in PS.lower()
    # the documented one-liner must not be "download | iex"
    assert "UpdateDesktop" in PS
    # the update path writes the script to a file; nothing is piped into Invoke-Expression
    assert "| iex" not in PS.lower() and "invoke-expression" not in PS.lower()
    # engine installer still pins wheels; desktop update reads SHA256SUMS from the release
    assert "releases/download" in PS or "SHA256SUMS" in PS


def test_install_sh_has_a_desktop_update_path_or_explains_the_engine():
    assert "--update-desktop" in SH or "update-desktop" in SH


def test_the_updates_dialog_reuses_the_same_commands_and_never_pipes_into_a_shell():
    js = (ROOT / "mewlith" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert "Update now" in js
    assert "-UpdateDesktop" in js
    assert du.powershell_update_command("stable") in js
    assert du.bash_update_command() in js
    assert "| iex" not in js.lower()
    assert "can_self_update" in js
    assert "Open Microsoft Store" in js


def test_mac_and_linux_installs_are_recognised_and_never_self_update():
    from mewlith import desktop_update as du

    assert du.detect_unix_kind(appimage=True) == "appimage"
    assert du.detect_unix_kind(exe_path="/Applications/Mewlith.app/Contents/MacOS/Mewlith") == "macapp"
    assert du.detect_unix_kind(exe_path="/usr/bin/mewlith", dpkg_owns=True) == "deb"
    assert du.detect_unix_kind(exe_path="/usr/bin/mewlith", rpm_owns=True) == "rpm"
    assert du.detect_unix_kind(exe_path="/home/x/mewlith") is None
    for kind in ("deb", "rpm"):
        assert not du.can_self_update(kind)
        assert du.kind_label(kind) != kind
    for kind in ("macapp", "appimage"):  # signed Tauri updater payloads in latest.json
        assert du.can_self_update(kind)
        assert du.kind_label(kind) != kind


def test_updates_dialog_shows_the_command_for_the_users_os():
    js = (ROOT / "mewlith" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert "Or update from PowerShell" in js
    assert "Or update from a terminal" in js
    assert "The AppImage updates itself" in js and "sudo apt install ./Mewlith-*.deb" in js
    assert "The Mac app updates itself" in js and "unsigned .dmg" in js
    assert 'cmd.os === "windows"' in js


def test_rust_module_mirrors_the_unix_kinds():
    rs = (ROOT / "apps" / "desktop" / "src-tauri" / "src" / "update.rs").read_text(encoding="utf-8")
    for token in ("MacApp", "Deb", "Rpm", "AppImage", "detect_unix_kind", '"macapp"', '"appimage"'):
        assert token in rs

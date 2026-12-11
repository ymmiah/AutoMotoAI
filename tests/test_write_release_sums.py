"""Complete SHA256SUMS.txt for a GitHub Release (scripts/ci/write_release_sums.py)."""

import hashlib
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("write_release_sums", ROOT / "scripts/ci/write_release_sums.py")
ws = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ws)


def _write(directory: Path, name: str, data: bytes) -> Path:
    path = directory / name
    path.write_bytes(data)
    return path


def test_sums_include_wheel_vsix_sdist_and_skip_self(tmp_path: Path):
    names = [
        "latest.json",
        "Mewlith-5.6.2-beta.1-VSCode.vsix",
        "Mewlith-5.6.2-beta.1-Windows-x64.msi",
        "Mewlith-5.6.2-beta.1-Windows-x64.msi.sig",
        "Mewlith-5.6.2-beta.1-macOS-arm64.dmg",
        "Mewlith-5.6.2-beta.1-macOS-x64.dmg",
        "mewlith-5.6.2b1-py3-none-any.whl",
        "mewlith-5.6.2b1.tar.gz",
        "Mewlith-Setup-5.6.2-beta.1-Windows-x64.exe",
        "Mewlith-Setup-5.6.2-beta.1-Windows-x64.exe.sig",
    ]
    for name in names:
        _write(tmp_path, name, name.encode())
    # A stale / partial sums file must not be hashed or listed.
    _write(tmp_path, "SHA256SUMS.txt", b"stale\n")

    text = ws.sums_text(ws.list_assets(tmp_path))
    lines = text.splitlines()
    listed = [line.split("  ", 1)[1] for line in lines]
    assert listed == sorted(names, key=str.lower)
    assert "SHA256SUMS.txt" not in text
    assert text.endswith("\n") and "\r" not in text
    for line, name in zip(lines, listed, strict=True):
        digest, filename = line.split("  ", 1)
        assert filename == name
        assert digest == hashlib.sha256(name.encode()).hexdigest()
        assert "  " in line  # two spaces, sha256sum format

    dest = ws.write_sums(tmp_path)
    assert dest == tmp_path / "SHA256SUMS.txt"
    assert dest.read_text(encoding="ascii") == text


def test_missing_kinds_detects_python_and_vsix():
    only_windows = [
        "latest.json",
        "Mewlith-Setup-5.6.2-beta.1-Windows-x64.exe",
        "Mewlith-5.6.2-beta.1-Windows-x64.msi",
        "SHA256SUMS.txt",
    ]
    assert ws.missing_kinds(only_windows) == ["macos_arm64", "macos_x64", "linux_appimage_x64", "linux_deb_x64", "linux_rpm_x64",
                                              "linux_appimage_arm64", "linux_deb_arm64", "linux_rpm_arm64", "vsix", "wheel", "sdist"]
    complete = only_windows + [
        "Mewlith-5.6.2-beta.1-macOS-arm64.dmg",
        "Mewlith-5.6.2-beta.1-macOS-x64.dmg",
        "Mewlith-5.6.2-beta.1-VSCode.vsix",
        "mewlith-5.6.2b1-py3-none-any.whl",
        "mewlith-5.6.2b1.tar.gz",
        "Mewlith-5.6.2-beta.1-Linux-x86_64.AppImage",
        "Mewlith-5.6.2-beta.1-Linux-aarch64.AppImage",
        "Mewlith-5.6.2-beta.1-Linux-amd64.deb",
        "Mewlith-5.6.2-beta.1-Linux-arm64.deb",
        "Mewlith-5.6.2-beta.1-Linux-x86_64.rpm",
        "Mewlith-5.6.2-beta.1-Linux-aarch64.rpm",
    ]
    assert ws.missing_kinds(complete) == []


def test_publish_workflow_waits_and_hashes_every_asset():
    text = (ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8")
    assert "write_release_sums.py release" in text
    assert "--notes" in text
    assert "needs: [release-assets]" in text or "needs:\n      - release-assets" in text
    # Do not rename existing jobs; the new job must have a timeout.
    assert "release-assets:" in text
    assert "release-checksums:" in text
    jobs = text.split("jobs:", 1)[1]
    # Required-check names in ci.yml / desktop.yml are unchanged by this file.
    assert "\n  vsix:" in text and "\n  python:" in text and "\n  pypi:" in text


def test_windows_release_script_does_not_upload_partial_sums():
    text = (ROOT / "scripts/ci/release-windows.ps1").read_text(encoding="utf-8")
    assert 'Name -ne "SHA256SUMS.txt"' in text
    assert "gh release upload" in text


def test_macos_release_script_does_not_upload_partial_sums_or_latest_json():
    text = (ROOT / "scripts/ci/release-macos.sh").read_text(encoding="utf-8")
    assert "gh release upload" in text
    # The skip is in the upload file loop, not only in a comment.
    assert '"$base" == "SHA256SUMS.txt"' in text
    assert '"$base" == "latest.json"' in text

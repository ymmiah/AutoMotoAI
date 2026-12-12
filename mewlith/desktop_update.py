"""How a Mewlith desktop (or engine) install should be updated.

The Windows app prefers the signed Tauri updater. This module is the shared
description of: which GitHub release to use, which installer file to fetch,
how to read SHA256SUMS.txt, and the copyable terminal commands shown in the
Updates dialog. The Microsoft Store build must never self-update.
"""
from __future__ import annotations

import re
from typing import Any

REPO = "ymmiah/AutoMotoAI"
STORE_URL = "https://apps.microsoft.com/detail/9N9J7FLSSFG8"
STORE_PROTOCOL = "ms-windows-store://pdp/?productid=9N9J7FLSSFG8"
WINGET_STABLE = "ymmiah.Mewlith"
WINGET_BETA = "ymmiah.AutoMotoAI.Beta"
RAW_INSTALL_PS1 = f"https://raw.githubusercontent.com/{REPO}/main/scripts/install.ps1"
RAW_INSTALL_SH = f"https://raw.githubusercontent.com/{REPO}/main/scripts/install.sh"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases"
SUMS_NAME = "SHA256SUMS.txt"


def channel_of(version: str) -> str:
    """'beta' for a pre-release such as 5.6.2-beta.1 or 5.6.2b1, else 'stable'."""
    v = (version or "").strip().lstrip("v")
    return "beta" if ("-" in v or re.search(r"\d+b\d+", v)) else "stable"


def winget_id(channel: str) -> str:
    return WINGET_BETA if channel == "beta" else WINGET_STABLE


def winget_command(channel: str) -> str:
    return f"winget upgrade --id {winget_id(channel)}"


def pick_release(releases: list[dict[str, Any]], channel: str) -> dict[str, Any] | None:
    """Pick the newest GitHub release for this channel.

    ``releases`` is the GitHub list-releases payload (newest first). Stable uses
    the first non-prerelease; beta uses the first prerelease (or a tag with '-').
    """
    def tag(r: dict[str, Any]) -> str:
        return str(r.get("tag_name") or r.get("name") or "").lstrip("v")

    if channel == "beta":
        for r in releases:
            if r.get("prerelease") or "-" in tag(r):
                return r
        return None
    for r in releases:
        if not r.get("prerelease") and "-" not in tag(r) and not r.get("draft"):
            return r
    return None


def parse_sha256sums(text: str) -> dict[str, str]:
    """GNU coreutils ``sha256sum`` lines: lowercase hex, two spaces, filename."""
    out: dict[str, str] = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([0-9a-fA-F]{64}) [ *](.+?)\s*$", line)
        if not m:
            continue
        out[m.group(2).strip().lstrip("*")] = m.group(1).lower()
    return out


def installer_filename(version: str, kind: str = "setup") -> str:
    """Release asset name for the Windows desktop installer (NSIS setup or MSI)."""
    ver = (version or "").lstrip("v")
    if kind == "msi":
        return f"Mewlith-{ver}-Windows-x64.msi"
    return f"Mewlith-Setup-{ver}-Windows-x64.exe"


def asset_url(tag: str, name: str) -> str:
    t = tag if str(tag).startswith("v") else f"v{tag}"
    return f"https://github.com/{REPO}/releases/download/{t}/{name}"


def sums_url(tag: str) -> str:
    return asset_url(tag, SUMS_NAME)


def updater_feed_url(tag: str) -> str:
    return asset_url(tag, "latest.json")


def stable_feed_url() -> str:
    return f"https://github.com/{REPO}/releases/latest/download/latest.json"


def expected_digest(sums: dict[str, str], filename: str) -> str | None:
    return sums.get(filename) or sums.get(f"./{filename}")


def powershell_update_command(channel: str = "stable") -> str:
    """Download install.ps1 to a temp file, then run it (never pipe into iex).

    ``-UpdateDesktop`` fetches the matching GitHub installer, checks it against
    SHA256SUMS.txt, and runs it silently.
    """
    ch = f" -Channel {channel}" if channel == "beta" else ""
    return (
        "$d = Join-Path $env:TEMP 'mewlith-install.ps1'; "
        f"Invoke-WebRequest -UseBasicParsing -Uri '{RAW_INSTALL_PS1}' -OutFile $d; "
        f"powershell -NoProfile -ExecutionPolicy Bypass -File $d -UpdateDesktop -Yes{ch}"
    )


def bash_update_command() -> str:
    """Linux/macOS equivalent: the engine installer, which checks the wheel's SHA-256.

    GitHub Releases do not currently ship a Linux or macOS desktop installer.
    """
    return (
        f"curl -fsSL {RAW_INSTALL_SH} -o /tmp/mewlith-install.sh "
        "&& bash /tmp/mewlith-install.sh"
    )


def detect_unix_kind(
    *, exe_path: str | None = None, appimage: bool = False, dpkg_owns: bool = False, rpm_owns: bool = False
) -> str | None:
    """macOS / Linux: macapp, appimage, deb, rpm, or None (GitHub ships .dmg, .AppImage, .deb and .rpm files)."""
    if appimage:
        return "appimage"
    exe = (exe_path or "").replace("\\", "/")
    if ".app/Contents/MacOS/" in exe:
        return "macapp"
    if dpkg_owns:
        return "deb"
    if rpm_owns:
        return "rpm"
    return None


def detect_kind(
    *,
    is_msix: bool = False,
    winget_present: bool = False,
    exe_path: str | None = None,
    localappdata: str | None = None,
    program_files: list[str] | None = None,
) -> str:
    """Return msix, winget, nsis, msi, portable or unknown."""
    if is_msix:
        return "msix"
    if winget_present:
        return "winget"
    exe = (exe_path or "").replace("\\", "/").lower()
    la = (localappdata or "").replace("\\", "/").rstrip("/").lower()
    if exe and la and exe.startswith(f"{la}/mewlith/"):
        return "nsis"
    for pf in program_files or []:
        root = pf.replace("\\", "/").rstrip("/").lower()
        if exe and root and exe.startswith(f"{root}/mewlith/"):
            return "msi"
    if exe:
        return "portable"
    return "unknown"


def can_self_update(kind: str) -> bool:
    """The Store and winget copies must not silently run the GitHub installer, and .deb / .rpm copies belong to
    the package manager. The AppImage and the macOS .app replace themselves with the signed updater payload."""
    return kind in {"nsis", "msi", "portable", "appimage", "macapp"}  # never msix / winget / deb / rpm


def kind_label(kind: str) -> str:
    return {
        "msix": "Microsoft Store",
        "winget": "winget",
        "nsis": "Windows installer (GitHub, current user)",
        "msi": "Windows MSI (GitHub)",
        "portable": "Portable app (no installer record)",
        "macapp": "macOS app",
        "deb": "Linux .deb package",
        "rpm": "Linux .rpm package",
        "appimage": "Linux AppImage",
        "unknown": "This computer",
    }.get(kind, kind)

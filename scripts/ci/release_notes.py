"""GitHub Release notes and asset names, in one place.

    python scripts/ci/release_notes.py names VERSION              # the file names a release uses (JSON)
    python scripts/ci/release_notes.py notes --repo R --tag T [--out notes.md]   # full notes for a new release
    python scripts/ci/release_notes.py table --repo R --tag T     # only the "Which file do I need?" table
    python scripts/ci/release_notes.py ensure --repo R --tag T    # create the draft release if it's missing

``notes`` and ``table`` read the release's real asset list (and GitHub's SHA-256 digests) with the ``gh`` CLI,
so they also work for older releases with the old file names. Needs GH_TOKEN for ``gh``.
"""

from __future__ import annotations

import json
import re
import subprocess  # nosec B404 - only runs the gh CLI with fixed arguments
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from mewlith import brand  # noqa: E402

SITE = brand.HOMEPAGE.rstrip("/")
# The first-run / "pick your device" guide is published on the docs site. mewlith.com/START.html
# is a 404 (checked 2 Dec 2026); the same page lives at this URL (and in docs/START.md).
DOCS_SITE = "https://ymmiah.github.io/AutoMotoAI"
SLUG = brand.DEFAULT_NAME.replace(" ", "-")  # "Mewlith"


def names(version: str) -> dict[str, str]:
    """Asset names for a new release. Python files keep the names pip needs."""
    py = re.sub(r"-beta\.(\d+)$", r"b\1", version)
    return {"setup": f"{SLUG}-Setup-{version}-Windows-x64.exe", "msi": f"{SLUG}-{version}-Windows-x64.msi",
            "macos_arm64": f"{SLUG}-{version}-macOS-arm64.dmg", "macos_x64": f"{SLUG}-{version}-macOS-x64.dmg",
            "macos_update_arm64": f"{SLUG}-{version}-macOS-arm64.app.tar.gz",
            "macos_update_x64": f"{SLUG}-{version}-macOS-x64.app.tar.gz",
            "linux_appimage_x64": f"{SLUG}-{version}-Linux-x86_64.AppImage",
            "linux_appimage_arm64": f"{SLUG}-{version}-Linux-aarch64.AppImage",
            "linux_deb_x64": f"{SLUG}-{version}-Linux-amd64.deb", "linux_deb_arm64": f"{SLUG}-{version}-Linux-arm64.deb",
            "linux_rpm_x64": f"{SLUG}-{version}-Linux-x86_64.rpm", "linux_rpm_arm64": f"{SLUG}-{version}-Linux-aarch64.rpm",
            "vsix": f"{SLUG}-{version}-VSCode.vsix", "wheel": f"mewlith-{py}-py3-none-any.whl",
            "sdist": f"mewlith-{py}.tar.gz", "manifest": "latest.json", "sums": "SHA256SUMS.txt"}


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout  # nosec B603 B607


def assets(repo: str, tag: str) -> list[dict]:
    data = json.loads(gh("release", "view", tag, "--repo", repo, "--json", "assets"))  # also sees drafts
    return [{"name": a["name"], "size": a["size"], "digest": (a.get("digest") or "").removeprefix("sha256:")}
            for a in data.get("assets", [])]


def kind(name: str) -> str:
    n = name.lower()
    if n.endswith(".sig") or n == "latest.json" or n.endswith(".app.tar.gz"):
        return "updater"
    arm = "aarch64" in n or "arm64" in n
    for ext, k in ((".appimage", "linux_appimage"), (".deb", "linux_deb"), (".rpm", "linux_rpm")):
        if n.endswith(ext):
            return k + ("_arm64" if arm else "_x64")
    if n.startswith("sha256sums"):
        return "sums"
    if n.endswith(".exe"):
        return "setup"
    if n.endswith(".dmg"):
        if "macos-arm64" in n or "aarch64" in n:
            return "macos_arm64"
        if "macos-x64" in n or "x86_64" in n or "macos-intel" in n:
            return "macos_x64"
        return "macos"
    for ext, k in ((".msi", "msi"), (".vsix", "vsix"), (".whl", "wheel"), (".tar.gz", "sdist")):
        if n.endswith(ext):
            return k
    return "other"


def table(repo: str, tag: str, files: list[dict]) -> str:
    by: dict[str, str] = {}
    for f in files:
        by.setdefault(kind(f["name"]), f["name"])
    url = lambda n: f"https://github.com/{repo}/releases/download/{tag}/{n}"  # noqa: E731
    link = lambda k: f"[`{by[k]}`]({url(by[k])})" if k in by else None  # noqa: E731
    rows = []
    rows.append(("**Windows 10/11** (recommended)", f"[Get it from Microsoft]({brand.STORE_URL})",
                 "Install from the Microsoft Store. Microsoft signs this copy, so Windows does not show an unknown-publisher warning."))
    if "setup" in by:
        rows.append(("**Advanced:** direct installer (`.exe`)", link("setup"),
                     "Double-click it. Installs just for you, no admin rights. May show a SmartScreen warning until signed."))
    elif "msi" not in by:
        rows.append(("**Windows direct installers**",
                     f"no Windows app in this version: see the [newer releases](https://github.com/{repo}/releases)",
                     "Or use the Python file below with `scripts/install.ps1`."))
    if "msi" in by:
        rows.append(("**Advanced:** direct installer (`.msi`, IT / company PCs)", link("msi"),
                     "`msiexec /i <file> /qn` for a silent install. May show a SmartScreen warning until signed."))
    if "macos_arm64" in by:
        rows.append(("**Mac** (Apple Silicon, M1–M4)", link("macos_arm64"),
                     "Open the `.dmg` and drag Mewlith to Applications. The app is unsigned: first launch is right-click → Open, or System Settings → Privacy & Security → Open Anyway. It updates itself from the signed update in this release."))
    if "macos_x64" in by:
        rows.append(("**Mac** (Intel)", link("macos_x64"),
                     "Open the `.dmg` and drag Mewlith to Applications. The app is unsigned: first launch is right-click → Open, or System Settings → Privacy & Security → Open Anyway. It updates itself from the signed update in this release."))
    linux = [(k, lbl) for k, lbl in (("linux_appimage_x64", "AppImage, x64"), ("linux_appimage_arm64", "AppImage, Arm64"),
                                       ("linux_deb_x64", ".deb, x64"), ("linux_deb_arm64", ".deb, Arm64"),
                                       ("linux_rpm_x64", ".rpm, x64"), ("linux_rpm_arm64", ".rpm, Arm64")) if k in by]
    for k, lbl in linux:
        how = {"linux_appimage": "Any distro: `chmod +x <file>` then run it. Updates itself.",
               "linux_deb": "Ubuntu / Debian / Mint: `sudo apt install ./<file>`. Update by installing the newer .deb.",
               "linux_rpm": "Fedora / RHEL / openSUSE: `sudo dnf install ./<file>`. Update by installing the newer .rpm."}[k.rsplit("_", 1)[0]]
        rows.append((f"**Linux** ({lbl})", link(k), how))
    if "vsix" in by:
        rows.append(("**VS Code**", link("vsix"), "Extensions panel → `…` → *Install from VSIX…*"))
    if "wheel" in by:
        rows.append(("**Python 3.10+** (command line, any OS)", link("wheel"),
                     f"`pip install {url(by['wheel'])}`"))
    mac_shipped = "macos_arm64" in by or "macos_x64" in by or "macos" in by
    linux_shipped = bool(linux)
    start_label = ("**Phone or tablet** (Android and iOS apps: under development)" if mac_shipped and linux_shipped
                   else "**Linux, phone or tablet**" if mac_shipped else "**Mac, Linux, phone or tablet**")
    start_how = ("The Android and iOS apps are under development. Phones sign in from the browser for now."
                 if mac_shipped and linux_shipped
                 else "Phones sign in from the browser. Linux has no desktop installer yet: use the Python engine."
                 if mac_shipped else "No download needed for phones: sign in from the browser.")
    rows.append((start_label, f"[Start here: pick your device]({DOCS_SITE}/START.html)", start_how))
    out = ["## Which file do I need?", "", "| You have | Download | How |", "|---|---|---|"]
    out += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    extra = [n for n, k in ((by.get("sdist"), "the Python source package"), ) if n]
    out += ["", "You can ignore the other files: `.sig` files and `latest.json` are used by the app's automatic "
            "updates, `SHA256SUMS.txt` lists checksums" + (f", and `{extra[0]}` is the Python source package." if extra
                                                             else ".")]
    return "\n".join(out)


def changelog(version: str) -> str:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(version)}\b.*?$(.*?)(?=^## )", text, re.M | re.S)
    if not m:
        return "See the [CHANGELOG](https://github.com/{repo}/blob/main/CHANGELOG.md)."
    body = m.group(1).strip()
    return body.replace("### ", "#### ")


def checksums(files: list[dict]) -> str:
    rows = [f"{f['digest']}  {f['name']}" for f in sorted(files, key=lambda f: f["name"].lower())
            if f["digest"] and kind(f["name"]) not in ("updater",)]
    return "## Checksums (SHA-256)\n\n```\n" + "\n".join(rows) + "\n```" if rows else ""


def notes(repo: str, tag: str) -> str:
    version = tag.removeprefix("v")
    files = assets(repo, tag)
    beta = re.search(r"-beta\.(\d+)$", version)
    head = (f"**{brand.DEFAULT_NAME} {version}**" + (" is a **pre-release** for testers. The stable version stays the "
                                                     "latest release." if beta else "."))
    parts = [head, table(repo, tag, files), "## What's new", changelog(version).replace("{repo}", repo),
             checksums(files),
             f"Privacy policy: [{SITE}/PRIVACY.html]({SITE}/PRIVACY.html) · "
             f"Full history: [CHANGELOG](https://github.com/{repo}/blob/main/CHANGELOG.md)"]
    return "\n\n".join(p for p in parts if p) + "\n"


def ensure(repo: str, tag: str) -> None:
    """Create the release as a draft (a pre-release for -beta.N) unless it exists. Safe to run from two jobs."""
    version = tag.removeprefix("v")
    for attempt in range(3):
        if subprocess.run(["gh", "release", "view", tag, "--repo", repo], capture_output=True).returncode == 0:  # nosec
            return
        flags = ["--draft", "--verify-tag"]
        title = f"{brand.DEFAULT_NAME} {version}"
        m = re.search(r"^(.*)-beta\.(\d+)$", version)
        if m:
            flags += ["--prerelease", "--latest=false"]
            title = f"{brand.DEFAULT_NAME} {m.group(1)} Beta {m.group(2)}"
        r = subprocess.run(["gh", "release", "create", tag, "--repo", repo, *flags, "--title", title,  # nosec B603 B607
                            "--notes", f"{brand.DEFAULT_NAME} {version}. Files are being attached."],
                           capture_output=True, text=True)
        if r.returncode == 0:
            return
        time.sleep(10 * (attempt + 1))  # the other workflow may be creating it right now
    raise SystemExit(f"could not create release {tag}")


def main(argv: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["names", "notes", "table", "ensure"])
    ap.add_argument("version", nargs="?")
    ap.add_argument("--repo")
    ap.add_argument("--tag")
    ap.add_argument("--out", help="write UTF-8 to this file instead of stdout (Windows consoles aren't UTF-8)")
    a = ap.parse_args(argv)
    if a.cmd == "ensure":
        ensure(a.repo, a.tag)
        return 0
    if a.cmd == "names":
        text = json.dumps(names(a.version)) + "\n"
    elif a.cmd == "table":
        text = table(a.repo, a.tag, assets(a.repo, a.tag)) + "\n"
    else:
        text = notes(a.repo, a.tag)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

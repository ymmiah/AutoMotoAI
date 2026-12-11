"""Merge the Linux and macOS updater payloads into the release's signed latest.json.

The Windows job writes latest.json with the windows-* platforms. Once Windows, macOS and Linux are attached, the
updater-manifest job (desktop.yml) downloads latest.json and every .sig file, adds:

    linux-x86_64[-appimage]   Mewlith-<v>-Linux-x86_64.AppImage
    linux-aarch64[-appimage]  Mewlith-<v>-Linux-aarch64.AppImage
    darwin-aarch64[-app]      Mewlith-<v>-macOS-arm64.app.tar.gz
    darwin-x86_64[-app]       Mewlith-<v>-macOS-x64.app.tar.gz

and uploads it again. A payload without its .sig (no signing key) is left out, so the updater never sees an
unsigned file. .deb and .rpm copies are not in the feed: the package manager owns them.

    python scripts/ci/updater_manifest.py --dir assets --tag v5.6.3 --repo ymmiah/AutoMotoAI [--out latest.json]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

PAYLOADS = {  # file name suffix -> Tauri platform keys
    "-Linux-x86_64.AppImage": ("linux-x86_64", "linux-x86_64-appimage"),
    "-Linux-aarch64.AppImage": ("linux-aarch64", "linux-aarch64-appimage"),
    "-macOS-arm64.app.tar.gz": ("darwin-aarch64", "darwin-aarch64-app"),
    "-macOS-x64.app.tar.gz": ("darwin-x86_64", "darwin-x86_64-app"),
}


def platforms(sig_files: dict[str, str], base_url: str, version: str) -> dict[str, dict[str, str]]:
    """sig_files maps payload name -> signature text (the .sig file's content)."""
    out: dict[str, dict[str, str]] = {}
    for name, sig in sorted(sig_files.items()):
        for suffix, keys in PAYLOADS.items():
            if name == f"Mewlith-{version}{suffix}" and sig.strip():
                for k in keys:
                    out[k] = {"signature": sig.strip(), "url": f"{base_url}/{name}"}
    return out


def merge(base: dict | None, sig_files: dict[str, str], repo: str, tag: str) -> dict:
    version = tag.removeprefix("v")
    if base and base.get("version") not in (None, version):
        raise SystemExit(f"latest.json is for {base.get('version')}, not {version}")
    manifest = dict(base or {})
    manifest.setdefault("version", version)
    manifest.setdefault("notes", f"Mewlith {version} - see https://github.com/{repo}/blob/main/CHANGELOG.md")
    manifest.setdefault("pub_date", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    plats = dict(manifest.get("platforms") or {})
    plats.update(platforms(sig_files, f"https://github.com/{repo}/releases/download/{tag}", version))
    manifest["platforms"] = plats
    return manifest


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    d = Path(a.dir)
    base_path = d / "latest.json"
    base = json.loads(base_path.read_text(encoding="utf-8-sig")) if base_path.is_file() else None
    sigs = {p.name.removesuffix(".sig"): p.read_text(encoding="utf-8").strip() for p in d.glob("*.sig")}
    out = merge(base, sigs, a.repo, a.tag)
    added = sorted(k for k in out["platforms"] if k.startswith(("linux-", "darwin-")))
    Path(a.out or base_path).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("platforms:", ", ".join(sorted(out["platforms"])))
    if not added:
        print("::notice::no signed Linux/macOS payloads found; latest.json keeps only Windows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

"""Write a complete SHA256SUMS.txt covering every file on a GitHub Release.

The Windows installers, the VS Code extension and the Python packages are built in
different jobs, so a later step downloads the attached assets and hashes them all.
SHA256SUMS.txt itself is omitted (a checksums file cannot include its own digest).

    python scripts/ci/write_release_sums.py build DIR [--out DIR/SHA256SUMS.txt]
    python scripts/ci/write_release_sums.py release --repo R --tag T [--wait-minutes 80] [--notes]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
import release_notes as rn  # noqa: E402

# Kinds that must be on the release before the complete sums file is written.
# Updater .sig files are included when present, but are not required to start writing
# (a signing secret may be missing). SHA256SUMS.txt is never included in itself.
REQUIRED_KINDS = ("setup", "msi", "macos_arm64", "macos_x64", "linux_appimage_x64", "linux_deb_x64", "linux_rpm_x64",
                  "linux_appimage_arm64", "linux_deb_arm64", "linux_rpm_arm64", "vsix", "wheel", "sdist", "manifest")
CHUNK = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_assets(directory: Path) -> list[Path]:
    return [p for p in directory.iterdir() if p.is_file() and p.name != "SHA256SUMS.txt"]


def sums_text(paths: list[Path]) -> str:
    """GNU coreutils sha256sum format: lowercase hex, two spaces, filename, newline."""
    files = sorted(paths, key=lambda p: p.name.lower())
    return "".join(f"{sha256_file(p)}  {p.name}\n" for p in files)


def write_sums(directory: Path, out: Path | None = None) -> Path:
    dest = out or (directory / "SHA256SUMS.txt")
    dest.write_text(sums_text(list_assets(directory)), encoding="ascii")
    return dest


def present_kinds(names: list[str]) -> set[str]:
    # latest.json is classified as "updater" (with the .sig files) by release_notes.kind;
    # treat it as "manifest" here so we wait for the updater feed, not just a signature.
    kinds = {rn.kind(name) for name in names if name != "SHA256SUMS.txt"}
    if "latest.json" in names:
        kinds.add("manifest")
    return kinds


def missing_kinds(names: list[str], required: tuple[str, ...] = REQUIRED_KINDS) -> list[str]:
    have = present_kinds(names)
    return [kind for kind in required if kind not in have]


def _asset_names(repo: str, tag: str) -> list[str]:
    data = json.loads(rn.gh("release", "view", tag, "--repo", repo, "--json", "assets"))
    return [a["name"] for a in data.get("assets", [])]


def wait_for_assets(repo: str, tag: str, wait_minutes: float) -> list[str]:
    deadline = time.monotonic() + max(wait_minutes, 0) * 60
    names = _asset_names(repo, tag)
    missing = missing_kinds(names)
    while missing and time.monotonic() < deadline:
        time.sleep(20)
        names = _asset_names(repo, tag)
        missing = missing_kinds(names)
    if missing:
        raise SystemExit(
            f"release {tag} is still missing {', '.join(missing)} after {wait_minutes:g} minutes "
            f"(have: {', '.join(names) or 'nothing'})"
        )
    return names


def finalize(repo: str, tag: str, wait_minutes: float, update_notes: bool, work: Path) -> Path:
    wait_for_assets(repo, tag, wait_minutes)
    work.mkdir(parents=True, exist_ok=True)
    for leftover in work.iterdir():
        if leftover.is_file():
            leftover.unlink()
    # Download every attached asset, then hash all but SHA256SUMS.txt.
    rn.gh("release", "download", tag, "--repo", repo, "--dir", str(work), "--clobber")
    dest = write_sums(work)
    rn.gh("release", "upload", tag, "--repo", repo, "--clobber", str(dest))
    if update_notes:
        notes = work / "release-notes.md"
        # GitHub's asset digest can lag a moment after upload; retry so the notes
        # list the digest of the sums file we just attached.
        wanted = sha256_file(dest)
        for attempt in range(8):
            text = rn.notes(repo, tag)
            if wanted in text:
                notes.write_text(text, encoding="utf-8")
                rn.gh("release", "edit", tag, "--repo", repo, "--notes-file", str(notes))
                break
            time.sleep(2 * (attempt + 1))
        else:
            notes.write_text(rn.notes(repo, tag), encoding="utf-8")
            rn.gh("release", "edit", tag, "--repo", repo, "--notes-file", str(notes))
    return dest


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    build = sub.add_parser("build", help="hash every file in a directory (except SHA256SUMS.txt)")
    build.add_argument("directory")
    build.add_argument("--out")
    rel = sub.add_parser("release", help="download a release's assets, write SHA256SUMS.txt, upload it")
    rel.add_argument("--repo", required=True)
    rel.add_argument("--tag", required=True)
    rel.add_argument("--wait-minutes", type=float, default=80)
    rel.add_argument("--notes", action="store_true", help="rewrite the release notes after upload")
    rel.add_argument("--work", default="release-assets")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        dest = write_sums(Path(a.directory), Path(a.out) if a.out else None)
        sys.stdout.write(dest.read_text(encoding="ascii"))
        return 0
    dest = finalize(a.repo, a.tag, a.wait_minutes, a.notes, Path(a.work))
    sys.stdout.write(dest.read_text(encoding="ascii"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

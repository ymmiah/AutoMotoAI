#!/usr/bin/env bash
# On a version tag: attach the Linux packages (.AppImage, .deb, .rpm) and the AppImage updater .sig files
# in DIR to the GitHub Release. latest.json is written later by the updater-manifest job
# (scripts/ci/updater_manifest.py), once Windows, macOS and Linux are all attached. A folder-local
# SHA256SUMS.txt is not attached: the Publish workflow writes the complete file.
# Usage: scripts/ci/release-linux.sh --dir out --tag v5.6.3 --repo ymmiah/AutoMotoAI
set -euo pipefail
dir="out"
tag=""
repo=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) dir="$2"; shift 2 ;;
    --tag) tag="$2"; shift 2 ;;
    --repo) repo="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done
if [[ -z "$tag" || -z "$repo" ]]; then
  echo "usage: $0 --dir DIR --tag TAG --repo OWNER/REPO" >&2
  exit 1
fi
root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
files=()
for f in "$dir"/*; do
  [[ -f "$f" ]] || continue
  base="$(basename "$f")"
  [[ "$base" == "SHA256SUMS.txt" || "$base" == "latest.json" ]] && continue
  files+=("$f")
done
if [[ ${#files[@]} -lt 3 ]]; then
  echo "expected the .AppImage, .deb and .rpm in $dir" >&2
  exit 1
fi
python3 scripts/ci/release_notes.py ensure --repo "$repo" --tag "$tag"
gh release upload "$tag" --repo "$repo" --clobber "${files[@]}"
echo "attached: ${files[*]}"
python3 scripts/ci/release_notes.py notes --repo "$repo" --tag "$tag" --out release-notes.md
gh release edit "$tag" --repo "$repo" --notes-file release-notes.md

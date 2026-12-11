#!/usr/bin/env bash
# On a version tag: attach the macOS .dmg installer(s), the .app.tar.gz updater payloads and their .sig
# files in $DIR to the GitHub Release. Does not write latest.json: the updater-manifest job adds the
# darwin entries once every platform is attached.
# Does not attach a folder-local SHA256SUMS.txt. The Publish workflow downloads every
# asset and writes the complete file.
# Usage: scripts/ci/release-macos.sh --dir out --tag v5.6.3 --repo ymmiah/AutoMotoAI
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
shopt -s nullglob
dmgs=("$dir"/*.dmg)
if [[ ${#dmgs[@]} -lt 1 ]]; then
  echo "expected at least one .dmg in $dir" >&2
  exit 1
fi

python3 scripts/ci/release_notes.py ensure --repo "$repo" --tag "$tag"
files=()
for f in "$dir"/*; do
  [[ -f "$f" ]] || continue
  base="$(basename "$f")"
  if [[ "$base" == "SHA256SUMS.txt" || "$base" == "latest.json" ]]; then
    continue
  fi
  files+=("$f")
done
gh release upload "$tag" --repo "$repo" --clobber "${files[@]}"
echo "attached: ${files[*]}"
python3 scripts/ci/release_notes.py notes --repo "$repo" --tag "$tag" --out release-notes.md
gh release edit "$tag" --repo "$repo" --notes-file release-notes.md

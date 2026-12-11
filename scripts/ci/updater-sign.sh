#!/usr/bin/env bash
# Write Tauri updater .sig files for the self-updating Linux and macOS payloads in DIR
# (*.AppImage and *.app.tar.gz). The key comes only from the environment of the one CI step
# that runs this (TAURI_SIGNING_PRIVATE_KEY / _PASSWORD); the tauri CLI reads it from there,
# so it never appears on a command line. Skips with a notice when the key is not set (PRs).
# Usage: scripts/ci/updater-sign.sh --dir out
set -euo pipefail
dir="out"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) dir="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done
root="$(cd "$(dirname "$0")/../.." && pwd)"
dir="$(cd "$dir" && pwd)"
if [[ -z "${TAURI_SIGNING_PRIVATE_KEY:-}" ]]; then
  echo "::notice::No updater signing key - leaving the Linux/macOS update payloads without .sig files"
  exit 0
fi
shopt -s nullglob
files=("$dir"/*.AppImage "$dir"/*.app.tar.gz)
if [[ ${#files[@]} -eq 0 ]]; then
  echo "no .AppImage or .app.tar.gz in $dir" >&2
  exit 1
fi
cd "$root/apps/desktop"
for f in "${files[@]}"; do
  npx --no-install tauri signer sign "$f"
  test -s "$f.sig"
done

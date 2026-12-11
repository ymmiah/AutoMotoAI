#!/usr/bin/env bash
# Copy the Tauri .dmg (and the .app.tar.gz updater payload) to one folder with a clear, URL-friendly release name:
#   Mewlith-<version>-macOS-arm64.dmg
#   Mewlith-<version>-macOS-x64.dmg
# The names come from scripts/ci/release_notes.py. Usage:
#   scripts/ci/collect-macos.sh --out out --target aarch64-apple-darwin --asset macOS-arm64
set -euo pipefail

out="out"
target=""
asset=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) out="$2"; shift 2 ;;
    --target) target="$2"; shift 2 ;;
    --asset) asset="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done
if [[ -z "$target" || -z "$asset" ]]; then
  echo "usage: $0 --out DIR --target TRIPLE --asset macOS-arm64|macOS-x64" >&2
  exit 1
fi

root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
ver="$(python3 -c "import json; print(json.load(open('apps/desktop/src-tauri/tauri.conf.json'))['version'])")"
names_json="$(python3 scripts/ci/release_notes.py names "$ver")"
key="macos_arm64"
if [[ "$asset" == "macOS-x64" ]]; then
  key="macos_x64"
elif [[ "$asset" != "macOS-arm64" ]]; then
  echo "asset must be macOS-arm64 or macOS-x64, got: $asset" >&2
  exit 1
fi
dest_name="$(python3 -c "import json,sys; print(json.loads(sys.argv[1])[sys.argv[2]])" "$names_json" "$key")"

bundle="apps/desktop/src-tauri/target/${target}/release/bundle/dmg"
# Host-triple builds also land under target/release/bundle/dmg.
if [[ ! -d "$bundle" ]]; then
  bundle="apps/desktop/src-tauri/target/release/bundle/dmg"
fi
# Portable even on macOS bash 3.2 (no nullglob required).
dmgs=()
for f in "$bundle"/*.dmg; do
  [[ -f "$f" ]] && dmgs+=("$f")
done
if [[ ${#dmgs[@]} -ne 1 ]]; then
  echo "expected one .dmg in $bundle, got ${#dmgs[@]}" >&2
  ls -la "$bundle" >&2 || true
  exit 1
fi

mkdir -p "$out"
cp -f "${dmgs[0]}" "$out/$dest_name"
# The signed-updater payload: Mewlith.app at the root of a .tar.gz (scripts/ci/updater-sign.sh signs it).
app_dir="$(dirname "$bundle")/macos"
upd_key="macos_update_arm64"
[[ "$asset" == "macOS-x64" ]] && upd_key="macos_update_x64"
upd_name="$(python3 -c "import json,sys; print(json.loads(sys.argv[1])[sys.argv[2]])" "$names_json" "$upd_key")"
if [[ -d "$app_dir/Mewlith.app" ]]; then
  tar -C "$app_dir" -czf "$out/$upd_name" Mewlith.app
else
  echo "no Mewlith.app in $app_dir" >&2
  exit 1
fi

sums="$out/SHA256SUMS.txt"
: > "$sums"
for f in "$out"/*; do
  [[ -f "$f" ]] || continue
  base="$(basename "$f")"
  [[ "$base" == "SHA256SUMS.txt" ]] && continue
  hash="$(shasum -a 256 "$f" | awk '{print $1}')"
  printf '%s  %s\n' "$hash" "$base"
done | LC_ALL=C sort -k2,2 >> "$sums"

ls -la "$out"
cat "$sums"

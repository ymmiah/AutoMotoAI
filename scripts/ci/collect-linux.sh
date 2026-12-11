#!/usr/bin/env bash
# Copy the Tauri Linux bundles to one folder with clear release names (scripts/ci/release_notes.py names):
#   Mewlith-<version>-Linux-x86_64.AppImage   Mewlith-<version>-Linux-amd64.deb   Mewlith-<version>-Linux-x86_64.rpm
#   Mewlith-<version>-Linux-aarch64.AppImage  Mewlith-<version>-Linux-arm64.deb   Mewlith-<version>-Linux-aarch64.rpm
# Usage: scripts/ci/collect-linux.sh --out out --arch x86_64|aarch64
set -euo pipefail

out="out"
arch=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) out="$2"; shift 2 ;;
    --arch) arch="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done
case "$arch" in
  x86_64) suffix="x64" ;;
  aarch64) suffix="arm64" ;;
  *) echo "usage: $0 --out DIR --arch x86_64|aarch64" >&2; exit 1 ;;
esac

root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
ver="$(python3 -c "import json; print(json.load(open('apps/desktop/src-tauri/tauri.conf.json'))['version'])")"
names_json="$(python3 scripts/ci/release_notes.py names "$ver")"
name_of() { python3 -c "import json,sys; print(json.loads(sys.argv[1])[sys.argv[2]])" "$names_json" "$1"; }

bundle="apps/desktop/src-tauri/target/release/bundle"
mkdir -p "$out"
one() { # one <subdir> <ext> <names key>
  local found=()
  for f in "$bundle/$1"/*."$2"; do
    [[ -f "$f" ]] && found+=("$f")
  done
  if [[ ${#found[@]} -ne 1 ]]; then
    echo "expected one .$2 in $bundle/$1, got ${#found[@]}" >&2
    ls -la "$bundle/$1" >&2 || true
    exit 1
  fi
  cp -f "${found[0]}" "$out/$(name_of "$3")"
}
one appimage AppImage "linux_appimage_$suffix"
one deb deb "linux_deb_$suffix"
one rpm rpm "linux_rpm_$suffix"
chmod +x "$out"/*.AppImage

sums="$out/SHA256SUMS.txt"
: > "$sums"
for f in "$out"/*; do
  [[ -f "$f" ]] || continue
  base="$(basename "$f")"
  [[ "$base" == "SHA256SUMS.txt" ]] && continue
  printf '%s  %s\n' "$(sha256sum "$f" | awk '{print $1}')" "$base"
done | LC_ALL=C sort -k2,2 >> "$sums"
ls -la "$out"
cat "$sums"

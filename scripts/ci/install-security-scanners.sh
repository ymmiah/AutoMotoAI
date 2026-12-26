#!/usr/bin/env bash
# Install pinned, checksum-verified official release binaries of the free
# security scanners used by .github/workflows/security-guard.yml:
#   actionlint (workflow linter), zizmor (GitHub Actions security audit),
#   gitleaks (secret scanner), trivy (vulnerabilities, misconfigurations, secrets).
# Official upstream release tarballs are downloaded directly (no third-party
# actions) and checked against SHA-256 digests pinned below before extraction.
# Usage: scripts/ci/install-security-scanners.sh <destination-directory>
set -euo pipefail

DEST="${1:?destination directory required}"
mkdir -p "$DEST"

ACTIONLINT_VERSION="1.7.12"
ACTIONLINT_SHA256="8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8"
ZIZMOR_VERSION="1.33.1"
ZIZMOR_SHA256="3e6a301c7a820a2501915f5a9de8c0486da82bdec7965f068477538a98743d43"
GITLEAKS_VERSION="8.30.1"
GITLEAKS_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
TRIVY_VERSION="0.77.0"
TRIVY_SHA256="c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6"

arch="$(uname -m)"
if [ "$arch" != "x86_64" ]; then
  echo "::error::install-security-scanners.sh pins linux x86_64 digests only (runner arch: $arch)"
  exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fetch() {
  local url="$1" file="$2" sha="$3"
  bash "$(dirname "$0")/retry.sh" -- curl -fsSL --proto '=https' --tlsv1.2 -o "$tmp/$file" "$url"
  echo "$sha  $tmp/$file" | sha256sum --check --strict -
}

fetch "https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}/actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz" actionlint.tar.gz "$ACTIONLINT_SHA256"
fetch "https://github.com/zizmorcore/zizmor/releases/download/v${ZIZMOR_VERSION}/zizmor-x86_64-unknown-linux-gnu.tar.gz" zizmor.tar.gz "$ZIZMOR_SHA256"
fetch "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" gitleaks.tar.gz "$GITLEAKS_SHA256"
fetch "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz" trivy.tar.gz "$TRIVY_SHA256"

for tool in actionlint zizmor gitleaks trivy; do
  tar -xzf "$tmp/$tool.tar.gz" -C "$DEST" "$tool"
  chmod 0755 "$DEST/$tool"
done

"$DEST/actionlint" -version
"$DEST/zizmor" --version
"$DEST/gitleaks" version
"$DEST/trivy" --version

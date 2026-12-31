#!/usr/bin/env bash
# Audit every npm lock, even when an earlier project is vulnerable or unavailable.
# Fail closed: installation and advisory-query errors both fail the gate.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
failed=0
for dir in apps/desktop apps/vscode tools/developer-monaco; do
  echo "== $dir"
  if ! (cd "$dir" && bash ../../scripts/ci/retry.sh -- npm ci --ignore-scripts --no-fund --no-audit && npm audit --audit-level=moderate); then
    echo "::error::npm dependency audit failed for $dir"
    failed=1
  fi
done
exit "$failed"

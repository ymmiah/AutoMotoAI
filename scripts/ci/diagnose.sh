#!/usr/bin/env bash
# Lightweight failure diagnostics for core CI jobs (run with if: failure()).
# Writes a short classification and copyable local commands to the job summary.
# Read-only: never changes the repository.
#
# Env: MEWLITH_CI_JOB  job id (visual-foundation, test, ui, visual-regression,
#                     office, security, vscode, docker, install)
set -uo pipefail
job="${MEWLITH_CI_JOB:-unknown}"
marker_dir="${RUNNER_TEMP:-${TMPDIR:-/tmp}}"
marker="${marker_dir}/mewlith-retry-exhausted.txt"

if [ -s "$marker" ]; then
  kind="Transient network / download failure"
  why="A dependency install or download still failed after bounded retries:"$'
'"$(sed 's/^/    /' "$marker")"
  fix="Usually temporary (PyPI, npm, Playwright CDN or runner network). Re-run the failed jobs. If it repeats, check the service status and any proxy settings."
else
  case "$job" in
    security)
      kind="Security finding or audit-tool download"
      why="pip-audit, bandit or npm audit reported a problem, or the audit tools could not be installed."
      fix="Fix or upgrade the flagged dependency, or review the bandit finding. Do not silence the check." ;;
    visual-regression|visual-foundation)
      kind="Visual / rendering regression"
      why="A screenshot or rendered asset differs from the committed baseline, or rendering failed."
      fix="Compare the uploaded diff artefacts. Only update baselines when the visual change is intended." ;;
    *)
      kind="Lint, test or build failure"
      why="No install/download retry was exhausted, so the failure is most likely in lint, tests, or the build itself."
      fix="Open the first failed step above and reproduce it locally with the commands below." ;;
  esac
fi

case "$job" in
  visual-foundation) cmds='python -m pip install -r requirements.lock
python -m pytest -q tests/test_visual_foundation.py tests/test_visual_design.py' ;;
  test) cmds='python -m pip install -r requirements.lock
python -m pytest -q
ruff check .' ;;
  ui) cmds='python -m pip install .
cd apps/desktop && npm ci && npx playwright install chromium && npm run test:ui' ;;
  visual-regression) cmds='python -m pip install .
cd apps/desktop && npm ci && npx playwright install chromium && node test/visual-regression.cjs
cd ../.. && python scripts/ci/compare_visual_baselines.py --shots visual-shots --baselines tests/visual-baselines --diff-out visual-diffs' ;;
  office) cmds='python -m pip install -r requirements.lock
python -m pytest -q -rs tests/test_office.py tests/test_archives.py tests/test_wordpress.py tests/test_datafiles.py' ;;
  security) cmds='pip install pip-audit bandit
pip-audit -r requirements.lock && pip-audit -r requirements.txt
bandit -q -r mewlith -ll
(cd apps/vscode && npm ci && npm audit --audit-level=moderate)' ;;
  vscode) cmds='cd apps/vscode
npm ci
npm run lint && npm run test:unit
xvfb-run -a npm run test:integration   # macOS/Windows: npm run test:integration
npm run package' ;;
  docker) cmds='docker build -t mewlith:ci .
docker run --rm -p 8765:8765 -e MEWLITH_ADMIN_USER=owner -e MEWLITH_ADMIN_PASSWORD=ci-only-pass-123 -e MEWLITH_COOKIE_SECURE=0 mewlith:ci' ;;
  install) cmds='bash scripts/install.sh --from-source --yes      # Windows: ./scripts/install.ps1 -FromSource -Yes
python -m pytest -q tests/test_install.py' ;;
  *) cmds='python -m pytest -q' ;;
esac

report() {
  echo "### CI failure diagnostics: ${job}"
  echo
  echo "| Field | Value |"
  echo "| --- | --- |"
  echo "| Classification | ${kind} |"
  echo "| Runner | ${RUNNER_OS:-local} |"
  echo
  echo "${why}"
  echo
  echo "${fix}"
  echo
  echo "Reproduce locally from a clean checkout of this commit:"
  echo
  echo '```bash'
  printf '%s\n' "$cmds"
  echo '```'
}
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  report >> "$GITHUB_STEP_SUMMARY"
else
  report
fi
echo "::notice::CI failure classified as: ${kind}"

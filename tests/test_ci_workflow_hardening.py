"""Guardrails so Developer Studio CI keeps using resilient infrastructure.

These checks fail if a workflow goes back to a bare `apt-get install`, or if a
job is added without `timeout-minutes`. They do not weaken any product
assertion; they only inspect CI files and the path-filter helper.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import importlib.util

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "pr_self_changed", ROOT / "scripts" / "ci" / "pr_self_changed.py"
)
_HELPER = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_HELPER)
any_path_matches = _HELPER.any_path_matches
decide = _HELPER.decide
path_matches = _HELPER.path_matches

WORKFLOWS = ROOT / ".github" / "workflows"
APT_INSTALL = ROOT / "scripts" / "ci" / "apt-install.sh"
PR_HELPER = ROOT / "scripts" / "ci" / "pr_self_changed.py"

JOB_HEADER = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
JOB_LEVEL_USES = re.compile(r"^    uses:\s*")
JOB_LEVEL_TIMEOUT = re.compile(r"^    timeout-minutes:\s*\d+\s*$")
JOB_LEVEL_STEPS = re.compile(r"^    steps:\s*$")
APT_GET = re.compile(r"\bapt-get\s+(update|install)\b")
COMMENT_LINE = re.compile(r"^\s*#")


def _workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.yml"))


def _jobs(text: str) -> list[tuple[str, str]]:
    """Return (job_id, job_body) for top-level jobs: keys."""
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line == "jobs:")
    except StopIteration:
        return []
    jobs: list[tuple[str, list[str]]] = []
    current: str | None = None
    body: list[str] = []
    for line in lines[start + 1 :]:
        match = JOB_HEADER.match(line)
        if match:
            if current is not None:
                jobs.append((current, "\n".join(body)))
            current = match.group(1)
            body = []
            continue
        if current is not None:
            body.append(line)
    if current is not None:
        jobs.append((current, "\n".join(body)))
    return jobs


def _is_reusable_call(body: str) -> bool:
    has_uses = any(JOB_LEVEL_USES.match(line) for line in body.splitlines())
    has_steps = any(JOB_LEVEL_STEPS.match(line) for line in body.splitlines())
    return has_uses and not has_steps


def _code_lines(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not COMMENT_LINE.match(line))


@pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda p: p.name)
def test_every_job_has_timeout_minutes(workflow: Path):
    jobs = _jobs(workflow.read_text(encoding="utf-8"))
    assert jobs, f"{workflow.name} has no jobs"
    missing = []
    for name, body in jobs:
        if _is_reusable_call(body):
            continue
        if not any(JOB_LEVEL_TIMEOUT.match(line) for line in body.splitlines()):
            missing.append(name)
    assert missing == [], f"{workflow.name} jobs missing timeout-minutes: {missing}"


@pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda p: p.name)
def test_workflows_do_not_call_apt_get_directly(workflow: Path):
    text = _code_lines(workflow.read_text(encoding="utf-8"))
    hits = APT_GET.findall(text)
    assert hits == [], (
        f"{workflow.name} must install packages with scripts/ci/apt-install.sh, "
        f"not apt-get directly (found {hits})"
    )


def test_apt_install_helper_still_exists_and_handles_renames():
    text = APT_INSTALL.read_text(encoding="utf-8")
    assert "p7zip-full) printf '%s' 7zip" in text
    assert "ocaml-nox) printf '%s' ocaml" in text
    assert "libpng16-16) printf '%s' libpng16-16t64" in text
    assert "package_in_cache()" in text
    assert "--retry-all-errors" in text
    assert "DNS-over-HTTPS" in text


def test_package_replacement_function():
    if sys.platform == "win32":
        pytest.skip("apt-install.sh is a bash helper for Ubuntu runners")
    probe = subprocess.run(["bash", "-c", "exit 0"], check=False, capture_output=True)
    if probe.returncode != 0:
        pytest.skip("bash is required")
    script = r"""
set -euo pipefail
# shellcheck source=scripts/ci/apt-install.sh
source scripts/ci/apt-install.sh
[ "$(package_replacement p7zip-full)" = 7zip ]
[ "$(package_replacement ocaml-nox)" = ocaml ]
[ "$(package_replacement libpng16-16)" = libpng16-16t64 ]
[ -z "$(package_replacement curl)" ]
"""
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout


@pytest.mark.parametrize("status", [0, 100, 124, 137])
def test_apt_mirror_requires_complete_index_refresh(status):
    """Partial output and even downloaded indexes cannot excuse a failed refresh."""
    if sys.platform == "win32":
        pytest.skip("apt-install.sh is a bash helper for Ubuntu runners")
    script = r"""
set -euo pipefail
source scripts/ci/apt-install.sh
run_root() { :; }
disable_ubuntu_archive_sources() { :; }
write_sources() { :; }
apt_cmd() {
  if [[ "$2" == apt-get && "$3" == update ]]; then
    [[ "$*" == *"Dir::Etc::sourcelist=/etc/apt/sources.list.d/mewlith-ci-ubuntu.sources"* ]] || return 99
    [[ "$*" == *"Dir::Etc::sourceparts=-"* ]] || return 99
    [[ "$*" == *"APT::Update::Error-Mode=any"* ]] || return 99
    printf 'Get:1 http://example.invalid/ubuntu InRelease\n'
    return "$MOCK_UPDATE_STATUS"
  fi
  [[ "$2" == apt-get && "$3" == install ]]
}
resolve_packages_for_suite() { echo RESOLVED; }
packages_installed() { echo INSTALLED; }
REQUESTED_PACKAGES=(r-base-core)
install_from_mirror https://example.invalid/ubuntu resolute /fake/key
"""
    result = subprocess.run(
        ["bash", "-c", script], cwd=ROOT, text=True,
        env={**os.environ, "MOCK_UPDATE_STATUS": str(status)},
        capture_output=True, check=False,
    )
    if status == 0:
        assert result.returncode == 0, result.stderr
        assert "RESOLVED" in result.stdout and "INSTALLED" in result.stdout
    else:
        assert result.returncode == 1
        assert "incomplete" in result.stderr
        assert "RESOLVED" not in result.stdout
        assert "INSTALLED" not in result.stdout


@pytest.mark.parametrize(
    "path,pattern,expected",
    [
        ("mewlith/developer_logic.py", "mewlith/developer_logic.py", True),
        (
            ".github/workflows/developer-shell-v26.yml",
            ".github/workflows/developer-shell-v26.yml",
            True,
        ),
        ("./mewlith/developer_logic.py", "mewlith/developer_logic.py", True),
        ("mewlith/server.py", "mewlith/developer_logic.py", False),
        ("tests/fixtures/v31-logic/test/v31_fixture.hs", "tests/fixtures/v31-logic/**", True),
        ("tests/fixtures/v23-android/app/src/Main.kt", "tests/fixtures/v23-*/**", True),
        ("tests/fixtures/v24-swift/x.swift", "tests/fixtures/v23-*/**", False),
        ("mewlith/web/static/developer-studio.js", "mewlith/web/static/developer-logic.js", False),
    ],
)
def test_path_pattern_matching(path: str, pattern: str, expected: bool):
    assert path_matches(path, pattern) is expected


def test_shared_server_change_does_not_qualify_as_own_files():
    patterns = [
        "mewlith/developer_logic.py",
        "mewlith/web/static/developer-logic.js",
        "tests/test_developer_logic.py",
        "tests/fixtures/v31-logic/**",
        ".github/workflows/developer-logic-v31.yml",
    ]
    shared = ["mewlith/server.py", "mewlith/web/static/developer-studio.js"]
    assert any_path_matches(shared, patterns) is False
    assert any_path_matches(shared + ["mewlith/developer_logic.py"], patterns) is True


def test_non_pull_request_events_always_run_macos(tmp_path: Path):
    """Scheduled and manual runs always keep macOS; pushes are filtered like PRs."""
    assert decide("schedule", [], ["mewlith/developer_logic.py"]) is True
    assert decide("workflow_dispatch", [], ["mewlith/developer_logic.py"]) is True
    assert (
        decide(
            "pull_request",
            ["mewlith/server.py"],
            ["mewlith/developer_logic.py"],
        )
        is False
    )


def test_main_push_touching_only_shared_files_skips_macos():
    """A main push that only changes mewlith/server.py must not queue macOS jobs."""
    patterns = ["mewlith/developer_logic.py", "mewlith/web/static/developer-logic.js"]
    assert decide("push", ["mewlith/server.py"], patterns) is False
    assert decide("push", ["mewlith/server.py", "mewlith/web/static/developer-studio.js"], patterns) is False
    assert decide("push", ["mewlith/server.py", "mewlith/developer_logic.py"], patterns) is True
    assert decide("push", ["mewlith/web/static/developer-logic.js"], patterns) is True


def test_main_push_without_commit_range_keeps_macos(monkeypatch, tmp_path: Path):
    """If the pushed commit range is unknown, keep macOS coverage (self=true)."""
    monkeypatch.delenv("PUSH_BEFORE", raising=False)
    monkeypatch.delenv("PUSH_AFTER", raising=False)
    out = tmp_path / "out"
    rc = _HELPER.main([
        "--event", "push", "--repo", "o/r",
        "--patterns", "mewlith/developer_logic.py", "--github-output", str(out),
    ])
    assert rc == 0
    assert "self=true" in out.read_text(encoding="utf-8")


def test_main_push_compare_api_lists_changed_files(monkeypatch, tmp_path: Path):
    import io
    import json

    seen = {}

    class Resp(io.BytesIO):
        headers = {}
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout=30):
        seen["url"] = request.full_url
        return Resp(json.dumps({"files": [{"filename": "mewlith/server.py"}]}).encode())

    monkeypatch.setattr(_HELPER.urllib.request, "urlopen", fake_urlopen)
    before, after = "a" * 40, "b" * 40
    out = tmp_path / "out"
    rc = _HELPER.main([
        "--event", "push", "--repo", "o/r", "--before", before, "--after", after,
        "--patterns", "mewlith/developer_logic.py", "--github-output", str(out),
    ])
    assert rc == 0
    assert seen["url"].endswith(f"/repos/o/r/compare/{before}...{after}")
    assert "self=false" in out.read_text(encoding="utf-8")

    def renamed(request, timeout=30):
        return Resp(json.dumps({"files": [
            {"filename": "mewlith/developer_logic_new.py", "previous_filename": "mewlith/developer_logic.py"}
        ]}).encode())

    monkeypatch.setattr(_HELPER.urllib.request, "urlopen", renamed)
    out2 = tmp_path / "out2"
    _HELPER.main([
        "--event", "push", "--repo", "o/r", "--before", before, "--after", after,
        "--patterns", "mewlith/developer_logic.py", "--github-output", str(out2),
    ])
    assert "self=true" in out2.read_text(encoding="utf-8")


def test_path_filter_workflow_passes_push_commit_range():
    text = (WORKFLOWS / "ci-path-filter.yml").read_text(encoding="utf-8")
    assert "PUSH_BEFORE: ${{ github.event.before }}" in text
    assert "PUSH_AFTER: ${{ github.event.after }}" in text



def test_pr_self_changed_cli_writes_github_output(tmp_path: Path):
    out = tmp_path / "github-output"
    patterns = tmp_path / "patterns.txt"
    patterns.write_text("mewlith/developer_go.py\n", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            str(PR_HELPER),
            "--event",
            "pull_request",
            "--files",
            "mewlith/server.py,mewlith/web/static/developer-studio.js",
            "--patterns-file",
            str(patterns),
            "--github-output",
            str(out),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "self=false" in out.read_text(encoding="utf-8")


def test_developer_workflows_gate_macos_and_keep_ubuntu_on_shared_paths():
    """Unrelated PRs still trigger Ubuntu jobs; macOS jobs need the path filter."""
    for path in sorted(WORKFLOWS.glob("developer-*.yml")):
        text = path.read_text(encoding="utf-8")
        assert "mewlith/server.py" in text
        # Shared server.py changes must still start the workflow so the Ubuntu
        # (and Windows) jobs run; macOS is kept off by the path filter below.
        import yaml

        data = yaml.safe_load(text)
        on_block = data.get("on") or data.get(True) or {}
        for event in ("pull_request", "push"):
            paths = (on_block.get(event) or {}).get("paths") or []
            assert "mewlith/server.py" in paths, (
                f"{path.name} no longer runs Ubuntu jobs when {event} changes mewlith/server.py"
            )
        assert "uses: ./.github/workflows/ci-path-filter.yml" in text
        assert "needs: paths" in text
        assert "needs.paths.outputs.self == 'true'" in text
        assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in text
        assert "schedule:" in text
        assert "push:" in text
        # Shared files must not be in the reusable filter's own-file patterns.
        block = text.split("patterns: |", 1)[1].split("\n\n", 1)[0]
        assert "mewlith/server.py" not in block
        assert "developer-studio.js" not in block


def test_v23_script_still_requires_status_ok_and_ui_marker():
    text = (ROOT / "tests" / "scripts" / "v23_android_emulator.sh").read_text(encoding="utf-8")
    assert 'grep -q "Status: ok"' in text
    assert "V23_ANDROID_EMULATOR_UI_PASS" in text
    assert "V23_ANDROID_RUNNING" in text
    assert "cat /sdcard/v23-window.xml | grep" not in text
    assert "| grep -q V23_ANDROID_RUNNING" not in text


def test_desktop_workflow_signs_before_updater_and_skips_msix():
    """Authenticode signing must run before updater .sig / SHA256SUMS, and must not sign Store packages."""
    text = (WORKFLOWS / "desktop.yml").read_text(encoding="utf-8")
    assert "azure/trusted-signing-action@" in text
    assert "Azure Artifact Signing skipped" in text
    assert "TRUSTED_SIGNING_ENDPOINT" in text
    assert "TRUSTED_SIGNING_ACCOUNT" in text
    assert "TRUSTED_SIGNING_PROFILE" in text
    assert "AZURE_TENANT_ID" in text and "AZURE_CLIENT_ID" in text
    sign_app = text.find("Sign the app executable")
    sign_inst = text.find("Sign the Windows installers")
    script_call = text.find("updater-sign.ps1")
    msix = text.find("Microsoft Store package (MSIX)")
    assert -1 not in (sign_app, sign_inst, script_call, msix), (sign_app, sign_inst, script_call, msix)
    assert sign_app < sign_inst < script_call < msix
    # The Store package is built after signing and is not in the installer file filter.
    sign_block = text[sign_inst:script_call]
    assert "files-folder-filter: exe,msi" in sign_block
    assert "msix" not in sign_block.lower()
    assert "docs/signing/TRUSTED_SIGNING_SETUP.md" in text


def test_desktop_workflow_builds_unsigned_macos_dmgs():
    """macOS .dmg jobs must run on PRs, stay unsigned, and never write latest.json."""
    text = (WORKFLOWS / "desktop.yml").read_text(encoding="utf-8")
    assert "\n  macos:" in text or "\n  macos:\n" in text or "  macos:" in text
    assert "macos-15" in text and "macos-15-intel" in text
    assert "aarch64-apple-darwin" in text and "x86_64-apple-darwin" in text
    assert "macOS-arm64" in text and "macOS-x64" in text
    assert "collect-macos.sh" in text and "release-macos.sh" in text
    assert "--bundles app,dmg" in text
    for secret in ("APPLE_CERTIFICATE", "APPLE_ID", "APPLE_API_KEY", "APPLE_TEAM_ID"):
        assert secret not in text, secret
    # The updater signing key is only in the steps that sign updater payloads.
    jobs = {"macos": text.split("\n  macos:", 1)[1].split("\n  linux:", 1)[0],
            "linux": text.split("\n  linux:", 1)[1].split("\n  updater-manifest:", 1)[0]}
    for job, body in jobs.items():
        with_key = [st for st in body.split("\n      - ") if "TAURI_SIGNING_PRIVATE_KEY" in st]
        assert with_key and all(st.startswith("name: Sign updater payload") for st in with_key), job
    assert "never writes latest.json" in jobs["macos"]
    assert "updater_manifest.py" in text and "needs: [windows, macos, linux]" in text
    assert 'signingIdentity": "-"' in text or "signingIdentity: '-'" in text or 'signingIdentity": "-"' in macos



# -- Phase 4.0 visual regression (G8) ----------------------------------------------
def test_visual_regression_job_compares_baselines_and_fails():
    """The theme x layout matrix must be compared in CI, and a mismatch must
    fail the job (no `|| true`, no continue-on-error on the compare step)."""
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    jobs = dict(_jobs(text))
    assert "visual-regression" in jobs, "ci.yml has no visual-regression job"
    body = jobs["visual-regression"]
    assert "timeout-minutes:" in body
    assert "test/visual-regression.cjs" in body
    assert "compare_visual_baselines.py" in body
    assert "tests/visual-baselines" in body
    assert "continue-on-error" not in body
    assert "|| true" not in body
    baselines = sorted((ROOT / "tests" / "visual-baselines").glob("*.png"))
    expected = {f"theme-{t}-layout-{l}.png"
                for t in ("midnight", "cloud", "violet")
                for l in ("centred", "workbench")} | {"ui-kit-cloud.png", "ui-kit-dialog-cloud.png", "ui-kit-dialog-midnight.png", "ui-kit-midnight.png"}
    assert {p.name for p in baselines} == expected


def test_package_json_ui_checks_theme_scripts_and_css():
    """node --check covers shell.js, theme-boot.js and visual-studio.js, and
    the zero-dependency CSS + theme-boot checks run in test:ui."""
    import json

    pkg = json.loads((ROOT / "apps" / "desktop" / "package.json").read_text(encoding="utf-8"))
    test_ui = pkg["scripts"]["test:ui"]
    for script in ("shell.js", "theme-boot.js", "visual-studio.js"):
        assert f"node --check ../../mewlith/web/static/{script}" in test_ui, script
    assert "node test/css-check.cjs" in test_ui
    assert "node test/theme-boot.cjs" in test_ui

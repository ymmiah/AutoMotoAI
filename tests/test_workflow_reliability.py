"""Regression checks for CI reliability: no cancelled main/tag runs, a path
filter that keeps coverage when GitHub is flaky, visible skipped release
channels, and Developer Studio push triggers that match pull requests.
"""
from __future__ import annotations

import importlib.util
import urllib.error
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

_SPEC = importlib.util.spec_from_file_location(
    "pr_self_changed_reliability", ROOT / "scripts" / "ci" / "pr_self_changed.py"
)
_HELPER = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_HELPER)


def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), path.name
    return data


def _on(data: dict):
    # PyYAML 1.1 reads the bare key ``on`` as boolean True.
    return data.get("on", data.get(True))


def _workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.yml"))


@pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda p: p.name)
def test_every_workflow_yaml_parses(workflow: Path):
    data = _load(workflow)
    assert "jobs" in data, workflow.name


def _concurrency_blocks(data: dict) -> list[dict]:
    blocks = []
    if isinstance(data.get("concurrency"), dict):
        blocks.append(data["concurrency"])
    elif isinstance(data.get("concurrency"), str):
        blocks.append({"cancel-in-progress": False})
    for job in (data.get("jobs") or {}).values():
        if isinstance(job, dict) and isinstance(job.get("concurrency"), dict):
            blocks.append(job["concurrency"])
    return blocks


@pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda p: p.name)
def test_main_and_tag_runs_are_never_cancelled(workflow: Path):
    data = _load(workflow)
    triggers = _on(data)
    if isinstance(triggers, str):
        triggers = {triggers: None}
    elif isinstance(triggers, list):
        triggers = {name: None for name in triggers}
    triggers = triggers or {}
    runs_outside_prs = any(name != "pull_request" and name != "pull_request_target" for name in triggers)
    for block in _concurrency_blocks(data):
        cancel = block.get("cancel-in-progress", False)
        if cancel is True or str(cancel).strip().lower() == "true":
            assert not runs_outside_prs, (
                f"{workflow.name} cancels in-progress runs unconditionally; merges to main "
                "and tag releases would cancel each other"
            )
        elif isinstance(cancel, str) and "pull_request" in cancel:
            assert "github.event_name == 'pull_request'" in cancel, (workflow.name, cancel)


def test_core_workflows_only_cancel_pull_request_runs():
    for name in ("ci.yml", "desktop.yml", "mobile-clients.yml"):
        block = _load(WORKFLOWS / name)["concurrency"]
        assert block["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}", name


def test_pages_deploy_is_never_cancelled():
    block = _load(WORKFLOWS / "pages.yml")["concurrency"]
    assert block["cancel-in-progress"] is False


def test_path_filter_defaults_to_self_true_on_failure():
    text = (WORKFLOWS / "ci-path-filter.yml").read_text(encoding="utf-8")
    data = _load(WORKFLOWS / "ci-path-filter.yml")
    steps = data["jobs"]["filter"]["steps"]
    checkouts = [s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkouts) >= 2, "checkout should be retried once"
    assert all(s.get("continue-on-error") is True for s in checkouts)
    assert checkouts[1]["if"] == "steps.checkout.outcome == 'failure'"
    filt = next(s for s in steps if s.get("id") == "filter")
    assert filt.get("continue-on-error") is True
    output = str(data["jobs"]["filter"]["outputs"]["self"])
    assert "|| 'true'" in output, output
    assert "steps.filter.outputs.self == 'false'" in output
    assert "self=true" in text


def test_path_filter_script_retries_then_defaults_true(monkeypatch, tmp_path, capsys):
    calls = {"n": 0}

    def boom(*_args, **_kwargs):
        calls["n"] += 1
        raise urllib.error.URLError("503 Service Unavailable")

    monkeypatch.setattr(_HELPER.urllib.request, "urlopen", boom)
    monkeypatch.setattr(_HELPER.time, "sleep", lambda _s: None)
    out = tmp_path / "out"
    rc = _HELPER.main([
        "--event", "pull_request", "--repo", "o/r", "--pr", "1",
        "--patterns", "mewlith/developer_go.py", "--github-output", str(out),
    ])
    assert rc == 0
    assert calls["n"] == _HELPER.FETCH_ATTEMPTS >= 2
    assert "self=true" in out.read_text(encoding="utf-8")


def _paths(data: dict, event: str) -> set[str] | None:
    triggers = _on(data) or {}
    cfg = triggers.get(event)
    if not isinstance(cfg, dict) or "paths" not in cfg:
        return None
    return set(cfg["paths"])


@pytest.mark.parametrize(
    "workflow", sorted(WORKFLOWS.glob("developer-*.yml")), ids=lambda p: p.name
)
def test_developer_push_paths_cover_pull_request_paths(workflow: Path):
    data = _load(workflow)
    pr = _paths(data, "pull_request")
    push = _paths(data, "push")
    if pr is None:
        return
    assert push is not None, f"{workflow.name} push has no paths while pull_request does"
    missing = sorted(pr - push)
    assert missing == [], f"{workflow.name} push.paths omits {missing}"


def test_skipped_release_channels_are_reported_in_job_summaries():
    desktop = (WORKFLOWS / "desktop.yml").read_text(encoding="utf-8")
    publish = (WORKFLOWS / "publish.yml").read_text(encoding="utf-8")
    for text, marker in (
        (desktop, "Azure Artifact Signing skipped - not set"),
        (desktop, "Microsoft Store upload skipped - not set"),
        (publish, "VSCE_PAT secret not set"),
        (publish, "OVSX_PAT secret not set"),
        (publish, "PYPI_PUBLISH repository variable is not true"),
    ):
        idx = text.find(marker)
        assert idx != -1, marker
        window = text[max(0, idx - 200): idx + 1200]
        assert "::warning::" in window, marker
        assert "GITHUB_STEP_SUMMARY" in window, marker
    # Unconfigured channels must not fail the release.
    assert "Microsoft Store upload skipped" in desktop


def test_v27_ubuntu_installs_bundler():
    text = (WORKFLOWS / "developer-scripting-v27.yml").read_text(encoding="utf-8")
    assert "apt-install.sh ruby-full bundler" in text


# -- Security, speed and self-healing pipeline guardrails ---------------------------
import os
import re
import shutil
import subprocess
import sys

RETRY = ROOT / "scripts" / "ci" / "retry.sh"
DIAGNOSE = ROOT / "scripts" / "ci" / "diagnose.sh"
GUARD = ROOT / "scripts" / "ci" / "pipeline_guard.py"
RETRY_ACTION = ROOT / ".github" / "actions" / "retry-step" / "action.yml"
SECURITY_GUARD = WORKFLOWS / "security-guard.yml"

_GUARD_SPEC = importlib.util.spec_from_file_location("pipeline_guard", GUARD)
_GUARD = importlib.util.module_from_spec(_GUARD_SPEC)
assert _GUARD_SPEC is not None and _GUARD_SPEC.loader is not None
_GUARD_SPEC.loader.exec_module(_GUARD)

_BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(
    _BASH is None or sys.platform == "win32",
    reason="bash helper scripts are exercised on Linux/macOS (GitHub runs them with shell: bash everywhere)",
)


def _steps(data: dict):
    for job_id, job in (data.get("jobs") or {}).items():
        for step in (job or {}).get("steps") or []:
            if isinstance(step, dict):
                yield job_id, step


@pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda p: p.name)
def test_every_workflow_declares_least_privilege_permissions(workflow: Path):
    data = _load(workflow)
    assert "permissions" in data, f"{workflow.name} has no top-level permissions"
    perms = data["permissions"]
    assert perms != "write-all", workflow.name
    if isinstance(perms, dict):
        assert perms.get("contents", "read") == "read", (
            f"{workflow.name} top-level contents permission must stay read; elevate per job only"
        )


@pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda p: p.name)
def test_every_job_has_a_timeout(workflow: Path):
    data = _load(workflow)
    for job_id, job in data["jobs"].items():
        if "uses" in job and "steps" not in job:
            continue  # reusable workflow call: timeout lives in the called workflow
        timeout = job.get("timeout-minutes")
        assert isinstance(timeout, int) and 0 < timeout <= 120, (workflow.name, job_id, timeout)


@pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda p: p.name)
def test_checkouts_do_not_persist_credentials(workflow: Path):
    for job_id, step in _steps(_load(workflow)):
        if str(step.get("uses", "")).startswith("actions/checkout@"):
            assert (step.get("with") or {}).get("persist-credentials") is False, (workflow.name, job_id)


_UNSAFE = re.compile(
    r"\$\{\{\s*github\.event\.(?:issue\.(?:title|body)|pull_request\.(?:title|body)|comment\.body)"
)


@pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda p: p.name)
def test_no_untrusted_text_interpolated_into_run_blocks(workflow: Path):
    for job_id, step in _steps(_load(workflow)):
        run = step.get("run")
        if isinstance(run, str):
            assert not _UNSAFE.search(run), (workflow.name, job_id, step.get("name"))
            assert not _GUARD.UNTRUSTED_EXPR.search(run) or any(
                run and b in run for b in ("inputs.open_pr", "inputs.store_upload")
            ), (workflow.name, job_id, step.get("name"))


def test_pipeline_guard_passes_on_this_repository():
    assert _GUARD.workflow_findings(WORKFLOWS) == []
    assert _GUARD.retry_findings(ROOT) == []
    assert _GUARD.secret_findings(ROOT) == []


def test_pipeline_guard_detects_script_injection_and_missing_permissions(tmp_path: Path):
    wf = tmp_path / "wf"
    wf.mkdir()
    (wf / "bad.yml").write_text(
        "name: bad\non: [issues]\njobs:\n  x:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: echo \"${{ github.event.issue.title }}\"\n",
        encoding="utf-8",
    )
    problems = _GUARD.workflow_findings(wf)
    assert any("no top-level permissions" in p for p in problems), problems
    assert any("timeout-minutes" in p for p in problems), problems
    assert any("script injection" in p for p in problems), problems


def test_pipeline_guard_detects_secrets_and_unredacted_har(tmp_path: Path):
    leak = tmp_path / "leak.txt"
    leak.write_text("token = ghp_" + "Z9x8Qw7" * 6 + "\n", encoding="utf-8")
    har = tmp_path / "capture.har"
    har.write_text(
        '{"log": {"entries": [{"request": {"headers": [{"name": "Authorization", "value": "Bearer abc123"}],'
        ' "cookies": []}, "response": {"headers": [{"name": "Set-Cookie", "value": "[REDACTED]"}], "cookies": []}}]}}',
        encoding="utf-8",
    )
    clean = tmp_path / "clean.har"
    clean.write_text(
        '{"log": {"entries": [{"request": {"headers": [{"name": "Cookie", "value": "[REDACTED]"}], "cookies": []}}]}}',
        encoding="utf-8",
    )
    found = _GUARD.secret_findings(tmp_path, ["leak.txt", "capture.har", "clean.har"])
    assert any("GitHub token" in p for p in found), found
    assert any("Authorization" in p for p in found), found
    assert not any(p.startswith("clean.har") for p in found), found


def test_retry_helper_and_composite_action_are_bounded():
    text = RETRY.read_text(encoding="utf-8")
    assert "attempts=5" in text, "retry helper must cap attempts"
    assert "delay * 2" in text, "retry helper must back off exponentially"
    action = _load(RETRY_ACTION)
    assert action["runs"]["using"] == "composite"
    step = action["runs"]["steps"][0]
    assert step["shell"] == "bash"
    assert "inputs.command" not in step["run"]
    assert "inputs.command" in step["env"]["MEWLITH_RETRY_COMMAND"]


def test_network_install_steps_use_the_retry_helper_under_bash():
    install = re.compile(r"^\s*(?:python -m pip install|pip install|npm ci|npm install|npx playwright install|flutter pub get)\b", re.MULTILINE)
    wrapped = 0
    for workflow in _workflow_files():
        for job_id, step in _steps(_load(workflow)):
            run = step.get("run")
            if not isinstance(run, str):
                continue
            assert not install.search(run), (workflow.name, job_id, "network install without retry helper")
            if "scripts/ci/retry.sh" in run:
                wrapped += 1
                assert step.get("shell") == "bash", (workflow.name, job_id)
    assert wrapped >= 20, wrapped


@needs_bash
def test_retry_helper_succeeds_after_transient_failures(tmp_path: Path):
    counter = tmp_path / "n"
    script = tmp_path / "flaky.sh"
    script.write_text(
        f'#!/usr/bin/env bash\nn=$(cat "{counter}" 2>/dev/null || echo 0)\nn=$((n+1))\necho $n > "{counter}"\n[ $n -ge 3 ]\n',
        encoding="utf-8",
    )
    env = {**os.environ, "MEWLITH_RETRY_DELAY": "0", "RUNNER_TEMP": str(tmp_path)}
    result = subprocess.run([_BASH, str(RETRY), "--", _BASH, str(script)], env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert counter.read_text().strip() == "3"
    assert not (tmp_path / "mewlith-retry-exhausted.txt").exists()


@needs_bash
def test_retry_helper_gives_up_after_bounded_attempts(tmp_path: Path):
    counter = tmp_path / "n"
    script = tmp_path / "always.sh"
    script.write_text(f'#!/usr/bin/env bash\necho x >> "{counter}"\nexit 7\n', encoding="utf-8")
    env = {**os.environ, "MEWLITH_RETRY_DELAY": "0", "RUNNER_TEMP": str(tmp_path)}
    result = subprocess.run(
        [_BASH, str(RETRY), "--attempts", "3", "--", _BASH, str(script)], env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 7
    assert counter.read_text().count("x") == 3
    assert (tmp_path / "mewlith-retry-exhausted.txt").exists()


@needs_bash
def test_diagnostics_classify_network_and_test_failures(tmp_path: Path):
    summary = tmp_path / "summary.md"
    env = {**os.environ, "RUNNER_TEMP": str(tmp_path), "GITHUB_STEP_SUMMARY": str(summary), "MEWLITH_CI_JOB": "test"}
    subprocess.run([_BASH, str(DIAGNOSE)], env=env, check=True, capture_output=True)
    text = summary.read_text(encoding="utf-8")
    assert "Lint, test or build failure" in text
    assert "python -m pytest -q" in text
    (tmp_path / "mewlith-retry-exhausted.txt").write_text("npm ci\n", encoding="utf-8")
    summary.write_text("", encoding="utf-8")
    subprocess.run([_BASH, str(DIAGNOSE)], env=env, check=True, capture_output=True)
    assert "Transient network" in summary.read_text(encoding="utf-8")


def test_core_ci_jobs_write_failure_diagnostics():
    data = _load(WORKFLOWS / "ci.yml")
    for job_id, job in data["jobs"].items():
        last = job["steps"][-1]
        assert last.get("if") == "failure()", job_id
        assert "scripts/ci/diagnose.sh" in last.get("run", ""), job_id
        assert last["env"]["MEWLITH_CI_JOB"] == job_id


def test_security_guard_is_read_only_and_runs_weekly():
    data = _load(SECURITY_GUARD)
    triggers = _on(data)
    assert "schedule" in triggers and "workflow_dispatch" in triggers
    assert "pull_request" in triggers
    assert data["permissions"] == {"contents": "read"}
    for job_id, job in data["jobs"].items():
        assert "permissions" not in job, job_id
    text = SECURITY_GUARD.read_text(encoding="utf-8")
    assert "scripts/ci/pipeline_guard.py" in text
    assert "tests/test_workflow_reliability.py" in text
    assert "git push" not in text and "git commit" not in text
    block = data["concurrency"]
    assert block["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_all_npm_locks_share_the_same_security_gate():
    for workflow in ("ci.yml", "security-guard.yml"):
        steps = list(_steps(_load(WORKFLOWS / workflow)))
        audits = [step for _, step in steps if "npm-audit-all.sh" in step.get("run", "")]
        assert len(audits) == 1
        assert audits[0].get("continue-on-error", False) is False
        assert audits[0]["shell"] == "bash"


@needs_bash
@pytest.mark.parametrize("failure", ["", "apps/desktop:ci", "apps/vscode:audit", "tools/developer-monaco:audit"])
def test_npm_audit_gate_checks_every_lock_and_fails_closed(tmp_path, failure):
    # Run the real helper with synthetic packages; no registry calls or installs.
    root = tmp_path / "repo"
    helper = root / "scripts" / "ci"
    helper.mkdir(parents=True)
    shutil.copyfile(ROOT / "scripts" / "ci" / "npm-audit-all.sh", helper / "npm-audit-all.sh")
    (helper / "retry.sh").write_text('#!/usr/bin/env bash\nshift\n"$@"\n', encoding="utf-8")
    projects = ["apps/desktop", "apps/vscode", "tools/developer-monaco"]
    for project in projects:
        (root / project).mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    npm = bin_dir / "npm"
    npm.write_text(
        '#!/usr/bin/env bash\n'
        'project="${PWD#"$TEST_ROOT/"}"\n'
        'echo "$project:$1" >> "$TEST_LOG"\n'
        'if [[ "$project:$1" == "$TEST_FAILURE" ]]; then exit 7; fi\n',
        encoding="utf-8",
    )
    npm.chmod(0o755)
    log = tmp_path / "npm.log"
    env = {**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
           "TEST_ROOT": str(root), "TEST_LOG": str(log), "TEST_FAILURE": failure}
    result = subprocess.run([_BASH, str(helper / "npm-audit-all.sh")], env=env,
                            capture_output=True, text=True, timeout=15, check=False)
    expected = [f"{project}:{action}" for project in projects for action in ("ci", "audit")
                if not (action == "audit" and failure == f"{project}:ci")]
    assert log.read_text(encoding="utf-8").splitlines() == expected
    assert result.returncode == (1 if failure else 0), result.stdout + result.stderr


def test_dependency_caches_are_configured():
    missing = []
    for workflow in _workflow_files():
        for job_id, step in _steps(_load(workflow)):
            uses = str(step.get("uses", ""))
            if not uses.startswith("actions/setup-python@"):
                continue
            with_ = step.get("with") or {}
            if with_.get("cache") == "pip":
                continue
            # Release workflows must not restore dependency caches (zizmor
            # cache-poisoning): publish.yml only runs for tags, and desktop.yml
            # also builds tagged releases. Both must disable the cache explicitly.
            if workflow.name in {"desktop.yml", "publish.yml"} and with_.get("package-manager-cache") is False:
                continue
            missing.append((workflow.name, job_id, "pip"))
    assert missing == [], missing
    ci = _load(WORKFLOWS / "ci.yml")
    node_cached = [
        step for _, step in _steps(ci)
        if str(step.get("uses", "")).startswith("actions/setup-node@") and (step.get("with") or {}).get("cache") == "npm"
    ]
    assert len(node_cached) >= 4
    desktop = (WORKFLOWS / "desktop.yml").read_text(encoding="utf-8")
    assert desktop.count("Swatinem/rust-cache@") >= 3


def test_developer_workflows_keep_ubuntu_on_server_py_but_gate_macos():
    """Shared mewlith/server.py changes still start every developer workflow so
    Ubuntu/Windows jobs run, but the own-file path filter must keep macOS jobs
    off unless that version's own files changed (PRs and main pushes alike)."""
    for wf in sorted(Path(".github/workflows").glob("developer-*.yml")):
        data = yaml.safe_load(wf.read_text(encoding="utf-8"))
        on_block = data.get("on") or data.get(True) or {}
        for event in ("pull_request", "push"):
            paths = (on_block.get(event) or {}).get("paths") or []
            assert "mewlith/server.py" in paths, (
                f"{wf.name} no longer runs Ubuntu jobs when {event} changes mewlith/server.py"
            )
        text = wf.read_text(encoding="utf-8")
        assert "uses: ./.github/workflows/ci-path-filter.yml" in text, wf.name
        assert "needs.paths.outputs.self" in text, f"{wf.name} does not gate macOS on the path filter"
        block = text.split("patterns: |", 1)[1].split("\n\n", 1)[0]
        assert "mewlith/server.py" not in block, f"{wf.name} treats server.py as an own file"
    # Pushes to main are filtered by the commits they changed, not always macOS.
    assert _HELPER.decide("push", ["mewlith/server.py"], ["mewlith/developer_go.py"]) is False
    assert _HELPER.decide("push", ["mewlith/developer_go.py"], ["mewlith/developer_go.py"]) is True
    assert _HELPER.decide("schedule", None, ["mewlith/developer_go.py"]) is True


def test_pipeline_guard_blocks_pil_imagemath_usage(tmp_path):
    """Pipeline guard must block PIL.ImageMath while Pillow CVE-2026-137940 is unfixed upstream."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "pipeline_guard", Path("scripts/ci/pipeline_guard.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Repo itself must have zero banned API findings
    assert mod.banned_api_findings(Path(".")) == []

    # Synthetic violation must be caught
    bad = tmp_path / "mewlith" / "bad_img.py"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text("from PIL import ImageMath\n", encoding="utf-8")
    findings = mod.banned_api_findings(tmp_path, files=["mewlith/bad_img.py"])
    assert len(findings) == 1
    assert "ImageMath" in findings[0]


def test_macos_runner_fanout_stays_within_capacity_and_preserves_checks():
    """ci.yml spreads macOS across Intel and arm64 pools while keeping required check
    names, and desktop.yml serialises its two macOS builds so total concurrent macOS
    jobs on a PR stay under GitHub's 5-runner limit."""
    ci = _load(WORKFLOWS / "ci.yml")
    test_inc = ci["jobs"]["test"]["strategy"]["matrix"]["include"]
    macos_test = [e for e in test_inc if e["os"] == "macos-latest"]
    assert {e["python"] for e in macos_test} == {"3.11", "3.13"}
    assert {e["runner"] for e in macos_test} == {"macos-15", "macos-15-intel"}
    assert ci["jobs"]["test"]["name"] == "test (${{ matrix.os }}, ${{ matrix.python }})"

    inst_inc = ci["jobs"]["install"]["strategy"]["matrix"]["include"]
    macos_inst = [e for e in inst_inc if e["os"] == "macos-latest"]
    assert len(macos_inst) == 1
    assert macos_inst[0]["runner"] == "macos-15-intel"
    assert ci["jobs"]["install"]["name"] == "install (${{ matrix.os }})"

    desktop = _load(WORKFLOWS / "desktop.yml")
    assert desktop["jobs"]["macos"]["strategy"].get("max-parallel") == 1

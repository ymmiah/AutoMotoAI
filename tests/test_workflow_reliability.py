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

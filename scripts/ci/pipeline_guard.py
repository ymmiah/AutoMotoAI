#!/usr/bin/env python3
"""Security & Pipeline Guard for Mewlith GitHub Actions.

Read-only static checks over the repository. Exit code 1 when a problem is found.

Checks
  1. Every .github/workflows/*.yml parses, declares top-level permissions,
     and never grants write-all.
  2. Every job has timeout-minutes (reusable-workflow calls are exempt:
     GitHub does not allow the key there; the called workflow's jobs have it).
  3. Every actions/checkout step sets persist-credentials: false.
  4. Every external action is pinned to a full commit SHA.
  5. No pull_request_target trigger that could expose secrets to untrusted code.
  6. No direct interpolation of attacker-controlled text (issue, pull request,
     comment, review, commit messages, branch names, dispatch inputs) inside a
     run: block (script injection). Pass such values through env:.
  7. Retry helper and composite action are present and bounded.
  8. Secret-pattern scan of tracked files: GitHub / cloud / API tokens, private
     keys, and unredacted HAR Authorization / Cookie headers.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

UNTRUSTED_EXPR = re.compile(
    r"\$\{\{\s*(?:"
    r"github\.event\.(?:issue|pull_request|comment|review|discussion|discussion_comment|head_commit)\.(?:title|body|message)"
    r"|github\.event\.commits\b[^}]*\.message"
    r"|github\.event\.pull_request\.(?:head|base)\.(?:ref|label)"
    r"|github\.head_ref"
    r"|github\.event\.inputs\.[A-Za-z0-9_-]+"
    r"|inputs\.[A-Za-z0-9_-]+"
    r")[^}]*\}\}"
)
# Boolean workflow_dispatch inputs cannot carry shell syntax.
BOOLEAN_INPUTS = {"open_pr", "store_upload"}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("OpenAI-style key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b")),
    ("NVIDIA API key", re.compile(r"\bnvapi-[A-Za-z0-9_-]{40,}\b")),
    ("Groq API key", re.compile(r"\bgsk_[A-Za-z0-9]{40,}\b")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{34,}\b")),
]
PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY-----\r?\n"
    r"[A-Za-z0-9+/=\r\n]{200,}?"
    r"-----END"
)
SENSITIVE_HAR_HEADERS = {"authorization", "cookie", "set-cookie", "proxy-authorization", "x-api-key"}
REDACTED = re.compile(r"^(?:|\[?redacted\]?|\*+|<redacted>|x+)$", re.IGNORECASE)
# Vendored upstream test fixtures that intentionally contain throw-away keys.
ALLOWLIST_PREFIXES = ("third_party/ios-toolchain/Vendor/swift-rcodesign/Tests/fixtures/",)
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".icns", ".webp", ".woff", ".woff2", ".ttf", ".zip", ".gz", ".pdf"}


def _on(data: dict):
    return data.get("on", data.get(True))


def workflow_findings(workflows: Path) -> list[str]:
    problems: list[str] = []
    files = sorted(workflows.glob("*.yml")) + sorted(workflows.glob("*.yaml"))
    if not files:
        return [f"no workflows found in {workflows}"]
    for path in files:
        name = path.name
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            problems.append(f"{name}: YAML parse error: {exc}")
            continue
        if not isinstance(data, dict) or "jobs" not in data:
            problems.append(f"{name}: missing jobs")
            continue
        perms = data.get("permissions")
        if perms is None:
            problems.append(f"{name}: no top-level permissions (declare least privilege, e.g. contents: read)")
        elif perms == "write-all" or (isinstance(perms, dict) and "write-all" in perms.values()):
            problems.append(f"{name}: top-level permissions grant write-all")
        triggers = _on(data)
        names = set(triggers) if isinstance(triggers, (dict, list)) else {triggers}
        if "pull_request_target" in names:
            problems.append(f"{name}: uses pull_request_target")
        for job_id, job in (data.get("jobs") or {}).items():
            if not isinstance(job, dict):
                continue
            reusable = "uses" in job and "steps" not in job
            if not reusable and "timeout-minutes" not in job:
                problems.append(f"{name}: job {job_id} has no timeout-minutes")
            if job.get("permissions") == "write-all":
                problems.append(f"{name}: job {job_id} grants write-all")
            for step in job.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                uses = str(step.get("uses", ""))
                if (
                    uses.startswith("actions/checkout@")
                    and (step.get("with") or {}).get("persist-credentials") is not False
                ):
                        problems.append(f"{name}: job {job_id} checkout keeps git credentials (set persist-credentials: false)")
                if (
                    uses
                    and not uses.startswith("./")
                    and not uses.startswith("docker://")
                    and not re.search(r"@[0-9a-f]{40}$", uses)
                ):
                        problems.append(f"{name}: action {uses} is not pinned to a commit SHA")
                run = step.get("run")
                if isinstance(run, str):
                    for m in UNTRUSTED_EXPR.finditer(run):
                        expr = m.group(0)
                        tail = expr.rstrip("} ").rsplit(".", 1)[-1].strip()
                        if tail in BOOLEAN_INPUTS:
                            continue
                        problems.append(
                            f"{name}: job {job_id} step {step.get('name', '?')!r} interpolates {expr} "
                            "directly in run: (script injection risk; pass it via env:)"
                        )
    return problems


def retry_findings(root: Path) -> list[str]:
    problems: list[str] = []
    helper = root / "scripts" / "ci" / "retry.sh"
    action = root / ".github" / "actions" / "retry-step" / "action.yml"
    if not helper.is_file():
        problems.append("scripts/ci/retry.sh is missing")
    else:
        text = helper.read_text(encoding="utf-8")
        for marker in ("attempts=5", "delay * 2", "mewlith-retry-exhausted.txt"):
            if marker not in text:
                problems.append(f"scripts/ci/retry.sh lost bounded-retry marker {marker!r}")
    if not action.is_file():
        problems.append(".github/actions/retry-step/action.yml is missing")
    else:
        data = yaml.safe_load(action.read_text(encoding="utf-8")) or {}
        steps = (data.get("runs") or {}).get("steps") or []
        run_steps = [s for s in steps if isinstance(s, dict) and "run" in s]
        if not run_steps:
            problems.append("retry-step composite action has no run step")
        for s in run_steps:
            if "MEWLITH_RETRY_COMMAND" not in (s.get("env") or {}):
                problems.append("retry-step composite action must pass its command through env")
            if "inputs.command" in str(s.get("run", "")):
                problems.append("retry-step composite action interpolates inputs.command into run:")
    for path in sorted((root / ".github" / "workflows").glob("*.yml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue
        for job_id, job in ((data or {}).get("jobs") or {}).items():
            for step in (job or {}).get("steps") or []:
                if (
                    isinstance(step, dict)
                    and "scripts/ci/retry.sh" in str(step.get("run", ""))
                    and step.get("shell") != "bash"
                ):
                        problems.append(f"{path.name}: job {job_id} retry step must set shell: bash")
    return problems


def _looks_like_placeholder(token: str) -> bool:
    """Test fixtures use obviously fake values such as ghp_abcdefghijklmnopqrstuvwxyz0123456789."""
    body = token.split("_", 1)[-1].lower()
    if "abcdefghij" in body or "0123456789abcdef" in body:
        return True
    return len(set(body)) <= 4


def _tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8", "replace").split("\0") if p]


def _har_findings(rel: str, text: str) -> list[str]:
    problems: list[str] = []
    try:
        har = json.loads(text)
    except ValueError:
        return [f"{rel}: HAR file is not valid JSON"]
    for entry in ((har.get("log") or {}).get("entries") or []):
        for side in ("request", "response"):
            part = entry.get(side) or {}
            for header in part.get("headers") or []:
                hname = str(header.get("name", "")).lower()
                value = str(header.get("value", "")).strip()
                if hname in SENSITIVE_HAR_HEADERS and not REDACTED.match(value):
                    problems.append(f"{rel}: HAR {side} header {header.get('name')} is not redacted")
            for cookie in part.get("cookies") or []:
                if not REDACTED.match(str(cookie.get("value", "")).strip()):
                    problems.append(f"{rel}: HAR {side} cookie {cookie.get('name')} is not redacted")
    return problems


def secret_findings(root: Path, files: list[str] | None = None) -> list[str]:
    problems: list[str] = []
    for rel in files if files is not None else _tracked_files(root):
        if rel.startswith(ALLOWLIST_PREFIXES):
            continue
        path = root / rel
        if path.suffix.lower() in SKIP_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if path.suffix.lower() == ".har":
            problems.extend(_har_findings(rel, text))
        for lineno, line in enumerate(text.splitlines(), 1):
            for label, pattern in SECRET_PATTERNS:
                for m in pattern.finditer(line):
                    if _looks_like_placeholder(m.group(0)):
                        continue
                    problems.append(f"{rel}:{lineno}: possible {label} committed")
        if PRIVATE_KEY.search(text):
            problems.append(f"{rel}: private key block committed")
    return problems




BANNED_PYTHON_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "PIL.ImageMath usage (blocked while Pillow CVE-2026-137940 has no upstream fix)",
        re.compile(r"\bImageMath\b"),
    ),
]


def banned_api_findings(root: Path, files: list[str] | None = None) -> list[str]:
    """Fail if Mewlith runtime code imports or calls a dependency API with an unfixed CVE."""
    problems: list[str] = []
    for rel in files if files is not None else _tracked_files(root):
        if not rel.startswith("mewlith/") or not rel.endswith(".py"):
            continue
        path = root / rel
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            for label, pattern in BANNED_PYTHON_PATTERNS:
                if pattern.search(line):
                    problems.append(f"{rel}:{lineno}: {label}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--skip-secrets", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    problems = workflow_findings(root / ".github" / "workflows") + retry_findings(root) + banned_api_findings(root)
    if not args.skip_secrets:
        problems += secret_findings(root)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if problems:
        print(f"Pipeline guard found {len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
            print(f"::error::{p}")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as fh:
                fh.write("### Security & Pipeline Guard: problems found\n\n")
                fh.writelines(f"- {p}\n" for p in problems)
        return 1
    print("Pipeline guard: workflows, retry helper and tracked files look good.")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(
                "### Security & Pipeline Guard: passed\n\n"
                "Workflow permissions, timeouts, checkout credentials, action pins, "
                "script-injection checks, retry helper and secret-pattern scan all passed.\n"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())


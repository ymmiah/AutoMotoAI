#!/usr/bin/env python3
"""Decide whether a CI event should run heavy macOS / real-toolchain jobs.

Scheduled and manually dispatched runs always qualify, so the staggered
weekly macOS coverage is kept. A pull request or a push to main qualifies
only when it touches one of the version-specific path patterns. Shared files
such as mewlith/server.py or developer-studio.js are deliberately excluded
from those patterns so that a change to a shared file does not re-queue
every older version's macOS jobs. Ubuntu and Windows jobs still run because
the workflow-level path filters include the shared files.

If the changed-file list cannot be retrieved, this script reports
self=true so coverage is not silently dropped.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Iterable, List, Optional, Sequence


def path_matches(path: str, pattern: str) -> bool:
    path = path.replace("\\", "/")
    if path.startswith("./"):
        path = path[2:]
    pattern = pattern.strip().strip("\"'").replace("\\", "/")
    if pattern.startswith("./"):
        pattern = pattern[2:]
    if not pattern or pattern.startswith("#"):
        return False
    if path == pattern:
        return True
    regex = "^" + re.escape(pattern)
    regex = regex.replace(r"\*\*/", "(?:.*/)?")
    regex = regex.replace(r"\*\*", ".*")
    regex = regex.replace(r"\*", "[^/]*")
    regex = regex.replace(r"\?", ".")
    regex += "$"
    return re.search(regex, path) is not None


def any_path_matches(files: Iterable[str], patterns: Sequence[str]) -> bool:
    cleaned = [p.strip() for p in patterns if p.strip() and not p.strip().startswith("#")]
    for path in files:
        for pattern in cleaned:
            if path_matches(path, pattern):
                return True
    return False


def load_patterns(text: str) -> List[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


FETCH_ATTEMPTS = 3
FETCH_BACKOFF_SECONDS = 2


def fetch_pr_files(repo: str, number: int, token: str) -> List[str]:
    files: List[str] = []
    url: Optional[str] = (
        f"https://api.github.com/repos/{repo}/pulls/{number}/files?per_page=100"
    )
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "mewlith-ci-pr-self-changed",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    while url:
        request = urllib.request.Request(url, headers=headers)
        last_exc: Optional[Exception] = None
        for attempt in range(FETCH_ATTEMPTS):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    payload = json.load(response)
                    files.extend(item.get("filename", "") for item in payload if item.get("filename"))
                    link = response.headers.get("Link", "")
                last_exc = None
                break
            except urllib.error.HTTPError as exc:
                last_exc = exc
                # Retry only transient server errors / rate limits; 4xx will not heal.
                if exc.code < 500 and exc.code != 429:
                    break
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                last_exc = exc
            if attempt + 1 < FETCH_ATTEMPTS:
                time.sleep(FETCH_BACKOFF_SECONDS * (attempt + 1))
        if last_exc is not None:
            raise RuntimeError(f"could not list pull request files: {last_exc}") from last_exc
        url = None
        for part in link.split(","):
            if 'rel="next"' in part:
                url = part.split(";", 1)[0].strip().strip("<>")
                break
    return files


_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_ZERO_SHA_RE = re.compile(r"^0+$")
# The compare API lists at most 300 files; a longer push cannot be judged safely.
COMPARE_FILE_LIMIT = 300


def fetch_push_files(repo: str, before: str, after: str, token: str) -> List[str]:
    """List files changed by a push, using the compare API (checkout is shallow)."""
    before = (before or "").strip()
    after = (after or "").strip()
    if not repo or not _SHA_RE.match(before) or not _SHA_RE.match(after) or _ZERO_SHA_RE.match(before):
        raise RuntimeError("push event needs --repo and valid --before/--after commit SHAs")
    url = f"https://api.github.com/repos/{repo}/compare/{before}...{after}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "mewlith-ci-pr-self-changed",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    last_exc: Optional[Exception] = None
    payload = None
    for attempt in range(FETCH_ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.load(response)
            last_exc = None
            break
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code < 500 and exc.code != 429:
                break
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_exc = exc
        if attempt + 1 < FETCH_ATTEMPTS:
            time.sleep(FETCH_BACKOFF_SECONDS * (attempt + 1))
    if last_exc is not None:
        raise RuntimeError(f"could not compare pushed commits: {last_exc}") from last_exc
    entries = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise RuntimeError("compare response did not include a file list")
    if len(entries) >= COMPARE_FILE_LIMIT:
        raise RuntimeError("push changed 300 or more files; file list may be truncated")
    files: List[str] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        for key in ("filename", "previous_filename"):
            if item.get(key):
                files.append(item[key])
    return files


def decide(
    event: str,
    files: Optional[Sequence[str]],
    patterns: Sequence[str],
    *,
    repo: str = "",
    pr: Optional[int] = None,
    token: str = "",
    before: str = "",
    after: str = "",
) -> bool:
    event = (event or "").strip()
    if event == "push":
        # Main pushes are filtered like pull requests so a shared-file change
        # (for example mewlith/server.py) keeps Ubuntu/Windows coverage without
        # queueing every Developer Studio macOS job.
        if files is None:
            files = fetch_push_files(repo, before, after, token)
        return any_path_matches(files, patterns)
    if event != "pull_request":
        return True
    if files is None:
        if not repo or not pr:
            raise RuntimeError("pull_request event needs --files, or --repo and --pr")
        files = fetch_pr_files(repo, pr, token)
    return any_path_matches(files, patterns)


def write_output(path: str, value: bool) -> None:
    line = f"self={'true' if value else 'false'}\n"
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line)
    sys.stdout.write(line)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", default=os.environ.get("GITHUB_EVENT_NAME", ""))
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--pr", default="", help="Pull request number")
    parser.add_argument("--patterns", default="", help="Newline or comma separated patterns")
    parser.add_argument("--patterns-file", default="")
    parser.add_argument("--files", default="", help="Comma-separated file list (tests / offline)")
    parser.add_argument("--files-file", default="")
    parser.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT", ""))
    parser.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    parser.add_argument("--before", default=os.environ.get("PUSH_BEFORE", ""), help="Push event: previous commit SHA")
    parser.add_argument("--after", default=os.environ.get("PUSH_AFTER", ""), help="Push event: new commit SHA")
    args = parser.parse_args(argv)

    if args.patterns_file:
        with open(args.patterns_file, encoding="utf-8") as handle:
            patterns = load_patterns(handle.read())
    else:
        patterns = load_patterns(args.patterns.replace(",", "\n"))

    files: Optional[List[str]]
    if args.files_file:
        with open(args.files_file, encoding="utf-8") as handle:
            files = [line.strip() for line in handle if line.strip()]
    elif args.files:
        files = [part.strip() for part in args.files.split(",") if part.strip()]
    else:
        files = None

    pr_number: Optional[int] = None
    if str(args.pr).strip():
        pr_number = int(args.pr)

    try:
        value = decide(
            args.event,
            files,
            patterns,
            repo=args.repo,
            pr=pr_number,
            token=args.token,
            before=args.before,
            after=args.after,
        )
    except Exception as exc:  # noqa: BLE001 — fail closed toward running macOS
        sys.stderr.write(f"pr_self_changed: {exc}; defaulting to self=true so coverage is kept\n")
        value = True
    write_output(args.github_output, value)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

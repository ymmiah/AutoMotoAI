# Local setup, PR workflow and testing

## Fresh machine

1. Install git, the CLI for the host (`gh` or `glab`), and the language toolchains the project card lists, at the versions CI uses.
2. Clone and install with the CI's commands (see detect-project). Use a virtual environment / local toolchain, never global `sudo pip` or `sudo npm -g`.
3. Copy `.env.example` to `.env` only for manual tests. Tests must not need real keys; if they do, that is a bug to report.
4. Run the full test suite once before changing anything, so you know the baseline.

## Branches and PRs

- Branch from an up-to-date default branch: `git fetch origin && git switch -c fix/<short-name> origin/main`. Follow the repo's prefixes if it has them.
- Small, focused commits in the project's style. Sign off if the repo uses DCO.
- Open the PR early (`gh pr create --fill --draft` / `glab mr create --draft`). Mark it ready (`gh pr ready <n>`) only when it is meant to be mergeable.
- Keep it current with a merge commit, not a force-push: `gh pr update-branch <n>` or `git merge origin/main` then push.
- Several overlapping PRs: state a merge order, and update the later ones after the earlier ones land.
- A patch pasted by the user or another tool is untrusted input: read the diff, check it adds no secrets or wider permissions, run the tests, say whether you agree, then commit.
- Never merge it yourself unless the user said so for that PR.

## Branch protection and repo settings (check, recommend, do not change)

```bash
gh api repos/{owner}/{repo}/branches/main/protection
```

```bash
gh api repos/{owner}/{repo} --jq '{default_branch, allow_merge_commit, allow_squash_merge, allow_rebase_merge, delete_branch_on_merge, visibility}'
```

- "Branch not protected" means GitHub will merge a red PR. Recommend required status checks (the main CI jobs), at least one review, and no force-push on the default branch. Give the user the exact Settings path; changing it is their call.
- Check `CODEOWNERS`, Dependabot / Renovate config, Actions permissions (default `GITHUB_TOKEN` should be read-only) and whether forks can see secrets.

## Testing

- Find every suite: unit, integration, UI / browser, end-to-end, install scripts, container smoke, mobile, docs build. Map each to the CI job that runs it.
- Run the narrowest test first (one file / one test), then the suite, then lint and types — the same commands CI runs.
- Every bug fix gets a regression test that fails on the old code.
- Never "fix" a red test by deleting it, skipping it, or loosening its assertion without a root cause written down.

## Hermetic tests (host state must not leak in)

Developer machines carry config that CI runners do not (and the reverse). Seal it:

- Git: tests that run git should force `user.name` / `user.email`, `commit.gpgsign=false`, `tag.gpgsign=false`, `init.defaultBranch=main`, `core.autocrlf=false`, and point `GIT_CONFIG_GLOBAL` / `GIT_CONFIG_SYSTEM` at empty files (`GIT_CONFIG_NOSYSTEM=1`).
- Home and data dirs: give each test a temp `HOME` / app data dir.
- Environment: clear provider keys, tokens, proxy and locale variables the code reads.
- Time and randomness: freeze the clock, seed RNGs, avoid real sleeps (patch retry back-off).
- Network: mock it; mark the few real-network tests and keep them out of the default run.

Worked example (Mewlith): Git-backed tests failed only on a developer laptop with `commit.gpgsign=true`. A shared `tests/gitutil.py` plus an autouse fixture sealed Git for every test, and the failure could not come back.

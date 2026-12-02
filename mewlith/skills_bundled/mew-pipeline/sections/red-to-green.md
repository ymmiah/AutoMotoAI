# Red check to green

## 1. Read the real failure

GitHub:

```bash
gh pr checks <number>
```

```bash
gh run list --branch <branch> --limit 10
```

```bash
gh run view <run-id> --log-failed
```

GitLab: `glab ci status`, `glab ci view`, `glab ci trace <job-id>`. Others: open the job log in the provider UI or API.

Go to the **first** real error, not the last cancelled step. Write down: job name, step, command, first error line, OS / runner.

## 2. Flake or real?

Usually a flake — re-run the failed job once (`gh run rerun <run-id> --failed`), do not change the product:

- runner capacity, queueing, "The hosted runner lost communication", "The operation was canceled" caused by a newer push (concurrency group)
- transient download failures (toolchains, SDKs, NDK, registry 5xx, rate limits)
- a single timeout on a job that is otherwise stable

Usually real — fix in code and add a test:

- assertion failure, compile error, type error, lint error
- dependency audit finding
- a file, artefact or name that no longer exists (after a rename or version bump)
- failing only on one OS, or only on a fresh checkout

If the re-run fails the same way, it is real. If it flips between runs, it is a flaky test — find the race or leaked state; do not retry forever.

## 3. Reproduce locally with the CI's exact command

Copy the command from the workflow file, run it with the same language version. Not reproducible locally → compare OS, versions, env vars, file modes, locale, and whether CI used a clean checkout.

## 4. Failure classes and fixes

| Class | Signs | Fix |
|---|---|---|
| Test assertion | `AssertionError`, `expected ... got ...` | Reproduce one test (`pytest path::name -x`, `npm test -- -t name`, `go test -run Name ./pkg`, `cargo test name`). Fix code or a genuinely wrong test; explain which. |
| Compile / type | `error[E...]`, `TS2345`, `cannot find symbol`, mypy errors | Fix the code. Do not add blanket `any` / `# type: ignore` / `#[allow]` without a reason. |
| Lint / format | ruff, eslint, clippy `-D warnings`, gofmt, prettier, `dotnet format` | Run the formatter / linter locally with the CI's config and version. Code used only in some build profiles (release-only, feature-gated, platform-gated) must still be clean in the profile CI checks — gate it with the right `cfg` / build tag, don't silence the whole crate. |
| Dependency audit | `npm audit`, `pip-audit`, `cargo audit`, `osv-scanner`, Dependabot alert | Read the advisory. Bump the direct dependency, or pin the transitive one precisely (`overrides` in npm, `resolutions` in yarn, `constraints.txt` in pip, `[patch]` in Cargo). Re-run the audit. No blanket ignore; a documented, dated exception only if no fix exists and the code path is unreachable. |
| Lockfile drift | `npm ci` "lock file out of sync", `cargo --locked` fails, `poetry.lock` mismatch | Regenerate the lockfile with the project's tool and version, commit it. |
| Missing artefact / renamed path | `No such file`, `pattern matched no files`, upload-artifact empty | Search the repo for the old name (`git grep -n old-name`). Read names from the source of truth (manifest / config) instead of hard-coding. |
| Version mismatch | "versions do not agree", publish rejects existing version | Bump every file that carries the version together. |
| File mode / line endings | `Permission denied` on a script, CRLF in shell scripts, snapshot diffs on Windows | `git update-index --chmod=+x path`; add `.gitattributes` (`*.sh text eol=lf`). |
| OS-specific | passes on Linux, fails on Windows/macOS | Paths (`/` vs `\`), file locks (close files / DB connections before delete), timestamps (ctime unreliable on Windows; use content hashes), case-insensitive filesystems, shell differences (bash vs PowerShell). |
| Race / timing | intermittent, deadline / timeout, "already exited" | Wait for a condition instead of sleeping; reap a process before reporting its state; widen a deadline only with evidence. |
| Leaked host state | fails only for one person or one runner | Seal the test (see setup-and-testing: hermetic tests). |
| Secrets missing | `secrets.X` empty on PRs from forks or Dependabot | Make the step skip cleanly with a notice when the secret is absent; never print secrets; never move secrets to `pull_request_target` with a PR checkout. |
| Permissions | 403 from the API, "Resource not accessible by integration" | Add the narrowest `permissions:` the job needs (e.g. `pull-requests: write` for one job), not `write-all`. |
| Stale branch | conflicts, CI ran on an old merge base, fixed on main already | Update the branch with a merge commit, then re-check. |
| Docs build | strict mode, broken link / anchor | Fix the link; search for stale names after renames. |
| Container | build fails, health check fails | Build locally with the same Dockerfile and build args; check the health path and port. |
| Mobile | Gradle / SDK / Xcode / signing | Re-run download flakes once; debug builds should not need signing; real analyse / test failures need code fixes. |
| Cancelled | "canceled", "higher priority waiting request" | Not a failure in your code. Re-run or wait for the newest run. |

## 5. After the fix

1. Push to the PR branch (merge commit to update from the base branch if needed).
2. Watch the checks until they finish: `gh pr checks <n> --watch`.
3. Report with the table from working-method. Do not merge.

## Worked examples (Mewlith, kept as models)

- New npm advisories (`cross-spawn`, `glob`, `minimatch`) failed the security job on every open PR at once → precise `overrides` pins to the patched versions, audit re-run, same fix applied to each PR.
- Clippy `-D warnings` flagged three functions as dead code; they were used only by the release-build updater → gated the warning to the test build only, no blanket allow.
- After a product rename, install scripts looked for `oldname-5.6.1.whl` but the release asset was `newname-5.6.1.whl` → name chosen by version, plus tests for both names; also `install.sh` had lost its executable bit → `git update-index --chmod=+x`.
- Windows-only undo test failure: `st_ctime_ns` doesn't change reliably on Windows → file index plus SHA-256.
- Debugger test raced: crash reported before the process was reaped → reap, then report; regression test that used to lose the race.
- macOS simulator job cancelled for runner capacity → re-run; not a code change.

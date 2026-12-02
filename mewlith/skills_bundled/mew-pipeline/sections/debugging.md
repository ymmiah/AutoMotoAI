# Debugging and bug hunting

## Reproduce first

Never patch from a stack trace you have not reproduced or a log you have not read in full. Reduce it to one command that fails the same way: one test, one lint call, one script run with fixed inputs.

## Explain the cause in one sentence before changing code

Wrong type, off-by-one, None / null, race, wrong path, stale cache, leaked state, version skew, missing permission. If you cannot say it, keep investigating.

## Minimise and bisect

- Cut the input or test to the smallest case that still fails.
- Unknown culprit commit:

```bash
git bisect start
```

```bash
git bisect bad HEAD
```

```bash
git bisect good <known-good-sha>
```

```bash
git bisect run <the failing test command>
```

```bash
git bisect reset
```

## Read logs properly

- Full traceback, bottom-up: the last frame in the project's own code is usually the culprit.
- Note build profile (debug vs release, feature flags), OS, runtime version.
- In CI, distinguish the failing step from jobs that were only cancelled after it.

## Cross-platform checklist

Paths and separators, file locking (close files and DB handles before deleting), timestamps (prefer content hashes), line endings (`.gitattributes`), executable bits, case sensitivity, shell (bash vs PowerShell vs cmd), locale and time zone, default encodings (always pass `encoding="utf-8"` in Python).

## Races and timing

Replace sleeps with waits on a condition, serialise shared resources, reap child processes before inspecting them, and add a test that used to lose the race.

## Proactive sweeps (after a merge, rename or big change)

- `git grep -n` for old names, paths, versions and URLs.
- Run install / packaging tests against the real artefact names.
- Run the audits (`npm audit`, `pip-audit`, `cargo audit`, `osv-scanner -r .`).
- List each bug found, fix each with a test, report the list.

## Static analysis before you push

Run the same tools CI runs, same versions: linters, type checkers, formatters, `bandit` / `semgrep` / `gosec`, audits.

## Every fix gets a regression test

Name it after the failure, make it fail on the old code, keep it in the default suite.

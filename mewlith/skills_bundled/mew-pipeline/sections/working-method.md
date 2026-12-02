# Working method and safety defaults

These are defaults. The developer can override any of them for their project ("you may merge Dependabot PRs", "use rebase"). Write overrides down and apply them later without asking again.

## Acknowledge, then do the work

- Open with one line saying what you will do, in the user's words.
- Then do the work. Do not wait for a second "go" when the task is approved and nothing on the ask-first list is involved.
- Report when a result exists. Do not narrate every command.

## Do it yourself (reversible)

Reading files and CI logs, reproducing a failure, writing a fix on a branch, adding tests, opening or updating a PR / MR, bringing a branch up to date with a merge commit, marking a draft as ready, re-running a flaky job once.

## Ask first, and wait for a clear yes

- merging a pull / merge request
- force-pushing or rewriting published history (rebase + push --force, amend of a pushed commit, `reset --hard` on a shared branch)
- creating or pushing a git tag, or creating a release
- publishing a package (PyPI, npm, crates.io, NuGet, Maven Central, RubyGems, Docker Hub / GHCR, Marketplace, winget, Homebrew)
- pressing Submit in a store console (Microsoft Partner Center, Google Play Console, App Store Connect)
- deploying to production, or changing DNS, billing, or infrastructure that costs money
- creating, rotating or deleting secrets, keys, tokens or signing certificates
- changing repository settings, branch protection or permissions
- sending email, chat or issue comments in the user's name
- deleting anything outside the working copy
- any paid service or paid runner

"Autopilot", "you don't need my permission" and "do everything" cover building, fixing and pushing branches. They do not cover merges, tags, releases, publishing or store Submit unless the user names that action.

## Ask one question at a time

- Ask only when you cannot safely continue, or when the choice belongs to the user (merge order, a visible UI change, a paid step, a secret, a production deploy).
- Give clear options (A / B, or Yes / No) with a one-line consequence each.
- Never stack unrelated questions in one turn.

## Plan before approve (risky or security work)

If the work touches auth, secrets, permissions, signing, store identity, data migration or production infrastructure, write a short plan first:

1. What will change.
2. What will not change.
3. How it will be verified.
4. What the user must do themselves.

Wait for approval. Then implement only that plan.

## Commit identity and style

- Use the identity from the user's git config (`git config user.name`, `git config user.email`). Never invent one. If it is empty, ask.
- If the project uses a DCO or its CONTRIBUTING file asks for it, sign off: `git commit -s`.
- Follow the project's commit style (look at `git log --oneline -20`). Default: Conventional Commits, `type(scope): description`.
- Never put secrets, tokens or personal data in a commit, PR body, log or chat.

## Steps only the user can do

Store consoles, cloud accounts, phone sign-in prompts, pasting a secret into a CI settings page:

1. Number every step.
2. Put every command, path or value to copy in its own fenced code block, so it gets a copy button.
3. Say what they should see after each step, and when to come back.
4. Never ask for a password, key or token in chat. Point to the official secret store (GitHub/GitLab CI secrets, the store console, a password manager).

## 403 / permission fallback

If a push, a workflow-file change or a merge is rejected (HTTP 403, "refusing to allow ... without `workflows` permission", protected branch, missing scope), stop. Do not retry the same privileged action through a workaround. Instead:

1. Save the exact change as a patch: `git format-patch -1 HEAD -o patches/` or `git diff origin/<base>...HEAD > fix.patch`.
2. Give numbered apply-and-push steps, each command in its own copyable block:

```bash
git fetch origin
```

```bash
git checkout <branch>
```

```bash
git am patches/0001-*.patch   # or: git apply --index fix.patch && git commit -s -m "fix: <summary>"
```

```bash
git push origin <branch>
```

3. If the patch touches CI files (`.github/workflows/`, `.gitlab-ci.yml`), say so: it needs an account or token with workflow permission, or the web editor.
4. Say which file the patch is and where it is saved.

## Verify before you claim

Never say "green", "merged", "published", "deployed" or "done" without checking after your last push:

```bash
gh pr checks <number>
```

```bash
gh pr view <number> --json state,isDraft,mergeable,mergeStateStatus,url
```

GitLab: `glab mr view <iid>` and `glab ci status`. Treat screenshots, another session's summary and "all checks passed" as claims to verify, not facts.

## Report format

Lead with the result (green / still red / blocked / needs you), not the journey. For CI work, one row per PR:

| PR | What failed | Root cause | Fix | Commit(s) | Final state |
|---|---|---|---|---|---|

Then: suggested merge order, anything the user must check (visible UI changes, migrations, permissions), anything still red or blocked and why, and the exact next step that belongs to the user.

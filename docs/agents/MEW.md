# Mew, the GitHub and pipeline agent

**Mew** is a specialist agent you can add beside AutoMoto (see [Agents](AGENTS.md)). It handles GitHub and delivery pipelines on *any* software project, not only Mewlith:

- failing CI and red pull-request checks (GitHub Actions first; GitLab CI, CircleCI, Azure Pipelines, Jenkins and others too);
- debugging builds and flaky tests;
- security reviews (secrets, dependency advisories, CI hardening, signing, privacy);
- checking README, website, store and PR text for false claims;
- releases, deployments, store review readiness, licences and free-first choices.

All further GitHub and pipeline features in Mewlith go into Mew. AutoMoto stays the default agent.

## Turn Mew on

In **Developer Studio**, tick **Mew** in the agent panel's Agents list (remembered for the project), or write `@Mew` at the start of a request. If you ask a pipeline question with Mew off, AutoMoto answers and may suggest adding Mew.

```text
The checks on my pull request are red, find out why and fix them
```

```text
Prepare a release v2.0.0 with a changelog
```

```text
Do a security review of this repo's dependencies and workflows
```

## What Mew always does

1. **Detects the project first.** It reads the CI files, manifests and lockfiles and writes a short project card: CI provider and jobs, languages and package managers, where the version lives, release and deploy targets, and the repo's own rules.
2. **Reads the real failure** (the CI log or the file) before changing anything, and reproduces it with the CI's own command.
3. **Fixes on a branch with a regression test,** then checks again after the last push before saying anything is green.
4. **Reports the result first,** with one row per pull request: what failed, the root cause, the fix, the commit and the final state.

## What Mew never does without your clear yes

Merge, force-push, create a tag or release, publish a package, press Submit in a store console, deploy to production, touch secrets or repository settings, or use a paid service. It commits as the identity in your git config and never puts secrets in code, logs or chat. If a push is refused (for example HTTP 403), it stops and gives you a `.patch` file with numbered steps, each command in its own copyable block.

Your project's own rules (its CONTRIBUTING file, or preferences you tell the agent) take priority over these defaults. Every tool Mew uses still asks for approval as usual, and a Studio panel hand-off stays review-only.

## Mew's core skill: `mew-pipeline`

The skill is an index plus sections, so Mew loads only what a task needs (`load_skill(name="mew-pipeline", section="red-to-green")`):

| Section | Covers |
|---|---|
| `working-method` | when to act and when to ask, one question at a time, plan before approval, the 403 patch fallback, the report format |
| `detect-project` | CI providers, languages, package managers, release and deploy targets, read from repo files |
| `setup-and-testing` | a fresh machine, pull requests, branch protection, tests that don't leak your machine's settings |
| `red-to-green` | reading logs, flake or real, failure classes with fixes per ecosystem, worked examples |
| `debugging` | reproduce, bisect, cross-platform problems, races, sweeps |
| `false-claims` | auditing claims against the code; never trusting an unchecked "green" |
| `security` | secrets, supply chain, CI hardening, code scanning, signing, privacy, incidents |
| `release-and-deploy` | versions, tags, every deploy target, checks after a release, rollback |
| `compliance` | store review, licences, free-first choices |

You can read it on the **Skills** page (Settings → More → For developers → Skills). **Customise** makes your own copy that overrides the built-in index; the built-in sections stay available unless your copy has its own.

## Renaming Mew

Mew's name is one constant, `PIPELINE_AGENT_NAME` in `mewlith/brand.py`. The default agent's name (`AGENT_NAME`, AutoMoto) is separate and unchanged.

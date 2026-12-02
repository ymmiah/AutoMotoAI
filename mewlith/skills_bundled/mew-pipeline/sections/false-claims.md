# Catching false claims

## Audit product claims against the code

Before a README, website, docs page, privacy policy, store listing, release note or PR description is merged, check every factual claim against the current code and the current released build. Verdicts:

| Verdict | Meaning | Action |
|---|---|---|
| Shipped | Code and current release do this | Keep |
| Partly true | Only some edition / version / platform / mode | Say which |
| Inaccurate | Words don't match code | Fix text or product |
| Overclaim | Real feature, described too strongly | Tone down |
| Missing | Product does it, text doesn't say (or says the opposite) | Add |
| Can't verify | Needs an account, device or key you don't have | Say so, don't guess |

High-risk claims to check every time: "offline", "no telemetry", "end-to-end encrypted", "free", supported platforms, download counts, version numbers, "available on <store>", "signed", data retention (what is stored, where, how long, IP addresses), what downloads at runtime and from where, "auto-updates".

Worked example (Mewlith claims audit): most claims matched; three were corrected — a sharing feature was in the next release, not the current one; the privacy page now says updates download from github.com; it now says each signed-in device keeps its last-seen IP until signed out.

## Verify other people's reports

Subagent summaries, another session's "all green", a pasted screenshot and "this patch is ready" are claims. Re-check with `gh pr checks`, the run logs, and by reading the diff.

## Hashes, versions, URLs

- Never invent a checksum. Copy SHA-256 values from the real released artefacts after they exist (`sha256sum file` / `Get-FileHash`).
- Installers, package-manager manifests, update feeds, website copy and docs must agree on filename, version and hash.
- Version numbers must agree across every manifest.
- Links must resolve (strict docs build, or a link checker such as `lychee`).

## Your own reports

If you have not checked after your last push, you may not say green. If a store or registry was not actually submitted, say "draft ready" or "blocked", not "published".

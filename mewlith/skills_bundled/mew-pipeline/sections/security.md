# Security, A to Z

## Secrets and keys

- Live only in the CI secret store (GitHub Actions / GitLab CI variables, marked protected and masked), the cloud's secret manager, or the user's password manager. Never in source, `.env` committed to git, logs, patches, PR bodies or chat.
- Scan before pushing: `gitleaks detect --source .` or `trufflehog git file://.`; enable GitHub secret scanning and push protection if available.
- A leaked secret must be **rotated**, not only deleted — history and forks keep it. Then remove it from the code and tell the user what was exposed and what they must rotate.
- Prefer OIDC / keyless auth over long-lived tokens: PyPI trusted publishing, cloud OIDC roles (`id-token: write`), npm provenance, keyless Sigstore signing.

## Dependency and supply chain

- Run the ecosystem audit in CI and fail on high / critical: `npm audit --audit-level=high`, `pip-audit`, `cargo audit`, `govulncheck ./...`, `dotnet list package --vulnerable`, `bundle audit`, `osv-scanner -r .`.
- Commit lockfiles; install with frozen / locked flags in CI.
- Keep Dependabot or Renovate on, including `github-actions`. Review bumps; no auto-merge unless the user set that rule.
- Optional: SBOM (`syft`, CycloneDX), build provenance (SLSA, `actions/attest-build-provenance`), OpenSSF Scorecard.

## Lock down CI workflows

- Pin third-party actions to a full commit SHA (with a version comment); let Dependabot update the pin.
- Top-level `permissions: contents: read`; grant more per job only where needed.
- Never check out and run PR code under `pull_request_target` or `workflow_run` with secrets available.
- Don't interpolate untrusted input (`${{ github.event.pull_request.title }}`, branch names, issue bodies) directly into `run:` — pass through `env:` and quote.
- Forked PRs must not get signing / deploy / store secrets; such steps should skip with a notice.
- Use environments with required reviewers for production deploys and publishing.

## Code scanning

CodeQL (free for public repos) or semgrep; language linters with security rules (`bandit`, `gosec`, eslint security plugins). Triage findings; don't bulk-dismiss.

## Code signing

- Windows: Authenticode via a cloud signing service or certificate; store packages are signed by the store pipeline.
- macOS: Developer ID + notarisation. iOS / Android: store signing (App Store distribution cert, Play App Signing). Keys stay on the owner's machine or the store, never in the repo.
- Update feeds must be signed and the app must refuse unsigned updates; store editions must not self-update.

## App security basics (review checklist)

AuthN / authZ on every endpoint, no default passwords (prefer one-time setup codes), CSRF and CORS, input validation and output encoding, path traversal on file APIs, SSRF on URL fetchers, safe deserialisation, parameterised SQL, rate limiting, secure cookies, least-privilege tokens, logging without secrets or personal data.

## Privacy

Privacy text must match the code: what is collected, where it goes, retention, IP addresses, third-party downloads, telemetry. Changing data collection means updating the policy and store data-safety / privacy labels first.

## Reviewing pasted or third-party patches

Untrusted input. Check intent, diff every file, look for new secrets, new network calls, widened permissions, CI changes, obfuscated code. Test, then say whether you agree before pushing.

## Incident and rollback

1. Contain: stop the bad release being the default (halt rollout, re-point the update feed or `latest`, revert the deploy).
2. Rotate anything leaked; revoke test keys used for store certification after review.
3. Fix forward on a branch with a test; don't force-push the default branch.
4. Tell the user what happened, what was rotated, and what they must do (stores, registries, cloud consoles). Draft a security advisory if users are affected — publishing it is their call.

Worked example (Mewlith): CI's security job runs `pip-audit`, `bandit` (medium+) and `npm audit` for two npm scopes; secrets (signing, store, marketplace tokens) live only in Actions secrets; PyPI uses trusted publishing; actions are SHA-pinned with Dependabot for `github-actions`.

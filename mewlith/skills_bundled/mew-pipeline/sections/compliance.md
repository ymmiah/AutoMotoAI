# Store review, licence and cost

## Store review readiness

Common rejection reasons and how to avoid them:

- **Not fully functional / reviewer can't sign in** (Microsoft 10.1.2, Apple 2.1, Google "restricted access"): give a working test account or limited key in the private reviewer notes, never in git; revoke it afterwards.
- **Capabilities / permissions not explained**: justify each (full trust, background, location, camera…).
- **Privacy policy** URL must load and match the app; Google data-safety form and Apple privacy labels must match real data flows.
- **Self-updating store builds** are rejected: disable the in-app updater in store editions.
- **Generative AI content**: explain where replies come from and give a way to report content.
- **Screenshots and listing** must match the current UI and pass the false-claims audit.
- **Identity**: published package identities / bundle ids / application ids can't change; only display names can.
- **Debug builds**: stores need release, signed artefacts.
- **Minimum functionality / spam**: the app must do something useful beyond a wrapped website.

## Licence compliance

- Read `LICENSE`, `NOTICE`, `COPYING` and any commercial licence. Keep SPDX identifiers and headers as the project has them. Never relicense or remove notices.
- Adding a dependency: check its licence is compatible (copyleft vs permissive, AGPL / GPL obligations, attribution in NOTICE). Tools: `pip-licenses`, `license-checker` (npm), `cargo deny check licenses`, `go-licenses`.
- Network-served AGPL software must offer its source to users.
- Contributor terms: follow CONTRIBUTING (DCO sign-off, CLA).
- Don't copy substantial third-party text or code into the repo or into marketing.

## Free-first rule

Prefer free tools and tiers. Flag paid options and ask before using them.

| Need | Free path | Paid (ask first) |
|---|---|---|
| CI | GitHub Actions / GitLab CI included minutes, free for public repos | larger runners, extra minutes |
| Code scanning | CodeQL (public repos), semgrep OSS, ecosystem audits | commercial SAST |
| Secret scanning | gitleaks, trufflehog, GitHub push protection (public) | enterprise scanning |
| Signing | Sigstore keyless, store signing | paid certificates / signing services |
| Hosting | free tiers (note sleep and storage limits), own machine + tunnel | paid plans, disks |
| Registries | PyPI, npm, crates.io, Open VSX | paid promotion |
| Heavy hosted coding agents | local git + CLI | credit-heavy agents — ask every time |

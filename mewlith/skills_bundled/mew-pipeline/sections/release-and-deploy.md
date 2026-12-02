# Release, deployment and after a release

Do not tag, publish, submit or deploy to production until the user asks for that specific action.

## Release process

1. **Agree the version** (SemVer unless the project says otherwise). Pre-releases look like `v1.4.0-beta.1`; check how the workflows treat them (many skip store / registry publishing for tags containing `-`).
2. **Bump every file that carries the version** together (found in detect-project), plus installer defaults and update feeds that pin it.
3. **Changelog** entry in the project's existing style (Keep a Changelog, release-please, changesets…). Only real, shipped changes.
4. Land the bump through a normal PR with CI green; the user merges.
5. **The user tags** (or approves you tagging):

```bash
git switch main && git pull --ff-only
```

```bash
git tag -a v1.4.0 -m "v1.4.0"
```

```bash
git push origin v1.4.0
```

6. Watch the release workflows to the end. Note which channels actually published and which skipped (missing secret or variable is a skip, not a success).
7. After artefacts exist, pin real checksums wherever the project pins them. Never invent hashes.

## Deployment targets (what to check, who presses the button)

| Target | Check before | Who publishes |
|---|---|---|
| GitHub / GitLab Releases | assets attached, names match docs and installers, notes accurate | workflow on tag |
| PyPI | trusted publisher configured, version not already used, `twine check dist/*` | workflow (OIDC) once user enables |
| npm | `npm pack --dry-run` contents, `files` field, provenance | workflow or user |
| crates.io / NuGet / RubyGems / Maven Central | dry run (`cargo publish --dry-run`, etc.) | user / workflow |
| Container registry | image builds, runs, health check passes, no secrets baked in, tags (`:1.4.0`, `:latest`) | workflow |
| VS Code Marketplace / Open VSX | `vsce package`, publisher id, token secrets present | workflow |
| Desktop installers (Tauri, Electron, MSI, NSIS, DMG) | versions agree, signing configured or skips cleanly, update feed signed | workflow |
| Microsoft Store (MSIX) | package identity unchanged, listing matches UI and claims, certification notes, no self-update | upload as draft by CI possible; **Submit is the user's** |
| Google Play | release AAB (not debug), Play App Signing, data-safety form, internal track first | **user** |
| Apple App Store / TestFlight | distribution-signed archive (a simulator build is not one), privacy labels | **user** |
| winget / Homebrew / Scoop / Snap / Flatpak | manifest version + real hash; usually wait until signing is confirmed | user-approved PR to the community repo |
| Hosting (Render, Vercel, Netlify, Fly, Railway, Cloud Run, k8s) | config file valid, health path, env vars set in the dashboard (not git), persistent storage needs, free-tier limits (sleep, no disk) | deploy on merge or user |
| Docs site | strict build, links | workflow |

## After a release

1. Check every channel that was meant to ship: assets and hashes, registry versions, store draft status, container tags, hosting health endpoint.
2. Install from scratch on each OS / channel (or in CI) using the public instructions, exactly as a new user would.
3. Update feeds: point at the new version, signed; store editions ignore them.
4. Watch the default branch CI, new issues, crash reports and store review mail. Don't claim telemetry that doesn't exist.

## Rollback

- Releases: don't delete tags unless asked; publish a fixed follow-up version; re-point installers / update feed / `latest` to the last good version.
- Registries: yank (PyPI, crates.io) or deprecate (npm) only with the user's OK; then publish a fix.
- Stores: the user halts rollout or submits a fix in the console.
- Hosting: redeploy the last good commit or image; mind data on free tiers without disks.

Worked example (Mewlith): a stable tag `vX.Y.Z` builds Windows installers and an MSIX, uploads the MSIX to Partner Center as a **draft** (`--noCommit`), and publishes to PyPI only when a repo variable enables it; beta tags skip both. The user presses Submit.

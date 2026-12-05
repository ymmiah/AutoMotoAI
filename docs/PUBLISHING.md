# Publishing Mewlith (for Yasin)

Everything here is free. The GitHub Release is already automated; the stores need **one-time accounts and
tokens that only you can create**. Once the secrets exist, pushing a tag publishes everywhere.

## 0. How a release works

```bash
# bump the version everywhere (mewlith/__init__.py, pyproject.toml, apps/vscode/package.json + package-lock.json,
# apps/desktop/*), update CHANGELOG.md, commit, then:
git tag v5.5.0 && git push origin v5.5.0
```

The **Publish** workflow (`.github/workflows/publish.yml`) then:

| Step | Runs when | Skips with a notice when |
|---|---|---|
| Build + test the `.vsix`, upload as artifact | always | — |
| VS Code Marketplace | repo secret `VSCE_PAT` exists | not set |
| Open VSX (VSCodium, Cursor, Gitpod…) | repo secret `OVSX_PAT` exists | not set |
| Build sdist + wheel, `twine check` | always | — |
| PyPI (trusted publishing, no token) | repo **variable** `PYPI_PUBLISH` = `true` | not set |

| Attach the `.vsix`, wheel and sdist to the tag's GitHub Release (a draft) and write the notes | every `v*` tag | — |

The **Desktop app** workflow (`.github/workflows/desktop.yml`) builds and smoke-tests the Windows
installers, optionally Authenticode-signs the app executable and the `.exe`/`.msi` with **Azure Artifact Signing**
when those secrets are set (skipped with a notice otherwise; never signs the Store package — see
[Trusted Signing setup](signing/TRUSTED_SIGNING_SETUP.md)), builds the **Microsoft Store package**
(`mewlith-msstore` artifact, see [Windows distribution](WINDOWS-DISTRIBUTION.md)), and builds
unsigned macOS `.dmg` installers (Apple Silicon and Intel) with no Apple signing or notarisation.
On a tag it attaches the Windows installers plus `latest.json`, and the macOS `.dmg` files, to the
release. Updater `.sig` files are written after Authenticode signing so they match the files people
download. The in-app updater stays Windows-only: macOS builds are not added to `latest.json`. The
Publish workflow then attaches the `.vsix`, wheel and sdist, waits until every expected asset is
present (including both macOS `.dmg` files), and writes `SHA256SUMS.txt` covering all of them.

**Release file names** (from 5.6.0 Beta 4 on; older releases keep their names):

| File | For |
|---|---|
| Microsoft Store ([Get it from Microsoft](https://apps.microsoft.com/detail/9N9J7FLSSFG8)) | Windows, recommended |
| `Mewlith-Setup-<version>-Windows-x64.exe` (+ `.sig`) | Advanced: direct installer (may show a SmartScreen warning until signed) |
| `Mewlith-<version>-Windows-x64.msi` (+ `.sig`) | Advanced: direct installer for IT / all users (may show a SmartScreen warning until signed) |
| `Mewlith-<version>-macOS-arm64.dmg` | Mac, Apple Silicon (unsigned: right-click → Open the first time) |
| `Mewlith-<version>-macOS-x64.dmg` | Mac, Intel (unsigned: right-click → Open the first time) |
| `Mewlith-<version>-VSCode.vsix` | VS Code |
| `mewlith-<pep440>-py3-none-any.whl`, `mewlith-<pep440>.tar.gz` | pip (names pip needs) |
| `latest.json`, `SHA256SUMS.txt` | the app's updater; checksums |

The notes start with a **"Which file do I need?"** table that leads with the Microsoft Store link and
labels the `.exe`/`.msi` as advanced direct installers, then the CHANGELOG section and the SHA-256 of every
file (`scripts/ci/release_notes.py`; the names are defined there too). The release stays a **draft** until you
publish it. For a beta, copy its `latest.json` to `packaging/updater/beta.json` afterwards.

## 1. VS Code Marketplace (free)

1. Sign in at <https://dev.azure.com> with a Microsoft account (create an organisation if asked — free).
2. *User settings → Personal access tokens → New token*:
   * Organization: **All accessible organizations** (important — otherwise publishing fails with 401)
   * Scopes: *Custom defined → Marketplace → **Manage***
   * Expiry: up to 1 year (put a reminder in your calendar)
3. Create the publisher at <https://marketplace.visualstudio.com/manage> → *Create publisher* → ID **`ymmiah`**
   (must match `"publisher"` in `apps/vscode/package.json`).
4. GitHub → repo *Settings → Secrets and variables → Actions → New repository secret*: `VSCE_PAT` = the token.
5. Manual alternative: `cd apps/vscode && npx vsce login ymmiah && npx vsce publish --no-dependencies`.

## 2. Open VSX (free)

1. Sign in at <https://open-vsx.org> with GitHub.
2. Profile → link an **Eclipse Foundation** account and sign the *Publisher Agreement* (free, one form).
3. *Settings → Access Tokens → Generate new token*.
4. Create the namespace once: `npx ovsx create-namespace ymmiah -p <token>`.
5. Repo secret `OVSX_PAT` = the token. (Optionally claim the namespace as verified via an issue on
   github.com/EclipseFdn/open-vsx.org.)

## 3. PyPI (optional, free, no token stored)

1. Create an account at <https://pypi.org> and turn on 2FA.
2. *Your projects → Publishing → Add a new pending publisher* → GitHub:
   owner `ymmiah`, repository `AutoMotoAI`, workflow `publish.yml`, environment `pypi`, project name `mewlith`.
3. GitHub → *Settings → Environments → New environment* `pypi` (optionally require your approval).
4. *Settings → Secrets and variables → Actions → Variables* → `PYPI_PUBLISH` = `true`.
5. Next tag push uploads the sdist and wheel; people can then `pip install mewlith`.

## 4. Check before you tag

```bash
python -m pytest -q
bandit -q -r mewlith -ll && pip-audit -r requirements.txt
cd apps/vscode && npm ci && npm run lint && npm run test:unit && npm run package && npm audit --audit-level=moderate
python -m build && twine check dist/*
```

Then check the wheel carries the web assets (the Mewlith brand SVGs included) and the Developer Studio modules:

```bash
python -m pytest -q tests/test_package_contents.py
python -c "import zipfile,glob; n=zipfile.ZipFile(glob.glob('dist/*.whl')[0]).namelist(); print(sum('static/brand/' in x for x in n), 'brand files')"
```

### What the next release ships

The next tag after 5.6.0 is the first release with everything under *Unreleased* in `CHANGELOG.md`:
Developer Studio V32–V54 (run and test, local Git, share to GitHub or GitLab, review and checks, safe patches and
safe file creation, the task planner, debugger and device tools), Android and iPhone phone control, offline tuning
and the studio queue, and the Mewlith brand. Until it's published, the website and README should describe those as
"on `main`" or "coming in the next release", not as released.

## Notes

* Store listings use `apps/vscode/README.md`, `CHANGELOG.md`, `LICENSE` and `media/icon.png`.
* Marketplace versions can't be reused — bump the version for every publish.
* Never paste tokens into code, issues or chat; only into GitHub secrets. Revoke a leaked token at once
  (Azure DevOps → Personal access tokens / Open VSX → Access Tokens).

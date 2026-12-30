# Installed features: what each package actually contains

Inventory made 2026-12-15 for PR #204 (issue: "Mewlith Doctor and other features
seem missing from installed app"). It compares what is advertised
(`README.md`, `docs/START.md`, `CHANGELOG.md` 5.7.1,
`packaging/msstore/listing.md`) with what each package's build configuration
actually puts on the computer. It is a **packaging** inventory: "present"
means the files/entry points are in the package configuration, not that the
feature was run end-to-end on that platform. Runtime behaviour that was not
checked is marked unverified, plainly.

**Status key**

- **Present** — included by the packaging configuration named in the evidence.
- **Missing** — not in that package, or no way to launch it from the install.
- **Unverified** — the configuration includes it, but nobody has checked the
  installed result on that platform for this build.
- **—** — not applicable to that package.

**Important:** the Doctor bundling below is new in PR #204 and ships in the
published 5.7.1 Windows installers (`.exe` and `.msi`, with a Start-menu
shortcut), Linux and macOS packages and VS Code extension. The published
5.7.0 packages and the Store package (which follows the GitHub release and
may lag) do **not** contain Mewlith Doctor; before 5.7.1 it was only
downloadable separately (`docs/DOCTOR.md`). Also, the desktop CI workflow overrides
`bundle.resources` when it builds each platform (`.github/workflows/desktop.yml`),
so the workflow must list the Doctor files too, or a build that replaces
(rather than merges) the resource map would silently drop them again. That
workflow change is a manual step (the GitHub App cannot push workflow files);
until it lands, treat "Doctor files present" as **unverified in CI builds**
even though `tauri.conf.json` now lists them.

## How the desktop packages are put together

The desktop app is a shell (`apps/desktop/src-tauri/tauri.conf.json`,
`frontendDist: ../dist`). Almost every advertised feature lives in the Python
engine, not in the shell: Local mode installs the engine from the bundled
`resources/install.ps1` (Windows) / `install.sh` (Linux, macOS) plus the
matching engine wheel that CI adds to `resources/`; account mode runs the
same features on the account server. So "the feature is in the installer"
usually means "the installer can install the engine that has it, after the
user chooses Local mode" — models and media engines are further downloads
the app asks about first. A local `tauri build` without the CI resource
override bundles only `install.ps1` and the Doctor files: no wheel, no
`install.sh`.

## Feature × platform

| Feature (as advertised) | Windows `.exe` (NSIS) | Windows `.msi` (WiX) | Microsoft Store (MSIX) | Linux (AppImage/.deb/.rpm) | macOS `.dmg` | VS Code `.vsix` |
|---|---|---|---|---|---|---|
| Desktop app, chat, sign-in / account mode | Present | Present | Present | Present | Present | — (chat view in editor) |
| Local mode engine install (wheel + install script) | Present (CI override) | Present (CI override) | Present (staged by `pack-msix.ps1`) | Present (CI override) | Present (CI override) | Missing — needs a server already running |
| Assistant: research, document/spreadsheet/slides, files, approvals | Present via engine/server; runtime Unverified per platform | Present via engine/server; Unverified | Present via engine/server; Unverified | Present via engine/server; Unverified | Present via engine/server; Unverified | Partial: ask/fix/explain/task/Office commands only |
| Studios (Document, Spreadsheet, Research, Visual, Developer) | Present via engine/server; Unverified | Present via engine/server; Unverified | Present via engine/server; Unverified | Present via engine/server; Unverified | Present via engine/server; Unverified | Missing as studios; agent tasks can use the server |
| Director: make a video, voices, captions | Present via engine + asked-first downloads; Unverified | Present via engine + downloads; Unverified | Advertised in Store listing; via engine + downloads; Unverified | Present via engine + downloads; Unverified | Present via engine + downloads; Unverified | Missing |
| Offline AI (built-in engine, model download/import) | Present via engine; model is a download; Unverified | Present via engine; Unverified | Present via engine; Unverified | Present via engine; Unverified | Present via engine; Unverified | Missing |
| Free AI router / bring-your-own-key providers | Present via engine/server; needs user's own keys; Unverified | Present via engine/server; Unverified | Present via engine/server; Unverified | Present via engine/server; Unverified | Present via engine/server; Unverified | Partial: provider setting, server does the work |
| **Mewlith Doctor files** (`resources/doctor/…`) | Present (new, PR #204; CI build Unverified, see above) | Present (new, PR #204; Unverified) | Present (new, PR #204, staged by `pack-msix.ps1`; Unverified) | Present (new, PR #204; Unverified) | Present (new, PR #204; Unverified) | Missing |
| **Mewlith Doctor launcher entry** (Start menu / app list / command) | Present: Start-menu shortcut (new, PR #204) | Present: Start-menu shortcut in WiX template (new, PR #204; installer build Unverified) | **Missing** — manifest can only start an `.exe`, no second Start tile for the `.cmd` launcher; files are in the package | **Missing** — no `.desktop` entry; run the bundled `.sh` by hand | **Missing** — no app entry; run the bundled `.command` by hand | Present: `Mewlith: Run Offline AI Doctor` command (new, PR #204; needs a running Mewlith server) |
| Self-update | Present (Tauri updater) | Present (Tauri updater) | Present via Microsoft Store | AppImage Present; `.deb`/`.rpm` Missing (install the newer package) | Present (`.app.tar.gz` updater; unsigned, not notarised) | Missing (install the newer `.vsix`) |
| `mewlith` command line | Present only inside the installed engine venv | Present only inside the engine venv | Present only inside the engine venv | Present only inside the engine venv | Present only inside the engine venv | Missing |
| Android / iOS app | — | — | — | — | — | — (under development, not shipped; phones use the browser) |

Notes on specific rows:

- **`mewlith doctor` is not Mewlith Doctor.** The command-line `doctor`
  subcommand tests provider keys (`mewlith/cli.py`); the health/system/
  security check is `scripts/doctor/` (`docs/DOCTOR.md`). The similar names
  are a real source of "Doctor is missing" confusion.
- **Doctor needs Python** for its page (the launchers look for Python, offer
  to install it, or fall back to a text check on Windows). Bundling the
  files does not change that; a PC with only the desktop app and no Local
  mode engine may still be asked to install Python.
- **MSI shortcut:** a `DoctorShortcut` component in
  `apps/desktop/src-tauri/wix/main.wxs` points at
  `[INSTALLDIR]resources\doctor\Mewlith Doctor.cmd` (PR #204). A real MSI
  build/install is still Unverified.
- **Store/MSIX launcher gap:** a second Start tile would need the main
  executable to accept a Doctor argument (or a small launcher `.exe`); the
  manifest in `packaging/msstore/msix.py` deliberately keeps one
  Application with the unchanged Store identity (`ymmiah.AutoMotoAI`,
  Application Id `AutoMotoAI`). Not done here.
- **Linux/macOS launcher gap:** a second `.desktop` entry (deb/rpm/
  AppImage) and a macOS app entry need the exact installed resource path
  verified on a real build first; guessing the path could ship a broken
  entry, so the files are bundled and the entry is left Missing above.
- **VS Code:** `Mewlith: Run Offline AI Doctor` (`mewlith.doctor`) calls
  the running server's `/api/local/doctor` (PR #204). It needs Mewlith
  already running; it is not the standalone system Doctor page.

## Evidence

| Claim | Evidence in this repo |
|---|---|
| Advertised features | `README.md` (Key features, Director, Health check, Install table), `docs/START.md` (What's new in 5.7.1), `CHANGELOG.md` 5.7.1, `packaging/msstore/listing.md` |
| Desktop shell + bundled resources | `apps/desktop/src-tauri/tauri.conf.json` (`bundle.resources`, `bundle.windows.nsis.startMenuFolder`, `bundle.windows.wix.template`, `bundle.linux`, `bundle.macOS`) |
| CI adds engine wheel / swaps install script per platform | `.github/workflows/desktop.yml` (`engine-bundle.json` resource overrides for Windows, macOS, Linux) |
| Doctor files bundled, siblings kept together | `tauri.conf.json` resources map `scripts/doctor/*` → `resources/doctor/*`; launchers expect `mewlith_doctor.py` / `mewlith-doctor.sh` / `mewlith-doctor.ps1` beside them (`scripts/doctor/Mewlith Doctor.cmd`, `.sh`, `.command`) |
| NSIS Doctor shortcut + uninstall removal | `packaging/branding/out/installer-hooks.nsh` (`NSIS_HOOK_POSTINSTALL`, `NSIS_HOOK_PREUNINSTALL`), generated by `packaging/branding/generate.py` |
| MSI Doctor shortcut | `apps/desktop/src-tauri/wix/main.wxs` (`DoctorShortcut` → `[INSTALLDIR]resources\doctor\Mewlith Doctor.cmd`; resources come from `{{resources}}`) |
| MSIX staging + single Application, identity unchanged | `scripts/ci/pack-msix.ps1` (stages exe, `resources/install.ps1`, wheel, `resources/doctor/*`, verifies unpacked contents), `packaging/msstore/msix.py` (`APP_ID`, identity placeholders) |
| Windows install smoke checks Doctor | `scripts/ci/smoke-windows.ps1` (Doctor files after install; Start-menu shortcut for NSIS) |
| Linux/macOS package contents | `scripts/ci/collect-linux.sh`, `scripts/ci/collect-macos.sh`; package smoke checks in `.github/workflows/desktop.yml` |
| VS Code commands actually contributed | `apps/vscode/package.json` (`contributes.commands`: ask, fix, explain, run task, create Office, repack ZIP, validate WordPress, open web UI, allow workspace, Doctor, status) |
| Engine features ship in the wheel | `pyproject.toml` package data; `tests/test_package_contents.py` |

## Unverified (do not claim these yet)

- The same build candidate installed and run on Windows `.exe`, `.msi`,
  Store MSIX, Linux, macOS and VS Code.
- Doctor launching from the new NSIS shortcut, and the bundled Doctor files
  surviving the CI resource override on every platform (needs the workflow
  change above, then a real build).
- Real replies from every advertised model, offline and online; Assistant
  reading local data and creating/reopening a file on a user's Windows PC.
- Director, studios and offline AI running from a Store install (the listing
  advertises them; the packaging path is engine-install-on-first-Local-use,
  which has not been checked end-to-end from the Store package here).

`tests/test_installed_features.py` pins the packaging facts above (Doctor
resource map, NSIS/WiX shortcuts, MSIX staging, VS Code Doctor command, this
document's Missing/Unverified rows) so the inventory cannot silently drift
from the configuration.

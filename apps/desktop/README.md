# Mewlith — desktop app (Tauri 2)

> **5.6.2.** The window keeps Mewlith's own caption bar (minimize, maximize, close, drag). Store steps: [docs/store/RELEASE_STEPS.md](../../docs/store/RELEASE_STEPS.md).

The **Mewlith app** is a small native window (Tauri 2, the system WebView2 on Windows) that opens on a
**sign-in screen** with two choices:

* **Your Mewlith account** — sign in to a Mewlith account server (hosted mode, see `docs/HOSTING.md`). Chats, files,
  memory, usage time and bonus time live on the server, so the same account shows the same things in the app, in a
  browser and on a phone.
* **Local mode** — no account: the app starts the Mewlith engine installed on this PC on `127.0.0.1:8765`, opens
  it, and stops it when the window closes.

Users on Windows: [Get it from Microsoft](https://apps.microsoft.com/detail/9N9J7FLSSFG8) (recommended). Advanced: the
direct installer on [Releases](https://github.com/ymmiah/AutoMotoAI/releases/latest) may show a SmartScreen
warning until it is signed — see [docs/INSTALL.md → Windows app](../../docs/INSTALL.md#windows-app) and
[the GUI guide § 0](../../docs/GUI-GUIDE.md#0-the-windows-app). macOS: unsigned `.dmg` files for Apple Silicon and
Intel are built in CI and attached to each GitHub release; first launch is right-click → Open (no Apple signing).
Linux builds compile (`npm run build`) but are not released or tested in CI.

## How it works

| Part | File |
|---|---|
| Sign-in / mode screen (static HTML/JS, no remote code) | `dist/index.html`, `dist/app.js`, `dist/app.css` |
| Commands the page can call (7, all checked against the caller's URL) | `src-tauri/src/main.rs`, `build.rs`, `capabilities/default.json` |
| Account sign-in, device token, launch codes (HTTP in Rust, never in the page) | `src-tauri/src/account.rs` |
| Local engine: find, start, wait for `/api/health`, stop (whole process tree) | `src-tauri/src/local.rs` |
| Settings (server address, username, device name, last mode — no secrets) | `src-tauri/src/settings.rs` → `%APPDATA%\com.ymmiah.mewlith\settings.json` |

**Account sign-in:** the password goes once to `POST /api/auth/device/login` and the server returns a revocable
device token. The token is kept in **Windows Credential Manager** (macOS Keychain; on Linux the kernel keyring, which forgets it at logout) — never in a
file and never given to the web page. To open the window the app exchanges the token for a one-time 60-second launch
code and loads `<server>/?device_launch=<code>`, which becomes a normal browser session tied to that device. The user
sees and revokes devices in **Account → My devices**; admins in **Admin → Signed-in apps**. Server addresses must be
`https://` (plain `http://` only for `localhost`/`127.0.0.1`).

**Why Local mode doesn't bundle Python:** a frozen Python (PyInstaller) sidecar would add ~150–250 MB per install,
is a frequent antivirus/SmartScreen false-positive, and would need its own update path. Instead the installer ships
the official `scripts/install.ps1` (the Store MSIX also includes the matching engine wheel and SHA-256); **Install the local engine** runs it in a visible PowerShell window (the same
checksum-pinned install as the docs), and the app then finds `%LOCALAPPDATA%\mewlith\venv\Scripts\python.exe`
(or `MEWLITH_PYTHON`). If an engine is already running on 8765, the app asks it for a one-time link (like the VS
Code extension) instead of starting a second one.

## Security

* **Capabilities:** the account and engine commands stay on the bundled sign-in page. A separate capability allows only
  the caption bar (drag, minimize, maximize, close, and the Menu actions) on that page, the local engine, and the
  signed-in server. No shell, file system, or HTTP plugin is exposed.
* **Window frame (Windows):** `decorations: false` plus the caption in the page. See [docs/WINDOWS-CHROME.md](../../docs/WINDOWS-CHROME.md).
* **CSP** on the bundled page: `default-src 'self'; script-src 'self'; connect-src ipc: http://ipc.localhost; …`;
  `freezePrototype` on.
* **Navigation:** the window may show only the app page, the signed-in server's origin and the local engine; every
  other link (and `target=_blank`) opens in the default browser.
* **Network:** rustls, no redirects followed, credentials never put in URLs.
* **Updates** come from the **beta channel** (`packaging/updater/beta.json`, the signed `latest.json` of the newest
  beta release) and are checked against the public key in `tauri.conf.json`; an update without a valid signature is refused. The private key exists only as the repo
  secrets `TAURI_SIGNING_PRIVATE_KEY` / `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` (and Yasin's offline backup).
* The installers contain no keys or secrets. The default server address can be baked in at build time with the repo
  variable `MEWLITH_DEFAULT_SERVER`.

## Build from source

Prerequisites: Rust **1.90+**, Node 20+, and the [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/)
(Windows: Visual Studio C++ Build Tools + WebView2; Linux: `libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev`).

```powershell
cd apps\desktop
npm ci
npm run build:win          # -> src-tauri\target\release\bundle\nsis\*.exe and bundle\msi\*.msi
```

Without the updater key, build with `npx tauri build --config '{"bundle":{"createUpdaterArtifacts":false}}'`.
Development: `npm run dev`. Rust checks: `cd src-tauri && cargo test && cargo clippy -- -D warnings`.

## CI and releases

`.github/workflows/desktop.yml` has a `windows` job (windows-latest) and a `macos` matrix (macos-15 for Apple Silicon, macos-15-intel for Intel). Both check that all version numbers agree, install toolchains, and build the app. The Windows
job runs the Rust tests and clippy, builds the `.exe` and `.msi`, optionally Authenticode-signs them with Azure
Artifact Signing when those secrets are set (skipped with a notice otherwise; the Store MSIX is never signed here),
writes Tauri updater signatures after that, then smoke-tests **each** installer on the runner: silent install (`/S`,
`msiexec /qn`), launch on the sign-in screen (screenshot), `--local` starts the engine and `/api/health` answers,
closing the window stops the engine, silent uninstall. The macOS job builds an unsigned `.dmg` (`signingIdentity`
is `-`; no Apple secrets), mounts it to check the bundle is named Mewlith, and does not write `latest.json`.
Installers are uploaded as artifacts. On a `v*` tag the jobs attach the installers to that tag's GitHub Release
(created as a draft if it doesn't exist yet). The in-app updater stays Windows-only.

Signing, the Microsoft Store and winget: [docs/WINDOWS-DISTRIBUTION.md](../../docs/WINDOWS-DISTRIBUTION.md).
Azure Artifact Signing setup: [docs/signing/TRUSTED_SIGNING_SETUP.md](../../docs/signing/TRUSTED_SIGNING_SETUP.md).

## Limits (honest list)

* The Microsoft Store copy is signed by Microsoft. The GitHub `.exe`/`.msi` stay unsigned, and may show a SmartScreen warning, until Azure Artifact Signing is configured.
* Local mode needs the engine installed separately (one click, but it downloads Python packages).
* The app shows the server's own web GUI; there is no offline copy of account chats.
* The macOS `.dmg` is unsigned (no Apple Developer account), so Gatekeeper requires right-click → Open the first time. The in-app updater stays Windows-only.
* Linux builds compile but are not released or tested in CI.

Browser checks: `python -m pip install .` from the repository root, then `npm ci && npx playwright install chromium && npm run test:ui` here. Set `PYTHON` if the engine uses a virtual environment. Screenshots are written to `UI_SHOTS` when provided. Store update: [Beta 5 release notes](../../docs/RELEASE-5.6.0-beta.5-MSSTORE.md).

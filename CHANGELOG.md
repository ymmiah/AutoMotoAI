# Mewlith (formerly AutoMoto AI) - Version History & Changelog

Entries below this rename keep the old names (AutoMoto AI, `automoto`, `AUTOMOTO_*`) as they were at the time.

## Unreleased

- **Phone access on your Wi-Fi (off by default).** Settings > Phone turns on access from a phone browser on the same private network (`mewlith serve --lan`): scan the QR code or type a one-time 6-digit code, then chat, Files and every editor work on the phone. Each phone gets its own revocable sign-in, turning it off stops phones at once, and public-internet clients are always refused, even if the port is forwarded. Use a trusted home network only. Tests: `tests/test_lan_access.py`.
- **Documents edits every format in its own editor.** Opening a document, text, Markdown, CSV, spreadsheet, slides or PDF file now edits it in that format — replace text, fill {{placeholders}}, set a cell, add a slide, append a PDF page — always as a new copy, with the original preserved and proven unchanged by hash. Legacy .doc/.xls/.ppt files are convert-only and say so plainly. Publish checks block on unfilled placeholders, macros, external links and script content before sharing. The simple screen also gains Redo (typing is undoable too), clickable gaps with a count, Copy, a remembered text-size control, and Download as document, PDF, Markdown, text, CSV, spreadsheet or slides. New endpoints: `GET /api/documents/edit/formats`, `POST /api/documents/edit/inspect`, `POST /api/documents/edit/apply` and `POST /api/documents/edit/check`. Tests: `tests/test_document_edit.py`.
- **Documents, rebuilt for everyone.** The Documents studio now opens on one question, “What would you like to write?”. Describe it (or pick A report, A letter, A CV, An essay, Meeting notes or A proposal, or start from a file), and Mew writes the whole document on a real page. Ask for changes in plain words or with one tap (Make it shorter, Make it more formal, Fix spelling and grammar, Add a short summary at the top), or click the page and type. Gaps to fill in, like [Your name], are highlighted. It saves as you go, Undo goes back one change, and Download gives a document file or a PDF. On a phone, Chat and Document switch with one tap. The previous editor is still there as Advanced editor (page styles, references, imported Office files). New endpoints: `POST /api/documents/write/ai` and `POST /api/documents/write/save`. Tests: `tests/test_document_write.py`.
- **Free public AI asks first.** Kilo AI Gateway, OVH AI Endpoints, LLM7.io and AI Horde may keep what is sent, so they are now used only after you say yes (asked once on the home screen when no other AI is set up, and a switch in Settings > AI providers), or when you pick Free Keyless yourself. Until then Mewlith does not contact them at all, and they are never a silent fallback from your own providers. Privacy policy updated.
- **Fixed: turning on Offline only showed an error.** The setting was saved, but the reply was an error and the local model was not warmed up.
- **Installers follow 5.7.4.** `install.ps1` and `install.sh` install 5.7.4 by default, pinned to the wheel hash in the v5.7.4 `SHA256SUMS.txt`; docs and winget drafts point at 5.7.4.

## 5.7.4 — the model you choose is used, FreeLLMApi, free keyless providers and one chat box

Patch release after 5.7.3, published 28 December 2026 (tag v5.7.4). Covers pull requests #222 and #225. The Microsoft Store package and website follow the GitHub release and may lag briefly.

- **The model you choose is now used (#225).** The composer control labelled Model listed providers, so changing it never sent a model id, and a model saved under Settings > AI models for Chat was ignored on Assistant steps. The menu now lists real models, saves the choice, and sends both the provider and the model. A model chosen for Chat is used for Assistant steps when the assistant job is still Automatic, and the reverse. If Offline only is on, picking a cloud model says so instead of failing quietly.
- **FreeLLMApi (#225).** Settings > AI models has a FreeLLMApi connection box with an editable base URL (default `http://localhost:3001/v1`), an API key kept in the OS keychain, a model (default `auto`) with List models, and Test connection. Once connected, FreeLLMApi appears in the chat model menu and works for streaming replies and assistant tool turns.
- **Free keyless providers (#225).** Kilo AI Gateway, OVH AI Endpoints, LLM7.io and AI Horde can answer with no sign-up and no API key. They are tried after your own providers and local models, never while Offline only is on, and they cool down after a rate limit or outage.
- **One chat box (#225).** The desktop app and the browser share one chat screen with one composer, which answers a question and still runs assistant steps when the request needs files or tools. Approvals stay on the composer chip. The older chat routes still work for other callers and accept a model id too.
- **Quieter build pipelines (#222).** Changes to shared files no longer re-queue every older Developer Studio macOS job, which keeps macOS runner capacity free.
- **Known limits, unchanged.** The direct Windows `.exe` / `.msi` are still unsigned (SmartScreen may warn; the Microsoft Store copy is signed by Microsoft) and the macOS `.dmg` is still not notarised.

## 5.7.3 — faster replies that stream, API Forge and Enterprise licensing

Patch release after 5.7.2, published 26 December 2026 (tag v5.7.3). Covers pull requests #217, #218, #219, #220 and #221. The Microsoft Store package and website follow the GitHub release and may lag briefly.

- **Faster Assistant replies.** Assistant replies appear while they are being written, as they already did in Chat, and Stop ends a reply part-way. A plain general-knowledge question goes out with a short prompt and no tools; the model can still ask for its tools, and anything that may need files, the web or an action keeps them from the start. Approval rules are unchanged. Tests: `tests/test_live_replies.py`.
- **Security:** pypdf floor raised to 7.4.2 (7.2.0 fixes crafted-PDF memory-exhaustion CVEs). Pillow CVE-2026-137940 affects ImageMath, which Mewlith does not use; no fixed Pillow release exists yet, so pip-audit still reports it.
- **Fixed: slow models were cut off and asked again.** Timeouts for Assistant steps now measure silence, not the whole reply, and a model that stayed silent for the whole wait is not asked a second time. `LOCAL_AI_TIMEOUT` now defaults to 120 seconds (was 30).

- **Agent replies stream live too (#220).** Agent-mode replies now appear token by token as they are written, for free cloud providers and offline models alike. Cloud fast chat no longer spends time on hidden thinking tokens where the provider allows switching them off (with a safe fallback if it refuses), memory learning no longer blocks the first token, and Offline AI diagnostics show which acceleration backend and GPU offload state the local engine is really using.
- **API Forge (#219).** A built-in tool that turns a website browser network capture (`.har` file) into a typed Python or TypeScript API client and a reusable Mewlith Skill. Secrets such as authorisation and cookie headers are scrubbed before anything is summarised, saved or sent to an AI, and generated clients read credentials from environment variables.
- **Enterprise licensing, optional (#221).** Organisations can activate a signed Enterprise licence in Settings; it is verified offline and nothing Enterprise appears before activation. No existing free or AGPL feature is locked.
- **Safer, faster build pipelines (#218).** The release and test workflows gained least-privilege permissions, timeouts, secret-pattern scanning and caching, so builds are quicker and a leaked credential in a tracked file fails the build.
- **Known limits, unchanged.** The direct Windows `.exe` / `.msi` are still unsigned (SmartScreen may warn; the Microsoft Store copy is signed by Microsoft) and the macOS `.dmg` is still not notarised.

## 5.7.2 — Microsoft Store 10.1.3 compliance, fast AI streaming, headless updater and Doctor

Patch release after 5.7.1, built 19 December 2026 (tag v5.7.2). Covers pull requests #208, #209, #210, #211 and #212 plus Microsoft Store listing compliance for all OS channels (Windows Store MSIX, Windows installers, macOS, Linux, Android, iOS, PyPI and VS Code). The install scripts now install 5.7.2 by default, pinned to the wheel hash from the v5.7.2 SHA256SUMS.txt.

- **Microsoft Store Policy 10.1.3 compliance.** Removed third-party product titles from `packaging/msstore/listing.md` Search Terms, replaced them with 7 generic policy-safe terms, refreshed the Store What's new text for 5.7.2, and added regression tests in `tests/test_msstore_listing.py`.
- **Faster AI streaming & resumable downloads (#208).** Improved online and offline AI streaming responsiveness, added resumable downloads, and moved in-app local engine updates to a headless flow without disruptive console windows.
- **Full-authority Mewlith Doctor & structured errors (#208).** Upgraded Mewlith Doctor with broader diagnostics and repair, added structured error cards with flat high-contrast native Mewlith styling, and added an external browser prompt before opening external links.
- **Cleaner upgrades and zero-trace uninstaller (#208).** Preserves the local engine virtual environment during silent `/S` NSIS upgrades and adds a clean zero-trace uninstall path.

## 5.7.1 — composer and offline AI reliability fixes

Patch release after 5.7.0, published 16 December 2026. Covers pull requests #203 and #204. The install scripts now install 5.7.1 by default, pinned to the wheel hash from the v5.7.1 `SHA256SUMS.txt`; the Microsoft Store package and website follow the GitHub release and may lag briefly.

- **Fixed: microphone and Send buttons no longer overlap.** The composer keeps its controls separate and clickable with a wide docked preview, the Workbench open, zoom up to 1.6 and narrow or phone widths (10 layout scenarios tested in Chromium). A microphone that fails to start, stops with an error or is denied now resets the button instead of leaving it stuck, and the approval chip and message toasts no longer cover the composer in short zoomed windows.
- **Offline Chat and Assistant no longer fake success.** A model that fails to load now reports the error with a reason code and next step: no stale plan, no "Done", and no referral to get a cloud key when you asked for local AI. A failed download or test never changes the selected model, and download progress stops at 99% until the file is checked. A plain greeting is answered directly, without Assistant planning or old task context; "hi, create a file…" still plans.
- **Offline provider choice is honest.** Ollama is only tried when it is actually running with a model, or when you picked it yourself; it no longer shadows a ready built-in model, and local calls bypass the system proxy. Load and reply times are shown separately, with tokens per second counted on reply time only.
- **Mewlith Doctor ships in the installers.** The Doctor files are bundled in every desktop package, the Windows `.exe` and `.msi` add a **Mewlith Doctor** Start-menu shortcut, the MSIX package stages and verifies the files, and VS Code gains a **Run Offline AI Doctor** command. `docs/INSTALLED-FEATURES.md` lists which advertised feature is in which installed package. Known limits: the MSIX package has no second Start tile yet, and Linux and macOS have no Doctor launcher entry yet — both are deferred, not hidden.
- **Model setup is easier to follow.** Model, API-key, browse, Terms, Source and Get-it links are copyable everywhere, and a model is tested before it can be selected. Z.ai now defaults to its free Flash models (`glm-4.7-flash`, `glm-4.5-flash`, `glm-4.6v-flash`) and joins the free router; the paid `glm-4.6` is only used when set explicitly. A live Z.ai reply still needs a free key to verify.
- **Downloads survive rate limits.** Model and engine downloads and Ollama pulls retry HTTP 429 and server errors with backoff and `Retry-After`, and refuse honestly instead of waiting for hours. The Linux engine bundle accepts its own library aliases, model checks no longer read a multi-GB file all at once, and re-selecting a just-tested model keeps the warm engine.
- **Assistant local-file work is proven in tests.** A test reads a local file, creates a file through the normal approval step (asked once, exact arguments), then reopens it and checks the exact contents; denying approval creates nothing. Doing the same with a real model on a Windows PC is still to be verified by hand.
- **Model matrix.** `scripts/model_matrix.py` catalogues all 98 advertised model rows with integrity checks and can run live checks (`--live`) where keys or downloaded models exist. In the build sandbox 0 of 98 were verified, so this release does not claim every model was live-tested.
- **Security: VS Code extension audit.** `semver` is overridden to 7.8.6, clearing the moderate ReDoS advisory GHSA-rfgr-cjwv-66j6. Visual baselines were refreshed for the intentional composer spacing and status-chip changes.
- **Known limits, unchanged.** The direct Windows `.exe` / `.msi` are still unsigned (SmartScreen may warn; the Microsoft Store copy is signed by Microsoft) and the macOS `.dmg` is still not notarised. Why one large vision model (Kimi-VL) failed to load on one PC is still unknown; the Doctor now reports a code and suggests a smaller model instead of guessing.

## 5.7.0 — macOS and Linux apps, free AI router, Doctor, multi-language voice

Stable release after 5.6.2. Covers pull requests #179 to #199. Not yet released: the Microsoft Store package and website follow the tag.

- **Linux desktop app.** The Desktop app workflow builds an AppImage, a `.deb` and an `.rpm` for x64 and Arm64 on Ubuntu 22.04 runners, smoke-tests them (package contents, architecture, a 25-second headless launch) and attaches them to the release on a version tag. See `docs/START.md` section C3.
- **Self-update on Linux and macOS.** The AppImage and the macOS `.app.tar.gz` are signed with the Tauri updater key, and a new `updater-manifest` job merges the Windows, macOS and Linux entries into one `latest.json` on a version tag, then refreshes `SHA256SUMS.txt`. `.deb` and `.rpm` copies do not self-update: the app shows the apt or dnf command. macOS builds are still not notarised by Apple. Tests: `tests/test_updater_manifest.py`.
- **Branded update window.** A small frameless window with the Mewlith cat and a progress ring shows checking, update available, downloading, installing, restarting, up to date, Store-managed and error with Retry, in light and dark and with reduced motion respected. The same card is used for engine and model downloads in the web UI.
- **First-run disclaimer and a calmer launch.** The installers' licence page and the first launch show a disclaimer with an "I agree" box; it is shown again only when its text version changes. **The disclaimer text is a draft that needs a lawyer's review.** The launch animation now ends with a short "Ready" line and a cross-fade.
- **Mewlith free router.** Settings > AI providers > Free AI lists verified free providers (each row sourced to the provider's own page; unclear limits are marked unverified), keeps keys in the operating system's keychain, and switches to the next provider when one runs out or fails, after a one-time consent. A job that starts on a free or local provider never moves to a paid one unless that provider is ticked "Allowed to use paid". Tests: `tests/test_free_router.py`.
- **Settings: easy setup and testing for AI providers and Offline AI.** The recommended order is Offline AI, then Free AI, then your other providers; each provider has a status dot, a **Test** button, **Test all**, and drag-to-reorder. Offline AI leads with models recommended for this computer, groups the rest by size, and **Test offline AI** shows the seconds taken and tokens per second. Tests: `tests/test_settings_setup.py`.
- **Settings: AI providers cleaned up.** Every provider has a short note saying what it is, whether it runs here or in the cloud, whether it is free, a free tier, a trial or paid, whether it needs a key, and why you would pick it; the Test and Set up buttons and radio buttons line up on desktop and stack on phones. Tests: `apps/desktop/test/ai-providers-layout.cjs`.
- **AI models and Video & media settings.** Pick which AI or model does which job, including a custom OpenAI-compatible endpoint and the LM Studio, llama.cpp and Ollama addresses. Make a video uses the built-in offline AI as its planner by default, so it no longer falls back to a plain template when keys are only pasted in the tab. Fixed a Settings crash when saved settings were missing.
- **Offline AI engine picks the best build for any graphics card.** The engine tries CUDA, ROCm, Metal, OpenCL or Vulkan builds in a fixed order for the detected card and driver, skips and remembers any that fail to download or start, then falls back to the CPU build and smaller models. Settings has a Processor switch (Automatic, GPU, CPU) and an Advanced list of backends; GPU builds fit the model to free video memory. Speculative decoding with a draft model is opt-in (`MEWLITH_LLAMA_DRAFT=1`). The engine's display name is a placeholder (`ENGINE_NAME` in `mewlith/brand.py`).
- **Make a video: multi-language voice with recommendation cards.** Language detection, a language picker, per-line language tags and caption fonts. Each picked language gets a card with the recommended voice, what it is (engine, size, offline or online, licence), why it was picked, collapsed "Other options" and "Not used" lists, and Copy buttons for the card and for each install command. The ranking is fixed: licence is a hard gate (MMS-TTS and Habibi-TTS are always refused), offline before online, installed before download, smaller download, GPU fit, then catalogue order. The card is shown in the language picker, the editor's Voices tab and Settings > Video & media > Spoken languages.
- **Make a video: transitions, editor layout and drag and drop.** The preview now plays every transition the export applies (dissolve, fades, wipes and slides); the Transitions tab is on phones and tablets; the clip editor is roomier. Drag and drop works in the desktop app (the Tauri drop handler that swallowed the drops is off): drag from Your media to a track with a ghost and a snapping marker, Alt or Shift to overwrite, several items at once, files from the computer, titles and transitions. Tests: `apps/desktop/test/dragdrop.cjs`.
- **Fixed: VS Code extension audit.** `@vscode/vsce` is 4.1.1, which clears the `css-what` advisories and needs Node 22; the CI and publish jobs that build the extension now use Node 22.
- **CI: GitHub Actions bumps** (deploy-pages, setup-julia, setup-ruby, cache, setup-node, upload-pages-artifact), all pinned by SHA.

- **No more fake "done" answers (any AI, offline or online).** The agent harness now keeps a ledger of what tools really did: every file a successful tool call produced is opened and checked (Office files must be valid zip packages with their main part, PDFs need a header and an end marker, pictures need their signature, text must decode, nothing empty). Before the final answer is shown, Mewlith compares it with that ledger. A claimed file that does not exist or does not open, or a tool named as done that never succeeded, sends the answer back to the AI with the real results and the right next step (for example "create it first with office_create_pptx"), up to twice. If the AI still claims it, the answer is shown with a **Not verified** banner, the real errors, and each unbacked line marked *(unverified)*. Root cause of the 11 Dec 2026 report: a bare output name ("Recreat in a slides app.pptx") was saved in the workspace root while the system prompt told the model to use `artifacts/<date>-<task>/`, so the follow-up check and PDF conversion looked in the folder and failed with "no such file", and the old unverified-work check only ran before the first tool call. Create tools now put a bare file name in the task's artifacts folder, a "no such file" error says where the real file is (or that nothing has made it yet), and common slide layout names ("Title Slide", "title_and_content") are accepted. Tests: `tests/test_artifact_guard.py` (scripted models that lie, offline and online).
- **Files made appear as cards in the chat.** Each file the agent made shows under the answer with an icon, name, type, size and a Checked mark when Mewlith opened it, plus **Preview** (pictures, PDF, Office, text, Markdown, CSV), **Open** (the computer's default app), **Save as…** (the computer's own Save dialog in the desktop app; a normal **Download** in a browser) and **Show in folder** (Explorer, Finder or the Linux file manager), and a copy button for the path. Open, Save as and Show in folder only work on the computer running Mewlith, with the session token, for real files inside the workspace (symlinks resolved, traversal refused), and **Open never runs programs, scripts or macro files** (`.exe`, `.bat`, `.ps1`, `.sh`, `.xlsm` and files that start like a program): it shows a safety warning instead. No shell is used, and file names reach the Save dialog through the environment, never the command line. Tests: `tests/test_file_actions.py`, `apps/desktop/test/output-files.cjs`.
- **Mewlith Doctor.** A read-only health, system and security check for an installed Mewlith (Microsoft Store, Windows installer, macOS `.dmg`, pip and source), runnable today from `scripts/doctor/` with no new release: PowerShell for Windows, `sh` for macOS and Linux, and a standard-library Python file with the same checks. It reports PASS / WARN / FAIL with a one-line fix and a copyable command for each, a health score, system-settings advice (OS build, updates, power plan, graphics driver, page file, long paths, WebView2, locale, clock) and security warnings rated critical to low (network exposure, endpoints without sign-in, readable key files, outdated version, Defender / firewall / Gatekeeper / SIP, engine hash and licence mismatches). By default it changes nothing, uploads nothing and redacts keys; `--json` saves a shareable report. For non-technical users it adds a **What Mewlith needs** list (installed, missing or not running, with versions) and a simple local page opened by double-clicking `Mewlith Doctor.cmd` / `.command` / `.sh`: big health summary, Health / Security / Settings tabs, a traffic-light card and **Fix it** button per problem. A fix always shows what it will do and asks Fix / Not now, backs up first (`~/.mewlith/doctor/`), logs every change and offers Undo; installs use winget, Homebrew or the system package manager only, engine downloads are SHA-256 checked, and key values are never read or changed. The page listens on 127.0.0.1 only with a one-time token and CSRF checks. See `docs/DOCTOR.md`. Tests: `tests/test_doctor.py`.
- **macOS desktop app.** CI builds unsigned `.dmg` installers for Apple Silicon (`Mewlith-<version>-macOS-arm64.dmg`) and Intel (`Mewlith-<version>-macOS-x64.dmg`) and attaches them to each GitHub release. There is no Apple signing or notarisation, so the first launch is right-click → Open (or System Settings → Privacy & Security → Open Anyway). From 5.7.0 the app updates itself (see the Linux and macOS self-update entry below); a 5.6.2 or older Mac copy has no updater, so download the 5.7.0 `.dmg` once.


## 5.6.2 — Make a video, voices in sync, engine licence gate, fresh look

Stable release of the 5.6.2 betas, plus Director (Make a video). Microsoft Store package version 5.6.299.0.

- **Director: Make a video.** A video editor on this computer (`#/storyboard`): type an idea or open a project, edit on a multi-track timeline (video, text, voice, music, captions) with preview, trim, split, duplicate, undo/redo, autosave, per-clip speed, volume, looks and transitions, import your own media, simple settings (Sound, Captions, Transitions, Words and names), and an export with a sync check. Entry points: home screen, Pinned studios, Studios menu, workbench rail, command palette. Not offered on a hosted server. Tests: `tests/test_director_storyboard.py`, `apps/desktop/test/storyboard.cjs`, `storyboard-layout.cjs`.
- **Director: voices in sync, clips that move.** One placement rule for every voice line (starts 0.15 s after its shot and its incoming transition), Fit to voices and Lock length, an export sync gate (overlaps, lines crossing a cut, caption drift over 120 ms), a motion check that remakes weak AI clips (up to 2 retries), and 8 GB cards making clips in chained 49-frame segments. Tests: `tests/test_director_sync_motion.py`.
- **Director: local voices, captions, stills and clips.** Kokoro, Canora, Piper and Indic Parler-TTS voices in 22 languages and accents, faster-whisper captions, FLUX.1-schnell stills (group offload on 8 GB) and Wan2.2 TI2V-5B clips, a per-user pronunciation list, all downloads pinned by revision and SHA-256 and approval-gated.
- **Director: engine plug-in registry with the licence gate in code.** Every engine Director knows (Kokoro, Canora, Piper, Indic Parler-TTS, faster-whisper, FLUX.1-schnell, Wan2.2, plus the retired, not-wired, COND and EXCLUDE models from the licence table) is one entry in `data/engine_registry.json`, read by the stdlib-only `scripts/_registry.py`. Every narration, caption, visual run, clone-clip log and download asks the gate first: INCLUDE runs, COND only after the person accepts its conditions, EXCLUDE and unknown engines are refused. A new engine is one manifest entry plus one adapter. `MEWLITH_ENGINE_REGISTRY=legacy` keeps the built-in engine lists (identical result today; the gate still runs). Docs: `sections/models.md` section 9. Tests: `tests/test_director_registry.py`.
- **Store app is named Mewlith.** The Microsoft Store package shows the name Mewlith (reserved in Partner Center) with the Mewlith icon on every tile and logo. The package identity `ymmiah.AutoMotoAI` is unchanged, so installed copies update in place.
- **Agent hand-off foundation (nexus).** `mewlith/nexus_dispatch.py`: a quota-aware dispatch layer that can pass work to another agent when one reaches its limit. Backend only: no screen and not switched on yet. Docs: `docs/NEXUS-AGENT-FAILOVER.md`. Tests: `tests/test_nexus_dispatch.py`.

## 5.6.2-beta.2 — Fresh look, Offline AI fixed, one-click update, touch the orb

- **One-click update for a GitHub-installed Windows app.** The themed Updates dialog detects how this copy was installed (NSIS under `%LOCALAPPDATA%\Mewlith`, MSI, Microsoft Store, winget, or portable). "Update now" uses the signed Tauri updater, then falls back to downloading the matching installer from GitHub Releases, checking it against `SHA256SUMS.txt` (and Authenticode when a signature is present), running it silently and restarting. The Microsoft Store build never self-updates (it opens the Store page). A winget install shows `winget upgrade` instead of running the GitHub installer. Progress, cancel, and a copyable error are shown. A copyable PowerShell command writes `install.ps1` to a temp file and runs `-UpdateDesktop` (nothing is piped into a shell); macOS (.app) and Linux (.deb, .rpm, AppImage) copies are recognised too; GitHub ships no desktop installer for them, so the dialog says so and shows the engine installer command (`install.sh`, wheel SHA-256 checked). Only the command for the user's own system is shown, and the dialog scrolls so the buttons stay visible on small screens. Tests: `tests/test_desktop_update.py`, plus Rust unit tests in `update.rs`.
- **Security: DOMPurify 3.5.1.** Fixes GHSA-qm7q-q8h9-jg8q and GHSA-hrxw-jjj6-2g2j (SAFE_FOR_TEMPLATES bypass; patched in 3.4.18 / 3.5.0). The app's own `purify.min.js` and the offline Monaco editor build (`tools/developer-monaco`, rebuilt with its lockfile) now use 3.5.1, so `npm audit` in the security job is clean again.
- **Fixed: Offline AI stopped while loading every model** ("The built-in engine stopped while loading the model. Pick a smaller model."). The pinned llama.cpp engine (b12360) removed `--mmap`/`--no-mmap`, which the app still passed, so the engine quit at once; its output went nowhere, so the app blamed the model size. The app now reads the flags the engine supports (`-lm mmap|none`, `-fa on|off`, `-np 1`, `-ngl N`), writes the engine output to `~/.mewlith/logs/llama-server.log`, waits on `/health` with a 5-minute limit (`MEWLITH_LLAMA_LOAD_S`) and shows load progress, and spots a real exit straight away. If the selected model fails it retries with safe settings, then falls back to a smaller installed model for this session only, and says so; the error lists what was tried, the log path and what to do next, with a copy button. Pressing Test no longer changes the selected model, and the selected model is clearly marked "In use". Tests: `tests/test_offline_load_fallback.py`, `tests/test_offline_tune.py`.
- **Offline AI uses the graphics card**: the engine now has the llama.cpp Vulkan build (pinned with SHA-256) with the CPU build as fallback, and the backend shown is the real one ("GPU offload (Vulkan)" or "CPU only"). Model rows get a "Best for this computer" (or "Best for this server", in server mode) badge and a one-line fit note from the detected memory and graphics card; Refresh detects again. Qwen3 8B and Qwen3 4B (Apache-2.0) added. A duplicate model left in the old `~/.automoto` folder can be removed after you confirm.
- **Providers**: a Recommended setup card (Offline AI, then Gemini, then Groq) with free-key links and one-click order, and a Test button on each provider with the result and a copy button. Tests: `tests/test_provider_adapters.py`.
- **A fresh look in every theme** (Midnight, Cloud, Electric Violet, System): new type scale, spacing, cards, toggles, focus rings that do not outline whole panels, no coloured left-edge bars, reduced-motion aware page transitions, breadcrumbs, rail tooltips, and redesigned pop-up notifications (icon, close button, copy button on errors, stacking). A full Lucide icon set (ISC) with a stroke style per theme and a duotone in Electric Violet, and a proper send icon; `tests/test_icons.py` fails on any missing icon name. CSS and image files are now revalidated too.
- **About and Updates are themed in-app dialogs** instead of system message boxes, with version, channel, engine, what's new, links, licence and a Copy version info button. Memory journal lines no longer show a model's raw `<think>` text.
- **The app never opens an old AutoMoto AI engine without telling you** (Windows, macOS, Linux). The desktop app does not carry the engine: it opens the one installed on the PC, or one already running on port 8765. After upgrading from AutoMoto AI, an old engine could still be there (installed under `automoto-ai`, or still running from the old log-on task) and its window said "AutoMoto AI" with the old logo. The launcher now reads the running engine's `/api/health`, refuses to attach to one from before 5.6.1, and offers **Close the old engine and start Mewlith** or **Update the local engine**. The installer (`install.ps1`) also stops the old log-on task's running engine and warns if one is still on the port. Product name stays Mewlith everywhere; AutoMoto stays the agent's name.
- **Installers remove an older AutoMoto AI install by themselves, and keep your data.** The Windows installer (exe) now finds a previous per-user AutoMoto AI install (by its uninstall entry), closes the old app and its engine and the old log-on task, runs the old uninstaller silently, and deletes the old engine copy (`%LOCALAPPDATA%\automoto-ai`) and the WebView caches, before installing. It never touches `~/.automoto`, `~/.mewlith`, settings, chats, memory or keys. The MSI keeps one stable upgrade code (a new MSI replaces the previous Mewlith MSI) and also removes an MSI of the pre-rename app through a second upgrade row. The Windows app no longer copies the old app's WebView caches when it migrates its settings. `.deb`/`.rpm` packages replace and conflict with the old `automoto-ai` package; `install.sh` and `install.ps1` warn about a leftover old app, package or running engine. A macOS `.app` or an AppImage can't be removed by a drag-install, so move the old `AutoMoto AI.app` to the Trash (docs/INSTALL.md). The launcher also refuses an engine older than the app (not only the pre-rename ones) and offers to update it. Tests: `tests/test_installer_cleanup.py`.
- **Fixed: many buttons showed the same circled "i" after upgrading the Windows app** (found in 5.6.2-beta.1). The page loaded `app.js?v=<version>`, but the scripts it imports (`icons.js`, `copy.js`, `shell.js` and about 90 more) used plain URLs. The app's WebView had kept an older copy of `icons.js` from a previous release (the server sent no cache header then), and that copy lacked 14 icons the new screens use: back, forward, sidebar, studios, history, library, more, chevron, mic, send, code and others. Every missing icon drew as "info". The server now adds `?v=<version>` to every relative script import it serves, so each release gets fresh copies of all of them. An icon name that is not in the set also logs a console warning and is marked `data-missing-icon`, and `tests/test_icons.py` fails the build if the UI references a name that isn't in `icons.js` (it caught one more: the message menu's "Show steps" used a name that was never an icon; it now has a list icon). Tests: `tests/test_icons.py`, `tests/test_static_assets.py`.
- **Static files are always revalidated** (`Cache-Control: no-cache` on `/static/`), so a WebView or browser cannot keep showing an old copy of an un-versioned script after an upgrade.
- **Download links in the README and docs** now point to the Mewlith-named 5.6.1 files. New test (`tests/test_branding_everywhere.py`) fails if "AutoMoto AI" appears as the product name in any user-facing page.

- **Director mode, phase 1: from a shot list to a finished video, on your own computer, for anyone in the world.** A new bundled skill, `mewlith-director`, walks AutoMoto through the whole job from one instruction: brief, treatment, script in any language, a strict JSON shot list, style bible, edit, colour, sound, captions, your own brand mark, an AI-generated label and QC. Its detail lives in sections (`stages`, `safety`, `legal`, `languages`, `delivery`, `providers`, `prompts`, `colour`, `audio`, `qc`, `models`, `hardware`) loaded with `load_skill(name, section=id)`; your own copy in `~/.mewlith/skills/mewlith-director` still wins for the text, but the helper code that runs is always the bundled copy. New Director studio (`mewlith/director_studio_tools.py`, logic in `mewlith/director.py`) with 20 tools. Reading tools never ask: `director_status`, `director_validate_shotlist`, `director_consent_check`, `director_consent_verify`, `director_presets` (aspect and loudness for YouTube, TikTok, Douyin, Instagram, Facebook, X, LinkedIn, WhatsApp, Bilibili, Kuaishou, VK and the EBU R128, ATSC A/85 and ARIB broadcast standards, each tagged official, reported or assumed), `director_tts_voices` (which commercially usable open voice covers a language, with per-voice Piper licence verdicts, or an honest "no open voice" answer) and `director_prompt_pack`. Writing tools ask first: `director_init_project`, `director_assemble`, `director_colour_match`, `director_make_luts`, `director_mix_audio`, `director_loudnorm` (verified two-pass; pick a platform or preset), `director_burn_captions` (any writing system: Latin, Cyrillic, Greek, Arabic, Persian, Urdu and Hebrew right-to-left, Devanagari, Bengali, Tamil, Telugu, Thai, CJK, Ethiopic and more; Noto font fallback by script, script-aware line length with CJK about 16 characters, and it refuses instead of showing boxes, naming the free Noto font to install), `director_brand_mark` (only your own text or logo, off by default, any position), `director_ai_label` (metadata plus an optional on-screen label), `director_qc`, `director_import_asset` and the voice-consent register. **Never locked in:** when a shot, image, voice or music cannot be made locally, `director_prompt_pack` gives a copyable prompt pack (positive and negative prompt, aspect, duration, seed, references, a Midjourney-style variant) plus provider options, free first, each with its cost type, limits, commercial terms and link and the date checked (`data/providers.json`; free tiers change, and only what was verified is listed); you make the file there yourself and `director_import_asset` checks it, conforms it, records provider, plan and the AI label in the shot list and `CREDITS.md`, and carries on. No provider is ever contacted and no API key is ever handled. `director_consent_register` always asks, even in auto-approve mode. Everything runs on the CPU with FFmpeg; there are no network calls and no model downloads, so it works the same in offline mode. It needs local apps, so hosted servers never see it. Without FFmpeg each step says how to install it (`winget install Gyan.FFmpeg`, `brew install ffmpeg`, `sudo apt install ffmpeg`); colour tools need numpy (new optional extra `mewlith[director]`). AI image, video and voice generation and consented voice cloning come in later phases; the skill's `models` section lists only models whose licence works in every country and says why XTTS-v2, F5-TTS weights, MusicGen and HunyuanVideo (its licence excludes the EU, UK and South Korea) are out and which revenue-threshold licences are the person's decision. The `legal` section summarises, with sources, how voice, likeness and AI-labelling rules differ (EU AI Act Art. 50, China's labelling measures, US state laws); it is not legal advice. The app has no translation mechanism yet, so tool names are English; the skill replies in your language. Tests: `tests/test_director_studio_tools.py` (a real assemble-to-QC run on synthetic media when FFmpeg is installed) and `tests/test_director_global.py` (scripts, presets, voices, providers, prompt pack, import, label; font-dependent tests skip when a font is missing); the skill's own self-test runs with `MEWLITH_DIRECTOR_SELFTEST=1`.
- **The chat orb reacts to touch and sound** (see `docs/CHAT-ORB.md`). Press, drag or touch the orb and its particles gravitate toward your finger or pointer, then spring back when you let go; a quick tap sends a ring pulse (and a short buzz on a phone that supports it). The orb also vibrates with the sound: it follows the microphone's bass, mids and highs while you use voice typing, and the voice level and word pulses while a reply is read aloud. The launch intro's particles follow its own sting the same way (tapping the intro still skips it). The strength is the one tuned on the website's orb. Nothing changes when "Animated assistant orb" is off or your device asks for reduced motion (no touch, a still picture), and the 2D fallback for weak graphics leans and pulses too. The shared maths is in `mewlith/web/static/touch-logic.js`, unit-tested by `apps/desktop/test/touch-logic.cjs`.
- **Windows installer:** the last page's "Getting started guide" link now opens the published guide (`https://ymmiah.github.io/AutoMotoAI/START.html`); `mewlith.com/START.html` does not exist.

## 5.6.2-beta.1 — Welcome intro, What's new, chat orb and brand kit

- **Animated assistant orb in the chat** (see `docs/CHAT-ORB.md`). The intro's look now lives in the chat: AutoMoto's violet particle sphere and Mew's blue ring (circling the sphere when both work). While a reply is worked on, a compact orb replaces the three working dots, in the same box so nothing moves, and swirls beside the current step ("Searching the web…"). While voice typing or Read aloud is on, a larger orb rises above the message box with Listening… / Reading aloud… and a Stop button. It follows the microphone level only when the browser already has microphone permission (never a new prompt, never on Android); otherwise it pulses on the speech recogniser's events, and on each spoken word for Read aloud. Same fallbacks as the intro (2D, still frame for reduced motion), 30 FPS cap, paused when hidden, lazy-loaded, no library. The WebGL helpers are shared with the intro in `particles.js`. New setting `orb_enabled` (Settings > Appearance > Animated assistant orb). Browser automation never sees it unless the URL has `?orb=force`.
- **Brand kit sounds and logo exports** (see `docs/assets/brand/README.md`). The intro sting, logo-lock and notification clips are in the brand kit as MP3 and OGG, alongside PNG exports of the logos, wordmarks, app icons and the cat mark.
- **Welcome intro and What's new** (see `docs/WELCOME-INTRO.md`). The first launch and the first start after an update play a 7-second intro over the app: shards lock into the Mewlith mark (with the new version under it after an update), the camera pulls back to show AutoMoto and Mew as two lit 3D shapes with a line each, and they merge back into the logo, which fades into the app as it was. It's plain WebGL with no library, plus an original sting synthesised with the Web Audio API. Any key, click, tap, Esc or Skip closes it, and it has a mute button. Reduced motion gets a still fade, and no WebGL, a software GPU, a weak device or low FPS get a 2D version. After an update, an animated What's new tour explains the changes in plain words, from `whats-new.json`. Settings > Appearance can turn the intro off for updates, turn the sound off, replay the intro or open What's new. Help and Quick commands can open them too. New settings: `intro_on_updates`, `intro_sound` and `intro_seen_version`. Browser automation never sees the overlay unless the URL has `?intro=force`.
- **Agents: AutoMoto plus Mew** (see `docs/agents/AGENTS.md` and `docs/agents/MEW.md`). AutoMoto stays the default agent and is always on. A new agent registry (`mewlith/agents.py`) adds specialists beside it, each with its own name, role, instructions, tools and core skill; more can be registered later without touching the loop. The first is **Mew**, the GitHub and pipeline specialist: on any project it works out the CI, languages and release targets from the repo's files, then fixes red pull-request checks, debugs builds, reviews security and false claims, and prepares releases and deploys, following the new built-in `mew-pipeline` skill (an index plus sections; `load_skill` now takes `section=`). In Developer Studio you can turn on several agents at once, remembered per project; each request goes to the best-suited active agent, with the team and each step labelled, and `@Mew` / `@AutoMoto` forces one for a single request. If a request fits an agent you haven't turned on, AutoMoto still answers and Developer Studio offers a short suggestion (add for this request, keep for this project, not now, or don't suggest again) at most once per topic per session; no agent is ever turned on without your choice. Mew never merges, force-pushes, tags, publishes, submits to a store or deploys without your clear yes. The names are constants in `mewlith/brand.py` (`AGENT_NAME`, `PIPELINE_AGENT_NAME`). The main chat screen is unchanged.
- **Renamed to Mewlith everywhere.** The product, Windows app, Python package (`mewlith`, PyPI name `mewlith`), `mewlith` command, `MEWLITH_*` settings, `~/.mewlith` data folder, desktop app ID (`com.ymmiah.mewlith`), VS Code extension (`ymmiah.mewlith`, `mewlith.*` commands and settings), keychain entries, Docker image and volume, mobile project and docs are now all Mewlith. The AI agent inside Mewlith keeps its name, **AutoMoto** (`brand.AGENT_NAME`, one-line switch). Existing installs upgrade by themselves: `~/.automoto` is copied to `~/.mewlith` once (copied, not moved); `AUTOMOTO_*` variables still count as `MEWLITH_*` (the new name wins); Git tokens and the Windows app's account key move to the new keychain name after the new entry is written and read back; the Windows app copies its `com.ymmiah.automoto` folders; saved web preferences (`automoto_*`) are copied; the server still accepts the old `X-AutoMoto-Token` header and sign-in cookie; `automoto`, `python -m automoto` and `import automoto` keep working through a small compatibility shim; the VS Code extension still reads `automoto.*` settings and answers the old command IDs. The Microsoft Store identity (reserved name, publisher, application ID) is unchanged, because a published app's identity can't change. See docs/INSTALL.md, "Upgrading from AutoMoto AI".

- Save as skill: on the Tasks page, a finished task can become a skill. Its successful steps open in the skill editor as a draft (secrets redacted, contact details left out); you rename or edit it and press Save skill, or cancel and nothing is kept. AutoMoto then reuses the skill when you ask for something similar, and you can delete it on the Skills page. Saving a skill now always keeps its front-matter name in step with its folder name.
- Packaging guard: `tests/test_package_contents.py` fails if any data file under `mewlith/` isn't covered by package-data, if a page links a brand file that won't ship, or if a Developer Studio module the next release should carry is missing. The rename already added the brand images to the wheel; this keeps them there.
- Safe creation of new source files, Developer Studio V54 (see `docs/DEVELOPER-STUDIO-V54.md`). The bounded coding agent gains one more tool, `developer_agent_create`, which can propose a **new** source file in a folder that already exists. It can't overwrite a file, create folders, run commands or share code. The server checks the trusted project, the path, the file type and that the name is free; Python must parse. You see the exact diff with **Create checked file** and **Skip**, and each approval counts once. The file is created with exclusive creation, so a file that appears in the meantime is never overwritten. Undo deletes the file only if it's still unchanged, after another confirmation. Files are capped at 64 KiB and 120 lines. On Windows, a hostile concurrent reparse-point swap is a known remaining limitation.
- Transactional agent patches, Developer Studio V53 (see `docs/DEVELOPER-STUDIO-V53.md`). In a bounded coding session the agent no longer has the general write, shell, app, network or share tools, even behind approval. It has read-only project tools and `developer_agent_patch`, which changes one uniquely matching fragment of an existing file against the SHA-256 it read. The server prepares the diff through the V51 engine, the approval card shows exactly that diff (**Apply checked patch** / **Skip**), and only an approved call before the deadline is applied, with the same checksum check, atomic save and Undo. Global auto-approval never applies to these patches.
- Bounded coding agent, Developer Studio V52 (see `docs/DEVELOPER-STUDIO-V52.md`). The chat-first workspace and the classic agent share one review-first path: review the V50 plan, press **Review & start task**, then confirm. Each run has a budget, by default 8 model steps, 20 tool calls and 5 minutes (at most 12, 30 and 10 minutes). The server re-checks the plan against the current files and rejects a stale one. Only a short audited list of read-only tools runs without asking, even when global auto-approval is on. Stop cancels at the next safe point, including a waiting approval. The budget is cooperative, not an operating-system sandbox: a model request already in flight isn't killed. Only local, trusted projects can use it, one session at a time.
- Safe patch review, Developer Studio V51 (see `docs/DEVELOPER-STUDIO-V51.md`). Tools → **Safe patch** previews a change to one existing file as a unified diff. The original text must match exactly once, the file's SHA-256 is checked, patch size is limited, and protected or linked files are refused. Python is syntax-checked; other languages are marked **not syntax-checked**. **Apply patch** and **Undo applied patch** are separate confirmed clicks. Previews are single-use and expire after 15 minutes; up to 12 undo records are kept per file.
- Task planner, Developer Studio V50 (see `docs/DEVELOPER-STUDIO-V50.md`). A coding request in a trusted project first shows a plan card of up to six steps, each with the result to check and, where found, a link to the real file. The checkboxes mean *reviewed*, not *done*. Nothing is written, run or shared until you press **Review & start task**. If no source matched, the card says so instead of inventing a file.
- Source-grounded help, Developer Studio V49 (see `docs/DEVELOPER-STUDIO-V49.md`). **Explain my project** now answers with file-and-line evidence. A new read-only route and the `developer_sources` chat tool return project-relative paths, numbered excerpts and SHA-256 digests, or say plainly that nothing matched. The scan is capped (160 files, 3 MiB, 8 excerpts) and redacts common secrets. This is lexical search, so a citation shows where text came from, not that an answer is right.
- Device and simulator tools, Developer Studio V43 (see `docs/DEVELOPER-STUDIO-V43.md`). Tools → **Devices & emulators** checks hardware virtualisation, the Android Emulator, the iPhone Simulator, USB boards and app signing, with a plain status on each card and a copyable fix. **Find devices** lists phones, emulators and simulators as *Seen, not verified*, and **Verify** proves a device is really there with a random echo code. It never starts an emulator or simulator, never opens a serial port and never reads key files. Serial ports are reported with forward slashes, so simulated hosts pass on Windows CI.
- Debugger and profiling host, Developer Studio V42 (see `docs/DEVELOPER-STUDIO-V42.md`). Tools → **Debugger** pauses a program on a line and steps through it, with debugpy for Python and GDB 14+ or lldb-dap for C, C++ and Rust. You get the call stack, current values, watches and program output, plus Restart after a crash. **Explain a crash** reads pasted tracebacks, panics and stack traces without running anything, and **Find what's slow** profiles a Python file once with `cProfile`. Every run asks first, because your program is not sandboxed. Debuggers are pinned by SHA-256, project `.gdbinit` files don't run, and watches accept names and simple indexes only.
- Infrastructure and config checks, Developer Studio V36 (see `docs/DEVELOPER-STUDIO-V36.md`). Tools → **Infrastructure & config** checks Terraform and OpenTofu, Nix, Bicep, CUE, Dockerfiles, Kubernetes YAML and shaders, and explains each problem with a line number and a fix. An optional validator runs on a copy of one file after you confirm. `*.tfstate` files are flagged and never read. It never deploys, applies, builds images or changes a server, cluster or cloud.
- Newer languages, Developer Studio V35 (see `docs/DEVELOPER-STUDIO-V35.md`). Tools → **Zig, Nim & newer languages** shows which of Zig, Nim, Crystal, Odin, Mojo and MoonBit a project uses, whether each is installed, its maturity and whether the requested version is in the tested range. For Zig, Nim, Crystal and Odin you can build and run AutoMoto's own tiny test program, never your code, to prove the compiler works.
- Docs: a new [Studio version notes](docs/STUDIO-VERSIONS.md) page lists every studio version, and it's in the docs site menu. The README now points to Developer Studio V1–V54.
- iPhone mode for phone control (see `docs/PHONE-CONTROL.md`). The same eight phone tools now work on an iPhone or the iOS Simulator through a WebDriverAgent the person starts, so iOS developers can have the assistant test their own app. AutoMoto only connects to `127.0.0.1`, and only the port can change, through `AUTOMOTO_WDA_PORT` in the real environment. The screen comes from the accessibility tree. Taps and scrolls are touch actions, and typing supports any text but is refused in secure text fields. Apps open by bundle ID, and `phone_apps` lists the person's iPhone apps studio projects. A stale WebDriverAgent session is replaced once. The same button grant, per-action approval, untrusted fencing and audit log apply. The iPhone apps studio now offers to test after install. The panel is renamed **Phone control** and shows iPhone and Simulator setup steps. The fuzzy planner words are narrowed so "phones" in ordinary chat no longer pulls in the phone tools.
- Android phone control (see `docs/PHONE-CONTROL.md`). Developer Studio → Extensions & tools has a new **Android phone control** panel. It lists phones plugged in over adb with setup steps. You tick a box and press **Turn on phone control**, and the assistant cannot press that button. Control covers one phone and ends after 30 minutes or when you press **Stop phone control**. **Show the screen** shows a screenshot in the panel only. Eight assistant tools are added. `phone_status`, `phone_screen` (the screen as numbered text from the accessibility tree, so offline models can use it too) and `phone_apps` only read. `phone_tap` (by text, element number or position), `phone_type`, `phone_scroll`, `phone_key` and `phone_open` ask for approval each time. Screen text is fenced as untrusted, and typing into password boxes is refused. adb is never downloaded, runs with a fixed argument list and a minimal environment, and can't be redirected by a project `.env`. Each action is written to `phone-audit.jsonl`, with typed text recorded only as its length. Hosted servers have no phone routes or tools. Nothing is installed on the phone.
- Edit, test & share is now chat-first. Developer Studio → Tools → **Edit, test & share** opens the same Developer chat and its assistant, with a friendly start ("Hi! What do you want to build or fix today?") and six quick ideas: Explain my project, Fix the error, Test my app, Share to GitHub, Ask for a review and Map my project. On desktop and wide tablets, the chat sits on the left and a live panel on the right shows the file being changed, the test result or sharing. On narrow tablets, the panel slides in from the right with Close. On phones, the chat fills the screen and the panel slides up as a sheet. **Manual controls** and **All tools** are in the ••• menu, so the chat keeps the space. The assistant's file changes appear in the chat as a diff with **Apply** and **Skip**, and nothing is written until you press Apply. Its commands show the exact command with **Run once**. "Test my app", "Share to GitHub", "Ask for a review", "Save a checkpoint" and "Map my project" never go to the model. Each one shows an inline card with exactly what will run or be sent, and only your click runs, shares or asks. Results come back as small cards: a ring with "All 3 checks passed", "Shared ✓" with a link, or the `.patch` fallback with a copy button on every command. A small strip appears once you've edited, tested or saved something, in plain words ("All saved", "Tests passed", "Not shared yet"), with the numbers in its tooltips (local facts only). **Manual controls** still open the full Run my app, Checkpoints, Share and Ask for a review panels, and the old cards open the right panel. Approvals, keychain sign-in, the secret scan, no force-push and no merge are unchanged. No new model calls, and only the file a change needs is read. The desktop main screens are unchanged.
- Project map, roadmap V37–V40 "polyglot intelligence" (see `docs/PROJECT-MAP.md` and `docs/DEVELOPER-STUDIO-V37-V40.md`). Developer Studio → Tools has a new five-step card. **Map your project** builds a bounded, incremental, in-memory import graph across 20+ languages, with broken links, outside packages, cross-language links and data models (SQL, Prisma, Django, SQLAlchemy, TypeORM, Rails, Laravel, JPA). **What talks to what** matches frontend calls to API routes (FastAPI, Flask, Django, Express-style, Next.js, Spring, Go, ASP.NET, Laravel, Rails), then to handlers and models. The 46px ring card shows "N of M calls matched a route"; variable addresses are shown as *maybe* and never counted. **Rename safely** previews every change and blocks ambiguous, clashing, syntax-breaking or oversized renames. It flags API and data-model contracts and applies only after a confirm dialog, on a trusted project, with a single-use checksum-bound preview, atomic writes, rollback and undo. **Packages and bindings** lists monorepo parts, their dependencies, native bindings (PyO3, napi-rs, pybind11, cgo, JNI and others) and generated files, with build commands to copy, never run. Project code is only read and analysed statically.
- Ask for a review and Checks on GitHub or GitLab (V46–V48 plan, PR 4; see `docs/PULL-REQUESTS-AND-CI.md`). Developer Studio → Tools has a new guided card. *Write it for me* fills in a title and a description from your checkpoints, labelled and editable. *Ask for a review* opens a **draft** pull request (GitHub) or merge request (GitLab) only after a confirm dialog that shows the exact text. The click is bound with a hash to the previewed branch commit and base. AutoMoto never merges: there is no merge code at all. Read-only checks (check runs, or GitHub Actions jobs for fine-grained tokens, plus commit statuses; GitLab pipelines and jobs) appear in the same 46px health-ring card as Run my app, with Check again and the failing check's message or log tail as plain text. The card measures the same on phone, tablet and desktop. GitLab's `api` scope is requested only when you first ask for a review. All website text is cleaned, redacted and capped, and only same-host https links are shown. Any error opens per-OS steps with copy buttons: the compare link, `Start-Process`/`open`/`xdg-open`, the title and description, and `gh pr create`/`glab mr create --draft`.
- Share to GitHub or GitLab (V46–V48 plan, PR 3; see `docs/SHARE-TO-GITHUB.md`). Developer Studio → Tools has a new guided card: Connect, Pick where, Check, Share, plus Get latest. Each push or fetch uses a single-use credential helper for that one Git command. A broker on 127.0.0.1 answers once, within 60 seconds, only for the exact host and repository. Nothing is written to `.git/config` or remote addresses. Git ignores global and system settings, runs no hooks, uses no proxy, doesn't follow redirects, and only talks HTTPS to allowlisted hosts. Repositories whose settings redirect traffic or credentials (`insteadOf`, `credential.*`, `http.*`, `pushurl`, `sshCommand` and others) are refused. Sharing needs a click on a server-computed summary, bound to it with a hash. Force-push, tags and branch deletion are impossible, and default and protected branches get an amber warning with "Share as a new branch". Every outgoing commit is scanned for secrets, key and `.env` files, CI/workflow files, huge files and submodules. GitHub classic tokens are blocked for sharing (fine-grained only). Any failure saves a secret-scanned `.patch` (plus a `.bundle` for binaries) to `Documents/AutoMoto/patches/`, with plain-words steps for Windows, Mac and Linux and a copy button on every command. Remote actions go to `remote-audit.jsonl` with no secrets, and website text is shown as plain text.
- Connect GitHub or GitLab (V46–V48 plan, PR 2; see `docs/GIT-SIGN-IN.md`). Developer Studio → Tools has a new guided card: choose GitHub, gitlab.com or your own GitLab server (https only, from an allowlist you control); open the pre-filled, least-privilege token page; paste a fine-grained token. The token is checked against that host only, then kept **only in the OS keychain** (Windows Credential Manager, macOS Keychain, Secret Service) through `keyring`. Plaintext keyring backends are refused, and with no keychain the token stays in memory for the session only, after you agree. The page shows the signed-in user, the expiry, the scopes and the storage, with warnings for classic tokens, broad scopes and tokens that never expire. It also has Check again, Sign out (with links to turn the token off on the provider), Sign out everywhere, and handles expired or deleted tokens. Tokens found in `.env` (`GITHUB_TOKEN`, `GH_TOKEN`, `GITLAB_TOKEN`) can be moved into the keychain, with the `.env` line deleted after you agree. The GitHub device flow and GitLab PKCE/device grant are built in but stay off unless a public client ID is set; no client secret is ever used.
- Token safety fixes: a project's `.env` can no longer redirect the GitLab host (`GITLAB_URL` and client IDs come only from the real environment or `~/.automoto/.env`, and the host must be allowlisted). GitHub and GitLab tokens are no longer kept in or read from browser storage, and old entries are removed. Redaction now catches token patterns, partial tokens and URL-encoded or base64 forms on every log record, error and tool output. `service_api` calls to GitHub and GitLab go through an exact-host egress allowlist and use the signed-in account first. New dependency: `keyring`.
- Copy buttons across the whole app (`automoto/web/static/copy.js`): one shared, accessible button on every code block, command, log, diff and output box, and next to file paths and commands marked `data-copy`. It covers chat code blocks, Developer Studio outputs (run and test logs, diffs, conflict views, language panels), the other studios, the Tools page workspace path and the file preview. The button is always visible and stays put while a box scrolls. It's a real button with a label, works with Enter and Space, shows "Copied" and announces it through one polite live region. It's 44px on touch screens. It never appears inside `[data-sensitive]`/`[data-no-copy]` areas, form fields or editors, and it hides itself when the text looks like a token or private key. Chat code blocks keep their exact look. The desktop home and Developer Studio screens are unchanged, apart from the new icon on diff boxes in Review.
- Developer Studio V41, V44 and V45 (see `docs/DEVELOPER-STUDIO-V41-V45.md`):
  - **Real runs and test results.** Tools → Run my app (under Advanced details) finds the project's start and test commands without running anything. Run app and Run tests start the detected command after you approve the exact command line. Output streams live. Test runs show passed, failed and skipped counts and the failing test names, and the latest run also appears under Review → Tests.
  - **Live preview.** Apps run on a free 127.0.0.1 port and appear in a preview frame with Reload and Open in browser. If an app can be reached from your network, it is stopped. Every run has a Stop button and a time limit, and all runs stop when AutoMoto exits.
  - **Local Git.** Tools → Checkpoints (Git), under Advanced details, shows branches, staged and unstaged files, diffs, a commit box, recent commits and a conflict view with Keep mine, Keep theirs and Keep both. Git is pinned to the project folder, never pushes, pulls or fetches, and runs no hooks or repository-defined programs. Secret-looking files can't be staged.
  - **Beginner-friendly panels.** The Tools cards are called Run my app and Checkpoints (Git) and use guided steps in plain words: start your app, see it live, check it works; and see what changed, describe it, save a checkpoint. The test result shows a small "3/4" health ring next to the result and a Check again button, all in one card. The full panels are under Advanced details. Approvals are unchanged.
  - On phones and tablets, these open from the Tools tab. The desktop layout is unchanged.
- Developer Studio phone and tablet polish (900px and below; the desktop layout is unchanged): the toolbar no longer covers the first setup step; the editor stays visible below 720px with a Files / Code toggle; light-theme helper text meets 4.5:1 contrast; the iPhone steps no longer repeat the same paragraph, and Send to Apple looks disabled until you tick the box; the extra Stop button on the progress card is hidden (the composer Stop stays); the review footer says "Show file" when you are already in the editor; file-tree names ellipsis instead of wrapping mid-extension; the beginner status bar hides the checksum (it stays on the tooltip); Clear chat is shown; and the Files tab can keep or undo one file at a time.
- On phones and tablets (900px and below), Developer Studio uses a hybrid of a bottom tab bar (Chat, Files, Review, Tools) and pop-up sheets. Chat stays the home screen. When a run finishes, a review sheet rises with Keep / Undo (and per-file Keep / Undo); the Review tab reopens it and shows a badge while changes are waiting. Files and Tools open as sheets — on a tablet they sit beside the chat as a side panel. Sheets close with a swipe down, a tap on the backdrop, or Escape, and they respect reduced-motion settings. The desktop layout is unchanged.
- The studio chat is saved per project in this browser, so it comes back when you reopen the project after a reload.
- Developer Studio V32 (Fortran, COBOL, Ada, Pascal, Assembly: inert inspection and approved compilation), V33 (WebAssembly source and component evidence, the workbench layout) and V34 (guided "Start here" steps and starter tasks) join `main`, alongside the iPhone toolchain panel. See `docs/DEVELOPER-STUDIO-V32.md` to `V34.md`.
- The workbench uses the whole centre pane of the three-pane layout and sizes itself from that pane, not the window, so it no longer squeezes beside the sidebar and preview panel. The iPhone panel moves into the Extensions & tools drawer with the other specialist tools.
- Trusting or revoking a project now updates the "Start here" guide and the Run task button straight away. Before, they changed only after the next keystroke.
- Opening the tools drawer or jumping to a guide step no longer scrolls the whole window and hides the top bar.
- New browser test `apps/desktop/test/developer-studio-e2e.cjs` walks the studio from the rail and sidebar through read-only browsing, trust, starters, the tools drawer, Monaco and a stubbed agent task. It makes no model request.
- Developer Studio opens to a simpler, chat-first view. You see one prompt, "What do you want to build or fix?", with four starter cards that only fill the prompt in. Three setup steps (open a project, allow changes, ask) disappear once they are done. A task shows plain-language progress (Planning, Editing files, Running tests, Ready for your review) with a progress bar and Stop. When it finishes you get a checklist of what changed.
- Keep or Undo every task. Before a task starts, the studio saves a copy of the project's files (up to 3,000 files and 64 MB, skipping `.env`, `.git`, `node_modules`, other excluded folders and symlinks). Undo puts edited and deleted files back and removes new ones. Keep discards the copy. The review panel shows the diff under Changes, Files and Tests tabs. On narrow windows it becomes a bottom sheet. New local-only API: `/api/developer/studio/review/*`.
- "Open in editor" switches to a two-pane view with the file tree and editor on the left and chat on the right, plus an Allow AI to edit switch, Run app and Run tests. Run app and Run tests send a request to the assistant and still ask before running anything. "Back to chat" returns to the chat view, and the studio remembers which view you used last.
- One searchable "Tools & languages" page replaces the long column of panels. It shows a detected-stack banner and cards marked Installed or Not installed (based on the tool being on PATH). Each card opens the existing panel. "Show all panels (classic layout)" keeps the full expert layout. The separate drop zone is gone; use Attach in the prompt instead.

## 5.6.1 — Sidebar, Settings speed, offline tuning, studio queue

- The sidebar keeps New chat, search and Quick commands pinned at the top, and Settings, Help and the version pinned at the bottom. Studios, Library and chats scroll in the middle with a thin scrollbar, including short windows and the phone-width layout. A long chat list only draws the rows on screen.
- Settings opens from the last saved state. The offline model catalogue, hardware details and disk space load after the page is up, and the heavier tabs wait until you open them.
- Offline AI tunes llama.cpp for this PC: threads follow physical cores, context and batch fit the memory, memory mapping stays on, flash attention is requested where the engine supports it, the KV cache is quantised on a 16 GB machine, and a Vulkan, CUDA or Metal build is chosen when one is published and a GPU is present. The model that fits is marked Recommended for this PC. The first reply loads it and later replies reuse it. Chat tokens stream with a tokens-per-second count. Stop cancels the reply. The model unloads after it has been idle.
- Studios stay open while a task runs. A second task waits in a queue you can see, cancel and reorder, then starts when the previous one finishes. Switching studios does not cancel the running task. Drop a file on a studio to add it. Document, research, spreadsheet and visual reviews use the built-in engine when Offline is on.
- Microsoft Store package version for 5.6.1 is 5.6.199.0, above 5.6.99.0.

## 5.6.0 — Store release

- Merge the Developer Studio integration branch with the hotfixes already on `main` (iPhone toolchain, hosted admin setup, security review).
- Offline AI no longer asks you to install Ollama. Settings → Offline AI downloads a curated GGUF model and a pinned llama.cpp engine, then runs it on this computer. You can switch, test, delete and import your own `.gguf` file. Full Kimi K2 stays listed as too large for a normal PC; smaller Kimi, Qwen, Llama, Mistral, Gemma, DeepSeek and Phi models show disk and memory needs.
- Every setting, studio and tool has plain-language help, in the controls and on the in-app Help page.
- The window stays chat-first: studios and chats in the sidebar, the conversation in the column, settings in their own panel. The Windows caption bar is unchanged.
- The shared web UI is touch-friendly. Android debug APK/AAB and an iOS simulator build run in CI where the runners allow it.
- Package version for the Microsoft Store is `5.6.99.0` (the stable slot above the 5.6.0 betas). Publishing the submission, the git tag and the GitHub release stays with the owner.

## 5.6.0-beta.6 — Visual Studio v1–v5 and editable image workflow

- Add Visual Studio with editable design objects, safe local rendering, templates, drag-and-drop editing and export options.
- Add editable layer stack, group controls and a staged animated GIF timeline.
- Add review-first layout inspection, conservative repairs and a fix for reopening editable generated images.
- Add per-field repair selection, original-versus-proposed previews, server-side validation of the selected changes, and Undo.
- Preserve original source photographs, uploaded logos, exact text and existing animation settings. The editor does not automatically reconstruct individual objects from flattened images.
- Add visual design accessibility and spacing advisories. These are deterministic checks, not generative aesthetic critique.
- Include browser, renderer, security and Windows installer regressions; Microsoft Store submission remains a separate manual approval step.
- Prepare beta package version 5.6.6.0 for an existing Store listing, subject to publisher identity and version availability verification.


## 5.6.0-beta.5 — Desktop workspace and Microsoft Store update

- Windows uses AutoMoto's own caption bar (Menu, minimize, maximize, close) instead of the system title-bar buttons. Snap with Win+Z or by dragging the caption. See [docs/WINDOWS-CHROME.md](docs/WINDOWS-CHROME.md).
- Settings is split into Assistant, Offline AI, Appearance, Folders, Providers and More. Offline AI shows one status and a model list instead of a stack of equal cards.
- Redesigned native launcher and chat workspace, filterable ideas, setup status, quick commands and themes.
- Preserve unsent message drafts during navigation and contain keyboard focus in dialogs.
- Refresh engine installation status without overwriting sign-in drafts.
- Bundle the matching Python engine wheel and SHA-256 in the Store MSIX; align runtime and package versions.
- Add browser regression checks and screenshots. See [Store release notes](docs/RELEASE-5.6.0-beta.5-MSSTORE.md).
- Offline AI stays on this computer: hardware-honest model recommendations (8 GB graphics memory defaults to Qwen 3 8B), a longer context window on strong PCs, low temperature for tool calls, a short local-model task guide, and a visible warning when a weaker downloaded model is used instead of the one you picked. Thinking stays off unless `LOCAL_AI_THINK=1`.
- The chat is one assistant. You write the request; it chooses the files, tools and steps, finishes the task, and shows plain-language progress instead of a tool menu.
- The home screen loads again. A broken template in the Offline AI settings panel had stopped the whole interface script, so the assistant heading never appeared.
- The Windows rate-limit test no longer depends on `/api/status` (that probe can outlast the limit window). The clock is frozen in the test. The premium slides CI sample is copied from the isolated pytest workspace, with a clear error if that file is missing.

## Unreleased (on `main`, after 5.6.0-beta.3) — one central assistant, memory, artifacts, your own server
**Coming in the next beta.** Not in a tagged build yet.

- **First admin on any host, with no shell and no default password.** If no admin exists, the server prints a one-time setup code in the log. Open `/setup`, enter the code, and choose the admin username and password. The code is stored only as a hash, works once, expires after 60 minutes, and a restart replaces it. `AUTOMOTO_SETUP_CODE` can set it. `AUTOMOTO_ADMIN_USER` / `AUTOMOTO_ADMIN_PASSWORD` still work, but that password is temporary and is not written over an admin that already exists. `AUTOMOTO_ADMIN_RESET=1` prints a one-time code to reset an admin password. A temporary password (env, an admin, or `admin reset-password`) must be changed before any other API will answer.

- **Offline AI fixed: local models now load and work.** Four bugs made Ollama models fail or misbehave:
  (1) AutoMoto always asked Ollama for `qwen2.5:3b` (or the last picked model) even when only another model was
  downloaded, so Offline mode failed with "model not found" — it now uses the best downloaded model instead
  (`OLLAMA_MODEL` in `.env` still locks it); (2) that one "not found" hid the local model for an **hour**, so
  downloading it didn't help — local models are now retried after 30 s and a finished download clears it at once;
  (3) Ollama's default context (2–4k tokens on most PCs) silently cut off the agent's ~4k-token instructions and
  tool list — Ollama is now called through its native `/api/chat` with `num_ctx` 8192 (`LOCAL_AI_CONTEXT`);
  (4) models without tool calling (Gemma 3) wasted a failing request on every step — Ollama's `/api/show`
  capabilities now decide. Thinking models no longer think for minutes before each step on a CPU
  (`LOCAL_AI_THINK=1` to allow it), an installed Ollama that isn't running is started once automatically, and the
  **Test** button loads the model exactly as a chat will (and reports the time).
- **Newest free local models in Settings → Offline AI:** Qwen 3.5 (0.8B–27B, tools and images), Google Gemma 4
  (E2B, E4B, 12B), OpenAI gpt-oss 20B, DeepSeek R1 8B and Mistral 7B join Qwen 2.5/3, Llama 3.x and Gemma 3.
  Recommendations by hardware now prefer Qwen 3.5 from 16 GB of memory or a 6 GB graphics card up.

- **New licence: AGPL-3.0-only, with a paid commercial licence.** Copyright (C) 2025-2026 Yasin Mohammed Miah
  (see `NOTICE`). Free for personal, educational and open-source use under the AGPL; closed-source or commercial use
  without the AGPL obligations needs a [commercial licence](COMMERCIAL-LICENSE.md). Versions up to and including
  5.6.0-beta.3 were MIT and stay MIT for those copies. The web interface now has a **Source code** link (AGPL
  section 13; `AUTOMOTO_SOURCE_URL` for changed copies), the installers show the new licence, and contributions need a
  sign-off that allows commercial licensing (CONTRIBUTING.md).
- **Microsoft Store edition (MSIX), prepared.** The Windows app workflow now also builds
  `AutoMoto-AI-<version>-Windows-x64.msixupload` (unsigned: the Store signs it), validates it with `makeappx` and
  test-installs and launches a self-signed copy. Manifest and tiles come from `automoto/brand.py`
  (`packaging/msstore/msix.py`, `packaging/branding/generate.py`); the Store identity comes from the `MSSTORE_*`
  repository variables. MSIX version mapping keeps the beta numbering: `5.6.0-beta.3 → 5.6.3.0`. When it runs from
  the Store package the app's own updater is off (the Store updates it). Optional draft upload to Partner Center
  (manual run, needs the Store secrets). Listing kit in `packaging/msstore/`.
- **Privacy policy** moved to its own page, [docs/PRIVACY.md](docs/PRIVACY.md) (the Store needs its URL), with a
  *Report a problem* link in the web interface and a *Report content* issue form for AI output.
  `AUTOMOTO_NO_UPDATE_CHECK=1` turns off the GitHub app's update check. The SignPath code-signing steps were removed:
  SignPath Foundation doesn't accept projects with a commercial licence option.
- **Branded Windows installers and app icon.** New logo and multi-size icon; NSIS installer with header, sidebar,
  welcome/finish text, licence page, Start-menu folder, a getting-started link, uninstaller icon and full
  Add/Remove Programs details (publisher, homepage, support link); MSI banner, dialog image and licence. All of it is
  generated from `automoto/brand.py` by `packaging/branding/generate.py` (previews in `packaging/branding/previews/`).
- **Tidier release downloads.** New releases use `AutoMoto-AI-Setup-<version>-Windows-x64.exe`,
  `AutoMoto-AI-<version>-Windows-x64.msi` and `AutoMoto-AI-<version>-VSCode.vsix` (pip files keep their names), and the
  notes open with a "Which file do I need?" table (`scripts/ci/release_notes.py`). Older releases keep their names.
- **Engineering Studio overlay reviewed and folded in** (no separate studio mode or endpoints). Kept, rewritten into
  the planner/tool/policy architecture: a per-user research library (`library_add`, `library_search`: SQLite FTS5
  in `memory/library.sqlite3`, docs crawl that respects `robots.txt` and stays on one site, `.srt/.vtt` transcripts,
  versions kept side by side), public developer discovery (`discover`: GitHub, Stack Overflow, Hacker News, Bluesky),
  RSS/Atom (`read_feed`, defusedxml), static project inspection (`project_inspect`, never runs code) and a single
  local dev-page inspector (`page_inspect`: risky, loopback origins in `AUTOMOTO_BROWSER_ORIGINS` only, off in
  hosted mode, Playwright optional). All web results are fenced as untrusted and taint the run; Offline mode
  removes `discover`/`read_feed`. Rejected: the separate studio API/UI (its apply endpoint bypassed approvals),
  the long-lived clicking browser pool with an env-chosen executable, the installer that patched the repo, and
  duplicate engines.
- **Planner:** new *Research library* and *Your own server* capabilities; plain-language step labels for the new
  tools; the prompt tells the AI where to save files.
- **Workspace layout:** `uploads/ artifacts/ projects/ memory/ skills/ logs/ scratch/` with a README. New files
  in `artifacts/` need no approval (overwrites and edits still ask). Each run emits an `artifacts` event and the
  chat shows **Files made** links; `logs/<YYYY-MM>.md` gets one line per task.
- **Automatic memory:** facts and preferences are learnt from your own messages (no AI call; secrets, card and
  phone numbers and e-mail addresses are skipped), deduplicated, keyed facts replaced (new name, new city), mirrored
  to `memory/MEMORY.md`. Memory page: edit buttons, an *auto* tag and a *Learn from my messages* switch
  (`auto_memory` setting). New `PUT /api/memory/{id}` (also in hosted mode, per user).
- **Server helper:** `server_setup` tool + `server-setup` skill: read-only readiness check, plans and generated
  files for local, Cloudflare Tunnel, Docker, Oracle Always Free and Render (demo) in `artifacts/server-setup/`.
  It never runs commands itself. Guide: [docs/SERVER-SETUP.md](docs/SERVER-SETUP.md).
- **Name in one place:** `automoto/brand.py` (`AUTOMOTO_BRAND_NAME`, `AUTOMOTO_BRAND_SHORT`) feeds the page
  title, header, login page, CLI banner and UI text. Package, CLI, repo and installer IDs are unchanged.

## Earlier on `main` — Offline AI
**Run a free AI model on your own computer: no key, no internet.** Not in a tagged build yet.

- **Ollama provider** (`ollama`) and an **OpenAI-compatible local server** provider (`local`: llama.cpp
  `llama-server`, LM Studio, Jan, vLLM…). Off until you turn them on (pick a model, `OLLAMA_MODEL`, or
  `LOCAL_LLM_URL`). Local servers must be on this computer or your home network. Local models get a longer
  timeout (`LOCAL_AI_TIMEOUT`, default 600 s) and Qwen 3 `<think>` blocks are removed from answers.
- **Model picker that knows your computer.** Settings → *Offline AI* checks memory and graphics card and
  recommends small models that can use tools (`qwen2.5:0.5b` … `qwen3:14b`, `llama3.2:3b`, `llama3.1:8b`),
  with a one-click **Download** (Ollama pull with progress) and **Use this**.
- **Offline mode** (Settings switch, `automoto local offline` or `AUTOMOTO_OFFLINE=1`): only local AI is used,
  and web search, web pages, downloads, online services and connectors are switched off. The AI is told it is
  offline. Approvals, the sandbox and the network guard are unchanged.
- **CLI:** `automoto local [status|pull MODEL|use MODEL|offline|online|off]`.
- **Docs:** [docs/OFFLINE.md](docs/OFFLINE.md), linked from Start here and the install guide.

## 5.6.0-beta.3 "Agent" — Beta — 30 October 2026
**One smart assistant instead of an ocean of tools.** Still a pre-release (`v5.6.0-beta.3`, Python `5.6.0b3`);
5.5.0 stays the latest stable release. The Windows app offers this update to beta 1 and beta 2 automatically.

### New — the task planner picks the tools for you
- **Automatic routing.** A built-in planner (`automoto/planner.py`, no extra AI call) reads your request and any
  attached or mentioned files (`.pptx/.docx/.xlsx/.pdf/.csv/.json/.zip/.php/.py/images/audio/video…`), recognises
  the kind of task (document, spreadsheet, slides, PDF, data, archive, WordPress, code, web research, images, media,
  terminal, apps, connectors, routines, memory) and offers the AI only the tools that task needs, plus the
  matching skill's instructions in the prompt. Typos are understood (*"presntation"*, *"spredsheet"*).
- **Small prompts.** Before: all 48 tools (about 24 KB of tool descriptions) on every request. Now: 10-22 tools per
  task (median 13, about 4-10 KB). This helps every model and is designed for small local models next.
- **`more_tools`.** If a task turns out to need something else (e.g. "read my notes, then make a spreadsheet"),
  the AI asks for it mid-run and gets those tools. Works with native tool calling and the JSON-in-text mode.
- **Leaner tool set (48 → 41 offered).** `read_file` now reads anything: text and code, Document/spreadsheet/slides/PDF
  (`first`/`last` pages), JSON/YAML/XML (`select=`), archives (listing), images (size/EXIF), Parquet/SQLite
  (profile) and the end of a log (`tail=`). Also merged: `text_search` → `search_files` (inside one big file),
  `archive_inspect` → `archive_list check=true`, `office_render` → `office_review ai=false`, `sqlite_query` →
  `data_query sql=`. The old names still run if an older skill or model calls them; they are just not offered.
- **New `routine` tool.** *"Every morning at 8 give me the top 3 tech headlines"* sets up a routine from the
  chat (it asks first). Not available on hosted servers.
- `AUTOMOTO_PLANNER=off` offers every tool again (the old behaviour), for debugging.

### Changed — a clean chat
- **Idea cards instead of a tool list.** New chats show eight ideas (Summarise my file, Make a report, Analyse
  my spreadsheet or CSV, Fix my code, Research a topic, Make slides, Unzip & edit a WordPress plugin, Remember
  something). Attach a file and you get ideas for that file, e.g. *Summarise my slides*, *Speaker notes*,
  *Improve my deck* for a `.pptx`. New API: `POST /api/ideas`.
- **Plain-language steps.** Step cards and the status line say *Reading your slides*, *Building your spreadsheet*,
  *Writing your document*; the tool name and arguments are one click away. Approval cards say what will
  happen (*Allow: Writing your document?*) with the arguments under **Details**. A short note shows what the
  assistant is working with.
- **Tools and Skills moved to Settings → Advanced** (and Account → Advanced on hosted servers). The sidebar is
  now Tasks · Memory · Routines · Files · Settings.
- The attachment note sent to the AI no longer shows in your message bubble; the files appear as chips.
- **VS Code panel:** idea buttons on an empty chat, plain-language step lines and approval prompts, a plan line.
- **Windows app:** gets all of the above (it shows the same app).

### Fixed (found by the new scenario harness)
- Reading Office/PDF/data files through the merged reader failed with "takes 1 positional argument".
- `data_query` can sort by the column you aggregated (`sort=['-Units']` after `aggregate={'Units':'sum'}`).
- `run_app` reports a non-zero exit as a failure (the AI used to think a failed ImageMagick/ffmpeg run worked)
  and creates the output file's folder.
- Connector (MCP) tools were never matched by the planner's connector group; tools of a connector named in the
  request (*"in Linear"*) are now offered.
- "table of contents" no longer makes a report look like a data task; `rm`, `sudo`, `ls` etc. are terminal.

### Tests and evaluation
- **`python -m evals`**: 86 realistic scenarios (office, files, archives, data, coding, web, writing, images,
  media, terminal, WordPress, connectors, routines, memory, safety) run through the real agent loop with real
  sample files and a scripted model that can only call tools it was offered. Checks: task recognised, files
  created and valid, content correct, risky steps asked, unsafe ones refused (`rm -rf /`, `169.254.169.254`,
  `localhost`), plain-language labels. Result: **86/86** on the build machine (CI skips the few that need LibreOffice, PHP or ImageMagick), 85/86 routed right on the first try. Runs in CI as
  `tests/test_scenarios.py`. `python -m evals --real` runs the same requests against real keys.
- New `tests/test_planner.py`. 505 tests in total.
- Plain-language catalogue for users: [docs/CAPABILITIES.md](docs/CAPABILITIES.md).

## 5.6.0-beta.2 "Agent" — Beta — 30 October 2026
**Fixes for the first beta testers: AI errors and broken tool calls.** Still a pre-release (`v5.6.0-beta.2`, Python
`5.6.0b2`); 5.5.0 stays the latest stable release. The Windows app offers this update to beta 1 automatically.

### Fixed — "nim: NotFoundError: Error code: 404" / "All AI providers failed"
- **Cause:** a NIM key may only call some of NVIDIA's models. When the default model
  (`meta/llama-3.2-11b-vision-instruct`, agent `nvidia/nemotron-3.5-super-vl-120b-a12b`) returned 404 for a key,
  AutoMoto gave up on NIM, and with no other key every request failed.
- **Per-provider model fallback.** Each provider now has ordered backup models per role (chat, deep reasoning,
  vision, review, agent). A 404/410 or "model/function not found" tries the next model of the same provider
  before the next provider, and that model is skipped for 1 hour. Your own `NIM_MODEL` / `NIM_AGENT_MODEL` /
  `NIM_VISION_MODEL` / `NIM_REVIEW_MODEL` (and the Gemini, Groq, OpenRouter equivalents) are still tried first.
  NIM backups come from NVIDIA's public model list (e.g. `openai/gpt-oss-20b`, `deepseek-ai/deepseek-v4.1-flash`,
  `mistralai/mistral-large-2-instruct`, `nvidia/nemotron-3-super-120b-a12b`, vision `meta/llama-3.2-90b-vision-instruct`,
  `microsoft/phi-3-vision-128k-instruct`); Gemini backs up to `gemini-3.8-flash`, `gemini-3.6-flash`,
  `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`.
- **Retries with backoff for busy providers.** 503/502/500/504/429 and timeouts are retried on the same model
  twice (exponential backoff with jitter, honouring `Retry-After`; at most 20 s of waiting per request), then the
  provider's next model (e.g. another Gemini model on a persistent 503), then the next provider. A 429 goes to the
  next provider. Tune with `AUTOMOTO_RETRIES` and `AUTOMOTO_RETRY_BUDGET_S`.
- **Clear errors** in the chat, agent and CLI: which model failed and what to do. *403 = key rejected or expired,
  get a new key at build.nvidia.com*; *404 = model not available to this key, tried X, Y, Z*; *503 = provider busy,
  retried 2 times*; plus a tip to add a free Gemini or Groq key as a backup.
- **`automoto doctor`** and **Settings → Test keys**: a 1-token request to every model AutoMoto may use with your
  keys, a table of which answer, and the exact `NIM_MODEL=…` lines to set. Local mode only.

### Fixed — the agent stopped with a half-written tool call as its answer
- Seen as: *"…Let me try again to read the file…office_readpathuploads/Viva.pptx"*. Two causes: (1) Gemini 3 needs
  its "thought signature" sent back with each tool call, otherwise the next request is rejected and the run fell
  back to text mode; (2) the loop treated any reply without a proper tool call as the final answer.
- Gemini thought signatures are now kept and sent back (a documented placeholder is used for calls made by
  another provider after a failover). Other providers never get the extra field.
- **Lenient tool-call parsing** when unambiguous: `tool(path="x")`, `tool({...})`, `<invoke name="tool">…`,
  `<function=tool>{…}</function>`, `<tool><path>x</path></tool>`, JSON with `parameters`/`args`/`function`, and
  glued text like `office_readpathuploads/x.pptx`. A call missing a required argument is never guessed.
- **Corrective nudges:** a broken call, or a promise like *"Let me try again"* without a call, gets "Your tool call
  was NOT executed…" with the correct format for that tool, up to 3 times. A raw call is never shown as the
  answer; if the model keeps failing, you get a plain message instead.
- **Argument repair** before the safety check: `file`/`file_path`/`filename` → `path`, number strings, and path slips
  (`/uploads/x`, `uploads\x` on Linux, a bare file name that is in `uploads/`), never widening access.
- **Better tool errors for the model:** what was missing, what it sent, and a correct example call
  (`{"name": "office_read", "arguments": {"path": "uploads/file.pptx"}}`); unknown tools get "Did you mean…".

### Also in this beta
- The hosted sign-in page no longer shows the "Invite code" field when it should be hidden (a CSS rule overrode `hidden`).
- Docs: troubleshooting rows for 403 / 404 / 503 in [START.md](docs/START.md#g-help-its-not-working) and
  [INSTALL.md § 11](docs/INSTALL.md#11-troubleshooting).

## 5.6.0-beta.1 "Agent" — Beta — 30 October 2026
**One account everywhere, and the Windows app. This whole release is a beta** (GitHub pre-release
`v5.6.0-beta.1`; 5.5.0 stays the latest stable release).

Version numbers: the app and the release are `5.6.0-beta.1`; the Python package is `5.6.0b1` (PEP 440); the VS Code
extension is `5.6.0` packaged as a **pre-release** (`automoto-ai-5.6.0-beta.1.vsix`, VS Code's pre-release rules don't
allow `-beta` in the version); the MSI's product version is `5.6.0` because Windows Installer needs plain numbers.
Beta tags build everything but publish nothing to the VS Code Marketplace, Open VSX or PyPI.

### New — one account on every device
- **Device sign-in for apps:** `POST /api/auth/device/login` gives an app a revocable device token (`amd_…`, stored
  only as a SHA-256 hash, expires after `AUTOMOTO_DEVICE_DAYS` (90) days without use, max 20 per user). Tokens
  work only over HTTPS or on the same machine. `POST /api/auth/device/launch` turns the token into a one-time
  60-second code that opens the server's GUI signed in, as a session tied to that device.
- **Account → My devices** lists every app and browser signed in, with *Sign out*; **Admin → Signed-in apps**
  lets the admin sign any app out. Changing a password, suspending or deleting a user signs out every device.
- CORS only for the app's own origins (`tauri://localhost`, `http(s)://tauri.localhost`, `AUTOMOTO_APP_ORIGINS`),
  without credentials; app sign-in shares the web sign-in's rate limits.
- Chats, files, memory, usage time and bonus time were already stored per user on the server; now every client
  signs in to the same account (tested: two devices see the same chat and the same files).

### New — Windows app (`apps/desktop`, Tauri 2) — Beta
- Labelled **Beta** in the window title, the sign-in screen, About, and the installer names
  (`AutoMoto-AI_5.6.0-beta.1_x64-setup.exe`, `AutoMoto-AI_5.6.0-beta.1_x64_en-US.msi`).
- `.exe` (NSIS, per-user, no admin) and `.msi` installers on GitHub Releases, free.
- Opens on a **sign-in screen**: server address (default baked in with the repo variable `AUTOMOTO_DEFAULT_SERVER`,
  editable), username, password, device name; the device token is kept in Windows Credential Manager.
- **Local mode:** starts the AutoMoto engine installed on the PC and stops it on close; *Install the local engine*
  runs the bundled official `install.ps1`. Python isn't bundled (size and antivirus false positives).
- **Auto-update** on a **beta channel** (`packaging/updater/beta.json`, a signed manifest pointing at the beta
  release's files); unsigned updates are refused. Local mode installs the matching beta engine (`-Version 5.6.0b1`;
  `install.ps1`/`install.sh` know the beta tag and pin its wheel's SHA-256; their default stays 5.5.0).
- Security: 7 app commands only, for the bundled page only; strict CSP; no remote code; other sites open in the
  browser; HTTPS required for non-local servers; no secrets in the installer.
- CI (`.github/workflows/desktop.yml`, windows-latest): version check, Rust tests + clippy, build, silent
  install/launch/Local-mode health/close/uninstall smoke test for both installers, screenshots; on a tag, the
  installers and `latest.json` are attached to the release.
- `packaging/winget/` manifests (prepared, not submitted) and **docs/WINDOWS-DISTRIBUTION.md** (SmartScreen, free
  Microsoft Store registration, SignPath Foundation, winget), with sources.
- Docs: INSTALL.md *Windows app*, GUI guide § 0 with screenshots, HOSTING.md *Apps and devices*.

### Fixes
- A local one-time link opened from another site or the app (`&app=1`) answers with a short page instead of a
  redirect, so the browser keeps the SameSite=Strict sign-in cookie.

### Also in 5.6.0-beta.1 — install and deploy on every OS

#### New
- **docs/GUI-GUIDE.md:** beginner step-by-step guide to the web GUI and the VS Code panel (install, free key,
  every page, approval cards, files/CSV/archives, office docs, skills, connectors, routines, memory, settings,
  hosted mode and the Admin panel, phones, troubleshooting) with 36 real screenshots. Published with copy buttons
  on every command at https://ymmiah.github.io/AutoMotoAI/ (MkDocs Material, `.github/workflows/pages.yml`).
- **Help / Guide** link in the GUI sidebar and the command palette (opens the guide in a new tab).
- **Fix:** the agent no longer adds a stray "Done." turn when a final answer has a line ending in a colon
  followed by a list.
- **docs/INSTALL.md:** beginner step-by-step for Windows 10/11, macOS (Intel and Apple Silicon), Linux
  (Ubuntu/Debian, Fedora, Arch, openSUSE), Docker / Compose, hosted deploys (own PC + Cloudflare Tunnel, Oracle
  Cloud Always Free + Caddy, Render demo, phones on home Wi-Fi), VS Code (incl. remote), ChromeOS, Raspberry Pi,
  phones, BSD; free AI keys; updating, uninstalling, troubleshooting; and what was tested where. README has a
  *Quick install* table per OS.
- **Installers:** `scripts/install.sh` (Linux, macOS, ChromeOS, Pi) and `scripts/install.ps1` (Windows, no admin).
  They download the release wheel and refuse it unless its SHA-256 matches the pinned checksum (or install from
  source / a git ref), use a private virtualenv, add the `automoto` command, create `~/.automoto/.env` (mode 600),
  can install LibreOffice / poppler / 7-Zip / PHP after asking (`--system-deps` / `-SystemDeps`), can start
  AutoMoto at login (systemd user service, launchd agent, Task Scheduler without a window), and uninstall.
- **compose.yaml:** hosted mode on any OS, or full single-user mode on Linux (host network); data in a named volume.
  The Docker image now follows `AUTOMOTO_MODE` / `AUTOMOTO_HOST`.
- AutoMoto reads `~/.automoto/.env` (or `$AUTOMOTO_DATA_DIR/.env`) and a `.env` in the current folder, so pip /
  pipx installs need no repo folder; `automoto status` shows which files were read.
- `automoto open --print` prints the one-time link (SSH, Docker, services); a missing browser no longer fails silently.
- Clear "port already in use" message instead of a uvicorn traceback.
- 7-Zip is found in `C:\Program Files\7-Zip` on Windows even when it isn't on PATH.

#### Fixed
- A wrong ZipCrypto password that slips past the format's 1-byte check now says "wrong password" instead of
  "damaged data" (this also made a CI test flaky about 1 run in 256).

#### Tests / CI
- `tests/test_install.py` (.env discovery order, port message, `open --print`, 7-Zip path, installer checksum pin).
- New CI **install** job on ubuntu, macos and windows runners: lints both installers (shellcheck, PowerShell parser,
  PSScriptAnalyzer), installs the release wheel and the source, starts the server, signs in with the one-time link,
  checks the port message, tries start-at-login, uninstalls. The **docker** job also tests single-user host-network
  mode and Compose up/down/up with the data volume.

## Version 5.5.0 "Agent" - 28/10/2026
**Let other people use AutoMoto: an opt-in hosted multi-user mode with a 1-hour daily limit you control, plus a release you can download.**

### New
- **Hosted multi-user mode** (`AUTOMOTO_MODE=multiuser`, `serve --hosted`). Single-user local mode stays the
  default and is unchanged.
  - **Accounts:** sign up / sign in with scrypt-hashed passwords. Sign-up is invite-only by default; the admin
    can switch to open or closed. Invite links (`/?invite=am-…`) with a use count and expiry.
  - **Sessions:** HttpOnly, SameSite=Strict (Secure on HTTPS) cookies stored as hashes, per-session CSRF
    token plus Origin check, rate limits on sign-in/sign-up, 15-minute lockout after 5 wrong passwords.
  - **Usage quota:** 60 minutes of active usage per day by default (`AUTOMOTO_DEFAULT_QUOTA_MINUTES`). Active
    usage = model-call time + tool time (approval waits excluded). Daily reset at a configurable UTC hour, or
    weekly. Optional request and estimated-token caps. Checked on the server before every model call; a run
    that hits the limit stops with a friendly "limit reached, resets at …" card, and the sidebar shows a meter.
  - **Admin (owner) control:** `automoto admin create` or `AUTOMOTO_ADMIN_USER`/`_PASSWORD`. Admin page and CLI
    to list users and usage, set a personal limit or unlimited, give bonus minutes (expire at the next reset),
    reset usage, suspend/unsuspend, delete (with their files), change defaults, toggle sign-up, create
    invites, read the usage and audit logs. Role checks on the server, self-protection, audit log.
  - **Hosted safety:** per-user workspace, memory, skills, conversations and tasks; tools limited to web,
    memory, skills, Office, archive, WordPress and data; no shell, apps, desktop, folders, MCP or connector
    secrets; approvals forced to ask; 20 MB uploads, 200 MB storage and 2 concurrent runs per user; a route
    allow-list closes every endpoint not reviewed for hosted use.
  - **Account page:** remaining time, limits and password change.
- **Docker image** (`Dockerfile`, non-root, `/data` volume, poppler/PHP/7-Zip, optional LibreOffice) and a
  Render blueprint. **docs/HOSTING.md** compares free hosts honestly (which keep data, which aren't free).
  Public host names from Render / Koyeb / Hugging Face are allowed automatically.
- **Publishing:** GitHub Release with the `.vsix`, wheel and sdist. A `Publish` workflow on version tags pushes
  to the VS Code Marketplace / Open VSX when `VSCE_PAT` / `OVSX_PAT` exist (skips otherwise) and to PyPI by
  trusted publishing when `PYPI_PUBLISH=true`. **docs/PUBLISHING.md** has the exact steps.
- **Packaging:** SPDX license, project URLs and classifiers in `pyproject.toml`; the extension has gallery
  banner, pricing and issue links for the stores.
- `POST /api/files/delete` (both modes).

### Tests
- `tests/test_multiuser.py` (23 tests): hashing, sign-up modes and invites, cookie flags, lockout and rate
  limits, CSRF/Origin, the route allow-list across every route, master tokens disabled, local mode has no
  accounts API, admin role checks and actions, quota maths (bonus expiry, reset hour, weekly, caps), agent and
  chat stopping on quota, per-user task limit, isolation of files/chats/memory/tasks, hosted tool set,
  upload/storage limits, env bootstrap, CLI admin, platform host names.
- CI: new `docker` job builds the image and smoke-tests hosted mode.

### Live-tested
- Multi-user server on the box with an admin and two users: one user ran NIM agent tasks until her
  1-minute limit stopped her (limit card and meter); the admin gave the other user 30 bonus minutes from the
  Admin page; the user saw the new allowance.

## Version 5.4.0 "Agent" - 28/10/2026
**ZIP and other archives, WordPress plugins and themes, and CSV and other data files: extract, work on them and repack.**

### New
- **Archive tools** (group `archive`): `archive_list`, `archive_inspect`, `archive_read`, `archive_extract`,
  `archive_create`, `archive_repack` and `download_file`.
  - zip, tar, tar.gz/tgz, tar.bz2, tar.xz and single-file .gz can be listed, extracted and created.
  - 7z and rar are extract-only, through py7zr, unar or the 7z CLI when installed (status shown in
    `archive_inspect`).
  - Repacks are deterministic. You choose the top-level folder, and `.git`, `node_modules`, `.DS_Store`,
    `__MACOSX` and `.env` are excluded by default.
  - `download_file` fetches through the SSRF guard (100 MB cap), and downloaded archives are checked on arrival.
- **WordPress tools** (group `wordpress`): `wp_validate`, `wp_security_review`, `wp_bump_version`,
  `wp_add_guard` and `wp_package`.
  - **Plugin checks:** slug folder, `Plugin Name` header, `readme.txt` headers and Stable tag, no dev files.
  - **Theme checks:** `style.css` header, `index.php` or block templates, `theme.json`, screenshot, Text Domain.
  - **Lint and review:** `php -l` on every PHP file, a heuristic security checklist, and phpcs/WPCS when
    installed.
  - **Version bump:** updates the header, `@version` tags, VERSION constants, the Stable tag and the changelog.
  - **Guard and package:** inserts an ABSPATH guard (CRLF kept) and builds an installable zip with the slug as
    its top-level folder.
- **Data tools** (group `data`): `data_inspect`, `data_query`, `data_convert`, `data_read`, `sqlite_query`,
  `text_search`, `text_tail`, `pdf_text` and `image_info`.
  - **CSV/TSV:** encoding sniffing (including a cp1252 heuristic), plus delimiter, header and decimal-comma
    detection.
  - **Querying:** dd/mm and ISO dates, and filter/sort/group/aggregate with pandas.
  - **Derived columns:** a safe expression language, e.g. `[Units] * [Price]` and `yearmonth(Date)`.
  - **Other formats:** spreadsheets, JSON/JSONL, YAML, TOML, XML, Parquet and read-only SQLite.
  - **Text and media:** Markdown outline, log tail/grep/summary, image metadata and PDF text.
  - **Outputs:** CSV, TSV, xlsx, JSON, JSONL, Parquet and Markdown.
- **Three skills:** `zip-archives`, `wordpress-plugins-themes` and `data-files`, for 42 skills in total.
- **Web app:**
  - **Uploads:** the Files page and 📎 accept zip/tar/7z/csv/tsv/json/yaml/xml/parquet/sqlite/log/md files up to
    50 MB. Archives are inspected on upload and unsafe ones are refused.
  - **Viewers:** an archive tree, a CSV/spreadsheet table preview with row counts, a JSON/YAML outline and a text view.
  - **Actions:** Extract, "Clean zip" (deterministic repack) and Zip-folder buttons.
  - **API:** `GET /api/files/inspect` and `POST /api/files/archive`.
- **VS Code:** **AutoMoto: Repack folder as ZIP** and **AutoMoto: Validate WordPress plugin/theme** (command
  palette and Explorer context menu).
- **Dependencies:** PyYAML and tomli (Python < 3.11) are required. The optional `data` extra adds pyarrow, py7zr and
  tomli-w.

### Security
- **Archive safety:**
  - Zip-slip, absolute, drive-letter, `..` and NUL names are refused.
  - Symlink, hardlink and device members are skipped.
  - Bomb limits (bytes, files, ratio, nesting) are counted while streaming.
  - Extraction goes into a temp folder and is moved into place only on success.
  - Zip passwords are used only when you give one and are masked in events.
- `download_file` taints the run, so later risky calls ask again. Archive and data tool output is fenced as
  untrusted.
- **Data safety:**
  - YAML uses `safe_load` and XML uses defusedxml (no DTDs).
  - SQLite is read-only and immutable, with an authorizer and a time limit.
  - Pillow's pixel limit applies.
  - xlsx output writes `=`/`+`/`-`/`@` cells as text (no formula injection).
- **New:** every HTTP request now has a total deadline. A live run found a download that stalled for minutes, so `download_file`
  now also retries a throttled connection (under 32 KB/s after 15 s) up to 3 times.

### Tests
- New tests:
  - 31 archive tests (malicious zips and tars: traversal, absolute, symlink, hardlink, bombs, a lying gzip size,
    nested bombs, encrypted, cp437 names, 7z, the files API, a download deadline and a retry for throttled downloads)
  - 13 WordPress tests (including CRLF files)
  - 13 data tests (including Parquet, decimal commas and derived columns)
- **Total:** 296 tests.
- **CI:** the `office` job also installs PHP and 7-Zip, adds pyarrow and py7zr, and runs these suites with no
  skips.
- **Live (NVIDIA NIM, Nemotron 3.5 Super VL):** the agent ran three tasks, with samples in
  `automoto-archive-samples/`.
  - **Download:** it downloaded the real hello-dolly 1.7.2 zip and inspected it.
  - **Edit and repack:** it bumped hello-dolly to 1.8.0, added the ABSPATH guard, escaped the lyric output and
    repacked it as an installable zip.
  - **CSV analysis:** it analysed a cp1252, `;`-delimited, decimal-comma CSV (revenue by region and month, top
    products, missing units) into xlsx/csv/json. The figures matched an independent pandas check.
- **Live validation:** the real Twenty Twenty-Four 1.6 theme passed validation.
- **Bugs found and fixed in those runs:** `@version` docblock tags were not bumped, aggregate sums showed float
  noise, and a stalled download could hang the agent.

### Limitations
- rar is not tested and cannot be created. Creating 7z is not supported. AES-encrypted zips need py7zr or 7z.
- phpcs/WPCS and the official Plugin Check are optional and were not installed here (the result reports this).
  The security checklist is heuristic.
- A zip password is visible to the model in its own tool call (it is masked in the event log).
- Uploads are capped at 50 MB. Large data files are capped by size and rows (configurable).

## Version 5.3.0 "Agent" - 28/10/2026
**A free Office suite: documents, spreadsheets, slides and PDF, up to publication standard.**

### New
- **Office tools** (group `office`): `office_create_docx`, `office_create_xlsx`, `office_create_pptx`,
  `office_read`, `office_edit`, `office_convert`, `office_recalc`, `office_render`, `office_check` and
  `office_review`. They are built on python-docx, openpyxl, python-pptx and pypdf, with LibreOffice headless
  for PDF export, legacy `.doc/.xls/.ppt/.rtf` and OpenDocument, and formula recalculation, and poppler for
  page renders. No office suite is needed.
- **Document:** A4/Letter, title page, a contents page with real page numbers (two passes through LibreOffice,
  headings matched as whole lines), Heading 1-3, lists, tables with numbered captions and repeating header rows,
  images with alt text and "Figure n" captions, header, "Page X of Y" footer, comments, and Harvard references
  (Cite Them Right style, sorted, hanging indent). Also a Markdown → docx/pdf fallback when pandoc is missing.
- **Spreadsheet:** formulas, number formats, conditional formatting, validation lists, charts with explicit colours
  (so LibreOffice draws them filled), frozen header, autofilter, named ranges and landscape fit-to-width printing.
  `office_recalc` recalculates every formula and lists values and errors.
- **Slides:** 16:9 with the template's placeholders widened correctly, one theme, ten layouts (title,
  section, bullets, two-content, comparison, image, table, chart, statement, quote), slide numbers, footer and
  speaker notes. Empty placeholders are removed.
- **Lint (`office_check`):** heading hierarchy and duplicates, alt text, TOC placeholders, broken
  cross-references, document title, formula errors and missing sheets, approximate slide text overflow, small
  fonts, off-slide shapes, missing notes, and PDF fonts embedded / tagged / title / bookmarks.
- **Vision review (`office_review`):** renders up to 6 pages into one contact sheet (works with one-image
  models) and asks a vision model for a layout critique. On NIM it uses Nemotron VL first ("careful" mode),
  with Llama 3.2 Vision as the fallback. The review is advisory.
- **Six skills:** `word-documents`, `excel-spreadsheets`, `powerpoint-decks`, `publication-ready-pdf`,
  `google-docs-sheets-slides` and `microsoft-365-office` (39 skills in total).
- **Cloud office services:** `google-docs`, `google-sheets`, `google-slides` and `msgraph` in `service_api`
  (BYOK OAuth tokens). Graph is limited to files.
- **Web app:** a Files page (upload, page thumbnails, download, "Ask agent"), and the 📎 button now attaches
  Office/PDF files (they are uploaded to `uploads/` and passed to the agent as paths).
  API: `GET /api/files`, `POST /api/files/upload`, `GET /api/files/download`, `GET /api/files/preview`.
- **VS Code:** "AutoMoto: Create document/spreadsheet/deck from prompt…".

### Agent improvements
- When a model announces a step ("Now I'll build the document…") without calling a tool, it is asked once to
  make the call instead of ending the task. This is capped at two nudges per run.
- Agent steps get a bigger output budget (`AI_AGENT_MAX_TOKENS`, default max(AI_MAX_TOKENS, 8000)), so a whole
  document spec fits in one tool call. Empty replies from reasoning models are retried once on the same model.

### Security
- Office files are untrusted input. The guards are size, part-count, total and ratio limits (zip bombs), unsafe
  part names, DTD/ENTITY refusal (XXE), and macro and external-link detection.
- LibreOffice runs with a throwaway profile, macro security set to very high, macro execution disabled, VBA not
  loaded or executable, links never updated, a timeout, no shell and a secret-free environment.
- Office/PDF text is fenced as untrusted. The files API is limited to the workspace, with hidden/secret names
  refused, nosniff attachment downloads and raster-only previews.
- Microsoft Graph mail, chats, calendars, contacts and directory calls are blocked, as are sharing, invite and
  grant endpoints on every service.

### Tests
- 34 office tests (builders, readers, zip bomb/XXE/traversal/macros/links, LibreOffice conversion, TOC page
  numbers, recalc, renders, lint, policy, tools, services, files API) and 2 loop tests.
- A new CI `office` job installs LibreOffice and poppler on Ubuntu and runs the office tests with no skips.
- Live (NVIDIA NIM, Nemotron 3.5 Super VL): an agent built a report (title page, contents, table, figure,
  Harvard references) → PDF, a 12-month budget model (78 formulas, recalculated with 0 errors, chart) → PDF, and
  a 6-slide pitch deck with notes → PDF. Each was checked, vision-reviewed and rendered to PNG. Layout bugs found
  in those runs were fixed: duplicated "Figure 1:"/"Source:" labels, wrong TOC page when a heading word appeared
  in body text, a duplicated References heading, unfilled spreadsheet chart bars, zero-height slide placeholders, and
  an invalid multi-image request to one-image vision models.

### Limitations
- Footnotes, tracked changes, equations, SmartArt and PDF/A validation are not supported.
- Google and Microsoft 365 APIs are untested live (they need your OAuth token).
- Overflow detection is approximate.
- LibreOffice/poppler were exercised on Linux only. Windows/macOS run the same code, but CI there skips those tests.

## Version 5.2.0 "Agent" - 28/10/2026
**Skills, local apps, services, a VS Code extension, and a security pass.**

### New
- **Skills library:** 29 new bundled skills (33 in total). They cover web design, HTML/CSS, graphic design, video
  and audio editing, bug fixing, the Linux terminal, Python, JavaScript, LaTeX, Go, algorithms and cross-platform
  apps (Tauri, Electron, Flutter, PyInstaller, Go), plus VS Code, Photoshop, Illustrator, Premiere Pro, AutoCAD,
  Canva, Google Drive, OneDrive, GitHub, GitLab, Notion, Figma, Vercel, Zotero, online shopping research
  (Amazon/eBay/Etsy) and travel research (Booking.com). New front matter declares `tools`, `apps`,
  `optional_apps`, `env`, `connectors`, `category` and `status`. `automoto skills`, `GET /api/skills` and the Skills
  page show requirement checks and ✅/🟡/🔴 test status.
- **Local apps** (`apps.py`): a registry of 30 apps with per-OS detection. New tools are `list_apps`, `run_app`
  (no shell, per-app flag deny-lists, path checks), `open_in_app` and `run_app_script`. `run_app_script` drives
  Photoshop/Illustrator via ExtendScript over COM or AppleScript, AutoCAD via `accoreconsole`, Blender via
  `--python` and GIMP via Script-Fu. CLI: `automoto apps`.
- **Services** (`services.py`): a `service_api` tool for GitHub, GitLab, Vercel, Figma, Notion and Zotero REST
  APIs, using BYOK or `.env` tokens. GET is safe and writes are risky. Secret/admin endpoints and whole-repo
  deletes are blocked, and tokens are redacted.
- **Connector catalogue** (`mcp_catalog.py`): official MCP servers for GitHub (Docker), and GitLab, Notion, Figma,
  Canva, Vercel and Google Drive (remote, via `mcp-remote` OAuth). Also OneDrive and Zotero (community) and the
  reference filesystem server. Manage them in Settings → Connectors or with `automoto mcp`. `${VAR}` placeholders
  are expanded at start.
- **VS Code extension** (`apps/vscode`): a chat view, Ask about selection, Fix this error (with a quick fix),
  Explain file, Run agent task on workspace, Allow folder, Open web UI and Status. Approvals appear as modal
  dialogs. It is tested with mocha and @vscode/test-electron, and CI builds the `.vsix`.
- **Allowed folders:** `allowed_roots` setting / `AUTOMOTO_ALLOWED_ROOTS` / Settings → Files. Tasks can work in an
  allowed folder (`workspace` on `POST /api/agent`, `--workspace` on the CLI). Access outside the sandbox always asks.
- **Tools:** `edit_file` (exact snippet replace) and `search_files` (regex search that skips secrets).
- **CLI:** `automoto open` (fresh one-time sign-in link), `apps`, `mcp`, `--workspace`. `skills` now shows
  readiness.
- **API:** `/api/apps`, `/api/services`, `/api/connectors` (+ enable/disable/reload), `/api/session/launch`.
  `/api/agent/info` adds `extra_roots`.

### Security
- Launch-link sign-in: a one-time link sets an HttpOnly, SameSite=Strict cookie, and the page no longer
  contains the token. Without it you get a locked page.
- Host check (DNS rebinding, 421) and Origin check (CSRF, 403). Cookie writes need a same-origin `Origin`.
- Rate limiting (429), security headers, no `Server` header, and Swagger off by default.
- `session.json` (0600) for local clients, removed on exit.
- Secret-path blocklist: SSH/cloud/kube credentials, keychains, browser profiles, shell start-up files, system
  folders, AutoMoto's data folder, and `.env`/key files everywhere. Shell commands and app arguments that
  mention them are blocked.
- Prompt-injection defences: untrusted output is fenced in `<untrusted>`, auto-approval is suspended after a run
  reads web or third-party content, and the system prompt has rules against secrets and purchases.
- netguard strips credential headers on cross-host redirects. MCP servers get a cleaned environment.
- The v4 `run_command` no longer uses `shell=True` and goes through the same blocklist.
- CI `security` job: pip-audit, bandit, npm audit. See the threat model in SECURITY.md.
- The desktop shell makes a random launch token for its own window. Its loading page is now committed (it was
  hidden by the `dist/` ignore rule).

### Fixed
- `edit_file` with `count=0` replaced only one occurrence.
- git's `-C` was refused by a case-insensitive `-c` rule.
- CLI output no longer crashes on non-UTF-8 Windows consoles.

### Tested
- 203 pytest tests (91 new).
- Live on Linux: ffmpeg/ffprobe (generate, trim, scale, loudnorm), ImageMagick (SVG→PNG, resize, text),
  Tectonic (PDF with maths), LibreOffice (txt→PDF), git, Node, npm, Python, Go, GitHub and GitLab public API reads,
  and the MCP filesystem server.
- Two NVIDIA NIM agent runs went through the VS Code extension's client: the video-editing skill end to end, and a
  bug fix in an allowed folder that ignored an injected instruction.
- The VS Code extension passes lint, unit tests and an integration test in a real VS Code, and packages to a `.vsix`.
- Not testable here: Adobe apps, AutoCAD, OAuth connectors, Docker, Tauri build (needs Rust ≥ 1.90).

## Version 5.1.0 "Agent" - 28/10/2026
**A real app: AutoMoto's web UI is rebuilt as a full chat app.**

### New
- **App-style GUI** (`automoto/web/`): a sidebar with new chat, search and saved conversations (grouped by date,
  with rename and delete) and navigation to the pages. Next to it are the chat pane and an optional run-info pane
  showing status, provider, model, steps and failovers. The frontend is vanilla ES modules with no build step;
  marked, DOMPurify and highlight.js are vendored under `web/static/vendor/`, so nothing loads from a CDN.
- **Chat:** markdown with highlighted code and copy buttons, live tool-step cards (icons, arguments, results,
  timing), inline Approve / Deny cards (A / D keys), a Stop button, image paste, drag-drop and attach (shrunk in
  the browser, max 4), an Agent / Chat toggle, an Auto-first provider picker, and an answer footer with the
  provider, model, steps and failovers. Runs keep going in the background and pick up again when you reopen the
  chat.
- **Pages:**
  - Memory: add, filter and forget facts, and a journal timeline.
  - Routines: create, edit, pause or resume, run now, delete, and the last result.
  - Skills: list, view, create, edit and customise.
  - Tasks: live, with stop.
  - Tools: safety badges.
  - Settings: theme (dark, light or system), accent colour, approval mode, default mode, provider order, and
    BYOK keys kept in sessionStorage only.
- **Saved conversations** (`conversations.py`): SQLite in `AUTOMOTO_DATA_DIR`. Titles come from the first message.
  Agent runs started with `conversation_id` take their history from the database and save the answer with its
  provider, model and steps. Thinking events, oversized tool outputs and keys are never stored.
- **Settings** (`settings.py`, `GET/PUT /api/settings`): `approval_mode` overrides `AUTOMOTO_APPROVAL`, and
  `provider_order` reorders Auto failover. The API refuses anything that looks like a key, token, secret or
  password.
- **API:**
  - `/api/conversations` (list, search, create, read, rename, delete) and `/api/conversations/chat`
  - `PUT/DELETE /api/skills/{name}` (user skills only, from this computer only)
  - `PATCH /api/routines/{name}`
  - "Run now" for a routine records its last result
- **UX:**
  - Ctrl/⌘+K command palette, Ctrl/⌘+N or Ctrl/⌘+Shift+O for a new chat, Ctrl/⌘+B for the sidebar, Esc to stop
  - an empty state with suggestion chips, and toasts
  - a mobile layout (off-canvas sidebar below 760 px)
  - reduced-motion support, ARIA labels and live regions

### Security
- The index page sends a strict CSP (`script-src 'self'`, no inline scripts, `frame-ancestors 'none'`,
  `object-src 'none'`), plus `nosniff`, `no-referrer` and `no-store`. The session token moved into a meta tag.
- Model output is rendered through DOMPurify, and links open with `noopener noreferrer`.
- Everything from 5.0 is unchanged: the SSRF guard, sandbox, approvals and loopback-only desktop tools.

### Tests
- 12 new tests:
  - conversations: titles, search, history and meta slimming
  - the conversation chat and agent endpoints, checking that no BYOK key leaks into storage
  - settings validation, the approval-mode override and provider order
  - skill save and delete
  - routine PATCH and run-now recording
  - static assets and the CSP header
- 112 in total.

### Notes
- Live updates use polling (`/api/tasks/{id}?since=`), not SSE.
- The v4 screen-capture button is not in the new GUI. `/api/screen/explain` still works.
- Chrome reserves Ctrl+N for itself, so use Ctrl+Shift+O there.

## Version 5.0.0 "Agent" - 28/10/2026
**AutoMoto becomes an agent: it uses tools step by step until the job is done.**

### New
- **Agent loop** (`automoto/loop.py`): goal → AI → tool calls → approval policy → results → repeat,
  with a max-steps guard (`AUTOMOTO_MAX_STEPS`, default 12) and a summary when the limit is hit.
- **Tool calling on every provider** (`router.ask_turn`, `toolcalls.py`): native tool calls for
  OpenAI-compatible APIs (NIM, Gemini, Groq, OpenAI) and Claude (`tool_use`), plus a JSON-in-text
  protocol for models without them (OpenRouter free, or `AUTOMOTO_TOOL_MODE=text`). A rejected
  native call is retried in text mode. **Failover works mid-task**: one neutral history is
  re-rendered for whichever provider takes the next step. Providers with a rejected key are
  skipped for the rest of the run.
- **Tools**: `list_dir`, `read_file`, `write_file`, `run_shell`, `web_search` (DuckDuckGo HTML, no key),
  `fetch_url`, `remember`, `recall`, `forget`, `load_skill`, and desktop actions (`system_info`, `open_url`,
  `open_app`, `type_text`, `hotkey`).
- **Sandbox** (`sandbox.py`): a workspace jail at `~/.automoto/workspace` (symlink-safe). Shell commands run
  with the workspace as cwd, secret-free environment variables, a timeout and a process-tree kill. An optional
  Docker runner adds `--network none` and resource limits.
- **Approval policy** (`policy.py`): each call is safe, risky or blocked, with `AUTOMOTO_APPROVAL=ask|auto|readonly`,
  `AUTOMOTO_AUTO_APPROVE` and `AUTOMOTO_BLOCK_TOOLS`. Writes into `scratch/` are safe. Destructive or system
  shell commands are blocked.
- **SSRF guard** (`netguard.py`): blocks private and reserved ranges, including IPv4-mapped IPv6, NAT64, 6to4 and
  Teredo. Connections are pinned to the checked IP and redirects are re-checked. `AUTOMOTO_NET_ALLOW_CIDRS` is an
  opt-in for fake-IP DNS proxies; loopback and link-local can never be allow-listed.
- **Memory** (`memory.py`): SQLite facts plus a dated journal, injected compactly into the system prompt.
- **Skills** (`skills.py`): `SKILL.md` folders in `~/.automoto/skills`, with four bundled examples.
- **Routines** (`routines.py`): interval or 5-field cron schedules. They run while `serve` is up, are logged to
  `routines.log` and the journal, and risky tools are auto-denied.
- **Background tasks** (`tasks.py`): every web agent run is a thread with streamed events, Approve/Deny and cancel.
- **MCP client** (`mcp.py`): stdio servers from `~/.automoto/mcp.json`, exposed as `mcp__server__tool`.
- **Web UI**: Agent/Chat toggle, collapsible tool steps, approval cards, and a side panel with tasks, memory,
  routines, tools and skills. BYOK keys are still kept in sessionStorage only.
- **CLI**: agent chat by default (`--plain` for v4 chat), plus `do`, `routines`, `memory`, `skills` and `tools`.
- 74 new tests (100 total). CI also smoke-tests the new CLI commands.

### Changed
- NIM's first model for agent steps is `nvidia/nemotron-3.5-super-vl-120b-a12b` (`NIM_AGENT_MODEL`), and Groq's is
  `openai/gpt-oss-120b`. Plain chat keeps the v4 defaults.
- The desktop app scaffold version was bumped to 5.0.0. The mobile app still uses the plain-chat API.

### Known limits
- Native tool calling on Gemini, Groq, OpenAI and Claude is implemented and unit-tested but not yet live-tested.
- The Docker runner has not been tested on a machine with Docker.
- The local (non-Docker) sandbox is a cwd jail with command checks, not OS-level isolation.
- No Playwright browser tool yet.

---

## Version 4.0.0 "Cousin" - 27/10/2026
**Rebuild: the code now matches the README.**

### Fixed (what was broken in 2.1 / "3.1")
- `openai.ChatCompletion` (removed in openai>=1.0) replaced with the current client.
- `gemini-pro` (retired) replaced; Gemini now uses Google's OpenAI-compatible endpoint.
- Failover only happened when a provider *wasn't configured*; real errors (429, 5xx, bad key,
  timeout) were returned to the user as text. Now every failure moves to the next AI.
- `VERSION` still said 2.1.0 while the README advertised 3.1.0.
- System prompt claimed "Windows assistant"; tools now work on Windows, macOS and Linux.
- `.gitignore` ignored `test_*.py`, so tests could never be committed.
- README/SECURITY described a browser UI, voice I/O, Design Studio, 33 tools, TOTP 2FA and
  encrypted vaults that did not exist in code. Those claims are removed.

### New
- `automoto/` package: provider registry with vision flags, priority, text/vision/strong models.
- Providers: NVIDIA NIM, Google Gemini, Groq, OpenRouter (free), OpenAI, Anthropic Claude.
- `ask()` with auto-failover, `need_vision` routing, per-request BYOK keys, `tried` trail.
- Task heuristic: `classify_task()` / `recommend_provider()` (vision / code / chat).
- FastAPI local web UI with provider chips, auto mode, image paste/drop, screen explain,
  BYOK dialog (sessionStorage), and Run/Skip cards for proposed desktop actions.
- Rich CLI: chat, `ask --image`, `status`, `recommend`, `serve`.
- Desktop tools with risk levels and mandatory confirmation; shell off by default.
- `apps/desktop` Tauri 2 shell (Windows/macOS/Linux) and `apps/mobile` Flutter app
  (Android/iOS) scaffolds.
- pytest suite (mocked HTTP) + CI on Windows/macOS/Linux.

### Removed
- BLACKBOX provider (no documented public chat API).
- Legacy docs that described non-existent features (INDEX, PROJECT_SUMMARY, DOCUMENTATION,
  ARCHITECTURE.txt, setup_guide.txt, AI_PROVIDERS_GUIDE, QUICKSTART) - replaced by README.

---

> Note: README "v3.0/v3.1" entries were documentation-only; no v3 code was ever released.

## Version 2.1.0 - 11/10/2025
**Major Update: BLACKBOX AI Integration & Complete HTML Documentation**

### 🆕 New Features
- ✅ Added BLACKBOX AI as 4th AI provider
- ✅ Complete HTML/CSS documentation website
- ✅ Multi-provider automatic fallback system
- ✅ Enhanced API error handling

### 🔧 Technical Changes
- Added `requests` library to requirements.txt
- Implemented `ask_ai_blackbox()` function in main.py
- Added BLACKBOX_API_KEY to config.py
- Added BLACKBOX_API_URL configuration
- Updated test_installation.py for BLACKBOX verification
- Enhanced .env.example with 4 providers

### 📚 Documentation
- Created comprehensive HTML documentation site
- Added index.html (home page)
- Added getting-started.html (setup guide)
- Added installation.html (installation instructions)
- Added ai-providers.html (AI providers guide)
- Added features.html (features documentation)
- Added styles.css (responsive design)
- Added docs/README.md (documentation guide)

### 🐛 Bug Fixes
- Fixed Python syntax errors in actions.py
- Improved error messages for API failures
- Enhanced fallback logic for provider switching

---

## Version 2.0.0 - 11/10/2025
**Major Update: Multi-AI Provider Support**

### 🆕 New Features
- ✅ Added Google Gemini API support
- ✅ Added Anthropic Claude API support
- ✅ Multi-provider configuration system
- ✅ Automatic provider fallback
- ✅ Provider selection via environment variables

### 🔧 Technical Changes
- Refactored main.py for multi-provider support
- Added `initialize_ai_providers()` function
- Implemented `ask_ai_openai()` function
- Implemented `ask_ai_gemini()` function
- Implemented `ask_ai_claude()` function
- Added provider-specific error handling
- Updated config.py with AI_MODELS dictionary
- Added AI_TEMPERATURE and AI_MAX_TOKENS settings

### 📚 Documentation
- Created AI_PROVIDERS_GUIDE.md
- Updated README.md with multi-provider info
- Added provider comparison tables
- Added API key setup instructions

---

## Version 1.0.0 - 11/10/2025
**Initial Release: OpenAI-Powered Windows Automation**

### 🎉 Core Features
- ✅ Voice input via speech recognition
- ✅ Text input via GUI dialogs
- ✅ OpenAI GPT-4 integration
- ✅ Desktop automation with PyAutoGUI
- ✅ Application control (open/close)
- ✅ Window management (minimize/maximize)
- ✅ File and folder creation
- ✅ Screenshot capture
- ✅ Text-to-speech feedback
- ✅ Safe execution with user confirmation

### 📁 Project Structure
- Created main.py, config.py, actions.py, interaction.py, prompts.py
- Created requirements.txt, .env.example, .gitignore
- Created setup.bat, run.bat, test_installation.py
- Created comprehensive documentation files

### 📦 Dependencies
- openai, python-dotenv, pyttsx3, speechrecognition, pyautogui, pywin32

---

## Version Summary

| Version | Date | Key Features | AI Providers |
|---------|------|--------------|--------------|
| **2.1.0** | 11/10/2025 | BLACKBOX AI + HTML Docs | 4 providers |
| **2.0.0** | 11/10/2025 | Multi-AI Support | 3 providers |
| **1.0.0** | 11/10/2025 | Initial Release | 1 provider |

---

## Future Roadmap

### v2.2.0 (Planned)
- Complete remaining HTML documentation pages
- Usage guide, API reference, troubleshooting, examples

### v3.0.0 (Planned)
- Web browser automation
- Task scheduling
- Email & calendar integration
- Advanced file operations

---

**Last Updated:** 11/10/2025
**Current Version:** 2.1.0

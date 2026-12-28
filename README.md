<div align="center">

<a href="https://github.com/ymmiah/AutoMotoAI">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/readme/hero-static.webp">
    <img src="docs/assets/readme/hero.webp" alt="Hexagon tiles fly together into the Mewlith cat, which turns into the Mewlith logo with the words Build. Automate. Evolve. above a glowing hexagon floor." width="100%">
  </picture>
</a>

<br>

**AutoMoto, the AI agent by Mewlith, does the work — and asks before anything risky.**

Give it a goal. It chooses the steps, works on your files in a sandbox, and
asks before anything risky. After you download a model, it can run fully offline
on this computer — no extra installs.

<p>
  <a href="https://github.com/ymmiah/AutoMotoAI/releases/latest"><img src="https://img.shields.io/github/v/release/ymmiah/AutoMotoAI?style=for-the-badge&labelColor=0D1117&color=8B5CF6" alt="Release"></a>
  <a href="https://github.com/ymmiah/AutoMotoAI/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ymmiah/AutoMotoAI/ci.yml?branch=main&style=for-the-badge&label=tests&labelColor=0D1117" alt="CI"></a>
  <a href="#licence"><img src="https://img.shields.io/badge/license-AGPL--3.0--only-8B5CF6?style=for-the-badge&labelColor=0D1117" alt="Licence AGPL-3.0-only"></a>
  <a href="https://apps.microsoft.com/detail/9N9J7FLSSFG8"><img src="https://img.shields.io/badge/Microsoft_Store-Get_it-8B5CF6?style=for-the-badge&logo=microsoft&logoColor=white&labelColor=0D1117" alt="Microsoft Store"></a>
  <a href="#platforms-and-roadmap"><img src="https://img.shields.io/badge/Windows-10%20%2F%2011-8B5CF6?style=for-the-badge&logo=windows&logoColor=white&labelColor=0D1117" alt="Windows 10 / 11"></a>
</p>

<a href="https://apps.microsoft.com/detail/9N9J7FLSSFG8" title="Get it from Microsoft">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://get.microsoft.com/images/en-us%20light.svg">
    <img src="https://get.microsoft.com/images/en-us%20dark.svg" alt="Get it from Microsoft" height="56">
  </picture>
</a>

<p>
  <sub>
    <strong>Advanced:</strong>
    <a href="https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-Setup-5.7.4-Windows-x64.exe">direct installer (.exe)</a>
    ·
    <a href="https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Windows-x64.msi">direct installer (.msi)</a>
    — may show a SmartScreen warning until signed.
    See the <a href="https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.4">v5.7.4 release</a>.
  </sub>
</p>

<img src="docs/assets/readme/divider.svg" alt="" width="100%">

</div>

## See it in action

<div align="center">

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/readme/tour-static.webp">
  <img src="docs/assets/readme/tour.webp" alt="Animated tour of four Mewlith screens: ask in one box, choose who answers, turn an idea into a video, and build and fix code" width="100%">
</picture>

</div>

<table>
<tr>
<td width="40%" valign="top">
<a href="docs/assets/media/mewlith-ad.mp4"><img src="docs/assets/media/mewlith-ad.jpg" alt="Play the 38-second Mewlith film: a cat walks across a glowing circuit floor under the words This one can run on yours" width="100%"></a>
</td>
<td width="60%" valign="middle">

### Mewlith in 38 seconds

Most AI runs on someone else's computer. This one can run on yours.

**Now we need you.** Test it on real work, try to break it, and tell us what you think:

- **Get it:** [mewlith.com](https://mewlith.com) or the [Microsoft Store](https://apps.microsoft.com/detail/9N9J7FLSSFG8)
- **Tell us:** [open an issue](https://github.com/ymmiah/AutoMotoAI/issues/new/choose)

<sub>Click the picture to open the film (MP4, with sound).</sub>

</td>
</tr>
</table>

## Contents

- [See it in action](#see-it-in-action)
- [Why Mewlith](#why-mewlith)
- [What's new in 5.7.4](#whats-new-in-574)
- [Key features](#key-features)
- [Director: make a video](#director-make-a-video)
- [Screenshots](#screenshots)
- [Install](#install)
- [Health check](#health-check)
- [Quick start](#quick-start)
- [Offline AI](#offline-ai)
- [Platforms and roadmap](#platforms-and-roadmap)
- [Docs](#docs)
- [Contributing](#contributing)
- [Licence](#licence)
- [Credits](#credits)

## Why Mewlith

Most assistants only talk. Mewlith is built to **finish the work**: research a topic,
write a report, analyse a spreadsheet, edit a document, or work through a coding task.

You describe the result. It picks the tools, shows its steps in plain language, and
**asks before anything risky** — a command, a file change, or leaving the sandbox.
Your keys and files stay under your control. Chat, settings and models all have
in-app help (press <kbd>F1</kbd>).

New here? **[Start here: pick your device](docs/START.md)**
([docs site](https://ymmiah.github.io/AutoMotoAI/START.html)).

## What's new in 5.7.4

<table>
<tr>
<td width="50%" valign="top">

<img src="docs/assets/readme/new-chosen-model.svg" alt="" width="100%">

**The model you pick is the one that answers.** The Model menu in the chat box now lists real models and sends your choice with every request. A model saved for Chat is also used for Assistant steps.

<sub>No more answers from a different model than the one you selected.</sub>

</td>
<td width="50%" valign="top">

<img src="docs/assets/readme/new-freellmapi.svg" alt="" width="100%">

**Connect FreeLLMApi.** The AI models page in Settings can connect a FreeLLMApi gateway. Its key is kept in your OS keychain, and Test connection checks it before you use it.

<sub>Use your own FreeLLMApi gateway as another model source.</sub>

</td>
</tr>
<tr>
<td width="50%" valign="top">

<img src="docs/assets/readme/new-keyless-providers.svg" alt="" width="100%">

**Free providers with no sign-up.** Kilo AI Gateway, OVH AI Endpoints, LLM7.io and AI Horde can answer without any key or account. They are only tried after your own providers and local models, and never in Offline only mode.

<sub>You can still get an online answer when you have not added a key.</sub>

</td>
<td width="50%" valign="top">

<img src="docs/assets/readme/new-one-chat-box.svg" alt="" width="100%">

**One chat box.** Chat and Assistant now share one composer. It answers questions and still runs assistant steps when a request needs files or tools, and approvals stay on the composer.

<sub>One place to type, with no switch to choose first.</sub>

</td>
</tr>
</table>

**Added in 5.7.3**

<table>
<tr>
<td width="50%" valign="top">

<img src="docs/assets/readme/new-streaming-replies.svg" alt="" width="100%">

**Replies appear while they are written.** Assistant and Agent answers now stream live, and Stop ends a reply part-way. Plain questions take a short fast path instead of loading every tool.

<sub>Less waiting, and no more staring at a silent screen.</sub>

</td>
<td width="50%" valign="top">

<img src="docs/assets/readme/new-slow-models.svg" alt="" width="100%">

**Slow models are not cut off.** Timeouts now measure silence, not the whole reply, so a model that is still writing keeps going. Local replies get 120 seconds before timing out.

<sub>Fewer lost answers and fewer repeated questions.</sub>

</td>
</tr>
<tr>
<td width="50%" valign="top">

<img src="docs/assets/readme/new-api-forge.svg" alt="" width="100%">

**API Forge.** Turn a website browser capture into a typed client and a reusable skill. Secrets are scrubbed before anything is saved or sent to an AI.

<sub>Build your own integrations from sites you already use.</sub>

</td>
<td width="50%" valign="top">

<img src="docs/assets/readme/new-enterprise-licence.svg" alt="" width="100%">

**Optional Enterprise licensing.** Organisations can activate a signed Enterprise licence in Settings. It is checked offline, and no existing free feature is locked.

<sub>Teams get a supported route without changing the free app.</sub>

</td>
</tr>
</table>

Every release, in full: [Changelog](CHANGELOG.md) · [GitHub releases](https://github.com/ymmiah/AutoMotoAI/releases).

## Key features

<table>
<tr>
<td width="50%" valign="top">

<img src="docs/assets/readme/feature-assistant.svg" alt="" width="48" height="48">

**One smart assistant.** Say what you need or attach a file. Mewlith works out
the steps, picks the tools, and shows progress in plain words.

</td>
<td width="50%" valign="top">

<img src="docs/assets/readme/feature-offline.svg" alt="" width="48" height="48">

**Offline AI, no extra installs.** [Settings → Offline AI](docs/OFFLINE.md)
downloads a GGUF model and a built-in llama.cpp engine. No Ollama, no Python,
no separate runtime. After the download, chat works with the network off.
The catalogue includes smaller **Kimi**, **Qwen**, **Llama**, **Mistral**,
**Gemma**, **DeepSeek** and **Phi** models, and you can import any `.gguf` file.
Full Kimi K2 (about 624 GB) is listed so the size is visible, and is not offered
as a download. A model that will not fit this computer says why.

</td>
</tr>
<tr>
<td width="50%" valign="top">

<img src="docs/assets/readme/feature-studios.svg" alt="" width="48" height="48">

**Studios** for the work you actually do, with in-app help for each one:
[Document Assistant](docs/DOCUMENT-ASSISTANT-V8.md),
[Spreadsheet & Invoice](docs/INVOICE-SPREADSHEET-V8.md),
[Research Studio](docs/RESEARCH-STUDIO-V10.md),
[Visual Studio](docs/VISUAL-STUDIO.md),
and [Developer Studio](docs/DEVELOPER-STUDIO-V1.md) through
[V54](docs/DEVELOPER-STUDIO-V54.md). An overview is in
[Studios the assistant can use](docs/STUDIO-ASSISTANT.md), and every
version is listed in [Studio version notes](docs/STUDIO-VERSIONS.md).

</td>
<td width="50%" valign="top">

<img src="docs/assets/readme/feature-privacy.svg" alt="" width="48" height="48">

**Privacy, local-first.** No telemetry, no analytics, no ads. The app only talks
to the providers, pages, connectors and account server you choose. Risky steps
wait for your approval. Full list: **[Privacy policy](docs/PRIVACY.md)**.

</td>
</tr>
</table>

**Make it yours.** Three themes — Midnight, Cloud and Electric Violet — and two chat layouts, Centred and Workbench, in Settings → Appearance.

## Director: make a video

**Make a video** turns an idea into a finished, captioned video on your own computer, then lets you edit it like a
normal video editor. Open it from the home screen, **Pinned studios**, the Studios menu, the workbench rail or the
command palette (<kbd>Ctrl</kbd>+<kbd>K</kbd>, or <kbd>⌘</kbd>+<kbd>K</kbd> on a Mac). It arrived in version 5.6.2 and is not offered on a hosted server.

<table>
<tr>
<td width="50%" valign="top" align="center">
<a href="docs/assets/media/storyboard-sample.mp4"><img src="docs/assets/media/storyboard-sample.jpg" alt="Storyboard sample, 15 seconds: a fox walks through a sunlit forest, waves roll in, coffee steams on a rainy terrace; four voice lines in English, French and Arabic, each inside its own shot" width="100%"></a><br>
<sub><b>Storyboard sample</b> (15 s, 2.6 MB). Made in the editor: AI clips with real motion, four voice lines, sync check passed (0 overlapping lines, 0 ms caption drift).</sub>
</td>
<td width="50%" valign="top" align="center">
<a href="docs/assets/media/director-demo.mp4"><img src="docs/assets/media/director-demo.jpg" alt="Mewlith Director feature tour, about 2 minutes: voices and accents in many languages, FLUX stills and Wan 2.2 clips made on a local graphics card" width="100%"></a><br>
<sub><b>Feature tour</b> (2 min, 6.8 MB). Voices and accents, captions, stills and clips. Made with an earlier build, before the sync and motion checks.</sub>
</td>
</tr>
</table>

<sub>Click a picture to open the MP4 (GitHub plays it in the browser, or downloads it).</sub>

- **Quick start.** Type an idea and pick a shape (16:9, 9:16 or 1:1), length and voice. Director drafts the lines
  and shots with the AI you set up in Mewlith; with none, each sentence becomes a line. The editor then opens.
- **A familiar editor.** Preview player, a multi-track timeline (video, text, voice, music, captions) with trim,
  split, duplicate, drag to reorder, snapping and zoom, plus undo/redo and autosave. Per-clip speed, volume, looks,
  transitions and text, all applied by ffmpeg at export. Import your own video, pictures and music.
- **Simple settings.** Four plain cards — Sound, Captions, Transitions, Words and names — and an AI-label switch.
  Exact numbers sit under **More options**.
- **Voices in sync.** Each line starts 0.15 s after its shot (and after the transition into it) and ends before the
  next one. **Fit to voices** lengthens shots to their lines; **Lock length** keeps a shot and flags the line instead.
  The export runs a sync check (overlaps, lines crossing a cut, caption drift over 120 ms) and shows the result.
- **Clips that move.** Image-to-video with Wan2.2 TI2V-5B on an NVIDIA card (6 GB or more). Clips are as long as the
  shot and never slowed down; 8 GB cards make them in chained 49-frame segments at 832×480 draft size. A motion check
  scores each AI clip with the camera move taken out and remakes weak takes (up to 2 retries); each clip shows its score.
  Without a suitable GPU, stills move with Ken Burns, and you can import pictures or use copy-ready prompts.
- **Stills.** FLUX.1-schnell (GGUF). On an 8 GB card, Director streams the model in groups when it would not fit
  whole, instead of spilling out of video memory.
- **Voices and captions, offline.** Kokoro, Canora, Piper and Indic Parler-TTS stock voices cover 22 languages and
  accents (including British and American English, Bangla, Hindi, Modern Standard Arabic, French, German, Spanish,
  Polish, Ukrainian, Japanese and Mandarin). Accents with no licensed local voice get copy-ready text and free-first
  options instead of a fake. Captions come from faster-whisper.
- **Pronunciations.** A built-in list for product names, your own list in the Mewlith data folder
  (`director/pronunciations.json`) and an optional per-project list, edited in the editor's settings under **Words and names**.
- **Licence gate in code.** Every engine is listed with its licence in an engine registry. Director checks it before
  any run or download: commercially usable engines run, engines with conditions (such as a revenue cap) are never
  the silent default, and non-commercial ones are refused. Downloads are pinned (exact revision and SHA-256) and ask for your approval.

How the Director skill works, its models and licences: [`mewlith-director` skill](mewlith/skills_bundled/mewlith-director/SKILL.md)
· [model and licence table](mewlith/skills_bundled/mewlith-director/sections/models.md).

## Screenshots

Full-size screenshots of the current build (web UI, dark theme). Click any image to open it at full size.

### Desktop (1440 × 900)

**Home: chat-first, with Make a video**

<img src="docs/assets/screenshots/desktop/01-home-make-a-video.png" alt="Home screen in dark theme: chat-first layout with studios in the sidebar, a Make a video link in Pinned studios and under the headline, idea cards and the composer" width="100%">

**Make a video: quick start**

<img src="docs/assets/screenshots/desktop/02-quick-start.png" alt="Make a video page: type an idea, pick shape, length and voice, then Make my video or Start with a blank video; your videos listed as cards below" width="100%">

**Storyboard editor**

<img src="docs/assets/screenshots/desktop/03-storyboard-editor.png" alt="Storyboard editor: media and tools on the left, preview player in the middle, clip settings on the right, and a timeline with video, text, voice, music and caption tracks; voice blocks sit inside their shots and each AI clip shows a motion score" width="100%">

**Clip timing, Lock length and motion score**

<img src="docs/assets/screenshots/desktop/04-clip-timing-and-motion.png" alt="Editor with the first clip selected: In and Out times, a Lock length switch, speed and clip sound; the clip shows Motion 11.35 on the timeline" width="100%">

**Simple editor settings**

<img src="docs/assets/screenshots/desktop/05-editor-settings.png" alt="Editor settings panel: Sound card with background music, a Soft / Medium / Strong music-under-voice slider and where you will post it, followed by Captions" width="100%">

**Export with the sync check**

<img src="docs/assets/screenshots/desktop/06-export-sync-check.png" alt="Export panel: summary of the video, one Export button, and the last export's result: Sync check passed, 0 overlapping lines, captions within 0 ms" width="100%">

**Settings → Offline AI**

<img src="docs/assets/screenshots/desktop/07-settings-offline-ai.png" alt="Settings, Offline AI: built-in engine status tuned for this computer, and a catalogue of models with sizes, licences and Won't fit labels where a model is too big" width="100%">

**In-app Help**

<img src="docs/assets/screenshots/desktop/08-help-guide.png" alt="In-app Help: plain-language cards for Chat, Tasks, Memory, Routines, Files and Settings, with What's new and Replay intro buttons" width="100%">

### Mobile (390 × 844, phone-sized browser)

| Home | Quick start | Editor | Editor settings | Export |
|:---:|:---:|:---:|:---:|:---:|
| <img src="docs/assets/screenshots/mobile/01-home-make-a-video.png" alt="Phone: home screen with Make a video under the headline, idea cards and the composer" width="200"> | <img src="docs/assets/screenshots/mobile/02-quick-start.png" alt="Phone: Make a video quick start with the idea box, shape, length and voice" width="200"> | <img src="docs/assets/screenshots/mobile/03-storyboard-editor.png" alt="Phone: editor with the preview on top, the timeline below and tools in a bottom bar" width="200"> | <img src="docs/assets/screenshots/mobile/04-editor-settings.png" alt="Phone: editor settings sheet with Sound and Captions cards" width="200"> | <img src="docs/assets/screenshots/mobile/05-export-sync-check.png" alt="Phone: export sheet with the sync check passed" width="200"> |

<div align="center"><img src="docs/assets/readme/divider.svg" alt="" width="100%"></div>

## Install

**Windows 10/11 (recommended):** [Get it from Microsoft](https://apps.microsoft.com/detail/9N9J7FLSSFG8)
(Store ID `9N9J7FLSSFG8`). Microsoft signs this copy, so Windows does not show an
unknown-publisher warning, and the Store updates the app for you.

**Advanced — direct installers** from the [v5.7.4 GitHub release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.4).
These may show a SmartScreen warning until they are Authenticode-signed. Since 5.6.1 the files are named
Mewlith-… (older releases used the pre-rename AutoMoto-AI names).

| You have | Get | Notes |
|---|---|---|
| **Windows 10/11** | **[Get it from Microsoft](https://apps.microsoft.com/detail/9N9J7FLSSFG8)** | Recommended |
| **Advanced — exe** | [`Mewlith-Setup-5.7.4-Windows-x64.exe`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-Setup-5.7.4-Windows-x64.exe) | Per-user, no admin |
| **Advanced — msi** | [`Mewlith-5.7.4-Windows-x64.msi`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Windows-x64.msi) | IT / all users, `msiexec /i <file> /qn` |
| **VS Code** | [`Mewlith-5.7.4-VSCode.vsix`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-VSCode.vsix) | Extensions → ⋯ → Install from VSIX |
| **Python 3.11+** (any OS) | [`mewlith-5.7.4-py3-none-any.whl`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/mewlith-5.7.4-py3-none-any.whl) | Command-line engine and web UI |
| **Mac** (Apple Silicon / Intel) | [`Mewlith-5.7.4-macOS-arm64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-macOS-arm64.dmg) / [`Mewlith-5.7.4-macOS-x64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-macOS-x64.dmg) | Unsigned: right-click → Open the first time. A Mac on 5.6.2 or older must download this once; from 5.7.0 the app updates itself |
| **Linux** (x64 / Arm64) | [`Mewlith-5.7.4-Linux-x86_64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-x86_64.AppImage) / [`Mewlith-5.7.4-Linux-amd64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-amd64.deb) / [`Mewlith-5.7.4-Linux-x86_64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-x86_64.rpm); Arm64: [`-Linux-aarch64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-aarch64.AppImage) / [`-Linux-arm64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-arm64.deb) / [`-Linux-aarch64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-aarch64.rpm) | AppImage: any distro, updates itself. `.deb`: Ubuntu/Debian. `.rpm`: Fedora/openSUSE. [Steps](docs/START.md#c3-linux-desktop-app) |
| **Phone or tablet** | [Start here: pick your device](docs/START.md) | Android and iOS apps: **under development**. Phones sign in from the browser for now |

Step-by-step for every OS, Docker, hosting and troubleshooting:
**[Install guide](docs/INSTALL.md)** · **[GUI guide](docs/GUI-GUIDE.md)**.

<details>
<summary>Command-line engine (Windows, macOS, Linux)</summary>

The Windows app does not need this if you only sign in to an account. Use it for
Local mode's engine, the terminal, or the web UI at `http://127.0.0.1:8765`.

**Windows (PowerShell):**

```powershell
winget install -e --id Python.Python.3.12
git clone https://github.com/ymmiah/AutoMotoAI
cd AutoMotoAI
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

**macOS / Linux:**

```bash
# macOS: brew install python@3.12 git
# Debian/Ubuntu: sudo apt install python3 python3-venv git
git clone https://github.com/ymmiah/AutoMotoAI
cd AutoMotoAI
./scripts/install.sh
```

Then add a provider key to `~/.mewlith/.env` and run `mewlith serve`.
Pin a release with `-Version 5.7.3` / `--version 5.7.3`.
Docker and hosted mode: [Install](docs/INSTALL.md) · [Hosting](docs/HOSTING.md).

</details>

## Health check

Something not working, or want to know your setup is safe? Run **Mewlith Doctor**. It shows what Mewlith needs (installed, missing or not running), checks the app, local AI, FFmpeg, Director engines, settings, your system and security, and offers a big **Fix it** button for each problem. It asks **Fix / Not now** first, backs up before it changes anything, can undo, and never touches your API keys. Opening it only looks: nothing changes until you press Fix. It works on a Mewlith you already installed, no update needed.

**Easiest:** download the *Mewlith Doctor* launcher, double-click it, and a simple page opens in your browser ([step by step, with pictures](docs/DOCTOR.md)). Get it with one line:

Windows (PowerShell):

```powershell
iwr "https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/Mewlith%20Doctor.cmd" -OutFile ([Environment]::GetFolderPath('Desktop') + "\Mewlith Doctor.cmd")
```

macOS:

```bash
curl -fsSL "https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/Mewlith%20Doctor.command" -o ~/Desktop/"Mewlith Doctor.command" && chmod +x ~/Desktop/"Mewlith Doctor.command"
```

Linux:

```bash
curl -fsSL "https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/Mewlith%20Doctor.sh" -o ~/Desktop/"Mewlith Doctor.sh" && chmod +x ~/Desktop/"Mewlith Doctor.sh"
```

Prefer a text table in the terminal (read-only)?

**Windows** (PowerShell):

```powershell
iwr https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/mewlith-doctor.ps1 -OutFile "$env:TEMP\mewlith-doctor.ps1"; powershell -NoProfile -ExecutionPolicy Bypass -File "$env:TEMP\mewlith-doctor.ps1" -Json "$HOME\mewlith-doctor-report.json"
```

**macOS / Linux:**

```bash
f=$(mktemp) && curl -fsSL https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/mewlith-doctor.sh -o "$f" && sh "$f" --json ~/mewlith-doctor-report.json
```

The text report is saved to the path you give (`mewlith-doctor-report.json` in your home folder above) and is safe to share. What it checks, how to read it and its limits: [Mewlith Doctor](docs/DOCTOR.md).

## Quick start

1. Install from the [Microsoft Store](https://apps.microsoft.com/detail/9N9J7FLSSFG8).
2. Open **Mewlith**. Sign in to your account, or choose **Start local mode**.
3. For offline chat, open **Settings → Offline AI**, download a model that fits this
   computer, then click **Use** and **Test**.
4. Press <kbd>F1</kbd> or open **Help** for plain-language guides to every setting,
   studio and tool.
5. Describe what you want finished, or pick one of the idea cards on the home screen.
6. To make a video, click **Make a video**, type an idea and press **Make my video**. If this computer does not have
   the picture and clip models yet, the editor shows **Set up pictures and clips** with the steps; model downloads
   are pinned by checksum and ask before they start.

The window is chat-first: studios and chats in the sidebar, the conversation in the
main column, Settings in its own panel. The Windows caption bar is Mewlith's own.

## Offline AI

Open **Settings → Offline AI** at any time. Mewlith downloads a model and a pinned
llama.cpp engine into its own folder. You do not install Ollama, Python or llama.cpp
yourself. The first download needs the internet; after that, chat works with the
network off. Prompts and files for that chat stay on the PC.

Pick a row that fits, or the one marked **Best fit**. Rows marked **Won't fit**
explain why. You can delete a model, or **Import** a `.gguf` file you already have.

Full Kimi K2 is about a trillion parameters — even the Q4 copy is about 624 GB —
so it is listed without a download button. Smaller Kimi, Qwen, Llama, Mistral,
Gemma, DeepSeek and Phi options show disk and memory needs.

Details, sizes and troubleshooting: **[Offline AI](docs/OFFLINE.md)**.

## Platforms and roadmap

| Platform | Status |
|---|---|
| **Windows 10/11** (64-bit) | Stable app. Recommended from the Microsoft Store. The latest GitHub release is **5.7.4** (`.exe` / `.msi`). |
| **VS Code** | Extension on the [v5.7.4 release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.4). |
| **Python engine** | Command line and web UI on Windows, macOS and Linux (Python 3.11+). |
| **Android / iOS** | **Under development.** The layout fits phone screens. CI builds an Android APK/AAB and an iOS simulator build when a Mac runner is free. They are not on the Play Store or App Store yet. Phones can sign in to an account server from the browser. See [iPhone apps](docs/IOS.md). |
| **macOS** (Apple Silicon and Intel) | Unsigned `.dmg` installers are built in CI and attached to each GitHub release from 5.7.0. First launch: right-click → Open (no Apple signing). The app updates itself from a signed update in the release (Tauri updater signature; no Apple notarisation). See [Start here](docs/START.md#c1-mac-desktop-app-unsigned). |
| **Linux desktop app** (x64 and Arm64) | AppImage, `.deb` and `.rpm` are built and launch-tested in CI (Ubuntu 22.04) and attached to each GitHub release from 5.7.0. The AppImage updates itself; `.deb`/`.rpm` copies update by installing the newer package. See [Start here](docs/START.md#c3-linux-desktop-app). |

**What's next for Director** (planned, one release at a time; none of these ship yet):

| Step | What it adds |
|---|---|
| R2 | Qwen3-TTS expressive voices, and voice cloning only with recorded consent and an AudioSeal watermark |
| R3 | Better Bangla voices and captions, next to the current ones until a native speaker has checked them |
| R4 | ACE-Step music, with cuts that snap to the beat and still pass the sync check |
| R5 | Live local voice chat with AutoMoto that you can interrupt; typing stays as the fallback |

Each one is a new entry in the engine registry, checked by the licence gate, and off until you download it.

## Docs

| Guide | |
|---|---|
| **[Start here](docs/START.md)** | Short steps for a Windows PC, phone, Mac, Linux or VS Code |
| **[GUI guide](docs/GUI-GUIDE.md)** | The app, page by page, with screenshots |
| **[Install](docs/INSTALL.md)** | Every OS, Docker, updates, uninstall, troubleshooting |
| **[Mewlith Doctor](docs/DOCTOR.md)** | Read-only health, system and security check you can run today |
| **[Offline AI](docs/OFFLINE.md)** | Built-in models, sizes, import, and what "won't fit" means |
| **[What you can ask for](docs/CAPABILITIES.md)** | Tasks and tools the assistant can take on |
| **[Director](mewlith/skills_bundled/mewlith-director/SKILL.md)** · **[Models and licences](mewlith/skills_bundled/mewlith-director/sections/models.md)** | Make a video: voices, captions, stills, clips, sync and motion checks, and the engine licence gate |
| **[Studios](docs/STUDIO-ASSISTANT.md)** · **[Version notes](docs/STUDIO-VERSIONS.md)** | Document, spreadsheet, research, visual and developer studios, and what each version added |
| **[Privacy](docs/PRIVACY.md)** | What the app connects to, and when |
| **[Hosting](docs/HOSTING.md)** · **[Your own server](docs/SERVER-SETUP.md)** | Accounts, daily limits, first-admin setup |
| **[Windows distribution](docs/WINDOWS-DISTRIBUTION.md)** · **[Signing setup](docs/signing/TRUSTED_SIGNING_SETUP.md)** | Store, SmartScreen, Azure Artifact Signing (maintainers) |
| **[Publishing](docs/PUBLISHING.md)** · **[Changelog](CHANGELOG.md)** · **[Security](SECURITY.md)** | Releases, history, and the security model |

The docs site, with a copy button on every command: [ymmiah.github.io/AutoMotoAI](https://ymmiah.github.io/AutoMotoAI/).

## Contributing

Bugs and ideas: [GitHub Issues](https://github.com/ymmiah/AutoMotoAI/issues).
How to set up a dev environment, run tests, and the sign-off we need:
**[CONTRIBUTING.md](CONTRIBUTING.md)**.

## Licence

Copyright (C) 2025-2026 Yasin Mohammed Miah. Mewlith is dual-licensed:

- **Free under [AGPL-3.0-only](LICENSE)** (see [NOTICE](NOTICE)) for personal,
  educational and open-source use. If you change it and run it as a service for
  others, you must offer them your source. The in-app **Source code** link does
  this (`MEWLITH_SOURCE_URL` for a modified copy).
- **[Commercial licence](COMMERCIAL-LICENSE.md)** if you want to use, embed,
  modify or host it in a closed-source or commercial product without the AGPL
  obligations. Contact via [ymmiah.com](https://ymmiah.com) or
  [GitHub](https://github.com/ymmiah).

Versions up to and including **5.6.0-beta.3** were released under MIT and stay
MIT for those copies. Contributions need a sign-off that allows commercial
licensing ([CONTRIBUTING.md](CONTRIBUTING.md#licence-of-contributions)).

## Credits

Built by **Yasin Mohammed Miah, Student of BCU, BSc Computing Top-Up (Hons)**.

[GitHub](https://github.com/ymmiah) · [LinkedIn](https://linkedin.com/in/ymmiah) · [ymmiah.com](https://ymmiah.com)

<br>

<div align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/readme/footer-static.webp">
    <img src="docs/assets/readme/footer.webp" alt="Mew, the Mewlith cat, walks across a glowing hexagon floor under the words Build. Automate. Evolve." width="100%">
  </picture>
</div>

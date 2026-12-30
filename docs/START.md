# Start here: pick your device

> This guide is for **Mewlith 5.7.4**, the current stable release
> ([GitHub release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.4)).
> On Windows, the recommended install is the [Microsoft Store](https://apps.microsoft.com/detail/9N9J7FLSSFG8)
> (the Store package follows the GitHub release and may lag briefly).

Every code box has a **copy button** in its top-right corner. Click it, then paste with **Ctrl+V** (Mac: **⌘+V**).

**Mewlith** — Build. Automate. Evolve. **AutoMoto** is the AI agent by Mewlith, and it runs on your own
computer: it researches the web, works on your documents and files, remembers what matters and asks before
every risky step. Mewlith is at [mewlith.com](https://mewlith.com). On Windows, Microsoft signs the Store
copy, so Windows does not show an unknown-publisher warning. The Store package follows the GitHub release,
so it may still show an earlier version for a short time; the direct installers on the GitHub release are
5.7.4 now (published 28 December 2026).

## What's new in 5.7.4

5.7.4 is a patch release after 5.7.3 (pull requests #222 and #225). The full list, with checksums, is in the
[5.7.4 release notes](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.4) and the
[CHANGELOG](https://github.com/ymmiah/AutoMotoAI/blob/main/CHANGELOG.md).

* **The model you choose is used.** The Model menu in the chat box lists real models and sends your choice.
* **FreeLLMApi.** Connect a FreeLLMApi gateway in Settings > AI models and pick it in the chat model menu.
* **Free public AI.** Kilo AI Gateway, OVH AI Endpoints, LLM7.io and AI Horde can answer with no sign-up and no
  key, once you say yes to them. They may keep what you send, so don't send private information.
* **One chat box.** The desktop app and the browser share one chat screen and one composer.

## What's new in 5.7.3

5.7.3 is a patch release after 5.7.2 (pull requests #217, #218, #219, #220 and #221).
The full list, with checksums, is in the
[5.7.3 release notes](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.3) and the
[CHANGELOG](https://github.com/ymmiah/AutoMotoAI/blob/main/CHANGELOG.md).

* **Faster replies that stream.** Assistant and agent replies appear while they are being written, and
  Stop ends a reply part-way. A plain general-knowledge question takes a fast path with no tools; the
  model can still ask for its tools when it needs them.
* **Slow models are no longer cut off.** Timeouts now measure silence, not the whole reply, and the
  local model wait defaults to 120 seconds.
* **API Forge.** Turn a browser network capture (`.har` file) into a typed Python or TypeScript client
  and a reusable Skill, with secrets scrubbed before anything is saved or sent to an AI.
* **Enterprise licensing, optional.** Organisations can activate a signed Enterprise licence in
  Settings, verified offline. No existing free feature is locked.
* **Known limits:** the direct Windows `.exe` / `.msi` are still unsigned (SmartScreen may warn; the Store
  copy is signed) and the macOS `.dmg` is still not notarised.

## What's new in 5.7.2

5.7.2 is a patch release after 5.7.1 (pull requests #208, #209, #210, #211 and #212).
The full list, with checksums, is in the
[5.7.2 release notes](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.2) and the
[CHANGELOG](https://github.com/ymmiah/AutoMotoAI/blob/main/CHANGELOG.md).

* **Faster replies and resumable downloads.** Online and offline replies stream more smoothly, and model or
  engine downloads can resume instead of starting over after a drop.
* **Quiet in-app engine updates.** Local engine updates run inside Mewlith without flashing terminal
  windows, and silent upgrades keep your existing local engine.
* **Stronger Mewlith Doctor and clearer errors.** Mewlith Doctor can diagnose and repair more setup issues,
  and error cards explain what happened with direct action buttons.
* **Safer external links and clean uninstall.** Mewlith asks before opening an external website in your
  browser, and uninstalling offers a clean removal.
* **Microsoft Store listing compliance.** The Store search terms now use only generic words (Store policy 10.1.3).
* **Known limits:** the direct Windows `.exe` / `.msi` are still unsigned (SmartScreen may warn; the Store
  copy is signed) and the macOS `.dmg` is still not notarised.

## What's new in 5.7.1

5.7.1 is a patch release after 5.7.0 (pull requests #203 and #204) fixing the composer and offline AI.
The full list, with checksums, is in the
[5.7.1 release notes](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.1) and the
[CHANGELOG](https://github.com/ymmiah/AutoMotoAI/blob/main/CHANGELOG.md).

* **Microphone and Send buttons no longer overlap**, even with a wide docked preview, the Workbench open,
  zoom, or a narrow window; a microphone that fails or is denied resets instead of sticking.
* **Offline Chat and Assistant no longer fake success.** A model that fails to load says so, with a reason
  and next step — no stale plan, no "Done", no cloud-key referral when you asked for local AI. A plain
  greeting is answered directly, without planning.
* **Mewlith Doctor ships in the installers.** The Windows `.exe` and `.msi` add a **Mewlith Doctor**
  Start-menu shortcut, and VS Code gains a **Run Offline AI Doctor** command. The MSIX package has no
  second Start tile yet, and Linux and macOS have no Doctor launcher entry yet.
* **Model setup is easier:** copyable model and API-key links, test before selecting, Z.ai defaults to its
  free Flash models, and downloads retry instead of failing on rate limits.
* **Known limits:** the direct Windows `.exe` / `.msi` are still unsigned (SmartScreen may warn; the Store
  copy is signed) and the macOS `.dmg` is still not notarised.

## What's new in 5.7.0

5.7.0 is the stable release after 5.6.2 (pull requests #179 to #199). The full list, with checksums, is in the
[5.7.0 release notes](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.0) and the
[CHANGELOG](https://github.com/ymmiah/AutoMotoAI/blob/main/CHANGELOG.md).

* **Linux desktop app.** AppImage, `.deb` and `.rpm` downloads for x64 and Arm64 (for example a Raspberry Pi 5),
  attached to the GitHub release. See [C3](#c3-linux-desktop-app).
* **macOS desktop app, and self-update on macOS and Linux.** Unsigned `.dmg` installers for Apple Silicon and
  Intel; from 5.7.0 the Mac app and the Linux AppImage update themselves. `.deb` and `.rpm` copies do not
  self-update: the app shows the `apt` or `dnf` command instead. See [C1](#c1-mac-desktop-app-unsigned).
* **Branded update window.** A small window with the Mewlith cat and a progress ring shows checking, update
  available, downloading, installing, restarting, up to date, Store-managed, and errors with **Retry**, in light
  and dark and with reduced motion respected.
* **First-run disclaimer and a calmer launch.** The installers' licence page and the first launch show a
  disclaimer with an "I agree" box, shown again only when its text version changes. The disclaimer text is a
  draft that still needs a lawyer's review.
* **Mewlith free router.** **Settings → AI providers → Free AI** lists verified free providers (each row sourced
  to the provider's own page; unclear limits are marked unverified), keeps keys in your operating system's
  keychain, and switches to the next provider when one runs out or fails, after a one-time consent. A job that
  starts on a free or local provider never moves to a paid one unless you tick that provider "Allowed to use
  paid".
* **Settings: easy setup and testing.** The recommended order is Offline AI, then Free AI, then your other
  providers. Each provider has a status dot, a **Test** button, **Test all** and drag-to-reorder, plus a short
  note saying what it is, whether it runs here or in the cloud, whether it is free, a free tier, a trial or
  paid, and whether it needs a key. Offline AI leads with models recommended for this computer, and **Test
  offline AI** shows the seconds taken and tokens per second.
* **AI models and Video & media settings.** Pick which AI or model does which job, including a custom
  OpenAI-compatible endpoint and the LM Studio, llama.cpp and Ollama addresses. Make a video uses the built-in
  offline AI as its planner by default.
* **Offline AI picks the best build for your graphics card.** It tries CUDA, ROCm, Metal, OpenCL or Vulkan builds
  in a fixed order for the detected card and driver, skips and remembers any that fail, then falls back to the
  CPU build and smaller models. **Settings** has a Processor switch (Automatic, GPU, CPU) and an Advanced list
  of backends.
* **Make a video: multi-language voice with recommendation cards.** Language detection, a language picker,
  per-line language tags and caption fonts. Each picked language gets a card with the recommended voice, what it
  is (engine, size, offline or online, licence), why it was picked, collapsed "Other options" and "Not used"
  lists, and copy buttons. The ranking is fixed: licence is a hard gate, offline before online, installed
  before download, smaller download, graphics-card fit, then catalogue order.
* **Make a video: transitions, editor layout and drag and drop.** The preview plays every transition the export
  applies (dissolve, fades, wipes and slides), the Transitions tab is on phones and tablets, and drag and drop
  works in the desktop app: drag from Your media to a track, several items at once, files from the computer,
  titles and transitions.
* **No more fake "done" answers.** Mewlith keeps a ledger of what its tools really did and opens every file a
  tool produced to check it. A claimed file that does not exist or does not open sends the answer back to the AI
  with the real results; if the AI still claims it, the answer is shown with a **Not verified** banner and each
  unbacked line marked *(unverified)*.
* **Files made appear as cards in the chat**, with an icon, name, type, size and a **Checked** mark, plus
  **Preview**, **Open**, **Save as…**, **Show in folder** and a copy button for the path. **Open** never runs
  programs, scripts or macro files: it shows a safety warning instead.
* **Mewlith Doctor.** A read-only health, system and security check for an installed Mewlith, with PASS / WARN /
  FAIL, a one-line fix and a copyable command for each problem. By default it changes nothing, uploads nothing
  and redacts keys. See [Mewlith Doctor](DOCTOR.md).
* **VS Code extension** updated to 5.7.0 (see [D](#d-vs-code)); its build tooling was updated to clear security
  advisories.

## Which file do I need?

| You have | Download |
|---|---|
| **Windows 10/11** (recommended) | [Get it from Microsoft](https://apps.microsoft.com/detail/9N9J7FLSSFG8) — signed by Microsoft, no unknown-publisher warning |
| Windows, advanced (`.exe`, just for you, no admin) | [`Mewlith-Setup-5.7.4-Windows-x64.exe`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-Setup-5.7.4-Windows-x64.exe) — may show a SmartScreen warning until signed |
| Windows, advanced (`.msi`, IT / company PCs) | [`Mewlith-5.7.4-Windows-x64.msi`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Windows-x64.msi) — may show a SmartScreen warning until signed |
| **Mac** (Apple Silicon, M1–M4) | [`Mewlith-5.7.4-macOS-arm64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-macOS-arm64.dmg) — unsigned, see [C1](#c1-mac-desktop-app-unsigned) |
| **Mac** (Intel) | [`Mewlith-5.7.4-macOS-x64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-macOS-x64.dmg) — unsigned, see [C1](#c1-mac-desktop-app-unsigned) |
| **Linux** AppImage (x64 / Arm64) | [`Mewlith-5.7.4-Linux-x86_64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-x86_64.AppImage) · [`Mewlith-5.7.4-Linux-aarch64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-aarch64.AppImage) |
| **Linux** `.deb` (x64 / Arm64) | [`Mewlith-5.7.4-Linux-amd64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-amd64.deb) · [`Mewlith-5.7.4-Linux-arm64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-arm64.deb) |
| **Linux** `.rpm` (x64 / Arm64) | [`Mewlith-5.7.4-Linux-x86_64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-x86_64.rpm) · [`Mewlith-5.7.4-Linux-aarch64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-aarch64.rpm) |
| **VS Code** | [`Mewlith-5.7.4-VSCode.vsix`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-VSCode.vsix) |
| **Command line** (Python, any OS) | [`mewlith-5.7.4-py3-none-any.whl`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/mewlith-5.7.4-py3-none-any.whl) |
| **Phone or tablet** | No store app yet (Android and iOS apps are under development): sign in from the browser, see [B](#b-phone-or-tablet-android-and-iphone) |

You can ignore the other files on the release page: `.sig` files and `latest.json` are used by the app's
automatic updates, `SHA256SUMS.txt` lists checksums, and `mewlith-5.7.4.tar.gz` is the Python source package.

## Which one are you?

| I have… | Go to |
|---|---|
| A **Windows 10 or 11** PC or laptop | [A. Windows PC](#a-windows-pc) |
| An **Android phone** or an **iPhone / iPad** | [B. Phone or tablet](#b-phone-or-tablet-android-and-iphone) |
| A **Mac** | [C1. Mac desktop app](#c1-mac-desktop-app-unsigned) |
| A **Linux** computer | [C3. Linux desktop app](#c3-linux-desktop-app) or [C2. Command-line engine](#c2-command-line-engine-mac-or-linux) |
| An **Android** phone or an **iPhone** | Apps under development: use the browser (see the phone section) |
| **VS Code** (the code editor) | [D. VS Code](#d-vs-code) |
| More than one of these | [E. One account on every device](#e-one-account-on-every-device) |
| I run the server for other people (Yasin, teachers, admins) | [F. For admins](#f-for-admins-running-the-account-server) |
| Something isn't working | [G. Help, it's not working](#g-help-its-not-working) |

**Two words you'll see:**

* **Account**: a username and password on a **Mewlith server** that someone runs (often your admin, teacher or
  Yasin). Your chats and files are saved **on that server**, so you see them on every device. You don't need your own
  AI key.
* **Local mode**: Mewlith runs **only on your own computer**, with no account. Local mode is available without an
  account once you add your own free AI key, or download a free AI model that runs on your computer with no key
  and no internet: see [Offline AI](OFFLINE.md). Until you do one of those, it has no AI to answer with.
  Phones can't use Local mode.

---

## A. Windows PC

You need Windows 10 or 11 (64-bit) and the internet.

### A1. Install from the Microsoft Store (recommended)

1. Open **[Get it from Microsoft](https://apps.microsoft.com/detail/9N9J7FLSSFG8)**
   (Store listing [Mewlith](https://apps.microsoft.com/detail/9N9J7FLSSFG8), ID `9N9J7FLSSFG8`).
2. Click **Get** or **Install**.
3. Open **Mewlith** from the Start menu. The window title says **Mewlith**.

Microsoft signs the Store copy, so Windows does not show an unknown-publisher warning. The Store also updates
the app for you.

### A2. Advanced: direct installer (may show a SmartScreen warning until signed)

Use this only if you cannot use the Microsoft Store.

1. Open the **[v5.7.4 GitHub release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.4)**.
2. Scroll down to **Assets**.
3. Click **`Mewlith-Setup-5.7.4-Windows-x64.exe`** to download it. It installs just for you and doesn't
   need an admin password.

   *(The other installer, `Mewlith-5.7.4-Windows-x64.msi`, is for school or work IT and needs admin rights.)*

   If **Edge** says the file *isn't commonly downloaded*, click **⋯ → Keep → Show more → Keep anyway**.

4. **Optional safety check:** make sure the download wasn't changed on the way. Open **PowerShell** (Start menu → type
   *PowerShell* → open it) and paste:

   ```powershell
   (Get-FileHash "$HOME\Downloads\Mewlith-Setup-5.7.4-Windows-x64.exe").Hash
   ```

   Compare the result with the line for that file in `SHA256SUMS.txt` on the same release page.

5. Double-click the file in your **Downloads** folder. A blue box may say **"Windows protected your PC"**.
   That can happen for a direct GitHub installer until it is Authenticode-signed. It does not mean a virus was
   found. Click **More info**, then **Run anyway**. If you're not sure, use the Store instead, or do the safety
   check above, or ask an adult or your IT person. ([Why](WINDOWS-DISTRIBUTION.md).)
6. The installer opens. Click **Next** / **Install**, then **Finish**. It takes a few seconds. If the PC doesn't
   have **WebView2** (Windows 11 always has it), the installer downloads it for you.
7. Open **Mewlith** from the Start menu.

![The sign-in screen on Windows](gui-guide/66-windows-sign-in.png)

### A3. Choose: account or Local mode

The first screen has two boxes. **Pick one:**

* Someone gave you a **server address, username and password** → do **A4 (account)**.
* You want to use Mewlith **only on this PC** with your own free AI key → do **A5 (Local mode)**.

### A4. Sign in to your account

1. **Server address**: type what your admin gave you, e.g. `https://mewlith.example.org`.
   It must start with `https://`. (Plain `http://` only works for a server on the same PC.)
2. **Username** and **Password**: type yours.
3. Optional: click **This device's name** and type a name you'll recognise, like *Sam's laptop*.
4. Click **Sign in**.

![Filling in the sign-in screen](gui-guide/60-app-sign-in.png)

You're in. Your chats are in the list on the left.

![Signed in](gui-guide/61-app-signed-in.png)

* Your password is sent once to the server and **never saved** on the PC.
* The app keeps a **device key** in Windows Credential Manager, so next time it opens straight into your account.
* You **don't need an AI key**. The server has one.
* Start chatting: jump to **[A6](#a6-your-first-chat)**.

### A5. Local mode (no account, just this PC)

Local mode needs the **Mewlith engine** on your PC, and the engine needs **Python 3.11 or newer**.
You don't have to install Python yourself: the installer offers to do it. Here is exactly what happens:

**Steps 1 and 2: Python and the engine.** In the app, click **Install the local engine**. A **PowerShell window** opens and
runs Mewlith's official installer, which comes inside the app:

* It looks for Python 3.11 or newer. If there isn't one, it asks **"Install Python 3.13.17 now?"**. Type **y**
  and it downloads Python from python.org, checks its fingerprint (SHA-256) and its Python Software Foundation
  signature, and installs it just for your user: no admin rights, and your PATH isn't changed.
  Type **n** if you'd rather install Python yourself (`winget install -e --id Python.Python.3.13 --scope user`).
* It installs the engine that came with the app (or downloads the matching one from GitHub) and checks its
  fingerprint (SHA-256) before installing it.
* It installs into `%LOCALAPPDATA%\mewlith`, without admin rights.
* It may ask whether to install **optional tools** (LibreOffice, PDF tools, 7-Zip, PHP) with winget.
  Type **y** for yes or **n** for no. You can say no.
* It creates your private settings file `%USERPROFILE%\.mewlith\.env`.
* When it says **Done**, close that PowerShell window.

**Step 3: add a free AI key.** Mewlith needs one AI key in Local mode, or skip the key and download a model in **Settings → Offline AI** to work with no key and no internet.

1. Go to <https://build.nvidia.com>, sign in (it's free) and click **Get API Key**. Copy the key (it starts with
   `nvapi-`). *Kids: ask an adult to help with this step.*
2. Open your settings file. Paste this into PowerShell:

   ```powershell
   notepad "$env:USERPROFILE\.mewlith\.env"
   ```

3. Add this line, with **your** key instead of the example, then **save** (Ctrl+S) and close Notepad:

   ```text
   NVIDIA_API_KEY=nvapi-paste-your-key-here
   ```

Other free keys (Gemini, Groq, OpenRouter) work too: [INSTALL.md → free AI key](INSTALL.md#2-get-a-free-ai-key).
**Never** share your key or paste it into a chat.

**Step 4: start.** Click **Start local mode**. Mewlith starts on your PC and opens. When you close the window,
Mewlith stops too. If you added the key while Mewlith was running, close the app and open it again.

![Local mode on Windows](gui-guide/67-windows-local-mode.png)

### A6. Your first chat

1. Click in the box at the bottom that says **Give Mewlith a goal…**
2. Type something, e.g. *Explain photosynthesis in 3 short sentences*, and press **Enter**.
3. If AutoMoto wants to do something risky (like run a command), it shows **Approve / Deny**. Read it, then
   choose.

More about every page: [GUI guide](GUI-GUIDE.md) (from section 5).

### A7. Switching, updates and signing out

* **Back to the first screen** (switch between account and Local mode): menu **Mewlith → Sign-in screen /
  switch mode**, or press **Ctrl+Shift+H**.
* **Updates:** the app checks for a newer version when it starts and shows the branded update window (the
  Mewlith cat with a progress ring). Click to install and it restarts by itself. To check yourself:
  **Mewlith → Check for updates…**. Every update is signed, and the app refuses one that isn't. The Microsoft
  Store copy is updated by the Store instead.
* **Sign out on this PC:** **Mewlith → Sign out of this device**.

### A8. Uninstall

1. Open **Settings → Apps → Installed apps**.
2. Find **Mewlith** → **⋯** → **Uninstall**.

Your account and its chats stay on the server. If you used Local mode, your chats stay in `%USERPROFILE%\.mewlith`.
To also remove the local engine, paste this into PowerShell **before** uninstalling the app:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Mewlith\resources\install.ps1" -Uninstall
```

---

## B. Phone or tablet (Android and iPhone)

There's **no phone app in a store yet** (and no Android or iPhone app download). On a phone you use Mewlith
**in the web browser**, signed in to your **account**. You need the **server address**, **username** and
**password** from your admin.

### B1. Sign in

1. Open **Chrome** (Android) or **Safari** (iPhone/iPad).
2. Type the **server address** in the address bar, e.g. `https://mewlith.example.org`, and go.
3. Type your **username** and **password**, then tap **Sign in**.
   *(Got an invite link instead? Open it, tap **Create account**, pick a username and password.)*

<img src="gui-guide/70-phone-sign-in.png" width="260" alt="Signing in on a phone"> <img src="gui-guide/71-phone-home.png" width="260" alt="Mewlith on a phone after signing in">

4. Tap **☰** (top left) for the menu. Your chats from the PC are there too.

<img src="gui-guide/72-phone-menu-same-chats.png" width="260" alt="The phone menu with the same chats as the PC"> <img src="gui-guide/62-app-same-chat-phone.png" width="260" alt="A chat made on the PC, open on the phone">

### B2. Put it on your home screen (like an app)

**Android (Chrome):**

1. With Mewlith open, tap **⋮** (three dots, top right).
2. Tap **Add to Home screen**. (Some phones say **Install app** or **Create shortcut**.)
3. Tap **Add**.

**iPhone or iPad (Safari):**

1. With Mewlith open, tap the **Share** button (a square with an arrow pointing up). On newer iPhones it may be
   inside the **⋯** menu.
2. Scroll down and tap **Add to Home Screen**.
3. Tap **Add**.

Now there's a Mewlith icon on your home screen. It opens the website in the browser. It isn't a real app, and it
needs the internet.

### B3. What's different on a phone

* **Same account, same chats and files** as the PC and the Windows app.
* Your **usage time** (e.g. 60 minutes a day) is shared by all your devices. **Account** shows what's left.
* On the shared server the agent can search the web and work on Office, data and archive files. It **can't run
  commands or control a computer**. That's for Local mode on a PC.
* Uploads up to 20 MB each (your admin can change this).

### B4. Putting your own app on the iPhone

The phone page above is for *using* Mewlith. To *make* an iPhone app, you do it from a Windows PC, a Mac, or a Linux computer, then install it on the phone. Step by step: [iPhone apps](IOS.md).

On the iPhone itself:

1. Open **Settings**.
2. Tap **Privacy & Security**.
3. Tap **Developer Mode** and turn it on. The phone may restart.
4. Plug the phone into the computer. Tap **Trust**.
5. There is no pretend iPhone on Windows or Linux. The app runs on this phone.

---

## C. Mac or Linux

### C1. Mac desktop app (unsigned)

The Mac app is an unsigned `.dmg` from [GitHub Releases](https://github.com/ymmiah/AutoMotoAI/releases/latest)
(5.7.0 and later). Pick the file that matches your Mac:

* Apple Silicon (M1, M2, M3, M4):
  [`Mewlith-5.7.4-macOS-arm64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-macOS-arm64.dmg)
* Intel:
  [`Mewlith-5.7.4-macOS-x64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-macOS-x64.dmg)

1. Open the `.dmg` and drag **Mewlith** into **Applications**.
2. The first time you open it, Finder may say the app can't be opened because it is from an unidentified
   developer. That is expected: this build is not signed or notarised with Apple. In Finder, **right-click**
   (or Control-click) **Mewlith** and choose **Open**, then click **Open** again. Or go to **System Settings →
   Privacy & Security** and click **Open Anyway**.
3. If macOS still will not open it, paste this in **Terminal**:

```bash
xattr -dr com.apple.quarantine /Applications/Mewlith.app
```

From 5.7.0 the Mac app updates itself from the signed update on the release. A Mac that has 5.6.2 or older has no updater, so download the 5.7.4 `.dmg` once and replace the app in Applications.
The command-line engine in [C2](#c2-command-line-engine-mac-or-linux) still works if you prefer the browser.

### C3. Linux desktop app

From 5.7.0, [GitHub Releases](https://github.com/ymmiah/AutoMotoAI/releases/latest) has three
Linux files for x64 PCs and for Arm64 (for example a Raspberry Pi 5). Pick one:

* **AppImage**, any distro:
  [`Mewlith-5.7.4-Linux-x86_64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-x86_64.AppImage)
  (Arm64: [`Mewlith-5.7.4-Linux-aarch64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-aarch64.AppImage)).
  Updates itself.
* **Ubuntu, Debian, Mint**:
  [`Mewlith-5.7.4-Linux-amd64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-amd64.deb)
  (Arm64: [`Mewlith-5.7.4-Linux-arm64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-arm64.deb)).
* **Fedora, RHEL, openSUSE**:
  [`Mewlith-5.7.4-Linux-x86_64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-x86_64.rpm)
  (Arm64: [`Mewlith-5.7.4-Linux-aarch64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-aarch64.rpm)).

AppImage (run it from the folder you downloaded it to):

```bash
chmod +x Mewlith-*-Linux-*.AppImage
./Mewlith-*-Linux-*.AppImage
```

.deb:

```bash
sudo apt install ./Mewlith-*-Linux-*.deb
```

.rpm:

```bash
sudo dnf install ./Mewlith-*-Linux-*.rpm
```

To update a `.deb` or `.rpm` copy, download the newer file and run the same command. If an AppImage will not
start on an older distro, install FUSE 2 (Ubuntu: `sudo apt install libfuse2`).

### C2. Command-line engine (Mac or Linux)

On a Mac or Linux you can also:

* **Use your account in the browser.** Open the server address in Safari, Chrome or Firefox and sign in, like on a
  phone ([B1](#b1-sign-in)).
* **Install the Mewlith engine on the computer** (like Local mode) and use it in your browser:

1. Open **Terminal**.
2. Get Python and Git. On a **Mac** (needs [Homebrew](https://brew.sh)):

   ```bash
   brew install python@3.12 git
   ```

   On **Ubuntu / Debian Linux**:

   ```bash
   sudo apt install python3 python3-venv git
   ```

3. Download Mewlith:

   ```bash
   git clone https://github.com/ymmiah/AutoMotoAI
   ```

4. Go into the folder:

   ```bash
   cd AutoMotoAI
   ```

5. Install the 5.7.4 engine:

   ```bash
   ./scripts/install.sh --version 5.7.4
   ```

6. Add your free AI key (see [A5 Step 3](#a5-local-mode-no-account-just-this-pc) for getting one). Open the
   settings file. On a **Mac**:

   ```bash
   open -e ~/.mewlith/.env
   ```

   On **Linux**:

   ```bash
   nano ~/.mewlith/.env
   ```

   Add `NVIDIA_API_KEY=nvapi-…` with your key and save.
7. **Open a new Terminal window** (so it finds the new `mewlith` command), then start Mewlith:

   ```bash
   mewlith serve
   ```

   Your browser opens Mewlith by itself. Stop it with **Ctrl+C** in Terminal.

Every option (Fedora, Arch, Apple Silicon, start at login, Docker): [INSTALL.md](INSTALL.md).

---

## D. VS Code

The VS Code panel talks to Mewlith **running on the same computer** (Local mode or `mewlith serve`). It doesn't
sign in to a shared account server.

1. Install Mewlith on the computer first: Windows → [A5](#a5-local-mode-no-account-just-this-pc) Steps 1–3 (or
   [INSTALL.md](INSTALL.md#3-windows-1011)), Mac/Linux → [C](#c-mac-or-linux).
2. Download **`Mewlith-5.7.4-VSCode.vsix`** from the
   [v5.7.4 release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.4) (Assets).
3. Install it. In a terminal, in your **Downloads** folder:

   ```bash
   code --install-extension Mewlith-5.7.4-VSCode.vsix
   ```

   (Or in VS Code: **Extensions → ⋯ → Install from VSIX…** and pick the file.)
4. Start Mewlith (Local mode in the Windows app, or `mewlith serve`), then click the **Mewlith** icon in VS
   Code's left bar.

More: [GUI guide § 18](GUI-GUIDE.md#18-vs-code-panel-and-commands).

---

## E. One account on every device

**How it works:** your chats, files, memory and usage time are stored **on the Mewlith server**, not on the
device. Every device that signs in with the **same username** sees the same things. A chat started on the PC
shows up on the phone. A question asked on the phone shows up in the Windows app (press **Ctrl+R** to refresh).

![A question asked on the phone, seen in the Windows app](gui-guide/65-app-sees-phone-message.png)

**See every device signed in:** open **Account** (left menu) → **My devices**. *this one* is the device you're
holding.

![Account → My devices](gui-guide/63-app-my-devices.png)

On a phone it's the same page: **☰ → Account**, scroll to **My devices**.

<img src="gui-guide/73-phone-my-devices.png" width="260" alt="My devices on a phone">

**Lost a phone or laptop?**

1. On any other device, sign in and open **Account → My devices**.
2. Find the lost device and click **Sign out**. It's signed out straight away.
3. To be extra safe, **change your password** (also on the Account page). That signs out **every** other device.

Local mode is different: it keeps everything on that one PC and isn't part of your account.

---

## F. For admins (running the account server)

People can only sign in once someone runs a **Mewlith account server** (hosted mode). Free ways to run one, step
by step: **[HOSTING.md](HOSTING.md)** and [INSTALL.md § 7](INSTALL.md#7-host-it-for-other-people). Use HTTPS
(Cloudflare Tunnel or Caddy), because the Windows app refuses `http://` servers that aren't on the same PC.

> **Run 5.7.4 on the server.** The Windows app's sign-in uses features that are new in 5.6.0, so the server
> needs 5.6.0 or newer; 5.7.4 is the current stable release. A 5.5.0 server works in browsers but **not** in
> the app.

**Make accounts** (on the server, where `MEWLITH_DATA_DIR` points to the server's data). Create a user (it asks
for a password twice):

```bash
mewlith admin create amira
```

Or make an **invite code** that one person can use within 7 days to create their own account:

```bash
mewlith admin invite --uses 1 --days 7
```

Send them the link `https://<your-server>/?invite=<code>`. In the browser: **Admin → Invite codes → Create invite**.

![Creating an invite in the Admin page](gui-guide/37-admin-invite-link.png)

**Give more time:** 30 extra minutes for today's period:

```bash
mewlith admin bonus amira 30
```

Change someone's daily allowance to 2 hours:

```bash
mewlith admin quota amira --minutes 120
```

Or in the browser: **Admin → Users → + Bonus / Quota** ([GUI guide § 20](GUI-GUIDE.md#20-admin-panel-bonus-time-unlimited-suspend-reset-defaults)).

**Sign out someone's lost device:** **Admin → Signed-in apps → Sign out**.

![Admin → Signed-in apps](gui-guide/64-admin-signed-in-apps.png)

**Put your server address into the Windows app** so people don't have to type it. Set the repository variable once
(GitHub CLI, signed in as the repo owner):

```bash
gh variable set MEWLITH_DEFAULT_SERVER --body "https://mewlith.example.org" --repo ymmiah/AutoMotoAI
```

The **next** app build has it filled in. People can still change it. Already-released installers
keep an empty box.

---

## G. Help, it's not working

**Windows app**

| Problem | Fix |
|---|---|
| "Windows protected your PC" (GitHub `.exe`/`.msi` only) | Prefer the [Microsoft Store](https://apps.microsoft.com/detail/9N9J7FLSSFG8). Or **More info → Run anyway** ([why](#a2-advanced-direct-installer-may-show-a-smartscreen-warning-until-signed)). |
| *"Use https:// - your password and device key must not travel unencrypted"* | The address starts with `http://`. Use the `https://` address from your admin (try it in a browser first). |
| *"Network error …"* or *"the server answered …"* | Check the address and your internet. Open the address in a browser: you should see the Mewlith sign-in page. |
| *"wrong username or password"* | Check Caps Lock. Ask your admin to reset it (`mewlith admin passwd <name>`). |
| *"That address is not a Mewlith account server (hosted mode is off, or it is older than 5.6)"* | Sign-in works in a browser but not in the app: the server needs 5.6.0 or newer (5.7.4 is current). Ask the admin ([F](#f-for-admins-running-the-account-server)). |
| *"too many sign-in attempts - wait 15 minutes"* | Wait 15 minutes, then try again carefully. |
| *"this device was signed out - sign in again"* | Someone signed this PC out in **My devices**, or the password changed. Sign in again. |
| *The local engine is not installed yet* | Do [A5](#a5-local-mode-no-account-just-this-pc) Steps 1–2. |
| The engine install says Python is missing | Click **Install the local engine** again and type **y** when it offers to install Python, or install it yourself with `winget install -e --id Python.Python.3.13 --scope user`, **close** PowerShell, then try again. |
| Local mode opens, but the AI doesn't answer | Add a key (A5 Step 3), then close and reopen the app. Menu **Help → Open the local engine log** shows what happened. |
| *"NVIDIA NIM: the key was rejected (403)"* | The key is wrong or expired. Make a new one at <https://build.nvidia.com> (**Get API Key**), replace the `NVIDIA_API_KEY=` line in your settings file (A5 Step 3), then close and reopen the app. |
| *"model not available to this key (404) - tried …"* (or `nim: NotFoundError: Error code: 404`) | The key works, but NVIDIA doesn't let it use those models. Mewlith tries other models by itself. To see which ones answer, open **Settings → Test keys** (or run `mewlith doctor`), then put the suggested line, e.g. `NIM_MODEL=openai/gpt-oss-20b`, in your settings file. |
| *"503 = provider busy … retried 2 times"* (or `InternalServerError: Error code: 503`) | The AI company's servers are overloaded. It's not your key. Mewlith already waited and tried other models. Try again in a minute. |
| *"All AI providers failed"* with only one key | Add a second **free** key so one company can't stop you: Gemini (<https://aistudio.google.com/apikey>, `GEMINI_API_KEY=`) or Groq (<https://console.groq.com/keys>, `GROQ_API_KEY=`). |
| Local mode opens a Mewlith you started yourself | If something already runs on port 8765 (e.g. `mewlith serve`), the app opens that one instead of starting a second. |
| Stuck on a page | **Ctrl+R** reloads. **Ctrl+Shift+H** goes back to the first screen. |

**Phone**

| Problem | Fix |
|---|---|
| The page doesn't open | Check the address (with `https://`) and your internet. Your phone can't open `127.0.0.1`; that's only the PC itself. |
| *"Usage limit reached …"* | Your time for today is used up, on all devices together. Wait for the reset (shown on **Account**) or ask the admin for bonus time. |
| Signed out by itself | Someone signed this device out in **My devices**, or the password changed. Sign in again. |
| No "Add to Home Screen" | Android: use **Chrome**. iPhone: use **Safari**, then look in the **Share** menu (or the **⋯** menu). |

**Mac / Linux**

| Problem | Fix |
|---|---|
| `mewlith: command not found` | Open a **new** Terminal window. Or run `~/.local/bin/mewlith serve`. |
| *Python 3.11 or newer is needed* | On Windows, run the installer again and type **y** to let it install Python. On a Mac or Linux, install Python (step 2 in [C](#c-mac-or-linux)), then run the installer again. |
| The browser didn't open | Run `mewlith open --print` and open the link it prints. |

More fixes: [INSTALL.md § 11](INSTALL.md#11-troubleshooting) and [GUI guide § 22](GUI-GUIDE.md#22-troubleshooting).
Still stuck? Open an issue: <https://github.com/ymmiah/AutoMotoAI/issues> (never paste keys or passwords there).

---

**Mewlith** — Build. Automate. Evolve. · [mewlith.com](https://mewlith.com) ·
[Privacy policy](https://mewlith.com/PRIVACY.html) · AutoMoto is the AI agent by Mewlith.
Mewlith is free and open source under the
[AGPL-3.0-only licence](https://github.com/ymmiah/AutoMotoAI/blob/main/LICENSE); a
[commercial licence](https://github.com/ymmiah/AutoMotoAI/blob/main/COMMERCIAL-LICENSE.md) is also available.

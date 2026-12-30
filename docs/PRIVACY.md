# Privacy policy

*Mewlith (all editions: Windows app, Microsoft Store app, web interface, VS Code extension, Python engine).
Last updated: 30 December 2026.*

**In short:** Mewlith has **no telemetry, no analytics and no advertising**. The project (Yasin Mohammed Miah)
does **not** receive your chats, files or keys. The app only sends data to services **you** choose: the AI provider
you add a key for, the free public AI services you choose to turn on, the web pages a task opens, the connectors you
set up, and the account server you sign in to.

This program will not transfer any information to other networked systems unless specifically requested by the
user or the person installing or operating it. One exception: the desktop app checks for updates automatically
a few seconds after it starts, contacting raw.githubusercontent.com (which sees your IP address and the app
version). Turn on offline mode, or set MEWLITH_NO_UPDATE_CHECK=1, to stop it.

## What the app handles

| Information | Where it's kept | Who receives it |
|---|---|---|
| Your messages, the files you attach or let a task use, and the results | on your computer (`~/.mewlith`), or on the account server you sign in to | the AI provider you chose, when you send a message or run a task |
| AI provider keys and connector tokens you type in | in browser-tab session storage, or in a plaintext `.env` file (`~/.mewlith/.env` or a project `.env` in the current folder). The Windows app keeps its sign-in token in the Windows Credential Manager | only the service the key belongs to |
| Account name and password (only if you use a Mewlith account server) | on that server; passwords are stored as salted scrypt hashes | the server operator (your admin, teacher or yourself) |
| Session IP address (only if you use a Mewlith account server) | on that server: stored with each signed-in session until it expires (7 days by default, `MEWLITH_SESSION_DAYS`), and as the last-seen address of each signed-in device until that device is removed | the server operator (your admin, teacher or yourself) |
| Memory, routines and settings | on your computer or your account server | nobody else |

The app doesn't ask for your location, contacts, health or payment information.

Memory facts are also picked out of your messages automatically by default and stored with your memory on your
computer (`~/.mewlith/memory.db`); turn this off with the `auto_memory` setting.

## What it connects to, and when

| Connection | When | What is sent |
|---|---|---|
| The AI providers **you** add a key for (NVIDIA NIM, Google Gemini, Groq, OpenRouter, OpenAI, Anthropic, Z.ai GLM, Moonshot Kimi) | when you chat or run a task | your messages and the files or tool results the task uses. **Their** privacy policies apply. |
| Z.ai GLM (`https://api.z.ai/api/paas/v4`, key `ZAI_API_KEY`) | when you add the key and chat or run a task | your messages and the files or tool results the task uses. **Their** privacy policy applies. |
| Moonshot Kimi (`https://api.moonshot.ai/v1`, key `KIMI_API_KEY` or `MOONSHOT_API_KEY`) | when you add the key and chat or run a task | your messages and the files or tool results the task uses. **Their** privacy policy applies. |
| **Free public AI**: Kilo AI Gateway (`ai-gateway.kilo.ai`), OVH AI Endpoints (`oai.endpoints.kepler.ai.cloud.ovh.net`), LLM7.io (`api.llm7.io`) and AI Horde (`oai.aihorde.net`, answered by volunteer-run computers) | only after you say yes to *Use free AI* (asked once on the home screen, and switchable in Settings → AI providers), or pick *Free Keyless* yourself in the chat model menu. Never while Offline only is on, and until you say yes the app does not contact them at all | your messages and the files or tool results the task uses, with no account or key. **These are public anonymous services that may keep or log what you send**, so do not send private information. Their own terms apply. |
| A local AI (Ollama, llama.cpp, LM Studio…) on your computer or home network | when you pick it | the same, but it never leaves your network |
| Web search (DuckDuckGo) and the web pages, feeds and developer sites (GitHub, Stack Exchange, Hacker News, Bluesky) a task opens | only when you ask for research or give a link | the search words or the page address |
| Connectors you set up (GitHub, Notion, Google Drive…) | only when you connect them and a task uses them | the request for that service, with the token you gave |
| Your Mewlith account server | while signed in | your chats and files, to the server address **you** entered |
| Update check (Windows app only): `raw.githubusercontent.com` | a few seconds after start, and when you click *Check for updates* | a normal web request (IP address, app version). `MEWLITH_NO_UPDATE_CHECK=1` turns it off. **The Microsoft Store edition doesn't do this**: the Store updates it. `github.com` is contacted only when you choose to install an update (the installer downloads from the GitHub release) or open the releases link yourself. |
| Microsoft WebView2 download (installer from GitHub only) | during installation, only if WebView2 is missing | Microsoft's own installer |
| Apple (App Store Connect) | only after you press **Send to Apple** on an iPhone app you approved | the app file, the store text you approved, and your API key, which goes only to Apple |
| A provisioning helper on this computer (`127.0.0.1`) | only while signing in to Apple for a device install, if you use that step | the helper runs on your machine. A remote one is used only if you turn that on yourself |
| Python, Python packages (python.org, PyPI, winget) | only when you click *Install the local engine* and agree | the package downloads |
| Offline AI downloads: the pinned llama.cpp engine from `github.com/ggml-org/llama.cpp` releases, and the model file from `huggingface.co` | only when you click *Download* in Settings → Offline AI | the download request. The engine's SHA-256 is checked against a pinned value, and the model arrives over HTTPS and must be a GGUF file. After that, offline chat sends nothing |
| A phone you connect for phone control (Android over `adb`, or an iPhone through a WebDriverAgent you started) | only after you turn phone control on for that phone | taps, typing and screen reads go to that phone only. Each action is written to `phone-audit.jsonl` in your data folder; typed text is logged only as its length. Hosted servers can't use phone control |

**If an AI provider fails**, Mewlith automatically re-sends the same messages to the next provider you have a key
for, until one answers — so a failed request can send your messages and attached files to a second provider's API
without asking you again. Free public AI is never part of this unless you turned it on.

**Offline mode** (Settings) switches all web and connector traffic off. It is on by default for a first install;
an existing install keeps the setting it already has. Data in transit to providers and servers uses
HTTPS where the service supports it (local AIs on your own network may use plain HTTP).

## The mewlith.com website

The website has no cookies, analytics or sign-up forms. Its own privacy page covers what its hosting providers see.
A draft is kept in [website/privacy.md](website/privacy.md).

## AI-generated content

Replies, documents and other output are made by the **AI model you choose** and can be wrong, incomplete or
inappropriate. Check important results. Actions that change files, run commands or contact other services ask for
your approval first. To report inappropriate or harmful output, open an issue at
<https://github.com/ymmiah/AutoMotoAI/issues> (choose *Report content*) or use the contact below.

## Your choices

* Use a **local AI** to keep everything on your own computer or network.
* Delete chats, memory and files in the app, or delete the `~/.mewlith` folder (on Windows,
  `%USERPROFILE%\.mewlith`). Uninstalling the app removes the app; your data folder stays until you delete it.
* Remove a key or connector in **Settings**; revoke it at the provider too if you like.
* On an account server, ask its operator to delete your account (admins can do it in the admin panel).

## Account servers run by others

If you sign in to a server that someone else runs, that person is responsible for the data on it. The project
doesn't run a public server and doesn't receive that data.

## Children

Mewlith isn't directed at children under 13 and doesn't knowingly collect their information.

## Microsoft Store

If you install the app from the Microsoft Store, Microsoft handles the download, installation, updates and any
reviews or crash reports under the [Microsoft Privacy Statement](https://privacy.microsoft.com/privacystatement).
The project only sees the totals Microsoft shows developers in Partner Center (for example, install counts).

## Changes and contact

Changes to this policy are listed in the [repository history](https://github.com/ymmiah/AutoMotoAI/commits/main/docs/PRIVACY.md).
Questions: [GitHub issues](https://github.com/ymmiah/AutoMotoAI/issues), [github.com/ymmiah](https://github.com/ymmiah)
or [ymmiah.com](https://ymmiah.com).

Source code: [github.com/ymmiah/AutoMotoAI](https://github.com/ymmiah/AutoMotoAI) ·
Licence: [AGPL-3.0-only](https://github.com/ymmiah/AutoMotoAI/blob/main/LICENSE), or a
[commercial licence](https://github.com/ymmiah/AutoMotoAI/blob/main/COMMERCIAL-LICENSE.md).

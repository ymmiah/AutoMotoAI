# Corrected copy for mewlith.com

Each block lists the **current text**, why it needs to change, and the **replacement**, ready to paste. Order follows
the page from top to bottom. Evidence points at files in this repository.

## 1. Links and downloads (`/assets/js/config.js`)

Every GitHub, Releases, Download and *Build from source* button is currently a dead end, because these values are
empty. Paste this over the `window.MEWLITH` object. No secrets go in this file.

```js
window.MEWLITH = {
  downloads: {
    windows: {
      url: "https://github.com/ymmiah/AutoMotoAI/releases/download/v5.6.1/Mewlith-Setup-5.6.1-Windows-x64.exe",
      store: "https://apps.microsoft.com/detail/9N9J7FLSSFG8",
      status: "stable",
      file: "installer for Windows (.exe)",
      sha256: "d742dbc2ef6c5c4fda65a35881564213d07981e7d452cd28b4e7dad6a1b83645"
    },
    macos:   { url: "", store: "", status: "soon", file: "app for macOS", sha256: "" },
    linux:   { url: "", store: "", status: "soon", file: "package for Linux", sha256: "" },
    android: { url: "", store: "", status: "soon", file: "app for Android", sha256: "" },
    ios:     { url: "", store: "", status: "soon", file: "app for iPhone and iPad", sha256: "" }
  },
  links: {
    github: "https://github.com/ymmiah/AutoMotoAI",
    releases: "https://github.com/ymmiah/AutoMotoAI/releases"
  }
};
```

The SHA-256 comes from the release's `SHA256SUMS.txt`. When a newer release with Mewlith-named installers is published,
update `url` and `sha256` from that release's `SHA256SUMS.txt`.

Note: the v5.6.0 release itself still ships the pre-rename file name
`AutoMoto-AI-Setup-5.6.0-Windows-x64.exe` — checked live against the release's `SHA256SUMS.txt` on
1 December 2026, and the hash above matches it. The `Mewlith-Setup-…` name applies from the next release, so do
not change the v5.6.0 URL to it: that file does not exist in the v5.6.0 release and the link would 404.

Check it after deploying:

```bash
curl -sIL -o /dev/null -w "%{http_code}\n" https://github.com/ymmiah/AutoMotoAI/releases/download/v5.6.0/AutoMoto-AI-Setup-5.6.0-Windows-x64.exe
curl -sIL -o /dev/null -w "%{http_code}\n" https://apps.microsoft.com/detail/9N9J7FLSSFG8
```

Both should print `200`.

## 2. Home page (`/`)

### Hero

> Current: *Mewlith is the new home of AutoMoto: an open-source AI agent that runs on your own machine and grows with every task.*

Why: the app runs on your PC, but AI requests go to the cloud provider you add a key for, unless you use Offline AI.
Memory learns facts you tell it; it doesn't learn from every task (`mewlith/automemory.py`).

**Replace with:**

> Mewlith is the new home of AutoMoto: an open-source AI agent that works on your own computer, remembers what you
> tell it, and can run fully offline with a free built-in model.

When batch D (saved skills from finished tasks) is merged and released, you can use:

> …and learns reusable skills from the tasks you approve.

### Platform intro

> Current: *Here's where Mewlith is today. Every item shows its honest status, so you always know what's ready to use.*

**Replace with:**

> Here's where Mewlith is today, with the status of each part, so you know what's ready to use.

### Windows desktop app

> Current: *Beta. Install Mewlith on your PC and hand the agent real tasks, right from your desktop.*

Why: version 5.6.0 is a stable release on GitHub and in the Microsoft Store (ID `9N9J7FLSSFG8`).

**Replace with:**

> **Available.** Get Mewlith from the Microsoft Store, or download the Windows installer, and hand AutoMoto real
> tasks from your desktop. It asks before anything risky.

### Offline AI

> Current: *In development. Run local models through Ollama, so your work can stay on your machine, even without internet.*

Why: built-in offline models shipped in 5.6.0. Settings → Offline AI downloads a model and a pinned llama.cpp engine;
Ollama isn't needed (`mewlith/gguf_runtime.py`, `docs/OFFLINE.md`).

**Replace with:**

> **Available.** Download a free model in Settings → Offline AI and chat with the network off. No Ollama or other
> installs needed. Turn on Offline mode and your prompts and files never leave this PC. Already use Ollama or
> LM Studio? Mewlith works with those too.

### Developer Studio

> Current: *Beta. A workspace inside the app for building, testing and shipping your own projects with the agent.*

Why: running projects, Git and sharing to GitHub (V41–V54) are on `main` but not in the 5.6.0 release.

**Replace with (until the next release):**

> **Beta.** A workspace inside the app where AutoMoto helps you write, check and fix code in many languages. Running,
> testing and sharing to GitHub arrive in the next release.

**After the next release:**

> **Beta.** A workspace inside the app for building, testing and sharing your own projects with AutoMoto, with
> every change shown to you before it's saved or sent.

### Phone control

> Current: *In development. Let the agent test apps on Android phones and iPhones, with your approval before every action.*

Why: this is true in the default Ask mode. Every tap, typed word, scroll, key press and app launch is an approval-gated
tool (`mewlith/phone_studio_tools.py`). The draft PR "every phone action asks first" closes the one gap: in
Auto-approve mode, an action sent before the agent read the screen could skip the question. The wording can stay;
this version adds what people also need to know.

**Replace with:**

> **In development.** Let AutoMoto test apps on Android phones and iPhones. You turn it on for one phone at a time,
> access ends after 30 minutes, AutoMoto asks before every tap or typed word, and every action is logged.
> On iPhone, you start WebDriverAgent yourself first.

### Control from anywhere

No change needed: it's correctly labelled **Planned**.

### Open source

> Current: *The code is open on GitHub. Read it, run it and help shape it. View the repository*

Fixed by section 1 (the `github` link). Optionally add the licence:

> The code is open on GitHub under the AGPL-3.0 licence, with a commercial licence for companies that need one.
> Read it, run it and help shape it.

### Film

> Current: *1 minute · Sound on · Captions included*

Why: the video has no caption track. Either add one or drop the claim.

**Option A (add captions):** create `/assets/media/mewlith_film.en.vtt` and add inside the `<video>` tag:

```html
<track kind="captions" src="/assets/media/mewlith_film.en.vtt" srclang="en" label="English" default>
```

The site's CSP already allows media from its own domain.

**Option B (replace with):** *1 minute · Sound on*

### Closing call to action

> Current: *Ready when you are. Download Mewlith for your system, or build it yourself from source.*

Works once section 1 is pasted. No wording change.

## 3. Download page (`/download/`)

### Meta description

> Current: *Download the Mewlith beta for Windows, or build it from source.*

**Replace with:**

> Get Mewlith for Windows from the Microsoft Store or as an installer, or build it from source. Mac, Linux and phone
> apps are coming.

### About the beta

> Current: *This is an early release, so expect a few rough edges.*
> *Offline AI uses Ollama on your own machine. Install Ollama first if you want to work without the internet.*
> *Found a bug or have an idea? Your feedback shapes what we build next.*

**Replace the heading and bullets with:**

> **Before you start**
>
> - The Windows app is a stable release. Some studios, such as phone control, are still in development.
> - Offline AI is built in. After installing, open Settings → Offline AI, download a model that fits your PC, and
>   chat with no internet. You don't need Ollama.
> - Found a bug or have an idea? [Tell us on GitHub](https://github.com/ymmiah/AutoMotoAI/issues/new/choose). Your
>   feedback shapes what we build next.

### Build from source

Works once the `github` link is set: the Copy button then copies

```bash
git clone https://github.com/ymmiah/AutoMotoAI
```

## 4. Footer

> Current: *© 2026 Mewlith*

**Replace with:**

> © 2025–2026 Yasin Mohammed Miah. Mewlith is open source under AGPL-3.0-only, with a commercial licence available.
> [Privacy](/privacy/) · [Terms](/terms/) · [Licence](/licence/) · [Contact](/contact/)

## 5. New pages

Paste [privacy.md](privacy.md), [terms.md](terms.md) and [licence-and-contact.md](licence-and-contact.md) as
`/privacy/`, `/terms/`, `/licence/` and `/contact/`, and add them to `sitemap.xml`.

## 6. Netlify

In Netlify site settings, turn off the HUD badge and toolbar, so `/.netlify/scripts/hud` isn't added to public pages.


## 7. Update for Mewlith 5.7.2 (19 December 2026)

mewlith.com is hosted on Netlify and its source is not in this repository, so this section is the ready-to-paste
update. Every URL and SHA-256 below comes from the published [v5.7.2 release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.2)
and its `SHA256SUMS.txt` (checked 19 December 2026).

### 7.1 `/assets/js/config.js`

Replace the `downloads` object. The site's download dialog supports **one file per system**, so macOS points at the
Apple Silicon `.dmg` and Linux at the x64 AppImage; the other Mac and Linux files are in the table in 7.3.
The old Windows **beta** block (5.6.2 Beta 1) is removed: 5.7.2 is stable and newer than every beta.

```js
  downloads: {
    windows: {
      url: "https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-Setup-5.7.2-Windows-x64.exe",
      store: "https://apps.microsoft.com/detail/9N9J7FLSSFG8",
      status: "stable",
      version: "5.7.2",
      file: "installer for Windows 10 and 11 (.exe)",
      sha256: "9c705de60a11e22d6b1a220c511dbf1040a13c61523efdfd1f4beb610b501704"
    },
    macos: {
      url: "https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-macOS-arm64.dmg",
      store: "",
      status: "stable",
      version: "5.7.2",
      file: "Mac app for Apple Silicon (.dmg). Intel Macs: Mewlith-5.7.2-macOS-x64.dmg, see all files below",
      sha256: "31708c4ab977d1d6acc2c11ebbea60292fc5d49e36d532c4b695ed7581bebd74"
    },
    linux: {
      url: "https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Linux-x86_64.AppImage",
      store: "",
      status: "stable",
      version: "5.7.2",
      file: "Linux app for x64 (AppImage). .deb, .rpm and Arm64 files are in all files below",
      sha256: "37714033c3b54a2f984c4b57bcec7ff4bc28a0c44e0c325f29c70bd9aff0f72a"
    },
    android: { url: "", store: "", status: "soon", file: "app for Android", sha256: "" },
    ios:     { url: "", store: "", status: "soon", file: "app for iPhone and iPad", sha256: "" }
  },
```

Check after deploying (each should print `200`):

```bash
curl -sIL -o /dev/null -w "%{http_code}\n" https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-Setup-5.7.2-Windows-x64.exe
curl -sIL -o /dev/null -w "%{http_code}\n" https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-macOS-arm64.dmg
curl -sIL -o /dev/null -w "%{http_code}\n" https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Linux-x86_64.AppImage
```

### 7.2 Text on the pages

| Where | Now | Replace with |
|---|---|---|
| Home, "What's new" banner | *5.6.2 Beta 1 is out: see what's new* | *Mewlith 5.7.2 is out: see what's new* |
| Home, What's new heading | *Beta · Mewlith 5.6.2 Beta 1 · test release · 2 December 2026* and *The newest version is a test release… Version 5.6.1 is the stable release most people should use.* | *Mewlith 5.7.2 · stable release · 19 December 2026* and *The newest version is the stable release for Windows, Mac and Linux.* |
| Download page intro | *Version 5.6.1 is the stable release. Pick your system…* | *Version 5.7.2 is the stable release. Pick your system, or let us find it for you. We'll always ask before anything downloads.* |
| Download page, "Test release" block | *Want the newest features first? Mewlith 5.6.2 Beta 1 …* | Remove the block, or replace with *All versions and release notes are on [GitHub Releases](https://github.com/ymmiah/AutoMotoAI/releases).* |
| Download page meta description | *Download the Mewlith beta for Windows…* | *Download Mewlith 5.7.2 for Windows, Mac or Linux, or build it from source.* |
| Files heading | *Mewlith 5.6.1 · Stable · recommended · Released 1 December 2026* | *Mewlith 5.7.2 · Stable · recommended · Released 19 December 2026* |

The 5.7.2 cards are in `mewlith/web/static/whats-new.json`
in this repository (block `5.7.2`): faster replies and resumable downloads, quiet in-app engine updates,
stronger Mewlith Doctor and clearer errors, safer external links and clean uninstall.

### 7.3 "All files and checksums" table for 5.7.2

| File | What it is | Size | SHA-256 |
|---|---|---|---|
| [`Mewlith-Setup-5.7.2-Windows-x64.exe`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-Setup-5.7.2-Windows-x64.exe) | Windows installer (.exe). Double-click to install, just for you. No admin rights needed. | 8.5 MB | `9c705de60a11e22d6b1a220c511dbf1040a13c61523efdfd1f4beb610b501704` |
| [`Mewlith-5.7.2-Windows-x64.msi`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Windows-x64.msi) | Windows installer (.msi). For IT teams and company PCs. | 9.8 MB | `9fc3c069c662d076539716eb409358cbd18fd1d86d8c1877daaec7f8a353b9ec` |
| [`Mewlith-5.7.2-macOS-arm64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-macOS-arm64.dmg) | Mac app for Apple Silicon (M1 or newer). | 9.2 MB | `31708c4ab977d1d6acc2c11ebbea60292fc5d49e36d532c4b695ed7581bebd74` |
| [`Mewlith-5.7.2-macOS-x64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-macOS-x64.dmg) | Mac app for Intel Macs. | 9.4 MB | `d8c49016dcff2914057969d36be50a4f6faa7812508605dda4b41e25625dc4aa` |
| [`Mewlith-5.7.2-Linux-x86_64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Linux-x86_64.AppImage) | Linux app for x64, any distro. Updates itself. | 88.0 MB | `37714033c3b54a2f984c4b57bcec7ff4bc28a0c44e0c325f29c70bd9aff0f72a` |
| [`Mewlith-5.7.2-Linux-aarch64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Linux-aarch64.AppImage) | Linux app for Arm64, any distro. Updates itself. | 86.0 MB | `9de3516c5984320cb42666a8695749145f87859a795673125a69b6827fc8d7df` |
| [`Mewlith-5.7.2-Linux-amd64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Linux-amd64.deb) | Linux package for Ubuntu, Debian and Mint (x64). | 9.5 MB | `a2a912c444a137249882aec4589f4f91bb735c009c0c45c926846b9f3a59ad4e` |
| [`Mewlith-5.7.2-Linux-arm64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Linux-arm64.deb) | Linux package for Ubuntu, Debian and Mint (Arm64). | 9.4 MB | `1980eb7e9474251ae3c785f8aca09324e8ffd8fea124ca7fff3fe48986be1bed` |
| [`Mewlith-5.7.2-Linux-x86_64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Linux-x86_64.rpm) | Linux package for Fedora, RHEL and openSUSE (x64). | 9.6 MB | `c3574fdc39e63d24adf3999e366c72de7213a6ee42c342f87c873bb707283814` |
| [`Mewlith-5.7.2-Linux-aarch64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-Linux-aarch64.rpm) | Linux package for Fedora, RHEL and openSUSE (Arm64). | 9.4 MB | `9a8587f7f9d38c2e2119bb351c0daf9934d9ad0b39879650d84d53d61931fea7` |
| [`Mewlith-5.7.2-VSCode.vsix`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/Mewlith-5.7.2-VSCode.vsix) | VS Code extension. In VS Code: Extensions, then the … menu, then Install from VSIX. | 56 KB | `2cc90b97aa414f3959f29e0a40332f37b4d59892f586b81a08da4baaa85d888a` |
| [`mewlith-5.7.2-py3-none-any.whl`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/mewlith-5.7.2-py3-none-any.whl) | Python package for Python 3.11 or newer on any system. | 5.9 MB | `78230ae41886a99ff5bdca94591f1c61994e05402fbe08b1b83d17e07db59fad` |
| [`mewlith-5.7.2.tar.gz`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.2/mewlith-5.7.2.tar.gz) | The same Python package as source code. | 6.1 MB | `8effea4732b38450eb0847c1dde830da79f04cda7b5c6f2f710b8f51dc5a44f3` |

Also on the release: `SHA256SUMS.txt`, `latest.json` and the updater `.sig` files. People don't need those.

### 7.4 Notes to show next to the downloads

- **Windows:** the Microsoft Store copy is signed by Microsoft. The direct `.exe` and `.msi` are not code-signed yet, so
  Windows may show a SmartScreen warning: click **More info**, then **Run anyway**. In Edge, if the file *isn't commonly
  downloaded*, choose **Keep**.
- **Mac:** the `.dmg` is not signed or notarised by Apple. Open it, drag Mewlith into Applications, then the first time
  **right-click** (or Control-click) Mewlith and choose **Open**, then **Open** again. Or use **System Settings →
  Privacy & Security → Open Anyway**. A Mac that has 5.6.2 or older must download 5.7.2 once; from 5.7.0 the app updates itself.
- **Linux:** AppImage, any distro (make it executable, then run it). `.deb` for Ubuntu, Debian and Mint. `.rpm` for Fedora
  and openSUSE. Only the AppImage updates itself; for `.deb` and `.rpm`, download the newer file and install it the same way.

```bash
chmod +x Mewlith-5.7.2-Linux-x86_64.AppImage
./Mewlith-5.7.2-Linux-x86_64.AppImage
```

```bash
sudo apt install ./Mewlith-5.7.2-Linux-amd64.deb
```

```bash
sudo dnf install ./Mewlith-5.7.2-Linux-x86_64.rpm
```

Every command box on the site should keep its **Copy** button, as the docs site and the app do.

## 8. Update for Mewlith 5.7.3 (26 December 2026)

5.7.3 is the stable release. Every URL and SHA-256 below comes from the published
[v5.7.3 release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.3); replace the 5.7.2
download block (section 7) with these values. Headlines: faster Assistant and agent replies that
stream live with a Stop button, slow models no longer cut off, API Forge, optional Enterprise
licensing. The Microsoft Store copy is signed by Microsoft; the direct `.exe`/`.msi` are unsigned
and the macOS `.dmg` files are not notarised.

| File | SHA-256 |
| --- | --- |
| [`Mewlith-Setup-5.7.3-Windows-x64.exe`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-Setup-5.7.3-Windows-x64.exe) | `d701b2463dcb63b1d4a79b0a76b6786faabecb643883f956f04e8d13844e5485` |
| [`Mewlith-5.7.3-Windows-x64.msi`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-Windows-x64.msi) | `a96e102829aac005c5cdb4fd37531d041f0cdfd23c7d0413c836bdb37d7d643d` |
| [`Mewlith-5.7.3-macOS-arm64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-macOS-arm64.dmg) | `3b7c0124c6b5ec76ab01c6c3331515e7735f66ed7bd66a78c09075ae5d4391ae` |
| [`Mewlith-5.7.3-macOS-x64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-macOS-x64.dmg) | `a1c3f59674b8169e89e37ae854e34c3a55081efb248db8297bb49b0e976c80fb` |
| [`Mewlith-5.7.3-Linux-x86_64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-Linux-x86_64.AppImage) | `e861e34f2c11704f8c65365e82b37379be7be44f295d801684d547104df6a3b2` |
| [`Mewlith-5.7.3-Linux-aarch64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-Linux-aarch64.AppImage) | `6d2adc7bf1ff01802857957ac51701285fc944a523d10634cd5b3b769160471f` |
| [`Mewlith-5.7.3-Linux-amd64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-Linux-amd64.deb) | `520e6f8d2183acd4b2bd0df0216efcc94254292d08bde6f991ad017c69608242` |
| [`Mewlith-5.7.3-Linux-arm64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-Linux-arm64.deb) | `ee9926662fe764974c930b263e8d0ac702582dfd06384ea6f7874a7f0b280f93` |
| [`Mewlith-5.7.3-Linux-x86_64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-Linux-x86_64.rpm) | `12169697e49e649c179ac70682d57beef4eb19efa3d4af2c2ab37b078e997283` |
| [`Mewlith-5.7.3-Linux-aarch64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-Linux-aarch64.rpm) | `a083d0d68ff64b024b40c7720c4f7b544fcafe1ca2261a1bb8be717733e51b60` |
| [`Mewlith-5.7.3-VSCode.vsix`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/Mewlith-5.7.3-VSCode.vsix) | `af635ee562d470aaad0ac2b9faaeab4eb87ee404e2c46da0df4701d7ec07275e` |
| [`mewlith-5.7.3-py3-none-any.whl`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/mewlith-5.7.3-py3-none-any.whl) | `800d745ac039fb43413f92e5694e545a1942d1b5cbc081ccac1bd691277f9006` |
| [`mewlith-5.7.3.tar.gz`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.3/mewlith-5.7.3.tar.gz) | `5479783c582ae9ed6bad83d248b3f30c7a47302632b9022bca8daada01eb76f1` |

Also on the release: `SHA256SUMS.txt`, `latest.json` and the updater `.sig` files. People don't need those.

## 9. Update for Mewlith 5.7.4 (28 December 2026)

5.7.4 is the latest stable release. Every URL and SHA-256 below comes from the published
[v5.7.4 release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.4); replace the 5.7.3
download block (section 8) with these values. Headlines: the model you pick in chat is the one
that answers, FreeLLMApi gateway support, one unified chat box, and free keyless public AI with
automatic failover. The Microsoft Store copy is signed by Microsoft; the direct `.exe`/`.msi` are
unsigned and the macOS `.dmg` files are not notarised.

| File | SHA-256 |
| --- | --- |
| [`Mewlith-Setup-5.7.4-Windows-x64.exe`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-Setup-5.7.4-Windows-x64.exe) | `19b79bd472df2590d51d3db21910627ceac01466e61aa6c678e888ab7685d62d` |
| [`Mewlith-5.7.4-Windows-x64.msi`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Windows-x64.msi) | `e4ad84ab168cc551f3ab8a4d58fab643df775c3605290206d9b4478cc72f0e13` |
| [`Mewlith-5.7.4-macOS-arm64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-macOS-arm64.dmg) | `845610fbc33616468682c76b911eba81969fd5951f3b6ccbf4df389aa3dc0d24` |
| [`Mewlith-5.7.4-macOS-x64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-macOS-x64.dmg) | `f13210e939ca06345d7496ff9fe0d755ad9b86101222bcb9d92cff9958c216ee` |
| [`Mewlith-5.7.4-Linux-x86_64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-x86_64.AppImage) | `b15b80fd88596a3e2104295a98e8562de851f61500c358f3ecfa5a07976344d4` |
| [`Mewlith-5.7.4-Linux-aarch64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-aarch64.AppImage) | `7a6634e4e52cf2be095342c6c3fea0ee4042e0be521077ccafd27538811d62a5` |
| [`Mewlith-5.7.4-Linux-amd64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-amd64.deb) | `30a02b2a43ae787502e57aae4f9131b95e7276ab96f605707313a8a5003dc4a8` |
| [`Mewlith-5.7.4-Linux-arm64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-arm64.deb) | `458a11b3f97fdce44a8e945bb421d2212dfc90de6851f95c9c2d64f02a24a342` |
| [`Mewlith-5.7.4-Linux-x86_64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-x86_64.rpm) | `f411f38fc7efbbf7d84d833695b47ef45e458b58db4b66cdce499fdd4239c27c` |
| [`Mewlith-5.7.4-Linux-aarch64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-Linux-aarch64.rpm) | `5522568a74bf1a85e097d805d1ae6fd1336909ce7fc519f471d9f09f7b1d3c2e` |
| [`Mewlith-5.7.4-VSCode.vsix`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/Mewlith-5.7.4-VSCode.vsix) | `5de651707327e5a84625a32385ac87946669ef0fa14b060393c096fa50fb0c67` |
| [`mewlith-5.7.4-py3-none-any.whl`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/mewlith-5.7.4-py3-none-any.whl) | `c012abff389f288e83b83a9d8a956a0d58d2ed2e5a3ac4bec4b8295d3dfbec8f` |
| [`mewlith-5.7.4.tar.gz`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.4/mewlith-5.7.4.tar.gz) | `b2517648e723b97b58be6df458f2aef24fc9d355696e4298526b152b170216f9` |

Also on the release: `SHA256SUMS.txt`, `latest.json` and the updater `.sig` files. People don't need those.

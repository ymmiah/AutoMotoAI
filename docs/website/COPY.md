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


## 7. Update for Mewlith 5.7.0 (13 December 2026)

mewlith.com is hosted on Netlify and its source is not in this repository, so this section is the ready-to-paste
update. Every URL and SHA-256 below comes from the published [v5.7.0 release](https://github.com/ymmiah/AutoMotoAI/releases/tag/v5.7.0)
and its `SHA256SUMS.txt` (checked 13 December 2026). The live site still says 5.6.1 and shows macOS and Linux as "Coming soon".

### 7.1 `/assets/js/config.js`

Replace the `downloads` object. The site's download dialog supports **one file per system**, so macOS points at the
Apple Silicon `.dmg` and Linux at the x64 AppImage; the other Mac and Linux files are in the table in 7.3.
The old Windows **beta** block (5.6.2 Beta 1) is removed: 5.7.0 is stable and newer than every beta.

```js
  downloads: {
    windows: {
      url: "https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-Setup-5.7.0-Windows-x64.exe",
      store: "https://apps.microsoft.com/detail/9N9J7FLSSFG8",
      status: "stable",
      version: "5.7.0",
      file: "installer for Windows 10 and 11 (.exe)",
      sha256: "c0aaeae7f57b05f165657caa70ccd0df30e15d8c83d6f34ee8b109ff0502890a"
    },
    macos: {
      url: "https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-macOS-arm64.dmg",
      store: "",
      status: "stable",
      version: "5.7.0",
      file: "Mac app for Apple Silicon (.dmg). Intel Macs: Mewlith-5.7.0-macOS-x64.dmg, see all files below",
      sha256: "ec680835ff5bb8975243c2d84f562ec3db329992da321744abb159e725de4241"
    },
    linux: {
      url: "https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Linux-x86_64.AppImage",
      store: "",
      status: "stable",
      version: "5.7.0",
      file: "Linux app for x64 (AppImage). .deb, .rpm and Arm64 files are in all files below",
      sha256: "a15f934a29bc2f0c42dde7195df8c54453d55c25c36aa373b02ba5a34e52e3cf"
    },
    android: { url: "", store: "", status: "soon", file: "app for Android", sha256: "" },
    ios:     { url: "", store: "", status: "soon", file: "app for iPhone and iPad", sha256: "" }
  },
```

Check after deploying (each should print `200`):

```bash
curl -sIL -o /dev/null -w "%{http_code}\n" https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-Setup-5.7.0-Windows-x64.exe
curl -sIL -o /dev/null -w "%{http_code}\n" https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-macOS-arm64.dmg
curl -sIL -o /dev/null -w "%{http_code}\n" https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Linux-x86_64.AppImage
```

### 7.2 Text on the pages

| Where | Now | Replace with |
|---|---|---|
| Home, "What's new" banner | *5.6.2 Beta 1 is out: see what's new* | *Mewlith 5.7.0 is out: see what's new* |
| Home, What's new heading | *Beta · Mewlith 5.6.2 Beta 1 · test release · 2 December 2026* and *The newest version is a test release… Version 5.6.1 is the stable release most people should use.* | *Mewlith 5.7.0 · stable release · 13 December 2026* and *The newest version is the stable release for Windows, Mac and Linux.* |
| Download page intro | *Version 5.6.1 is the stable release. Pick your system…* | *Version 5.7.0 is the stable release. Pick your system, or let us find it for you. We'll always ask before anything downloads.* |
| Download page, "Test release" block | *Want the newest features first? Mewlith 5.6.2 Beta 1 …* | Remove the block, or replace with *All versions and release notes are on [GitHub Releases](https://github.com/ymmiah/AutoMotoAI/releases).* |
| Download page meta description | *Download the Mewlith beta for Windows…* | *Download Mewlith 5.7.0 for Windows, Mac or Linux, or build it from source.* |
| Files heading | *Mewlith 5.6.1 · Stable · recommended · Released 1 December 2026* | *Mewlith 5.7.0 · Stable · recommended · Released 13 December 2026* |

The What's new cards on the home page describe 5.6.2 Beta 1. The 5.7.0 cards are in `mewlith/web/static/whats-new.json`
in this repository (block `5.7.0`): Mac and Linux apps, free AI, voices in more languages, drag and drop in Make a video, files you can trust.

### 7.3 "All files and checksums" table for 5.7.0

| File | What it is | Size | SHA-256 |
|---|---|---|---|
| [`Mewlith-Setup-5.7.0-Windows-x64.exe`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-Setup-5.7.0-Windows-x64.exe) | Windows installer (.exe). Double-click to install, just for you. No admin rights needed. | 8.3 MB | `c0aaeae7f57b05f165657caa70ccd0df30e15d8c83d6f34ee8b109ff0502890a` |
| [`Mewlith-5.7.0-Windows-x64.msi`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Windows-x64.msi) | Windows installer (.msi). For IT teams and company PCs. | 9.6 MB | `de51ad634aa78d909e0abb8999d93c4cbf76a961d361a068bfef242c83ac05c8` |
| [`Mewlith-5.7.0-macOS-arm64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-macOS-arm64.dmg) | Mac app for Apple Silicon (M1 or newer). | 8.6 MB | `ec680835ff5bb8975243c2d84f562ec3db329992da321744abb159e725de4241` |
| [`Mewlith-5.7.0-macOS-x64.dmg`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-macOS-x64.dmg) | Mac app for Intel Macs. | 8.8 MB | `73acef8b40cfb1085aee2ecc6b7ffbbd4e02e45f7d2859d362c285d0c31218e6` |
| [`Mewlith-5.7.0-Linux-x86_64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Linux-x86_64.AppImage) | Linux app for x64, any distro. Updates itself. | 87.4 MB | `a15f934a29bc2f0c42dde7195df8c54453d55c25c36aa373b02ba5a34e52e3cf` |
| [`Mewlith-5.7.0-Linux-aarch64.AppImage`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Linux-aarch64.AppImage) | Linux app for Arm64, any distro. Updates itself. | 85.4 MB | `723b208dba8dc1d0f56d683413ade5fd57d377886189c2ebca9620982cf970f3` |
| [`Mewlith-5.7.0-Linux-amd64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Linux-amd64.deb) | Linux package for Ubuntu, Debian and Mint (x64). | 8.9 MB | `66ca817c631b8da719bbcd79906d64bce5e03c1cbaf3f07e94d0a41c2ca37c07` |
| [`Mewlith-5.7.0-Linux-arm64.deb`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Linux-arm64.deb) | Linux package for Ubuntu, Debian and Mint (Arm64). | 8.8 MB | `b666e6f5b0dfa50c97c04472cbd0982c734b570e6774cecd21eb4ebd41229607` |
| [`Mewlith-5.7.0-Linux-x86_64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Linux-x86_64.rpm) | Linux package for Fedora, RHEL and openSUSE (x64). | 8.9 MB | `c18f47aaecb04a62ef5e954200193a0aee900f83bbbe86e3e21d7e4cfec375eb` |
| [`Mewlith-5.7.0-Linux-aarch64.rpm`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-Linux-aarch64.rpm) | Linux package for Fedora, RHEL and openSUSE (Arm64). | 8.8 MB | `fa6f6f1173c851579dc403f7125471650ae099633a218b93e65046a2d0a5b3b8` |
| [`Mewlith-5.7.0-VSCode.vsix`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/Mewlith-5.7.0-VSCode.vsix) | VS Code extension. In VS Code: Extensions, then the … menu, then Install from VSIX. | 56 KB | `dd3cc0f07fb6c2adf255f2e7a94e67c127fda20a80cfe394589c869d821a59cc` |
| [`mewlith-5.7.0-py3-none-any.whl`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/mewlith-5.7.0-py3-none-any.whl) | Python package for Python 3.11 or newer on any system. | 5.8 MB | `35c23116a50ae827921f24588163fce4c1e11602e621763bbb9dd735f4420566` |
| [`mewlith-5.7.0.tar.gz`](https://github.com/ymmiah/AutoMotoAI/releases/download/v5.7.0/mewlith-5.7.0.tar.gz) | The same Python package as source code. | 6.0 MB | `ac8453beaf61de6615094c94a5391cd2f40801dd612f25d2db11e2b325a9c703` |

Also on the release: `SHA256SUMS.txt`, `latest.json` and the updater `.sig` files. People don't need those.

### 7.4 Notes to show next to the downloads

- **Windows:** the Microsoft Store copy is signed by Microsoft. The direct `.exe` and `.msi` are not code-signed yet, so
  Windows may show a SmartScreen warning: click **More info**, then **Run anyway**. In Edge, if the file *isn't commonly
  downloaded*, choose **Keep**.
- **Mac:** the `.dmg` is not signed or notarised by Apple. Open it, drag Mewlith into Applications, then the first time
  **right-click** (or Control-click) Mewlith and choose **Open**, then **Open** again. Or use **System Settings →
  Privacy & Security → Open Anyway**. A Mac that has 5.6.2 or older must download 5.7.0 once; from 5.7.0 the app updates itself.
- **Linux:** AppImage, any distro (make it executable, then run it). `.deb` for Ubuntu, Debian and Mint. `.rpm` for Fedora
  and openSUSE. Only the AppImage updates itself; for `.deb` and `.rpm`, download the newer file and install it the same way.

```bash
chmod +x Mewlith-5.7.0-Linux-x86_64.AppImage
./Mewlith-5.7.0-Linux-x86_64.AppImage
```

```bash
sudo apt install ./Mewlith-5.7.0-Linux-amd64.deb
```

```bash
sudo dnf install ./Mewlith-5.7.0-Linux-x86_64.rpm
```

Every command box on the site should keep its **Copy** button, as the docs site and the app do.

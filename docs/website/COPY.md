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
      url: "https://github.com/ymmiah/AutoMotoAI/releases/download/v5.6.0/AutoMoto-AI-Setup-5.6.0-Windows-x64.exe",
      store: "https://apps.microsoft.com/detail/9N9J7FLSSFG8",
      status: "stable",
      file: "installer for Windows (.exe)",
      sha256: "2b28aa812240363ecd5a4c3248de56189c81864de271ac9fd7af8cb5a61ae375"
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

> **Beta.** A workspace inside the app where AutoMoto helps you write, check and fix code in many languages. Running
> and testing arrive in the next release; sharing to GitHub stays a separate manual step, not part of V41–V54.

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

# Mewlith Doctor

A health check you can run **right now** on a Mewlith you already installed. No update and no new release. It tells you, in plain English, what is working, what is missing and what is not running, and it can fix most problems for you with one click.

It answers four questions:

1. **Is everything Mewlith needs installed and running?** The app, FFmpeg, the offline AI engine and model, Ollama, LM Studio, ComfyUI, the graphics driver, the Mewlith server, disk space and the internet.
2. **Is Mewlith working?** App, server, local AI, FFmpeg, Director engines, settings, internet.
3. **Is my computer set up well for it?** Windows or macOS version, updates, power plan, graphics driver, memory, long paths, time zone and clock.
4. **Is anything unsafe?** Anything open to your network, keys left readable, security software off, old versions, engine files that do not match their pinned hash or licence.

## How to use (no technical knowledge needed)

**1. Get the launcher.** Pick your computer and copy the one line into a terminal (on Windows, press the Start button, type `PowerShell`, open it). It puts one file called *Mewlith Doctor* on your Desktop. You only do this once.

Windows:

```powershell
iwr "https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/Mewlith%20Doctor.cmd" -OutFile ([Environment]::GetFolderPath('Desktop') + "\Mewlith Doctor.cmd")
```

macOS (open *Terminal* from Applications > Utilities):

```bash
curl -fsSL "https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/Mewlith%20Doctor.command" -o ~/Desktop/"Mewlith Doctor.command" && chmod +x ~/Desktop/"Mewlith Doctor.command"
```

Linux:

```bash
curl -fsSL "https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/Mewlith%20Doctor.sh" -o ~/Desktop/"Mewlith Doctor.sh" && chmod +x ~/Desktop/"Mewlith Doctor.sh"
```

**2. Double-click it.** A page opens in your web browser. (If your computer asks whether you trust the file, it is a short text file you can open in Notepad first and read. On Windows choose *More info > Run anyway*; on a Mac, right-click it and choose *Open*.) It needs Python. If Windows does not have it, the launcher offers to install it from the official source or to run a simpler text check instead.

**3. Read the big message at the top.** It says **All good** or **3 things need attention**.

**4. Fix what needs fixing.** Each problem is a card with a traffic light (green is fine, amber is worth fixing, red needs fixing). Press the big **Fix it** button on a card. The Doctor tells you in plain words exactly what it is about to do, then asks **Fix** or **Not now**. Nothing changes until you press **Fix**.

**5. Done.** The card turns green. If something goes wrong, or you change your mind, press **Undo** under the change (shown whenever a change can be undone). Close the browser tab when you are finished: the Doctor shuts itself down.

There are three tabs: **Health** (is everything installed and running), **Security** (is anything unsafe) and **Settings** (computer settings that help Mewlith). **Show technical details** under a card reveals the exact check, and every command has a **Copy** button.

### What it looks like

A healthy computer (desktop):

![Healthy computer, Health tab, desktop](assets/doctor/doctor-healthy-health-desktop.png)

![Healthy computer, Security tab, desktop](assets/doctor/doctor-healthy-security-desktop.png)

A computer with problems (desktop). The summary says how many things need attention, and each card has a **Fix it** button:

![Computer with problems, Health tab, desktop](assets/doctor/doctor-problem-health-desktop.png)

![Computer with problems, Security tab, desktop](assets/doctor/doctor-problem-security-desktop.png)

![Computer with problems, Settings tab, desktop](assets/doctor/doctor-problem-settings-desktop.png)

After you press **Fix it**, the Doctor explains and asks first:

![The Fix / Not now question, desktop](assets/doctor/doctor-problem-fix-dialog-desktop.png)

![After a fix: done, with Undo, desktop](assets/doctor/doctor-problem-fix-done-desktop.png)

The same on a phone-sized screen:

![Healthy computer, Health tab, mobile](assets/doctor/doctor-healthy-health-mobile.png)

![Healthy computer, Security tab, mobile](assets/doctor/doctor-healthy-security-mobile.png)

![Computer with problems, Health tab, mobile](assets/doctor/doctor-problem-health-mobile.png)

![Computer with problems, Security tab, mobile](assets/doctor/doctor-problem-security-mobile.png)

![Computer with problems, Settings tab, mobile](assets/doctor/doctor-problem-settings-mobile.png)

![The Fix / Not now question, mobile](assets/doctor/doctor-problem-fix-dialog-mobile.png)

![After a fix: done, with Undo, mobile](assets/doctor/doctor-problem-fix-done-mobile.png)

*These pictures use a made-up laptop report (`tests/fixtures/doctor_healthy.json` and `doctor_problem.json`), not a real person's computer.*

!!! success "Safe by default"
    Opening the Doctor only **looks**. It changes nothing until you press **Fix** on a card. It never reads out or changes the value of an API key, never uploads anything, never turns a security feature off, and never prints a key (anything key-shaped is replaced by `[REDACTED]` and your home folder is shown as `~`).

## What "Fix it" can do

| Problem | What Fix it does | Needs admin? |
|---|---|---|
| FFmpeg, WebView2, Ollama, LM Studio or Python missing | Installs it from the official source: `winget` on Windows, Homebrew on macOS, your system's package manager on Linux | Not on Windows or macOS. On Linux the system asks for your password in its own window |
| Ollama installed but not running | Starts it | No |
| Mewlith server not running | Starts it, listening on this computer only | No |
| Mewlith server open to your network | Stops it and starts it again listening on `127.0.0.1` only (your saved settings stay) | No |
| Key file readable by other accounts | Makes it private to you (only the permission changes, the file is never opened or copied) | No |
| Half-finished or damaged model download | Moves the broken file to a backup folder (never deletes it) so it downloads again | No |
| Damaged `settings.json` | Moves it to a backup folder so Mewlith writes a fresh one | No |
| Kokoro voice or Whisper captions engine not downloaded | Downloads it from Hugging Face, checks its exact size and SHA-256 against the engine registry before using it | No |
| Everything else (offline AI engine and model, ComfyUI, graphics driver, disk space, internet, power plan, firewall) | Shows short step-by-step instructions, official links and copyable commands. It does not change these for you | n/a |

Rules the Doctor follows:

- **Official sources only.** Package managers, the vendor's own installer page, or a hash-checked download from the engine registry. Nothing from other sites.
- **Plain English first.** Every fix shows exactly what will happen and asks **Fix** or **Not now**.
- **Back up, log, undo.** Before it changes a file it saves a backup in `~/.mewlith/doctor/backups/<date-time>/` and records the change in `~/.mewlith/doctor/fix-log.jsonl` (the log never holds key values). Undo is offered wherever it is possible (permissions, moved files). An installed program is removed the normal way for your system.
- **No admin unless unavoidable.** If it is needed, the Doctor says so clearly and uses your computer's own permission window. The Doctor never asks for or sees your password.
- **One fix at a time**, and each one is limited to the exact steps shown.

## How the page keeps you safe

- It listens on `127.0.0.1` only, on a random port, so other computers and other websites cannot reach it.
- The link contains a random one-time token. The first visit trades it for a private cookie; reusing the link fails.
- Every change request must carry a secret anti-forgery (CSRF) token, come from the page's own address and use JSON, and the page's `Host` must be this computer, so a web page you happen to have open cannot press buttons.
- A strict Content-Security-Policy (no outside scripts, fonts or images) and no `innerHTML`, so text from a log can never become code.
- It closes itself when you close the tab, when the page stops answering, or after 30 minutes with no use.
- Fixes run from a plan the Doctor made itself and showed you, never from text sent by the page.

## Text mode and power-user commands

These print the same checks as a table in a terminal and save a shareable report. They are read-only: nothing is changed. Pick your system, copy the one line, paste it into a terminal and press Enter. It downloads one small script from this repository's `main` branch.

**Windows** (PowerShell, works for the Microsoft Store app, the installer and pip):

```powershell
iwr https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/mewlith-doctor.ps1 -OutFile "$env:TEMP\mewlith-doctor.ps1"; powershell -NoProfile -ExecutionPolicy Bypass -File "$env:TEMP\mewlith-doctor.ps1" -Json "$HOME\mewlith-doctor-report.json"
```

**macOS**:

```bash
f=$(mktemp) && curl -fsSL https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/mewlith-doctor.sh -o "$f" && sh "$f" --json ~/mewlith-doctor-report.json
```

**Linux**:

```bash
f=$(mktemp) && curl -fsSL https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/mewlith-doctor.sh -o "$f" && sh "$f" --json ~/mewlith-doctor-report.json
```

**Any system with Python 3.8 or newer** (the same checks, nothing to install):

```bash
python3 -c "import urllib.request as u; u.urlretrieve('https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor/mewlith_doctor.py', 'mewlith_doctor.py')" && python3 mewlith_doctor.py --json mewlith-doctor-report.json
```

**From a source checkout** (developers):

```bash
python scripts/doctor/mewlith_doctor.py --json mewlith-doctor-report.json
```

!!! tip "Why download first instead of piping into a shell?"
    Mewlith never pipes a download straight into a shell. You can open the script and read it before it runs, and it is a single plain text file. The file you get is the current one on the `main` branch of this repository.

Open Mewlith first if you can: with the app running, the Doctor can also check the local server and see what is listening.

### Options

| Option (PowerShell / sh and Python) | What it does |
|---|---|
| `-Json FILE` / `--json FILE` | Also write the redacted JSON report |
| `-NoNetwork` / `--no-network` | Make no network requests at all |
| `-CheckUpdates` / `--check-updates` | Also ask the operating system which updates are waiting (this contacts Windows Update or Apple) |
| `-Deep` / `--deep` | SHA-256 every downloaded engine file, however big (slow) |
| `-Only Security,Hardware` / `--only Security,Hardware` | Run only some groups: `Install`, `Running app`, `Local AI`, `Video tools`, `Director engines`, `Settings`, `Network`, `Recent errors`, `Hardware`, `System settings`, `Security` |
| `-Quiet` / `--quiet` | Show only warnings and failures |
| `-NoColor` / `--no-color` | Plain text |
| `-Port N` / `--port N` | Mewlith server port (default 8765) |
| `-DataDir DIR` / `--data-dir DIR` | Data folder (default `~/.mewlith`, or `MEWLITH_DATA_DIR`) |
| `-PackageDir DIR` / `--package-dir DIR` | A Mewlith source or install folder to inspect |
| `--ui` | Open the simple page (see above). Python version only |
| `--no-open` | With `--ui`: print the link instead of opening a browser |
| `--report FILE` | Also write the plain-text report (redacted) |
| `--from-report FILE` | With `--ui`: show a saved report as a demo. Nothing is read or changed |

The exit code is `1` when something **fails** and `0` otherwise, so it also works in scripts.

## Reading the result

```text
== Security ==================================================================
FAIL [HIGH] Key files are private to your account
       .env is readable by every user on this computer (mode 644) and API keys are stored in plain text.
       Fix: Make the file readable only by you.
       $ chmod 600 "$HOME/.mewlith/.env"
```

Every row is one of:

| Status | Meaning |
|---|---|
| **PASS** | Good for Mewlith |
| **WARN** | Works, but something is worth fixing |
| **FAIL** | Something is broken or unsafe |
| **INFO** | Just a fact (not counted in the score) |

Every WARN and FAIL has a one-line **Fix** in plain English and a copyable **command** when one exists. In text mode the Doctor never runs the command for you. In the page, **Fix it** runs the fix you confirmed.

The **health score** is out of 100: PASS counts 1, WARN counts a half, FAIL counts 0, and security rows count more the more serious they are. The grade is **Healthy** (90+ and nothing failing), **Needs attention** (70+ and nothing critical) or **Unhealthy**. Any *critical* security issue is always Unhealthy.

## What it checks

| Group | Checks |
|---|---|
| **Install** | Which install it found (Microsoft Store, Windows installer, macOS `.dmg`, pip/pipx, install script, source checkout), the version, the data folder |
| **Running app** | Server port, `/api/health`, that the editor files load, what owns the port |
| **Local AI** | The built-in llama.cpp engine and its models (GGUF header check), Ollama, LM Studio, GPU memory fit |
| **Video tools** | FFmpeg and ffprobe versions, and the filters Director needs (`xfade`, `acrossfade`, `libx264`, `aac`) |
| **Director engines** | Each engine in `data/engine_registry.json` with its licence verdict, downloaded or not, half-finished downloads, the Python environment for stills and clips, scripts and transitions |
| **Settings** | `settings.json` is valid, which provider can do each job (chat, agent, pictures, video planning), and whether there is failover |
| **Network** | Can this computer reach the providers you use, GitHub and Hugging Face (a bare `HEAD` request, no key sent) |
| **Recent errors** | The tail of Mewlith's logs, with a plain-English fix for the common ones (out of memory, a port already in use, a locked folder, a certificate problem) |
| **Hardware** | RAM, free disk, processor, graphics card, VRAM and driver |
| **System settings** | See below |
| **Security** | See below |

### System settings

Each item says whether it is good for Mewlith and gives the exact command or steps to fix it. The Doctor never changes these computer settings for you.

| Item | Windows | macOS | Linux |
|---|---|---|---|
| OS version and build (and whether it still gets updates) | yes | yes | yes |
| Pending updates (readable without admin) | reboot pending, last hotfix age; `--check-updates` for a live search | `softwareupdate` with `--check-updates` | package manager hint |
| Power plan or battery saver | yes | yes (`pmset`) | yes (`powerprofilesctl`) |
| Graphics driver version and age (RTX 50-series needs 570+) | yes | n/a | yes |
| Virtual memory / page file / swap | yes | n/a | yes |
| Long paths | yes | n/a | n/a |
| Default browser and WebView2 runtime | yes | default browser | default browser |
| Language, region and UTF-8 | yes | yes | yes |
| Time zone and clock sync (measured against the server clock in HTTPS headers) | yes | yes | yes |

### Security warnings

Each warning is rated **critical**, **high**, **medium** or **low**, with a one-line fix.

| Rating | When | Example |
|---|---|---|
| **critical** | Anyone on your network can use it right now | The Mewlith server answers other devices *and* `/api/status` needs no sign-in; an engine file's SHA-256 does not match the pin |
| **high** | Likely to be abused if someone is on your network or account | Server bound to `0.0.0.0`; Ollama / LM Studio / llama.cpp reachable from the LAN; key file readable by every user; keys stored inside `settings.json`; Defender real-time protection off with no other antivirus; Windows Firewall off on public networks; Gatekeeper or SIP off; a non-commercial engine is active |
| **medium** | A weakness, not an open door | Keys visible in logs; a firewall rule that allows the Mewlith port; a risky setting (auto-approve, shell access, very broad folder access, short `MEWLITH_API_TOKEN`); FFmpeg older than 6.1; Mewlith one minor version behind |
| **low** | Worth knowing | Mewlith a patch behind; old Defender signatures; macOS firewall or FileVault off; the Doctor was run as administrator; llama.cpp older than the pinned build |

Things it looks at: the Mewlith server's bind address and LAN reachability, local endpoints that answer with no token (it expects HTTP 401 or 403), API key files and their permissions (only the **names** of keys are ever reported), your Mewlith version against the latest GitHub release, Defender / firewall / Gatekeeper / SIP / FileVault state, FFmpeg, llama.cpp and Python end-of-life dates, and downloaded engine files against the pinned size, SHA-256 and licence in the engine registry.

## Where the report is, and how to share it

With `--json FILE` the Doctor writes a JSON report to exactly that path (the commands above use `mewlith-doctor-report.json` in your home folder). Nothing else is written and nothing is sent anywhere.

- It is **safe to share**: keys, tokens and passwords are redacted and your home folder is shown as `~`. Open it in a text editor first if you want to see for yourself.
- To ask for help, attach the file to a [GitHub issue](https://github.com/ymmiah/AutoMotoAI/issues/new) or paste the text output.
- A sample from a developer run is in [`doctor-sample-report.txt`](doctor-sample-report.txt) and [`doctor-sample-report.json`](doctor-sample-report.json). It was made on a test data folder with a deliberately planted fake key and weak file permissions so you can see the warnings.

## Privacy and network use

- No keys are read out or sent. Key *names* are used only to know which providers you have set up.
- With the network on, the Doctor makes `HEAD` requests to your providers' public host names, GitHub and Hugging Face, and one `GET` of the public GitHub *latest release* API. `--no-network` turns all of it off. `--check-updates` is the only option that contacts your operating system's update service.
- The checks of the local server go to `127.0.0.1`, plus a connection test to this computer's own network address to see whether the port is open to the network.
- Nothing is uploaded. The only downloads are the ones you confirm with Fix it: official package managers and hash-checked engine files.

## Limits you should know about

- **Microsoft Store app.** The Store (MSIX) package runs in a container. The Doctor reads what Windows lets any program read: the package record (`Get-AppxPackage`), the Store-redirected data folders under `%LOCALAPPDATA%\Packages\ymmiah.AutoMotoAI_*\LocalCache`, the local server over `127.0.0.1`, and the engine environment. It cannot look inside `C:\Program Files\WindowsApps`, so it can't verify the app's own files; it reports what it could not see as INFO.
- **Not elevated.** Some state needs administrator rights (Defender details, the Windows Update history, firewall rules on some policies, Linux firewall state). Those rows say "could not read without admin rights"; they are never faked as PASS.
- **GPU memory.** True VRAM comes from `nvidia-smi`. Without it Windows reports at most 4 GB for any card, so the Doctor says "unknown" rather than guess.
- **Not a CVE scanner.** There is no vulnerability database on your computer. The FFmpeg, llama.cpp and Python checks are age and end-of-life tables, not a list of known CVEs.
- **Model hashes.** Director engine files are pinned by SHA-256 and checked. GGUF chat models you downloaded yourself have no pinned hash, so they are checked by size and file header only.
- **Pending updates** are offline by default (reboot flag plus how old the last update is); use `--check-updates` for a live answer.
- **Clock skew** is measured against the `Date` header of a GitHub or provider response, so it is only as exact as a second or two.
- **The page needs Python 3.8 or newer** (the launcher on Windows can install it). The PowerShell script is text-only: it has the same checks but no page and no Fix it buttons.
- **Guided, not automatic.** Fix it automates the items in the table above. The offline AI engine and model, ComfyUI, the graphics driver, disk space, the internet and the Microsoft Store app itself are explained step by step, not changed. Only the Kokoro and Whisper engines are downloaded for you.
- **Not tested on real Windows or macOS yet.** The Windows and macOS commands are built from each system's documented tools and tested against a faked machine; the launcher for Windows (`.cmd`) has not been run on a real PC in this build.
- **Server restart.** The Doctor only stops a process that is clearly Mewlith. The new server starts with your saved settings, not environment variables you set in an old terminal.
- The PowerShell script has the same checks as the Python one but is a separate implementation; if the two ever disagree, the JSON report says which produced it (`platform` and `doctor_version`).

## Design note: a Health page inside the app (not built yet)

The standalone page above is the first version of this. Moving it inside the app later needs no rewrite.

- **One schema.** The page already renders the JSON the script produces (`checks`, `components`, `fix_id`). An in-app page would render the same data.
- **Where it lives.** A *Health* tab in Settings (route `#/health`) with the same three tabs, plus a status dot on the home screen that turns amber or red when the last run had a WARN or FAIL.
- **How it runs.** A signed-in route, for example `GET /api/doctor`, imports `mewlith_doctor.build_ui_report()` in-process. Fix requests would reuse `plan_fix` and `run_plan` unchanged, with the same confirm step, backups, log and Undo. It must never be exposed on a hosted server, only on the local one.
- **Safety.** The app already has its own session and CSRF handling; the page would use it instead of the Doctor's own token. The same rules apply: no key values, no uploads, no security features switched off.
- **Report.** "Copy report" and "Save report" use the same redaction as the script.

## For contributors

- Code: [`scripts/doctor/mewlith_doctor.py`](https://github.com/ymmiah/AutoMotoAI/blob/main/scripts/doctor/mewlith_doctor.py) (standard library only, Python 3.8+), [`mewlith-doctor.ps1`](https://github.com/ymmiah/AutoMotoAI/blob/main/scripts/doctor/mewlith-doctor.ps1) (Windows native, no Python needed) and [`mewlith-doctor.sh`](https://github.com/ymmiah/AutoMotoAI/blob/main/scripts/doctor/mewlith-doctor.sh) (macOS and Linux; runs the Python file, with a short built-in fallback).
- A new check is one function that calls `r.add(id, section, title, status, detail, fix, command)`; security checks use `sec(...)` so the severity maps to WARN or FAIL the same way everywhere. Never read a key's value, never write, never call the network without going through `Ctx`.
- Fixes live in `plan_fix` (what will happen, in plain words, plus the exact steps) and `run_plan` (does only those steps, backs up first, logs, records how to undo). A new fix is a new case there plus a row in `CHECK_FIXES` or `build_inventory`. Never read or copy a key file, never delete (move to backup), never run a shell string: steps are argument lists.
- Tests: `tests/test_doctor.py` fakes processes, sockets, HTTP and the Windows registry through `Ctx`, so every check runs on any machine. Lint: `shellcheck -S warning scripts/doctor/mewlith-doctor.sh` and PSScriptAnalyzer on the `.ps1` (both run in CI, along with the two launcher scripts).

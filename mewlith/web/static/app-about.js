// @ts-check
// About, Updates and keyboard-shortcut dialogs (MEW-02), moved verbatim
// from app.js. The desktop shell calls window.mewlithAbout/mewlithUpdates;
// app.js re-registers those hooks from this module's exports.
import { icon, hydrateIcons } from "./icons.js";
import { installCopyButtons } from "./copy.js";
import { mwCopyBtn } from "./ui-kit.js";
import { $, esc, iconNode } from "./app-dom.js";
import { BRAND, isMac } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, openModal) @returns {any} */

export function createAbout(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const mwDialog = (...a) => ctx.mwDialog(...a);
  const dialogContent = (...a) => ctx.dialogContent(...a);
  function versionInfo() {
    const v = document.querySelector('meta[name="mewlith-version"]')?.getAttribute("content") || "";
    return v;
  }
  async function aboutData() {
    let health = {};
    try { health = await api("/api/health"); } catch { /* the dialog still opens without engine details */ }
    let app = {};
    try { app = (await window.__TAURI_INTERNALS__?.invoke?.("app_info")) || {}; } catch { /* browser or server mode */ }
    return { health, app };
  }
  const WHATS_NEW = [
    "A fresh look in every theme, with a matching icon set for each one.",
    "Offline AI loads again on the pinned engine, uses your graphics card when it can, and falls back safely.",
    "Recommended models and provider order for the computer the engine runs on.",
    "Themed About, Updates and notification pop-ups, with copy buttons.",
  ];
  async function openAbout(given = {}) {
    const { health, app } = await aboutData();
    const appVersion = given.app_version || app.version || "";
    const channel = given.channel || app.channel || (String(appVersion || health.version || "").includes("b") || String(appVersion).includes("beta") ? "Beta" : "Release");
    const engine = health.version || versionInfo();
    const where = appVersion ? `Desktop app ${appVersion}` : (location.hostname === "127.0.0.1" || location.hostname === "localhost") ? "Browser on this computer" : `Server ${location.host}`;
    const info = [`${BRAND} ${appVersion ? "app " + appVersion + " · " : ""}${channel}`, `Engine ${engine}`, `Running in: ${where}`,
      `OS: ${(/** @type {any} */ (navigator)).userAgentData?.platform || navigator.platform || ""}`, `Licence: AGPL-3.0-only (commercial licence available)`].join("\n");
    mwDialog({ content: dialogContent(`<div class="about">
        <div class="about-head"><span class="about-logo" aria-hidden="true">${document.querySelector(".am-mark svg")?.outerHTML.replace(/width="18" height="18"/, 'width="34" height="34"') || ""}</span>
          <div><h3>${esc(BRAND)}</h3><div class="muted">AutoMoto, the AI agent by ${esc(BRAND)}</div></div></div>
        <dl class="about-grid"><dt>App</dt><dd>${esc(appVersion || (where.startsWith("Server") ? "Web (server)" : "Web (browser)"))} <span class="pill">${esc(channel)}</span></dd><dt>Engine</dt><dd>${esc(engine || "—")}</dd><dt>Running in</dt><dd>${esc(where)}</dd><dt>Licence</dt><dd>AGPL-3.0-only, with a commercial licence available</dd></dl>
        <div><b style="font-size:13.5px">What's new</b><ul class="about-new">${WHATS_NEW.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
        <div class="about-links"><a href="https://mewlith.com" target="_blank" rel="noopener">${icon("globe")}mewlith.com</a><a href="https://github.com/ymmiah/AutoMotoAI" target="_blank" rel="noopener">${icon("code")}github.com/ymmiah/AutoMotoAI</a><a href="https://github.com/ymmiah/AutoMotoAI/blob/main/COMMERCIAL-LICENSE.md" target="_blank" rel="noopener">${icon("scale")}Licence</a></div>
        <div class="about-credit">Yasin Mohammed Miah, Student of BCU, BSc Computing Top-Up (Hons)</div>
        <div class="row"><button type="button" class="btn" data-a="copy">${icon("copy")}Copy version info</button><button type="button" class="btn primary" data-a="close">Close</button></div>
      </div>`), label: `About ${BRAND}`, onMount: (m, close) => {
        $('[data-a="close"]', m).onclick = close;
        $('[data-a="copy"]', m).replaceWith(mwCopyBtn({ text: info, label: "version info", labelText: "Copy version info", small: true }));
      } });
  }
  // state: checking | latest | available | store | downloading | installing | error | browser.
  // The desktop app calls window.mewlithUpdates(...) with the result of its signed updater check and
  // the install kind (nsis / msi / msix / winget / portable). Browser / server builds show the
  // copyable commands only. A Microsoft Store copy never self-updates.
  const UPDATE_PS = "$d = Join-Path $env:TEMP 'mewlith-install.ps1'; Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/install.ps1' -OutFile $d; powershell -NoProfile -ExecutionPolicy Bypass -File $d -UpdateDesktop -Yes";
  const UPDATE_PS_BETA = UPDATE_PS + " -Channel beta";
  const UPDATE_SH = "curl -fsSL https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/install.sh -o /tmp/mewlith-install.sh && bash /tmp/mewlith-install.sh";
  function updateCommands(st) {
    const inst = st.install || {};
    const ch = String(st.channel || inst.channel || "").toLowerCase().includes("beta") ? "beta" : "stable";
    return {
      powershell: inst.powershell || (ch === "beta" ? UPDATE_PS_BETA : UPDATE_PS),
      bash: inst.bash || UPDATE_SH,
      winget: inst.winget_command || (ch === "beta" ? "winget upgrade --id ymmiah.AutoMotoAI.Beta" : "winget upgrade --id ymmiah.Mewlith"),
      store: inst.store_url || "https://apps.microsoft.com/detail/9N9J7FLSSFG8",
      kind: inst.kind || "",
      os: inst.os || (isMac ? "macos" : /win/i.test(navigator.platform || "") ? "windows" : "linux"),
      label: inst.label || "",
      canSelf: inst.can_self_update === true,
    };
  }
  function openUpdates(st = { state: "checking" }) {
    const cur = st.current || versionInfo();
    const notes = st.notes_url || "https://github.com/ymmiah/AutoMotoAI/releases";
    const cmd = updateCommands(st);
    const rows = {
      checking: ["", `<span class="spin" aria-hidden="true"></span>`, "Checking for updates…"],
      latest: ["ok", icon("ok_circle"), `You have the latest version (${esc(st.version || cur)}).`],
      available: ["new", icon("download"), `Version ${esc(st.version || "")} is available. You have ${esc(cur)}.`],
      store: ["ok", icon("ok_circle"), `This copy (${esc(cur)}) comes from the Microsoft Store, which installs updates automatically.`],
      downloading: ["", `<span class="spin" aria-hidden="true"></span>`, st.detail ? esc(st.detail) : `Downloading the update… ${st.percent != null ? esc(String(st.percent)) + "%" : ""}`],
      installing: ["", `<span class="spin" aria-hidden="true"></span>`, "Installing. The app will restart when this finishes."],
      restarting: ["ok", `<span class="spin" aria-hidden="true"></span>`, "Restarting Mewlith…"],
      error: ["bad", icon("warn_circle"), `Couldn't update: ${esc(st.error || "unknown error")}`],
      browser: ["ok", icon("info"), "This page is served by your Mewlith engine. Use the desktop app for a one-click update, or the command below."],
    }[st.state] || ["", icon("info"), esc(st.state)];
    const kindLine = cmd.label ? `<p class="muted small">Installed as: ${esc(cmd.label)}</p>` : "";
    const pct = st.state === "downloading" && st.percent != null ? `<div class="load-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${esc(String(st.percent))}"><span style="width:${Number(st.percent) || 0}%"></span></div>` : "";
    const cmdBox = (label, text) => text ? `<div class="upd-cmd"><span class="muted small">${label}</span><pre class="copyable" data-copy-label="${esc(label)}">${esc(text)}</pre></div>` : "";
    const win = cmd.os === "windows";
    const osName = cmd.os === "macos" ? "macOS" : "Linux";
    const commands = st.state === "store" ? "" : win
      ? `<div class="upd-cmds"><h4 class="muted" style="margin:12px 0 6px">Or update from PowerShell</h4>
      <p class="muted small">The script is saved to a temp file first, so nothing is piped into a shell. It reads the latest ${esc(st.channel && String(st.channel).toLowerCase().includes("beta") ? "beta" : "stable")} release from GitHub, checks the installer against SHA256SUMS.txt, and only then runs it.</p>
      ${cmd.kind === "winget" ? cmdBox("winget (this copy was installed with winget)", cmd.winget) : ""}
      ${cmdBox("PowerShell (GitHub .exe / .msi, SHA-256 checked)", cmd.powershell)}
      ${cmd.kind === "winget" ? "" : cmdBox("winget (if you installed with winget)", cmd.winget)}</div>`
      : `<div class="upd-cmds"><h4 class="muted" style="margin:12px 0 6px">Or update from a terminal</h4>
      <p class="muted small">${cmd.os === "macos"
        ? "The Mac app updates itself with Update now (a signed .app update from the GitHub release). If that is not possible, download the new unsigned .dmg (Apple Silicon: macOS-arm64, Intel: macOS-x64), drag Mewlith to Applications, then right-click and choose Open the first time (or System Settings → Privacy & Security → Open Anyway). This command only updates the Mewlith engine; the script saves itself to a file, then checks the wheel's SHA-256 before installing it."
        : "The AppImage updates itself with Update now (a signed update from the GitHub release). A .deb or .rpm copy belongs to your package manager: download the new package from the release and run sudo apt install ./Mewlith-*.deb or sudo dnf install ./Mewlith-*.rpm. This command updates the Mewlith engine; the script saves itself to a file, then checks the wheel's SHA-256 before installing it."}</p>
      ${cmdBox(osName + " (engine, SHA-256 checked)", cmd.bash)}</div>`;
    let actions = `<button type="button" class="btn" data-a="close">Close</button>`;
    if (st.state === "available" && cmd.canSelf) {
      actions = `<button type="button" class="btn" data-a="later">Later</button><button type="button" class="btn primary" data-a="install">${icon("download")}Update now</button>`;
    } else if (st.state === "available" && cmd.kind === "winget") {
      actions = `<button type="button" class="btn" data-a="copy-winget">${icon("copy")}Copy winget command</button><button type="button" class="btn primary" data-a="close">Close</button>`;
    } else if (st.state === "store") {
      actions = `<button type="button" class="btn" data-a="store">${icon("globe")}Open Microsoft Store</button><button type="button" class="btn primary" data-a="close">Close</button>`;
    } else if (st.state === "downloading" || st.state === "installing") {
      actions = st.state === "downloading" ? `<button type="button" class="btn" data-a="cancel">Cancel</button>` : `<span class="muted small">Please wait…</span>`;
    } else if (st.state === "error") {
      actions = `<button type="button" class="btn" data-a="copy">${icon("copy")}Copy error</button><button type="button" class="btn primary" data-a="close">Close</button>`;
    }
    const html = `<div class="about" data-upd="1"><div class="about-head"><span class="about-logo" aria-hidden="true">${icon("refresh")}</span><div><h3>Updates</h3><div class="muted">${esc(BRAND)} ${esc(cur)}${st.channel ? ` · ${esc(st.channel)}` : ""}</div></div></div>
      <div class="upd-body">${kindLine}
      <div class="upd-state ${rows[0]}" role="status" aria-live="polite">${rows[1]}<div>${rows[2]}</div></div>
      ${pct}
      <div class="about-links"><a href="${esc(notes)}" target="_blank" rel="noopener">${icon("book")}Release notes</a></div>
      ${st.state === "downloading" || st.state === "installing" ? "" : commands}</div>
      <div class="row">${actions}</div></div>`;
    const bind = (m, close) => {
      $('[data-a="close"]', m)?.addEventListener("click", close);
      $('[data-a="later"]', m)?.addEventListener("click", close);
      $('[data-a="copy"]', m)?.replaceWith(mwCopyBtn({ text: String(st.error || ""), label: "error", labelText: "Copy error", small: true }));
      $('[data-a="copy-winget"]', m)?.replaceWith(mwCopyBtn({ text: cmd.winget, label: "winget command", labelText: "Copy winget command", small: true }));
      $('[data-a="store"]', m)?.addEventListener("click", () => {
        const url = cmd.store;
        if (window.__TAURI_INTERNALS__?.invoke) window.__TAURI_INTERNALS__.invoke("chrome_action", { action: "store" }).catch(() => window.open(url, "_blank", "noopener"));
        else window.open(url, "_blank", "noopener");
      });
      $('[data-a="install"]', m)?.addEventListener("click", () => {
        window.__TAURI_INTERNALS__?.invoke?.("chrome_action", { action: "install-update" }).catch((e) => toast(String(e), "bad", { copy: true }));
      });
      $('[data-a="cancel"]', m)?.addEventListener("click", () => {
        window.__TAURI_INTERNALS__?.invoke?.("chrome_action", { action: "cancel-update" }).catch(() => {});
        close();
        toast("Update cancelled.");
      });
      if (typeof installCopyButtons === "function") installCopyButtons(m);
    };
    const existing = document.querySelector(".mw-dialog [data-upd]");
    if (existing && (/** @type {any} */ (window)).__mwUpdatesClose) {
      const inner = existing.closest(".modal-box") || existing;
      (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(inner, html) : (inner.textContent = '')); // allowlisted: dialog markup refresh (see dialogContent)
      hydrateIcons(/** @type {any} */ (inner));
      bind(inner, (/** @type {any} */ (window)).__mwUpdatesClose);
      return (/** @type {any} */ (window)).__mwUpdatesClose;
    }
    const dlg = mwDialog({ content: dialogContent(html), label: "Updates",
      onMount: (m, close) => { (/** @type {any} */ (window)).__mwUpdatesClose = close; bind(m, close); },
      onDismiss: () => { (/** @type {any} */ (window)).__mwUpdatesClose = null; } });
    return dlg.close;
  }
  window.mewlithAbout = (p) => openAbout(p || {});
  window.mewlithUpdates = (st) => openUpdates(st || { state: "checking" });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "?" || e.ctrlKey || e.metaKey || e.altKey) return;
    if (document.querySelector("#sbRoot.ed-editing")) return; // the video editor shows its own shortcuts
    const el = document.activeElement;
    if (el && ((/** @type {any} */ (el)).isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return;
    e.preventDefault(); openShortcuts();
  });
  function openShortcuts() {
    const mod = isMac ? "⌘" : "Ctrl";
    const keys = [[`${mod}+K`, "Quick commands: jump to any page, chat or setting"], [`${mod}+N`, "New chat"], [`${mod}+B`, "Toggle sidebar"],
      [`${mod}+.`, "Toggle preview panel"], [`${mod}+,`, "Settings"], ["Alt+←  /  Alt+→", "Back / forward"], ["Enter", "Send · Shift+Enter for a new line"],
      ["Esc", "Stop a run or close a dialog"], ["?", "This list"]];
    mwDialog({ content: dialogContent(`<h3>${icon("keyboard")} Keyboard shortcuts</h3><dl class="kv" style="grid-template-columns:max-content 1fr">${keys.map(([k, t]) => `<dt><kbd>${esc(k)}</kbd></dt><dd>${esc(t)}</dd>`).join("")}</dl><div class="row"><button type="button" class="btn primary" data-a="close">Close</button></div>`), label: "Keyboard shortcuts", onMount: (m, close) => { $('[data-a="close"]', m).onclick = close; } });
  }

  return { openAbout, openUpdates, openShortcuts };
}

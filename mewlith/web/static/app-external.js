// @ts-check
// External-browser permission dialog (MEW-02), moved verbatim from app.js:
// external links ask first, per origin, then open in the default browser.
import { $, esc } from "./app-dom.js";
import { mwCopyBtn } from "./ui-kit.js";

/** @param {any} ctx late-bound helpers (toast, openModal, copyText) @returns {any} */

export function createExternal(ctx) {
  const toast = (...a) => ctx.toast(...a);
  const mwDialog = (...a) => ctx.mwDialog(...a);
  const dialogContent = (...a) => ctx.dialogContent(...a);
  const EXT_ALLOW_KEY = "mewlith_allowed_external_origins";
  function getAllowedExternalOrigins() {
    try {
      const arr = JSON.parse(localStorage.getItem(EXT_ALLOW_KEY) || "[]");
      return Array.isArray(arr) ? new Set(arr.filter((s) => typeof s === "string")) : new Set();
    } catch { return new Set(); }
  }
  function allowExternalOrigin(origin) {
    try {
      const set = getAllowedExternalOrigins();
      set.add(origin);
      localStorage.setItem(EXT_ALLOW_KEY, JSON.stringify([...set]));
    } catch { /* storage unavailable */ }
  }
  async function launchExternalUrl(url) {
    const invoke = window.__TAURI__?.core?.invoke;
    if (typeof invoke === "function") {
      try {
        await invoke("open_external_url", { url });
        return true;
      } catch (err) {
        toast(`Could not open default browser: ${err?.message || err}. Copy the link instead.`, "bad", { copy: true });
        return false;
      }
    }
    const win = window.open(url, "_blank", "noopener,noreferrer");
    if (!win) toast("Pop-up blocked by browser. Copy the link to open it.", "warn", { copy: true });
    return !!win;
  }
  function isExternalHttpUrl(raw) {
    try {
      const u = new URL(raw, location.href);
      if (!["http:", "https:"].includes(u.protocol)) return null;
      if (u.origin === location.origin) return null;
      if ((u.hostname === "127.0.0.1" || u.hostname === "localhost") && u.port === location.port) return null;
      return u;
    } catch { return null; }
  }
  function openExternalWithPrompt(rawUrl, { label = "" } = {}) {
    const u = isExternalHttpUrl(rawUrl);
    if (!u) return Promise.resolve(false);
    const allowed = getAllowedExternalOrigins();
    if (allowed.has(u.origin)) return launchExternalUrl(u.href);
    return new Promise((resolve) => {
      const host = u.hostname;
      const href = u.href;
      mwDialog({ content: dialogContent(`
        <div class="ext-link-modal">
          <div class="ext-link-head">
            <span class="ext-link-mark" aria-hidden="true"><svg viewBox="0 0 110 110" width="18" height="18" aria-hidden="true"><g transform="translate(5 8)" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path stroke-width="7.4" d="M15 45 L24 10 L42 22 Q50 20 58 22 L76 10 L85 45 Q89 58 82 69 Q77 80 65 85 L65 63 L50 75 L35 63 L35 85 Q23 80 18 69 Q11 58 15 45 Z"/><path stroke-width="5.2" d="M35 37 L44 44 L35 51 M52 51 H62"/><path stroke-width="4.8" d="M5 46 L16 48 M5 57 L17 55 M84 48 L95 46 M83 55 L95 57"/></g></svg></span>
            <div class="ext-link-titles"><h3>Open external website?</h3><p class="ext-link-host"><span data-icon="external" aria-hidden="true"></span><span>${esc(host)}</span>${label ? `<span class="ext-link-label">${esc(label)}</span>` : ""}</p></div>
          </div>
          <p class="ext-link-note">Mewlith will open this link in your default browser (Brave, Chrome, Edge, Firefox, or Safari).</p>
          <div class="ext-link-url-row">
            <code class="ext-link-url" title="${esc(href)}">${esc(href)}</code>
            <button type="button" class="ext-link-copy" id="extCopyBtn" aria-label="Copy URL" title="Copy URL"><span data-icon="copy"></span><span>Copy</span></button>
          </div>
          <label class="ext-link-remember"><input type="checkbox" id="extAlways"><span>Always allow <b>${esc(host)}</b> without asking</span></label>
          <div class="ext-link-actions">
            <button type="button" class="btn" id="extCancel">Cancel</button>
            <button type="button" class="btn primary" id="extOpen"><span data-icon="external"></span>Open in browser</button>
          </div>
        </div>
      `), label: "Open external website",
        onDismiss: () => resolve(false),
        onMount: (m, close) => {
          $("#extCopyBtn", m).replaceWith(mwCopyBtn({ text: href, label: "URL", small: true }));
          $("#extCancel", m).onclick = () => { close(); resolve(false); };
          $("#extOpen", m).onclick = async () => {
            if ($("#extAlways", m)?.checked) allowExternalOrigin(u.origin);
            close();
            resolve(await launchExternalUrl(href));
          };
        }, });
    });
  }
  window.__mewlithOpenExternal = openExternalWithPrompt;
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = (/** @type {any} */ (e.target))?.closest?.("a[href]");
    if (!a || a.hasAttribute("download") || a.dataset.noExtPrompt === "1") return;
    const u = isExternalHttpUrl(a.getAttribute("href"));
    if (!u) return;
    e.preventDefault();
    openExternalWithPrompt(u.href, { label: (a.textContent || "").trim().slice(0, 60) });
  });

  return { openExternalWithPrompt };
}

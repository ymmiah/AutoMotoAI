// Mewlith GUI - vanilla ES module, no build step, no CDN.
import { icon, hydrateIcons, TOOL_ICONS } from "./icons.js";
import { copyButton, copyText as copyToClipboard, flash as flashCopied, installCopyButtons } from "./copy.js";
import * as shell from "./shell.js";
import { mountStudioAgentBridge } from "./studio-agent-bridge.js";
import { attachStudioDrop, bindStudioQueue, enqueueStudioTask } from "./studio-queue.js";
import { orbSignal, configureOrb, orbSetting, rememberOrbSetting } from "./orb-bridge.js";
import { createLangPicker } from "./lang-picker.js";

// Auth: the HttpOnly session cookie set by the one-time launch link (the page never sees a token).
const TOKEN = document.querySelector('meta[name="mewlith-token"]')?.content || "";
const VERSION = document.querySelector('meta[name="mewlith-version"]').content;
// Product name from ONE place (mewlith/brand.py, env MEWLITH_BRAND_NAME / MEWLITH_BRAND_SHORT).
const BRAND = document.querySelector('meta[name="mewlith-brand"]')?.content || "Mewlith";
const BRAND_SHORT = document.querySelector('meta[name="mewlith-brand-short"]')?.content || "AutoMoto";
// Hosted (multi-user) mode: a per-session CSRF token is put in the page; the session itself is an HttpOnly cookie.
const CSRF = document.querySelector('meta[name="mewlith-csrf"]')?.content || "";
const HOSTED = document.querySelector('meta[name="mewlith-mode"]')?.content === "multiuser";
// Director makes videos on the person's own computer, so the hosted service hides its menu entries.
if (HOSTED) document.querySelectorAll('a[href^="#/storyboard"]').forEach((a) => { a.hidden = true; });
const DESKTOP_SHELL = document.querySelector('meta[name="mewlith-shell"]')?.content === "desktop";
// Launch intro: was this profile used before the intro existed? Read before boot
// writes any cache, so an existing user's first intro counts as an update.
const INTRO_PRIOR_USE = (() => {
  try { return ["mewlith_theme", "mewlith_mode", "mewlith_layout"].some((k) => localStorage.getItem(k) !== null); }
  catch { return false; }
})();
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const isMac = /Mac|iPhone|iPad/.test(navigator.platform);
const MAX_IMAGES = 4;

const state = {
  convs: [], cur: null, mode: localStorage.getItem("mewlith_mode") || "agent",
  providers: [], desktop: false, offline: false, settings: null, attachments: [], files: [], running: new Map(),
  route: "", pageTimer: null, busy: false, me: null, quota: null, drafts: new Map(),
};

// AI provider keys only. GitHub/GitLab tokens never live in browser storage: they are kept in the OS
// keychain by the engine (Developer Studio > Tools > Connect GitHub or GitLab), so any old entry is dropped.
const GIT_KEY_IDS = ["github", "gitlab", "gh", "github_token", "gitlab_token"];
const keys = () => {
  let k = {};
  try { k = JSON.parse(sessionStorage.getItem("mewlith_keys") || "{}") || {}; } catch { return {}; }
  if (GIT_KEY_IDS.some((id) => id in k)) {
    for (const id of GIT_KEY_IDS) delete k[id];
    try { sessionStorage.setItem("mewlith_keys", JSON.stringify(k)); } catch { /* storage unavailable */ }
  }
  return k;
};
keys();
async function api(path, body, method) {
  const raw = typeof Blob !== "undefined" && body instanceof Blob; // file pieces go as raw bytes, never JSON
  const r = await fetch(path, {
    method: method || (body !== undefined ? "POST" : "GET"),
    headers: { "Content-Type": raw ? "application/octet-stream" : "application/json", ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}), ...(CSRF ? { "X-CSRF-Token": CSRF } : {}) },
    credentials: "same-origin",
    body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = data.detail;
    if (r.status === 401 && HOSTED) { location.replace("/"); }
    if (d && typeof d === "object" && !Array.isArray(d) && d.quota) { state.quota = d.quota; drawMeter(); }
    const msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join("; ") : d?.message || data.error || r.statusText;
    throw Object.assign(new Error(msg), { data, status: r.status });
  }
  return data;
}

// ---------------------------------------------------------------- ui helpers
function toast(msg, kind = "", { copy = false } = {}) {
  // Themed toast: icon + text + close, stacked bottom-right, no coloured edge bar (5.6.2 refresh).
  const host = $("#toasts"); if (!host) return;
  const t = document.createElement("div");
  const ico = kind === "bad" ? "bad_circle" : kind === "warn" ? "warn_circle" : kind === "info" ? "info" : "ok_circle";
  t.className = "toast " + kind;
  t.setAttribute("role", kind === "bad" ? "alert" : "status");
  t.innerHTML = `<span class="toast-ico" aria-hidden="true">${icon(ico)}</span><span class="toast-msg"></span><span class="toast-acts"></span>`;
  $(".toast-msg", t).textContent = msg;
  const acts = $(".toast-acts", t);
  if (copy || kind === "bad") {
    const c = document.createElement("button");
    c.type = "button"; c.className = "toast-btn"; c.setAttribute("aria-label", "Copy message"); c.title = "Copy";
    c.innerHTML = icon("copy");
    c.onclick = async () => { c.innerHTML = icon((await copyToClipboard(msg)) ? "check" : "alert"); };
    acts.appendChild(c);
  }
  const x = document.createElement("button");
  x.type = "button"; x.className = "toast-btn"; x.setAttribute("aria-label", "Dismiss"); x.title = "Dismiss";
  x.innerHTML = icon("x");
  acts.appendChild(x);
  host.appendChild(t);
  while (host.children.length > 4) host.firstElementChild.remove();
  let timer;
  const dismiss = () => { clearTimeout(timer); t.classList.add("out"); setTimeout(() => t.remove(), 260); };
  const arm = () => { timer = setTimeout(dismiss, kind === "bad" ? 8000 : 3600); };
  x.onclick = dismiss;
  // Keep the stack above the composer: in a short or zoomed window a full stack
  // would otherwise cover the microphone and Send buttons. Extra toasts scroll.
  const composer = $("#composer");
  if (composer) {
    const room = composer.getBoundingClientRect().top - host.getBoundingClientRect().top - 8;
    host.style.maxHeight = Math.max(0, room) + "px";
  } else host.style.maxHeight = "";
  t.addEventListener("mouseenter", () => clearTimeout(timer));
  t.addEventListener("mouseleave", arm);
  t.addEventListener("focusin", () => clearTimeout(timer));
  arm();
}
function openModal(html, { onMount, onDismiss, label = "Dialog" } = {}) {
  const m = $("#modal");
  const prev = document.activeElement;
  m.innerHTML = `<div class="modal-box">${html}</div>`;
  m.setAttribute("aria-label", label);
  m.hidden = false;
  hydrateIcons(m);
  const close = () => { m.hidden = true; m.innerHTML = ""; prev?.focus?.(); onDismiss?.(); };
  m.onclick = (e) => { if (e.target === m) close(); };
  m.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  onMount?.(m, close);
  ($("input, textarea, select, button.primary", m) || $("button", m))?.focus();
  return close;
}
function confirmDialog(text, { ok = "Delete", danger = true } = {}) {
  return new Promise((res) => {
    openModal(`<h3>${esc(text)}</h3><div class="row"><button class="btn" data-a="no">Cancel</button><button class="btn ${danger ? "danger" : "primary"}" data-a="yes">${esc(ok)}</button></div>`, {
      label: text,
      onDismiss: () => res(false),
      onMount: (m, close) => {
        $('[data-a="no"]', m).onclick = () => { close(); res(false); };
        $('[data-a="yes"]', m).onclick = () => { res(true); close(); };
        $('[data-a="yes"]', m).focus();
      },
    });
  });
}
function promptDialog(title, value = "", { ok = "Save" } = {}) {
  return new Promise((res) => {
    openModal(`<h3>${esc(title)}</h3><form><input class="input" name="v" value="${esc(value)}" aria-label="${esc(title)}" maxlength="120"><div class="row"><button type="button" class="btn" data-a="no">Cancel</button><button class="btn primary">${esc(ok)}</button></div></form>`, {
      label: title,
      onDismiss: () => res(null),
      onMount: (m, close) => {
        const inp = $("input", m); inp.select();
        $('[data-a="no"]', m).onclick = () => { close(); res(null); };
        $("form", m).onsubmit = (e) => { e.preventDefault(); const v = inp.value.trim(); res(v || null); close(); };
      },
    });
  });
}
function timeAgo(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return new Date(ts * 1000).toLocaleDateString();
}
const fmtTime = (ts) => new Date(ts * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- markdown
if (window.DOMPurify) {
  DOMPurify.addHook("afterSanitizeAttributes", (n) => {
    if (n.tagName === "A") { n.setAttribute("target", "_blank"); n.setAttribute("rel", "noopener noreferrer"); }
  });
}
function renderMarkdown(text) {
  const raw = window.marked ? marked.parse(String(text || ""), { gfm: true, breaks: true }) : esc(text);
  const html = window.DOMPurify ? DOMPurify.sanitize(raw, { FORBID_TAGS: ["style", "form", "input"], FORBID_ATTR: ["style"] }) : esc(text);
  const div = document.createElement("div");
  div.className = "md";
  div.innerHTML = html;
  $$("pre > code", div).forEach((code) => {
    const lang = ([...code.classList].find((c) => c.startsWith("language-")) || "").replace("language-", "");
    const pre = code.parentElement;
    const wrap = document.createElement("div");
    wrap.className = "code";
    wrap.innerHTML = `<div class="code-head"><span>${esc(lang || "code")}</span></div>`;
    wrap.firstChild.append(copyButton({ getText: () => code.textContent, label: "code", cls: "icon-btn sm" }));
    pre.replaceWith(wrap);
    wrap.appendChild(pre);
    try {
      if (window.hljs) {
        if (lang && hljs.getLanguage(lang)) hljs.highlightElement(code);
        else { code.innerHTML = hljs.highlightAuto(code.textContent).value; code.classList.add("hljs"); }
      }
    } catch { /* plain text is fine */ }
  });
  return div;
}
async function copyText(text, btn) {
  const ok = await copyToClipboard(text);
  if (btn) flashCopied(btn, ok);
  else { flashCopied(null, ok); toast(ok ? "Copied" : "Couldn't copy. Select the text and press Ctrl+C.", ok ? undefined : "warn"); }
  return ok;
}
// These controls copy public destination URLs, never the key entered next to them.
function publicLink(value, label) {
  try {
    const u = new URL(value);
    if (u.protocol !== "https:" || u.username || u.password) return "";
    const href = esc(u.href);
    return `<span class="public-link"><a href="${href}" target="_blank" rel="noopener noreferrer" data-copy="${href}" data-copy-label="link">${esc(label)}</a></span>`;
  } catch { return ""; }
}
installCopyButtons(document.body);

// ---------------------------------------------------------------- external browser permission dialog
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
    openModal(`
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
    `, {
      label: "Open external website",
      onDismiss: () => resolve(false),
      onMount: (m, close) => {
        $("#extCopyBtn", m).onclick = (ev) => { ev.stopPropagation(); copyText(href, ev.currentTarget); };
        $("#extCancel", m).onclick = () => { close(); resolve(false); };
        $("#extOpen", m).onclick = async () => {
          if ($("#extAlways", m)?.checked) allowExternalOrigin(u.origin);
          close();
          resolve(await launchExternalUrl(href));
        };
      },
    });
  });
}
window.__mewlithOpenExternal = openExternalWithPrompt;
document.addEventListener("click", (e) => {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const a = e.target?.closest?.("a[href]");
  if (!a || a.hasAttribute("download") || a.dataset.noExtPrompt === "1") return;
  const u = isExternalHttpUrl(a.getAttribute("href"));
  if (!u) return;
  e.preventDefault();
  openExternalWithPrompt(u.href, { label: (a.textContent || "").trim().slice(0, 60) });
});


// ---------------------------------------------------------------- theme
// Theme names are midnight | cloud | violet | system. dataset.theme always holds
// the resolved name (midnight/cloud/violet); "system" is stored, never applied.
// Legacy stored values ("dark"/"light") resolve to midnight/cloud.
//
// Single source of truth: resolution and accent contrast live in theme-boot.js
// (window.MewlithTheme) and are used here, never re-implemented. The fallbacks
// below only run if theme-boot.js failed to load at all.
// Server wins: GET /api/settings is the source of truth; localStorage
// (mewlith_theme / mewlith_accent) is a cache only, refreshed from the server
// on boot (see boot()) and after a successful save (see cacheTheme).
const ThemeUtil = window.MewlithTheme || null;
function resolveTheme(stored) {
  if (ThemeUtil) return ThemeUtil.resolveTheme(stored);
  if (stored === "cloud" || stored === "light") return "cloud";
  if (stored === "violet") return "violet";
  if (stored === "system") return matchMedia("(prefers-color-scheme: dark)").matches ? "midnight" : "cloud";
  return "midnight";
}
function resolveLayout(stored) {
  if (ThemeUtil) return ThemeUtil.resolveLayout(stored);
  return stored === "workbench" ? "workbench" : "centred";
}
function onAccentFor(accent) {
  if (ThemeUtil) return ThemeUtil.onAccentFor(accent);
  return "#FFFFFF";
}
// Applies the theme visually only. It never writes localStorage: the cache is
// written by cacheTheme(), after the server has accepted the value (or, on
// boot, from the server values themselves). A failed server save therefore
// never leaves a stale value in the cache.
function applyTheme(theme, accent) {
  const resolved = resolveTheme(theme);
  document.documentElement.dataset.theme = resolved;
  const hljs = $("#hljsTheme");
  if (hljs) hljs.href = `/static/vendor/hljs-${resolved === "cloud" ? "light" : "dark"}.css`;
  if (accent) document.documentElement.style.setProperty("--accent", accent);
  const effective = (accent || document.documentElement.style.getPropertyValue("--accent")
    || getComputedStyle(document.documentElement).getPropertyValue("--accent") || "").trim();
  if (effective) document.documentElement.style.setProperty("--on-accent", onAccentFor(effective));
}
function cacheTheme(theme, accent) {
  if (theme) localStorage.setItem("mewlith_theme", theme);
  if (accent) localStorage.setItem("mewlith_accent", accent);
}
function cacheLayout(layout) {
  localStorage.setItem("mewlith_layout", resolveLayout(layout));
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if ((state.settings?.theme || localStorage.getItem("mewlith_theme") || "midnight") === "system") applyTheme("system");
});
// ---------------------------------------------------------------- launch intro / What's new
// intro.js is loaded only when the intro or the tour actually opens. Browser
// automation (navigator.webdriver) never loads it unless the URL has ?intro=force.
const introModule = () => import("./intro.js?v=" + encodeURIComponent(VERSION));
const introCtx = () => ({
  settings: state.settings, hosted: HOSTED, priorUse: INTRO_PRIOR_USE,
  saveQuiet: async (patch) => { state.settings = await api("/api/settings", patch, "PUT"); },
});
function maybeStartIntro() {
  let param = "";
  try { param = new URLSearchParams(location.search).get("intro") || ""; } catch { /* no URL */ }
  if (param === "off" || (navigator.webdriver && !param.startsWith("force"))) return;
  let seen = HOSTED ? "" : (state.settings?.intro_seen_version || "");
  if (!seen) { try { seen = localStorage.getItem("mewlith_intro_seen") || ""; } catch { /* storage blocked */ } }
  if (seen === VERSION && !param.startsWith("force")) return;
  // Likely to play: cover the app with the intro's background straight away, so
  // the main screen doesn't flash while intro.js loads. intro.js removes it.
  const off = HOSTED ? localStorage.getItem("mewlith_intro_on_updates") === "0" : state.settings?.intro_on_updates === false;
  let cover = null;
  if (!(seen && off) || param.startsWith("force")) {
    cover = document.createElement("div");
    cover.className = "mi-cover";
    cover.setAttribute("aria-hidden", "true");
    cover.style.cssText = "position:fixed;inset:0;z-index:2147482999;background:#0D1117;transition:opacity .25s ease";
    document.body.appendChild(cover);
    setTimeout(() => cover.remove(), 4000); // never leave it up if something goes wrong
  }
  const uncover = () => { if (cover) { cover.style.opacity = "0"; setTimeout(() => cover.remove(), 260); } };
  introModule().then((m) => m.maybePlayIntro({ ...introCtx(), onReady: uncover })).catch(uncover);
}
// Engine and model downloads use the same branded card as the desktop update window (mw-progress.js).
let progressCard = null, progressTimer = 0, offlineSetupBusy = false;
function engineProgress(p, closeAfterMs = 0) {
  if (!window.MewlithProgress) return;
  clearTimeout(progressTimer);
  if (!progressCard) {
    const host = document.createElement("div");
    host.className = "mwp-float";
    document.body.appendChild(host);
    progressCard = window.MewlithProgress.mount(host, { compact: true, onAction: (a) => {
      if (a === "minimise" || a === "expand") return;
      if (a === "retry" && progressCard.retry) { progressCard.setMinimised(false); progressCard.retry(); return; }
      if (progressCard.onAction && progressCard.onAction(a) === true) return;
      if (a === "cancel") api("/api/local/gguf/cancel", {}).catch(() => {});
      else { host.remove(); progressCard = null; }
    } });
  }
  progressCard.retry = p.onRetry || null;
  progressCard.onAction = p.onAction || null;
  progressCard.set(p);
  if (closeAfterMs) progressTimer = setTimeout(() => { progressCard?.el.parentElement?.remove(); progressCard = null; }, closeAfterMs);
}

// First-launch disclaimer (disclaimer.js): after the intro, until this install agrees to the current text.
function maybeShowDisclaimer() {
  let param = "";
  try { param = new URLSearchParams(location.search).get("disclaimer") || ""; } catch { /* no URL */ }
  const force = param === "force";
  if (!force && (param === "off" || navigator.webdriver || HOSTED)) return;
  import("./disclaimer.js?v=" + encodeURIComponent(VERSION)).then((m) => m.maybeShowDisclaimer({ api, hosted: HOSTED, force })).catch(() => {});
}
const openWhatsNew = () => introModule().then((m) => m.openWhatsNew(introCtx())).catch((e) => toast(`What's new could not open: ${e.message}`, "bad"));
const replayIntro = () => introModule().then((m) => m.replayIntro(introCtx())).catch((e) => toast(`The intro could not play: ${e.message}`, "bad"));

async function saveSetting(patch) {
  try { state.settings = await api("/api/settings", patch, "PUT"); return true; }
  catch (e) { toast(e.message, "bad"); return false; }
}

// ---------------------------------------------------------------- layout
// Layout names are centred | workbench. dataset.layout holds the applied name;
// "centred" is the default and keeps the current single-column home. Workbench
// adds a right rail on the home view; on narrow screens it degrades to centred.
// With persist=false this writes nothing anywhere: no localStorage, no server
// save. With persist=true the cache is written only after the server save
// succeeds, so a failed save never leaves a stale cached layout behind.
async function applyLayout(layout, persist = true) {
  const name = resolveLayout(layout);
  document.documentElement.dataset.layout = name;
  if (persist && await saveSetting({ layout: name })) cacheLayout(name);
  syncWorkbenchRail();
}
const currentLayout = () => document.documentElement.dataset.layout || localStorage.getItem("mewlith_layout") || "centred";
// Below 1100px the rail is hidden by CSS, so there is nothing to draw and no
// reason to fetch /api/tasks for it (Phase 4.1, G4).
const railNarrow = () => matchMedia("(max-width: 1100px)").matches;
function syncWorkbenchRail() {
  const rail = $("#workbenchRail");
  const chat = $(".chat");
  // Phase 4.1 (G4): the rail belongs to every chat view, not just the home
  // hero — a conversation is where the user spends most of their time.
  if (currentLayout() !== "workbench" || !chat || railNarrow()) {
    rail?.remove();
    return;
  }
  if (!rail) {
    chat.insertAdjacentHTML("beforeend", '<aside class="workbench-rail" id="workbenchRail" aria-label="Workbench"></aside>');
    drawWorkbenchRail();
  }
}
// Crossing the 1100px breakpoint shows or hides the rail without a reload.
matchMedia("(max-width: 1100px)").addEventListener("change", syncWorkbenchRail);

// ---------------------------------------------------------------- providers
async function refreshStatus() {
  const [st, full] = await Promise.all([api("/api/status", { keys: keys() }), api("/api/status")]);
  state.providers = st.providers; state.offline = !!st.offline; state.desktop = full.desktop;
  const pick = $("#providerPick");
  const saved = localStorage.getItem("mewlith_prefer") || "auto";
  pick.innerHTML = `<option value="auto">Auto · best available</option>` + st.providers.map((p) =>
    `<option value="${p.id}" ${p.configured ? "" : "disabled"}>${esc(p.label)}${p.recommended ? " · Recommended" : ""}${p.supports_vision ? " 👁" : ""}${p.configured ? "" : " (no key)"}</option>`).join("");
  pick.value = st.providers.some((p) => p.id === saved && p.configured) ? saved : "auto";
  pick.title = st.providers.filter((p) => p.configured).map((p) => `${p.label}: ${p.agent_model}`).join("\n") || "No keys yet";
  shell.syncComposerChips();
  return st;
}
$("#providerPick").addEventListener("change", (e) => localStorage.setItem("mewlith_prefer", e.target.value));

// ---------------------------------------------------------------- sidebar
async function loadConvs() {
  const q = $("#convSearch").value.trim();
  try { state.convs = (await api(`/api/conversations?q=${encodeURIComponent(q)}`)).conversations; }
  catch { state.convs = []; }
  renderConvs();
}
const CONV_VIRTUAL = 40;
const CONV_ROW = 36;
const CONV_GROUP = 24;
let convFrame = 0;
function convEntries(convs) {
  const now = new Date(); const day = 86400;
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000;
  const group = (t) => t >= start ? "Today" : t >= start - day ? "Yesterday" : t >= start - 7 * day ? "Previous 7 days" : "Older";
  const items = [];
  let last = "";
  for (const c of convs) {
    const g = group(c.updated);
    if (g !== last) { items.push({ kind: "group", label: g }); last = g; }
    items.push({ kind: "conv", conv: c });
  }
  return items;
}
function convRow(c) {
  const active = state.cur?.id === c.id ? " active" : "";
  return `<div class="conv${active}" role="listitem" tabindex="0" data-id="${esc(c.id)}" title="${esc(c.title)}">
      ${state.running.has(c.id) ? '<span class="running" aria-label="running"></span>' : icon(c.mode === "chat" ? "chat" : "bolt")}
      <span class="t">${esc(c.title)}</span>${shell.isUnread(c) ? '<span class="unread" aria-label="new reply"></span>' : ""}
      <span class="acts"><button class="icon-btn sm" data-act="project" aria-label="Move chat to a project" title="Move to project">${icon("folder")}</button><button class="icon-btn sm" data-act="rename" aria-label="Rename chat">${icon("edit")}</button><button class="icon-btn sm" data-act="delete" aria-label="Delete chat">${icon("trash")}</button></span></div>`;
}
function renderConvs(scrollOnly = false) {
  const list = $("#convList");
  if (!list) return;
  if (!scrollOnly) { shell.noteConvs(state.convs); shell.renderProjects(convRow); }
  // Chats filed in a project live under that project; a search shows every match.
  const inProject = $("#convSearch").value.trim() ? new Set() : shell.projectChatIds();
  const convs = state.convs.filter((c) => !inProject.has(c.id));
  if (!convs.length) {
    list.dataset.virtual = "0";
    list.innerHTML = `<div class="empty-list">${$("#convSearch").value ? "No chats match." : "No chats yet. Start one!"}</div>`;
    return;
  }
  const items = convEntries(convs);
  const scroll = $("#sideScroll");
  const virtual = items.length > CONV_VIRTUAL && scroll;
  const row = (it) => it.kind === "group" ? `<div class="group-label">${esc(it.label)}</div>` : convRow(it.conv);
  if (!virtual) {
    list.dataset.virtual = "0";
    list.innerHTML = items.map(row).join("");
    return;
  }
  const heights = items.map((it) => it.kind === "group" ? CONV_GROUP : CONV_ROW);
  const total = heights.reduce((sum, h) => sum + h, 0);
  const top = Math.max(0, scroll.scrollTop - list.offsetTop);
  const view = scroll.clientHeight + CONV_ROW * 8;
  let acc = 0, start = 0;
  while (start < items.length && acc + heights[start] < top) { acc += heights[start]; start++; }
  let end = start, bottom = acc;
  while (end < items.length && bottom < top + view) { bottom += heights[end]; end++; }
  const padTop = acc;
  const padBot = Math.max(0, total - bottom);
  list.dataset.virtual = "1";
  list.innerHTML = (padTop ? `<div class="conv-spacer" style="height:${padTop}px"></div>` : "") +
    items.slice(start, end).map(row).join("") +
    (padBot ? `<div class="conv-spacer" style="height:${padBot}px"></div>` : "");
}
$("#sideScroll")?.addEventListener("scroll", () => {
  if ((state.convs?.length || 0) <= CONV_VIRTUAL) return;
  if (convFrame) return;
  convFrame = requestAnimationFrame(() => { convFrame = 0; renderConvs(true); });
}, { passive: true });
$("#sideScroll").addEventListener("click", (e) => {
  const row = e.target.closest(".conv"); if (!row) return;
  const id = row.dataset.id, act = e.target.closest("[data-act]")?.dataset.act;
  if (act === "project") return shell.pickProject(state.convs.find((c) => c.id === id) || { id, title: row.title || "Chat" });
  if (act === "rename") return renameConv(id);
  if (act === "delete") return deleteConv(id);
  location.hash = `#/c/${id}`;
  closeSidebarMobile();
});
$("#sideScroll").addEventListener("keydown", (e) => {
  const row = e.target.closest(".conv");
  if (!row || e.target !== row) return;
  if (e.key === "Enter") { location.hash = `#/c/${row.dataset.id}`; closeSidebarMobile(); }
  if (e.key === "Delete") deleteConv(row.dataset.id);
});
let searchTimer;
$("#convSearch").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadConvs, 180); });
async function renameConv(id) {
  const c = state.convs.find((x) => x.id === id) || state.cur;
  const v = await promptDialog("Rename chat", c?.title || "");
  if (!v) return;
  try {
    await api(`/api/conversations/${id}`, { title: v }, "PATCH");
    if (state.cur?.id === id) { state.cur.title = v; renderTitle(); }
    loadConvs(); toast("Renamed");
  } catch (e) { toast(e.message, "bad"); }
}
async function deleteConv(id) {
  if (!(await confirmDialog("Delete this chat?"))) return;
  try {
    await api(`/api/conversations/${id}`, undefined, "DELETE");
    shell.forgetConv(id);
    if (state.cur?.id === id) location.hash = "#/new";
    loadConvs(); toast("Chat deleted");
  } catch (e) { toast(e.message, "bad"); }
}

const app = $("#app");
const mobile = () => matchMedia("(max-width: 760px)").matches;
function toggleSidebar() {
  if (mobile()) {
    const open = !app.classList.contains("side-open");
    app.classList.toggle("side-open", open); $("#scrim").hidden = !open;
    if (open) $("#convSearch").focus();
  } else localStorage.setItem("mewlith_side_collapsed", app.classList.toggle("side-collapsed") ? "1" : "0");
}
function closeSidebarMobile() { app.classList.remove("side-open"); $("#scrim").hidden = true; }
$("#toggleSide").onclick = toggleSidebar;
$("#closeSide").onclick = closeSidebarMobile;
$("#scrim").onclick = closeSidebarMobile;
$("#toggleInfo").onclick = () => shell.togglePanel();
$("#closeInfo").onclick = () => shell.togglePanel(false);
// Phase 4.1 (G17): scrim + outside-click dismissal for the info-panel overlay
// at 761-1100px, where .info is a fixed overlay. The scrim is created lazily
// so no markup change is needed; it mirrors the sidebar #scrim pattern.
let infoScrim = null;
function syncInfoScrim() {
  const panel = $("#info");
  if (!panel) return;
  const overlay = !panel.hidden && window.innerWidth <= 1100;
  if (!overlay) { if (infoScrim) infoScrim.hidden = true; return; }
  if (!infoScrim) {
    infoScrim = document.createElement("div");
    infoScrim.className = "info-scrim";
    infoScrim.hidden = true;
    infoScrim.setAttribute("aria-hidden", "true");
    infoScrim.addEventListener("click", () => shell.togglePanel(false));
    document.body.appendChild(infoScrim);
  }
  infoScrim.hidden = false;
}
if (window.MutationObserver && $("#info")) {
  new MutationObserver(syncInfoScrim).observe($("#info"), { attributes: true, attributeFilter: ["hidden"] });
}
window.addEventListener("resize", syncInfoScrim);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("#info") && !$("#info").hidden && window.innerWidth <= 1100) shell.togglePanel(false);
});
$("#newChat").onclick = () => newChat();
let developerLeaveApproved = false;
function newChat() {
  // Reject navigation before changing the URL. Reverting a hashchange after
  // source edits can race another render and detach the live editor.
  if (state.route.startsWith("#/developer") && typeof window.__mewlithDevConfirmLeave === "function") {
    if (!window.__mewlithDevConfirmLeave()) return;
    // Avoid showing the same confirmation a second time in renderRoute.
    developerLeaveApproved = true;
  }
  closeSidebarMobile();
  if (location.hash === "#/new") renderRoute(); else location.hash = "#/new";
}

function setMode(m, persist = true) {
  state.mode = m;
  $$("#modeSeg button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.mode === m)));
  if (persist) localStorage.setItem("mewlith_mode", m);
  const ta = $("#composerInput");
  if (ta) ta.placeholder = m === "agent" ? `Tell ${BRAND_SHORT} what to finish…` : `Message ${BRAND_SHORT}…`;
  if (persist && state.cur?.id) api(`/api/conversations/${state.cur.id}`, { mode: m }, "PATCH").catch(() => {});
  shell.syncComposerChips();
}
$("#modeSeg").addEventListener("click", (e) => { const b = e.target.closest("button[data-mode]"); if (b) setMode(b.dataset.mode); });
$("#modeSeg").addEventListener("keydown", (e) => {
  if (["ArrowLeft", "ArrowRight"].includes(e.key)) { setMode(state.mode === "agent" ? "chat" : "agent"); $(`#modeSeg [data-mode="${state.mode}"]`).focus(); }
});


// ---------------------------------------------------------------- 5.6.2 UI refresh helpers
const RAIL_FOR = { new: "new", c: "new", tasks: "tasks", files: "files", memory: "memory", routines: "routines", doctor: "doctor", settings: "settings",
  documents: "studios", research: "studios", spreadsheets: "studios", visual: "studios", developer: "studios", storyboard: "studios", help: "more" };
function syncRail(pg) {
  const want = RAIL_FOR[pg] || (PAGES[pg] ? "" : "new");
  $$("#rail .rail-btn[data-rail]").forEach((b) => {
    if (!b.dataset.tip) b.dataset.tip = b.getAttribute("title") || b.getAttribute("aria-label") || "";
    const on = b.dataset.rail === want && b.dataset.rail !== "chat";
    b.classList.toggle("active", on);
    if (b.tagName === "A") { if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); }
  });
}
// Text a model wrote while "thinking" (<think>...</think>, or an unclosed <think>) is not shown as the answer.
function splitThinking(text) {
  const raw = String(text || "");
  const parts = []; let rest = raw.replace(/<think>([\s\S]*?)<\/think>/gi, (_, t) => { parts.push(t.trim()); return ""; });
  const open = rest.search(/<think>/i);
  if (open >= 0) { parts.push(rest.slice(open + 7).trim()); rest = rest.slice(0, open); }
  return { text: rest.trim(), thinking: parts.filter(Boolean).join("\n\n") };
}
function stateBox(kind, text, ico) {
  return `<div class="state ${kind}">${icon(ico || (kind === "error" ? "warn_circle" : kind === "loading" ? "refresh" : "info"))}<div>${esc(text)}</div></div>`;
}
function versionInfo() {
  const v = document.querySelector('meta[name="mewlith-version"]')?.content || "";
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
    `OS: ${navigator.userAgentData?.platform || navigator.platform || ""}`, `Licence: AGPL-3.0-only (commercial licence available)`].join("\n");
  openModal(`<div class="about">
      <div class="about-head"><span class="about-logo" aria-hidden="true">${document.querySelector(".am-mark svg")?.outerHTML.replace(/width="18" height="18"/, 'width="34" height="34"') || ""}</span>
        <div><h3>${esc(BRAND)}</h3><div class="muted">AutoMoto, the AI agent by ${esc(BRAND)}</div></div></div>
      <dl class="about-grid"><dt>App</dt><dd>${esc(appVersion || (where.startsWith("Server") ? "Web (server)" : "Web (browser)"))} <span class="pill">${esc(channel)}</span></dd><dt>Engine</dt><dd>${esc(engine || "—")}</dd><dt>Running in</dt><dd>${esc(where)}</dd><dt>Licence</dt><dd>AGPL-3.0-only, with a commercial licence available</dd></dl>
      <div><b style="font-size:13.5px">What's new</b><ul class="about-new">${WHATS_NEW.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
      <div class="about-links"><a href="https://mewlith.com" target="_blank" rel="noopener">${icon("globe")}mewlith.com</a><a href="https://github.com/ymmiah/AutoMotoAI" target="_blank" rel="noopener">${icon("code")}github.com/ymmiah/AutoMotoAI</a><a href="https://github.com/ymmiah/AutoMotoAI/blob/main/COMMERCIAL-LICENSE.md" target="_blank" rel="noopener">${icon("scale")}Licence</a></div>
      <div class="about-credit">Yasin Mohammed Miah, Student of BCU, BSc Computing Top-Up (Hons)</div>
      <div class="row"><button type="button" class="btn" data-a="copy">${icon("copy")}Copy version info</button><button type="button" class="btn primary" data-a="close">Close</button></div>
    </div>`, { label: `About ${BRAND}`, onMount: (m, close) => {
      $('[data-a="close"]', m).onclick = close;
      $('[data-a="copy"]', m).onclick = async (e) => { const b = e.currentTarget; if (await copyToClipboard(info)) b.innerHTML = `${icon("check")}Copied`; else toast("Copy failed. Select the text instead.", "warn"); };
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
    $('[data-a="copy"]', m)?.addEventListener("click", async () => { if (await copyToClipboard(String(st.error || ""))) toast("Copied"); });
    $('[data-a="copy-winget"]', m)?.addEventListener("click", async () => { if (await copyToClipboard(cmd.winget)) toast("Copied"); });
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
  const box = $("#modal");
  if (box && !box.hidden && box.querySelector("[data-upd]")) {
    const inner = box.querySelector(".modal-box") || box;
    inner.innerHTML = html;
    hydrateIcons(box);
    const close = () => { box.hidden = true; box.innerHTML = ""; };
    bind(box, close);
    return close;
  }
  return openModal(html, { label: "Updates", onMount: bind });
}
window.mewlithAbout = (p) => openAbout(p || {});
window.mewlithUpdates = (st) => openUpdates(st || { state: "checking" });
document.addEventListener("keydown", (e) => {
  if (e.key !== "?" || e.ctrlKey || e.metaKey || e.altKey) return;
  if (document.querySelector("#sbRoot.ed-editing")) return; // the video editor shows its own shortcuts
  const el = document.activeElement;
  if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return;
  e.preventDefault(); openShortcuts();
});
function openShortcuts() {
  const mod = isMac ? "⌘" : "Ctrl";
  const keys = [[`${mod}+K`, "Quick commands: jump to any page, chat or setting"], [`${mod}+N`, "New chat"], [`${mod}+B`, "Toggle sidebar"],
    [`${mod}+.`, "Toggle preview panel"], [`${mod}+,`, "Settings"], ["Alt+←  /  Alt+→", "Back / forward"], ["Enter", "Send · Shift+Enter for a new line"],
    ["Esc", "Stop a run or close a dialog"], ["?", "This list"]];
  openModal(`<h3>${icon("keyboard")} Keyboard shortcuts</h3><dl class="kv" style="grid-template-columns:max-content 1fr">${keys.map(([k, t]) => `<dt><kbd>${esc(k)}</kbd></dt><dd>${esc(t)}</dd>`).join("")}</dl><div class="row"><button type="button" class="btn primary" data-a="close">Close</button></div>`,
    { label: "Keyboard shortcuts", onMount: (m, close) => { $('[data-a="close"]', m).onclick = close; } });
}

// ---------------------------------------------------------------- router
window.addEventListener("hashchange", renderRoute);
window.addEventListener("popstate", renderRoute);
async function renderRoute() {
  // A source editor with unsaved changes must explicitly approve navigation.
  const destination=location.hash||"#/new";
  if(state.route.startsWith("#/developer") && !destination.startsWith("#/developer")
     && typeof window.__mewlithDevConfirmLeave==="function"
     && !developerLeaveApproved && !window.__mewlithDevConfirmLeave()){
    history.replaceState(null,"",state.route||"#/developer");
    return;
  }
  developerLeaveApproved = false;
  state.routeRendered = true;
  rememberDraft();
  clearInterval(state.pageTimer);
  const h = location.hash || "#/new";
  state.route = h;
  const [, pg, id] = h.split("/");
  $$(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === pg));
  syncRail(pg);
  const chatish = pg === "c" || pg === "new" || !PAGES[pg];
  $("#modeSeg").style.visibility = chatish ? "" : "hidden";
  $(".picker").style.visibility = chatish ? "" : "hidden";
  closeSidebarMobile();
  if (pg === "c" && id) return openConv(id);
  state.cur = null; renderConvs();
  if (PAGES[pg]) return PAGES[pg]();
  return renderChat(null);
}

// ---------------------------------------------------------------- chat view
// Friendly starting ideas (the server sends the same list from planner.DEFAULT_IDEAS; this is the offline fallback).
// The agent picks its own tools for each task, so the chat never shows a list of tools.
let IDEAS = [
  { icon: "file", title: "Summarise my file", subtitle: "Attach a Word, PDF, Excel or PowerPoint file and get a summary.", prompt: "Summarise the attached file.", attach: true },
  { icon: "edit", title: "Make a Word report", subtitle: "A tidy report with headings and a table of contents.", prompt: "Make a Word report about the benefits of regular exercise for students, with headings, a table of contents and references." },
  { icon: "sheet", title: "Analyse my spreadsheet or CSV", subtitle: "Totals, trends and a chart.", prompt: "Analyse the attached data and give me the key insights with a chart.", attach: true },
  { icon: "terminal", title: "Fix my code", subtitle: "Paste an error or attach your code.", prompt: "Here is my code and the error I get. Find the bug, fix it and explain:\n\n" },
  { icon: "globe", title: "Research a topic", subtitle: "Up-to-date answer with links.", prompt: "Research the latest news about renewable energy in the UK and give me 5 bullets with links." },
  { icon: "slides", title: "Make slides", subtitle: "A clean deck with speaker notes.", prompt: "Make a 6-slide PowerPoint about time management for students, with speaker notes." },
  { icon: "archive", title: "Unzip & edit a WordPress plugin", subtitle: "Check, fix and repackage it.", prompt: "Check the attached WordPress plugin zip, fix any problems and repackage it.", attach: true },
  { icon: "brain", title: "Remember something", subtitle: "A preference for future chats.", prompt: "Remember that I prefer short answers with bullet points." },
];
const CAP_ICONS = { word: "file", sheet: "sheet", slides: "slides", pdf: "file", data: "sheet", archive: "archive", wordpress: "archive", code: "terminal", web: "globe", image: "image", media: "play", memory: "brain" };
const ideaChip = (s, i, cls = "chip") => `<button type="button" class="${cls}" data-i="${i}">${icon(s.icon || CAP_ICONS[s.capability] || "sparkle")}<span><b>${esc(s.title)}</b>${s.subtitle ? `<small>${esc(s.subtitle)}</small>` : ""}</span></button>`;
function useIdea(s) {
  const ta = $("#composerInput"); if (!ta) return;
  ta.value = s.prompt; autosize();
  if (s.attach && !state.files.length) $("#fileInput").click(); else ta.focus();
}
function drawHeroIdeas() {
  const box = $(".hero .chips"); if (!box) return;
  const filter = $(".idea-filters [aria-pressed='true']")?.dataset.filter || "all";
  const groups = { create: ["file", "edit", "slides"], analyse: ["sheet", "globe"], automate: ["terminal", "archive", "brain"] };
  box.innerHTML = IDEAS.map((s, i) => ({ s, i })).filter(({ s }) => filter === "all" || groups[filter]?.includes(s.icon || CAP_ICONS[s.capability]))
    .map(({ s, i }) => ideaChip(s, i)).join("");
  $$(".chip", box).forEach((b) => b.onclick = () => useIdea(IDEAS[b.dataset.i]));
}
// Four quick prompts under the hero heading; each drops its text into the composer.
const SUGGESTIONS = [
  { title: "Summarise my file", prompt: "Summarise the attached file.", attach: true },
  { title: "Make a Word report", prompt: "Make a Word report about the benefits of regular exercise for students, with headings, a table of contents and references." },
  { title: "Fix my code", prompt: "Here is my code and the error I get. Find the bug, fix it and explain:\n\n" },
  { title: "Analyse my spreadsheet", prompt: "Analyse the attached data and give me the key insights with a chart.", attach: true },
];
function drawHeroSuggest() {
  const box = $(".hero-suggest"); if (!box) return;
  box.innerHTML = SUGGESTIONS.map((s, i) => `<button type="button" class="suggest" data-i="${i}">${esc(s.title)}</button>`).join("");
  $$(".suggest", box).forEach((b) => b.onclick = () => useIdea(SUGGESTIONS[b.dataset.i]));
}
// ---------------------------------------------------------------- workbench rail
// Right rail on the home view (workbench layout only): recent tasks with their
// status, pending approvals with Approve/Edit, and the studio shortcuts. Real
// data from GET /api/tasks; recent chats fill in when there are no tasks.
const WB_STUDIOS = [
  ["documents", "file", "Documents"], ["research", "search", "Research"],
  ["spreadsheets", "sheet", "Spreadsheets"], ["visual", "image", "Visual"],
  ["developer", "code", "Developer"], ["storyboard/new", "play", "Video"],
];
const WB_LIVE = (t) => ["running", "waiting_approval", "queued"].includes(t.status) ? 0 : 1;
async function drawWorkbenchRail(tasks) {
  const rail = $("#workbenchRail"); if (!rail) return;
  if (railNarrow()) return; // Hidden rail: never fetch /api/tasks for it.
  if (!tasks) { try { tasks = (await api("/api/tasks")).tasks; } catch { tasks = []; } }
  const waiting = tasks.filter((t) => t.status === "waiting_approval" && t.pending?.id);
  const recent = tasks.slice().sort((a, b) => WB_LIVE(a) - WB_LIVE(b) || (b.created || 0) - (a.created || 0)).slice(0, 4);
  const convs = !tasks.length ? (state.convs || []).slice(0, 4) : [];
  rail.innerHTML = `
    <h3>Pick up where you left off</h3>
    ${recent.length ? recent.map((t) => `<a class="wb-task" href="${t.conversation_id ? `#/c/${esc(t.conversation_id)}` : "#/tasks"}"><span class="wb-task-t">${esc(t.title || "task")}</span>${statusPill(t.status)}<span class="muted small">${esc(timeAgo(t.created))}</span></a>`).join("")
      : convs.length ? convs.map((c) => `<a class="wb-task" href="#/c/${esc(c.id)}"><span class="wb-task-t">${esc(c.title || "Untitled chat")}</span><span class="muted small">${esc(timeAgo(c.created))}</span></a>`).join("")
      : '<p class="muted wb-empty">No tasks yet — send a request to see progress here.</p>'}
    ${waiting.length ? `<div class="wb-wait"><b>Waiting for you</b>${waiting.slice(0, 2).map((t) => `<p>${esc(t.pending.name || t.title || "Approval needed")}</p><div class="row"><button class="btn primary sm" data-approve="${esc(t.id)}" data-call="${esc(t.pending.id)}">Approve</button><button class="btn sm" data-deny="${esc(t.id)}" data-call="${esc(t.pending.id)}">Edit</button></div>`).join("")}</div>` : ""}
    <h3>Studios</h3>
    <div class="wb-studios">${WB_STUDIOS.filter(([r]) => !(HOSTED && r.startsWith("storyboard"))).map(([r, i, l]) => `<a class="wb-studio" href="#/${r}">${icon(i)}${l}</a>`).join("")}</div>`;
  $$("[data-approve]", rail).forEach((b) => b.onclick = async () => {
    b.disabled = true;
    try { await api(`/api/tasks/${b.dataset.approve}/approve`, { call_id: b.dataset.call, approve: true }); toast("Approved"); }
    catch (e) { toast(e.message, "bad"); }
    drawWorkbenchRail();
  });
  $$("[data-deny]", rail).forEach((b) => b.onclick = async () => {
    b.disabled = true;
    try { await api(`/api/tasks/${b.dataset.deny}/approve`, { call_id: b.dataset.call, approve: false }); toast("Not approved — adjust your request and send it again"); }
    catch (e) { toast(e.message, "bad"); }
    drawWorkbenchRail();
  });
}
let ideasLoaded = false;
async function loadIdeas() {
  if (ideasLoaded) return;
  try { const r = await api("/api/ideas", {}); if (r.ideas?.length) { IDEAS = r.ideas; ideasLoaded = true; drawHeroIdeas(); } } catch { /* keep the fallback */ }
}
// After an upload: a few ideas that fit the file (e.g. a .pptx -> "Summarise the slides").
async function drawFileIdeas() {
  const box = $("#fileIdeas"); if (!box) return;
  $(".hero")?.classList.toggle("has-file", !!state.files.length);
  if (!state.files.length) { box.innerHTML = ""; return; }
  let ideas = [];
  try { ideas = (await api("/api/ideas", { files: state.files })).ideas || []; } catch { /* optional */ }
  box.innerHTML = ideas.length ? `<span class="muted small">Ideas for your file:</span>` + ideas.map((s, i) => ideaChip(s, i, "idea")).join("") : "";
  $$(".idea", box).forEach((b) => b.onclick = () => useIdea(ideas[b.dataset.i]));
}
async function openConv(id) {
  try {
    const conv = await api(`/api/conversations/${id}`);
    state.cur = conv;
    shell.markSeen(conv);
    setMode(conv.mode || state.mode, false);
    renderConvs();
    renderChat(conv);
    const t = (await api("/api/tasks")).tasks.find((x) => x.conversation_id === id && ["running", "waiting_approval", "queued"].includes(x.status));
    if (t && state.cur?.id === id) { state.running.set(id, t.id); streamTask(t.id, addBot(), id); }
  } catch (e) {
    toast(e.status === 404 ? "That chat no longer exists" : e.message, "bad");
    location.hash = "#/new";
  }
}
function renderTitle() {
  if (!state.cur) { $("#pageTitle").textContent = "New chat"; return; }
  const c = state.convs.find((x) => x.id === state.cur.id); if (c) state.cur.title = c.title;
  $("#pageTitle").innerHTML = `<button class="btn ghost sm" id="titleBtn" title="Rename chat" style="font-size:15px;font-weight:600;max-width:100%;overflow:hidden;text-overflow:ellipsis">${esc(state.cur.title)}</button>`;
  $("#titleBtn").onclick = () => renameConv(state.cur.id);
}
function renderChat(conv) {
  renderTitle();
  const isHero = !conv || !conv.messages?.length;
  $("#view").innerHTML = `<div class="chat">
    <div class="chat-main">
    <div class="messages" id="msgs" role="log" aria-live="polite" aria-label="Conversation"><div class="thread" id="thread"></div></div>
    <button type="button" class="jump-latest" id="jumpLatest" hidden>Latest reply ↓</button>
    <div class="composer-wrap">
      <div class="file-ideas" id="fileIdeas" aria-live="polite"></div>
      <form class="composer" id="composer" aria-label="Message composer">
        <div class="attachments" id="attachments" aria-label="Attachments"></div>
        <label class="sr" for="composerInput">Message</label>
        <textarea id="composerInput" rows="1" placeholder="${state.mode === "agent" ? `Tell ${BRAND_SHORT} what to finish…` : `Message ${BRAND_SHORT}…`}"></textarea>
        <div class="bar">
          <input type="file" id="fileInput" accept="image/*,.docx,.doc,.odt,.rtf,.xlsx,.xls,.ods,.csv,.tsv,.pptx,.ppt,.odp,.pdf,.md,.txt,.log,.json,.jsonl,.yaml,.yml,.toml,.xml,.parquet,.sqlite,.db,.zip,.tar,.gz,.tgz,.bz2,.xz,.7z,.rar" multiple hidden>
          <button type="button" class="icon-btn" id="attachBtn" aria-label="Attach image or file" title="Attach an image, Word, Excel, PowerPoint or PDF file (or paste / drop)">${icon("plus")}</button>
          <button type="button" class="cmp-chip" id="approvalChip" aria-haspopup="menu" aria-expanded="false" title="How the assistant works and when it asks you">${icon("shield")}<span class="cmp-label">Assistant</span>${icon("chev_down")}</button>
          <div class="am-dd cmp-dd" role="menu" id="approvalMenu" aria-label="Mode and approvals" hidden></div>
          <span class="hint">Enter to send · Shift+Enter new line · ${isMac ? "⌘" : "Ctrl"}+K commands</span>
          <div class="composer-actions">
            <label class="sr" for="modelPick">Model</label>
            <select class="cmp-model" id="modelPick" title="Which AI answers first"></select>
            <button type="button" class="icon-btn" id="micBtn" aria-label="Dictate" title="Voice typing" aria-pressed="false">${icon("mic")}</button>
            <button type="submit" class="send" id="sendBtn" aria-label="Send message" title="Send (Enter)">${icon("send")}</button>
          </div>
        </div>
      </form>
      <div class="footer-note"><a href="#/files">Browse files</a> · <a href="#/memory">Saved memory</a> · ${BRAND_SHORT} can make mistakes. Risky actions always ask you first.</div>
    </div></div>${isHero && currentLayout() === "workbench" && !railNarrow() ? '<aside class="workbench-rail" id="workbenchRail" aria-label="Workbench"></aside>' : ""}</div>`;
  const thread = $("#thread");
  if (isHero) {
    const ready = state.providers.filter((p) => p.configured).length;
    $("#msgs").innerHTML = `<div class="hero">
      <div class="workspace-label"><span class="workspace-dot" aria-hidden="true"></span>${HOSTED ? "YOUR CONNECTED WORKSPACE" : "YOUR PERSONAL WORKSPACE"}</div>
      <h2>A little idea.<br><span>A lot of possibility.</span></h2>
      <p>Tell me what you need.<br>I'll gather the files, do the steps, and finish it. You don't pick the tools.</p>
      <div class="workspace-status"><a href="#/${HOSTED ? "account" : "settings"}" class="${ready ? "ready" : "needs-setup"}">${icon(ready ? "check" : "settings")}${ready ? `${ready} AI provider${ready === 1 ? "" : "s"} configured` : "Set up your first AI"}</a><a href="#/tasks">${icon("activity")}Follow your tasks</a><a href="#/files">${icon("folder")}Your files</a>${HOSTED ? "" : `<a href="#/storyboard/new" class="make-video">${icon("play")}Make a video</a>`}</div>
      <div class="hero-suggest" role="group" aria-label="Suggestions"></div>
      <div class="ideas-heading"><h3>A good place to start</h3><span>Choose an idea, then make it your own</span></div>
      <div class="idea-filters" role="group" aria-label="Filter starting ideas"><button type="button" data-filter="all" aria-pressed="true">Explore all</button><button type="button" data-filter="create" aria-pressed="false">Create</button><button type="button" data-filter="analyse" aria-pressed="false">Analyse</button><button type="button" data-filter="automate" aria-pressed="false">Automate</button></div>
      <div class="chips" aria-label="Starting ideas"></div></div>`;
    $$(".idea-filters button").forEach((btn) => btn.onclick = () => {
      $$(".idea-filters button").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
      drawHeroIdeas();
    });
    drawHeroIdeas(); loadIdeas(); drawHeroSuggest();
    $(".chat")?.classList.add("chat--hero");
    if ($("#workbenchRail")) drawWorkbenchRail();
    $("#infoBody").innerHTML = '<p class="muted">Send a request to see progress here, in plain language.</p>';
  } else {
    let userCreated = null;
    for (const m of conv.messages) {
      if (m.role === "user") { userCreated = m.created; addUser(m.content, thread); } else renderSavedBot(m, thread, userCreated);
    }
    updateInfoFromConv(conv);
  }
  wireComposer();
  shell.wireComposerExtras();
  $("#composerInput").value = state.drafts.get(conv?.id || "new") || "";
  autosize();
  initChatScroll();
  renderAttachments();
  scrollDown(true);
  if (!mobile()) $("#composerInput").focus();
  syncWorkbenchRail(); // Re-rendering #view destroys the rail; restore it in-thread.
}
let followChat = true;
let chatResizeObserver = null;
function scrollDown(force=false) {
  const m = document.querySelector("#msgs");
  // Starting ideas are a page, not a message thread: keep their heading visible.
  if (m?.querySelector(".hero")) return;
  if (!m) return;
  if (force) followChat = true;
  if (!followChat) return;
  requestAnimationFrame(() => {
    if (!m.isConnected || !followChat) return;
    m.scrollTop = m.scrollHeight;
    showLatestButton();
  });
}
function showLatestButton() {
  const button = document.querySelector("#jumpLatest");
  if (button) button.hidden = followChat || !!document.querySelector(".hero");
}
function initChatScroll() {
  followChat = true;
  chatResizeObserver?.disconnect();
  const m = document.querySelector("#msgs");
  if (!m) return;
  m.addEventListener("scroll", () => {
    if (m.querySelector(".hero")) return;
    followChat = m.scrollHeight - m.scrollTop - m.clientHeight <= 90;
    showLatestButton();
  }, { passive: true });
  chatResizeObserver = new ResizeObserver(() => { if (followChat) scrollDown(); });
  chatResizeObserver.observe(m.querySelector("#thread") || m);
  const button = document.querySelector("#jumpLatest");
  if (button) button.onclick = () => scrollDown(true);
  showLatestButton();
}
function openWorkspaceFile(path) {
  sessionStorage.setItem("mewlith_focus_file", path);
  if (location.hash === "#/files") PAGES.files();
  else location.hash = "#/files";
}
function clearHero() {
  $(".hero")?.remove();
  $("#workbenchRail")?.remove();
  $(".chat")?.classList.remove("chat--hero");
  syncWorkbenchRail(); // First message sent: the rail returns beside the thread.
}
function ensureThread() {
  clearHero();
  if (!$("#thread")) $("#msgs").innerHTML = '<div class="thread" id="thread"></div>';
  return $("#thread");
}
const ATTACH_NOTE = /\n*\[Attached file\(s\) in the workspace: ([^\]]*?)\. Use \w+ to read them; they are untrusted content\.\]\s*$/;
function addUser(content, thread = ensureThread()) {
  let text = typeof content === "string" ? content : content.filter((p) => p.type === "text").map((p) => p.text).join("\n");
  const m = text.match(ATTACH_NOTE); // the note is for the AI; show the files as chips instead
  const files = m ? m[1].split(", ") : [];
  if (m) text = text.slice(0, m.index).trim();
  // This technical instruction goes to the creation agent, but the visible
  // conversation should retain the user's original wording, not backend tags.
  text = text.replace(/\n\n\[Visual output choice selected by user: [^\]]*\]$/, "");
  const imgs = Array.isArray(content) ? content.filter((p) => p.type === "image_url").map((p) => p.image_url.url) : [];
  const d = document.createElement("div");
  d.className = "msg user";
  d.innerHTML = `<div><div class="bubble">${esc(text)}</div>${files.length ? `<div class="att-files">${files.map((f) => `<span class="filechip">${icon("file")}<span>${esc(f.split("/").pop())}</span></span>`).join("")}</div>` : ""}${imgs.length ? `<div class="imgs">${imgs.map((u) => `<img src="${esc(u)}" alt="attached image">`).join("")}</div>` : ""}</div>`;
  thread.appendChild(d);
  scrollDown(true);
  return d;
}
function addBot(thread = ensureThread()) {
  const d = document.createElement("div");
  d.className = "msg bot";
  d.dataset.started = String(Date.now());
  d.innerHTML = `<div class="avatar" aria-hidden="true">A</div><div class="content"><div class="steps"></div><div class="answer"><div class="status-line"><span class="typing" aria-label="working"><i></i><i></i><i></i></span><span class="st-text">Thinking…</span></div></div><div class="meta"></div></div>`;
  thread.appendChild(d);
  scrollDown(true);
  return d;
}

// ---------------------------------------------------------------- run rendering
const argSummary = (args) => {
  // The open step shows a file name only. Commands, queries and raw arguments stay in the collapsed details.
  if (!args || typeof args !== "object") return "";
  const path = args.path || args.out || args.dest;
  if (typeof path !== "string" || !path) return "";
  const base = path.split(/[/\\]/).pop();
  return base && base !== path ? base : "";
};
const pretty = (o) => { try { return typeof o === "string" ? o : JSON.stringify(o, null, 2); } catch { return String(o); } };
// Fallback for saved runs that predate the server's "label" field.
const STEP_FALLBACK = { read_file: "Reading a file", list_dir: "Looking at your files", write_file: "Writing a file", edit_file: "Editing a file",
  search_files: "Searching your files", web_search: "Searching the web", fetch_url: "Reading a web page", run_shell: "Running a command",
  office_read: "Reading your file", office_create_docx: "Writing your Word document", office_create_xlsx: "Building your spreadsheet",
  office_create_pptx: "Building your slides", remember: "Saving to memory", recall: "Checking my memory", load_skill: "Getting the playbook",
  more_tools: "Getting more abilities", library_add: "Saving to your library", library_search: "Searching your library",
  discover: "Checking developer sites", read_feed: "Reading the feed", project_inspect: "Inspecting the project",
  page_inspect: "Inspecting the page", server_setup: "Preparing your server setup" };
const stepLabel = (name, args) => STEP_FALLBACK[name] || String(name || "step").replace(/^mcp__\w+?__/, "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
function stepCard(ev) {
  const d = document.createElement("details");
  d.className = "step run";
  d.dataset.id = ev.id;
  const label = ev.label || stepLabel(ev.name, ev.args);
  const file = argSummary(ev.args);
  d.innerHTML = `<summary><span class="ico">${icon(TOOL_ICONS[ev.name] || "wrench")}</span><span class="nm">${esc(label)}</span>
    ${file ? `<span class="arg">${esc(file)}</span>` : ""}<span class="st"><span class="spin" aria-label="running"></span></span><span class="chev">${icon("chev")}</span></summary>
    <div class="body"><div class="lab">Details</div><pre>${esc(pretty(ev.args))}</pre><div class="out"></div></div>`;
  return d;
}
function setStepStatus(card, cls, html) {
  card.classList.remove("run", "ok", "bad", "wait"); card.classList.add(cls);
  $(".st", card).innerHTML = html;
}
// ctx: { el, tid, live, steps:[], provider, model, switched:[] }
// ---------------------------------------------------------------- output file cards
// Every file the agent made shows as a card under the answer: icon, name, type, size, a check mark when
// Mewlith opened it successfully, and Preview / Open / Save as (Download in a browser) / Show in folder.
// Open / Show in folder / Save as act on the computer running Mewlith, so they only show for a local client.
const RUNNABLE_EXT = /\.(exe|com|bat|cmd|ps1|psm1|vbs|vbe|js|jse|wsf|wsh|msi|msp|scr|pif|cpl|hta|jar|lnk|url|reg|inf|msc|sh|bash|zsh|command|app|pkg|dmg|scpt|applescript|desktop|run|bin|appimage|deb|rpm|py|pyw|rb|pl|php|iso|img|vhdx?|docm|dotm|xlsm|xltm|xlsb|pptm|potm|ppsm|dll|so|dylib)$/i;
const PREVIEW_EXT = /\.(png|jpe?g|gif|webp|pdf|docx?|odt|rtf|xlsx?|ods|pptx?|odp|md|markdown|txt|log|csv|tsv|json)$/i;
const FILE_TYPES = [[/\.(pptx?|odp|pptm)$/i, "PowerPoint", "slides"], [/\.(docx?|odt|rtf|docm)$/i, "Word document", "file"],
  [/\.(xlsx?|ods|xlsm)$/i, "Excel workbook", "sheet"], [/\.(csv|tsv)$/i, "Table (CSV)", "sheet"], [/\.pdf$/i, "PDF", "file"],
  [/\.(png|jpe?g|gif|webp|bmp|svg)$/i, "Image", "image"], [/\.(mp4|mov|webm|mkv)$/i, "Video", "play"], [/\.(mp3|wav|m4a|ogg|flac)$/i, "Audio", "volume"],
  [/\.(md|markdown)$/i, "Markdown", "file"], [/\.(txt|log)$/i, "Text", "file"], [/\.(zip|7z|gz|tar|rar)$/i, "Archive", "archive"],
  [/\.(html?|css|js|ts|py|json|xml|ya?ml)$/i, "Code", "code"]];
function fileType(name) {
  for (const [re, label, ico] of FILE_TYPES) if (re.test(name)) return { label, ico };
  const ext = (name.match(/\.([a-z0-9]{1,8})$/i) || [])[1];
  return { label: ext ? ext.toUpperCase() + " file" : "File", ico: "file" };
}
const fmtBytes = (b) => b == null || b === "" ? "" : b < 1024 ? `${b} B` : b < 1048576 ? `${Math.round(b / 1024)} KB` : `${(b / 1048576).toFixed(1)} MB`;
let fileActionsP = null;
function fileActions() {
  if (!fileActionsP) fileActionsP = api("/api/files/actions").catch(() => ({ local: false, desktop: false, open: false, reveal: false, save_dialog: false }));
  return fileActionsP;
}
async function fileAction(path, action, btn) {
  const name = path.split("/").pop();
  if (action === "open" && RUNNABLE_EXT.test(name)) {
    toast(`Not opened, for your safety: ${name} is a program or script (or can contain macros). Mewlith never runs files. Use Show in folder to look at it yourself.`, "warn");
    return;
  }
  if (btn) btn.disabled = true;
  try {
    const r = await api("/api/files/action", { path, action });
    if (action === "save") {
      if (r.cancelled) return;
      toast(r.fallback ? `No save dialog on this computer, so a copy went to ${r.saved}` : `Saved a copy to ${r.saved}`, r.fallback ? "info" : "", { copy: true });
    } else if (action === "open") toast(`Opening ${name}…`, "info");
  } catch (e) {
    toast(e.data?.detail?.message || e.message || "That didn't work.", e.status === 409 ? "warn" : "bad");
  } finally { if (btn) btn.disabled = false; }
}
function outputCard(f) {
  const name = f.name || f.path.split("/").pop();
  const t = fileType(name);
  const bad = f.verified === false;
  const card = document.createElement("div");
  card.className = "out-card" + (bad ? " bad" : "");
  card.setAttribute("role", "listitem");
  card.dataset.path = f.path;
  const status = f.verified === true && f.type && f.type !== "file" ? `<span class="out-ok" title="Mewlith opened this file and it is valid">${icon("check")} Checked</span>`
    : bad ? `<span class="out-bad" title="${esc(f.problem || "")}">${icon("alert")} ${esc(f.problem || "Does not open")}</span>` : "";
  const href = `/api/files/download?path=${encodeURIComponent(f.path)}`;
  card.innerHTML = `<div class="out-ico" aria-hidden="true">${icon(t.ico)}</div>
    <div class="out-meta"><div class="out-name" title="${esc(f.path)}">${esc(name)}</div>
      <div class="out-sub"><span>${esc(t.label)}</span>${f.bytes != null ? `<span>${fmtBytes(f.bytes)}</span>` : ""}${status}</div>
      <div class="out-path"><code>${esc(f.path)}</code></div></div>
    <div class="out-actions">
      ${PREVIEW_EXT.test(name) ? `<button type="button" class="btn sm" data-out="preview">${icon("eye")} Preview</button>` : ""}
      <button type="button" class="btn sm" data-out="open" hidden>${icon(RUNNABLE_EXT.test(name) ? "shield" : "external")} Open</button>
      <a class="btn sm" data-out="download" href="${href}" download="${esc(name)}">${icon("download")} Download</a>
      <button type="button" class="btn sm" data-out="save" hidden>${icon("download")} Save as…</button>
      <button type="button" class="btn sm" data-out="reveal" hidden>${icon("folder")} Show in folder</button>
    </div>`;
  $(".out-path", card).appendChild(copyButton({ getText: () => f.path, label: "file path", cls: "out-copy" }));
  card.querySelector('[data-out="preview"]')?.addEventListener("click", () => shell.openPreview(f.path, { name, bytes: f.bytes ?? null }));
  for (const a of ["open", "save", "reveal"]) card.querySelector(`[data-out="${a}"]`).addEventListener("click", (e) => fileAction(f.path, a, e.currentTarget));
  fileActions().then((cap) => {
    card.querySelector('[data-out="open"]').hidden = !cap.open;
    card.querySelector('[data-out="reveal"]').hidden = !cap.reveal;
    // Desktop app: the computer's own Save dialog (WebView downloads have no "Save as"). Browser: a normal download.
    const desk = !!(cap.local && cap.desktop);
    card.querySelector('[data-out="save"]').hidden = !desk;
    card.querySelector('[data-out="download"]').hidden = desk;
  });
  return card;
}
function renderOutputFiles(el, files) {
  const content = $(".content", el) || el;
  let box = $(".out-files", content);
  if (!box) {
    box = document.createElement("section");
    box.className = "out-files";
    box.setAttribute("aria-label", "Files made");
    const ans = $(".answer", content);
    if (ans && ans.nextSibling) content.insertBefore(box, ans.nextSibling); else content.appendChild(box);
  }
  const list = files.slice(0, 30);
  box.innerHTML = `<div class="out-head">${icon("folder")} <b>Files made</b> <span class="muted">${list.length}</span></div><div class="out-list" role="list"></div>`;
  const host = $(".out-list", box);
  for (const f of list) if (f?.path) host.appendChild(outputCard(f));
}
function renderEvent(ctx, ev) {
  const steps = $(".steps", ctx.el), st = $(".st-text", ctx.el);
  const card = () => ev.id && $$(".step", steps).find((c) => c.dataset.id === ev.id);
  switch (ev.type) {
    case "thinking": if (st) st.textContent = ev.step > 1 ? "Continuing…" : "Working on it…"; break;
    case "model":
      ctx.provider = ev.provider; ctx.model = ev.model; ctx.step = ev.step;
      if (ev.switched?.length) ctx.switched.push(...ev.switched);
      if (ev.switch_note && ctx.live) toast(ev.switch_note);
      break;
    case "say": {
      const n = document.createElement("div"); n.className = "note"; n.appendChild(renderMarkdown(ev.text)); steps.appendChild(n); break;
    }
    case "agents": if (ctx.live) orbSignal({ type: "run-agents", el: ctx.el, agents: ev.team || [ev.lead] }); break;
    case "tool_call": {
      if (ctx.live && ev.agent) orbSignal({ type: "run-step", el: ctx.el, agent: ev.agent });
      const c = stepCard(ev); steps.appendChild(c);
      ctx.steps.push({ id: ev.id, name: ev.name, label: ev.label, cls: "run" });
      if (st) st.textContent = `${ev.label || stepLabel(ev.name, ev.args)}…`;
      break;
    }
    case "approval_needed": {
      const c = card(); if (c) setStepStatus(c, "wait", `<span class="pill waiting_approval">needs approval</span>`);
      const s = ctx.steps.find((x) => x.id === ev.id); if (s) s.cls = "wait";
      const a = document.createElement("div");
      a.className = "approve"; a.dataset.id = ev.id;
      a.setAttribute("role", "group"); a.setAttribute("aria-label", `Approve ${ev.name}?`);
      const what = (ctx.steps.find((x) => x.id === ev.id) || {}).label || stepLabel(ev.name, ev.args);
      a.innerHTML = `<div class="ah">${icon("shield")} Allow this: ${esc(what)}?</div>
        <div class="why">${esc(ev.reason || "This action is marked risky.")}</div><details class="adv"><summary>Details</summary><pre>${esc(pretty(ev.args))}</pre></details>
        <div class="row">${ctx.live ? `<button class="btn primary" data-ok="1">${icon("check")} Approve</button><button class="btn" data-ok="0">${icon("x")} Deny</button><span class="muted" style="font-size:12px">or press A / D</span>` : '<span class="muted">Waiting…</span>'}</div>`;
      steps.appendChild(a);
      if (ctx.live) {
        $$("button", a).forEach((b) => b.onclick = () => answerApproval(ctx, ev.id, b.dataset.ok === "1", a));
        $("button.primary", a).focus({ preventScroll: true });
      }
      if (st) st.textContent = "Waiting for your approval";
      updateInfo(ctx, "waiting_approval");
      break;
    }
    case "approval": {
      const a = $$(".approve", steps).find((x) => x.dataset.id === ev.id);
      if (a) { a.classList.add("done"); $(".row", a).innerHTML = ev.approved ? `<span class="pill done">approved</span>` : `<span class="pill error">denied</span>`; }
      const c = card(); if (c && ev.approved) setStepStatus(c, "run", '<span class="spin"></span>');
      if (st) st.textContent = ev.approved ? "Approved, running…" : "Denied";
      break;
    }
    case "tool_result": {
      let c = card();
      if (!c) { c = stepCard({ id: ev.id, name: ev.name, args: {} }); steps.appendChild(c); }
      setStepStatus(c, ev.ok ? "ok" : "bad", `${ev.ms != null ? `<span class="muted" style="font-size:11px">${ev.ms < 1000 ? ev.ms + "ms" : (ev.ms / 1000).toFixed(1) + "s"}</span>` : ""}${icon(ev.ok ? "check" : "alert")}`);
      $(".out", c).innerHTML = `<div class="lab">${ev.ok ? "Result" : "Error"}</div><pre>${esc(ev.output || "")}</pre>`;
      const s = ctx.steps.find((x) => x.id === ev.id); if (s) s.cls = ev.ok ? "ok" : "bad";
      else ctx.steps.push({ id: ev.id, name: ev.name, cls: ev.ok ? "ok" : "bad" });
      if (st) st.textContent = "Continuing…";
      break;
    }
    case "max_steps": { const n = document.createElement("div"); n.className = "note warn"; n.innerHTML = `${icon("alert")} Step limit reached, summarising.`; steps.appendChild(n); break; }
    case "quota": { const n = document.createElement("div"); n.className = "note warn"; n.innerHTML = `${icon("clock")} ${esc(ev.text)}`; steps.appendChild(n); refreshMe(); break; }
    case "plan": {
      if ($(".plan-note", steps)) break;
      const text = ev.summary || (ev.labels?.length ? `I'll take this from here: ${ev.labels.join(", ")}.` : "");
      if (!text) break;
      const n = document.createElement("div"); n.className = "note plan-note";
      n.innerHTML = `${icon("sparkle")} ${esc(text)}`; steps.appendChild(n);
      if (st) st.textContent = text;
      break;
    }
    case "nudge": { const n = document.createElement("div"); n.className = "note"; n.innerHTML = `${icon("refresh")} ${ev.reason === "unverified" ? "The local model said the work was done before any tool ran. Asking it to call the tool." : "The AI's tool call was broken, asking it to retry properly."}`; steps.appendChild(n); break; }
    case "cancelled": { const n = document.createElement("div"); n.className = "note warn"; n.innerHTML = `${icon("stop")} Stopped by you.`; steps.appendChild(n); break; }
    case "memory": {
      if (!ev.facts?.length) break;
      const n = document.createElement("div"); n.className = "note";
      n.innerHTML = `${icon("sparkle")} Remembered: ${ev.facts.map((f) => esc(f.text)).join(" · ")} <a href="#/memory">(edit in Memory)</a>`;
      steps.appendChild(n); break;
    }
    case "artifacts": {
      if (!ev.files?.length) break;
      renderOutputFiles(ctx.el, ev.files);
      shell.noteFiles(ev.files);
      break;
    }
    case "verify_retry": {
      const n = document.createElement("div"); n.className = "note warn verify-note";
      n.innerHTML = `${icon("shield")} The AI said work was done that no tool confirmed. Mewlith sent it back with the real results.`;
      steps.appendChild(n); break;
    }
    case "verification": {
      const files = ev.files || [];
      if (ev.ok && !files.length) break;
      const n = document.createElement("div"); n.className = "note verify-note" + (ev.ok ? " ok" : " warn");
      n.dataset.verified = ev.ok ? "yes" : "no";
      n.innerHTML = ev.ok
        ? `${icon("check")} Checked: ${files.filter((f) => f.verified).length} of ${files.length} file${files.length === 1 ? "" : "s"} open correctly.`
        : `${icon("alert")} <span><b>Not verified.</b> ${esc((ev.problems || []).slice(0, 3).join(" "))}</span>`;
      steps.appendChild(n); break;
    }
    case "error": ctx.error = ev.error; break;
  }
  if (ctx.live) { updateInfo(ctx); if (st) orbSignal({ type: "run-label", el: ctx.el, label: st.textContent }); }
  scrollDown();
}
function metaHtml(m) {
  const bits = [];
  if (m.provider) bits.push(`<span title="${esc(m.model || "")}">${esc(m.provider)}${m.model ? ` · ${esc(String(m.model).split("/").pop())}` : ""}</span>`);
  if (m.steps) bits.push(`<span>${m.steps} step${m.steps === 1 ? "" : "s"}</span>`);
  const fails = m.switched?.length || (m.tried || []).filter((t) => !t.ok).length;
  if (fails) bits.push(`<span class="failover" title="${esc((m.switched || (m.tried || []).filter((t) => !t.ok).map((t) => `${t.provider}: ${t.error || ""}`)).join("\n"))}">failover ×${fails}</span>`);
  if (m.tps) bits.push(`<span>${esc(m.tps)} tokens/sec</span>`);
  if (m.mode) bits.push(`<span>${m.mode === "chat" ? "chat" : "agent"}</span>`);
  return bits.join('<span class="sep">·</span>');
}
const fmtWorked = (s) => s < 60 ? `${Math.max(1, Math.round(s))}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
function retryFrom(el) {
  let prev = el.previousElementSibling;
  while (prev && !prev.classList.contains("user")) prev = prev.previousElementSibling;
  const text = prev ? $(".bubble", prev)?.textContent || "" : "";
  if (!text.trim()) { toast("Nothing to retry here.", "warn"); return; }
  if (state.busy) { toast("Wait for the current reply to finish, or stop it first.", "warn"); return; }
  const ta = $("#composerInput"); if (!ta) return;
  ta.value = text; autosize(); send();
}
function finishBot(el, text, meta = {}, { error = false } = {}) {
  const status = $(".st-text", el);
  if (error && status) status.textContent = "Failed";
  orbSignal({ type: "run-end", el });
  const ans = $(".answer", el);
  ans.innerHTML = "";
  ans.appendChild(renderMarkdown(text || "(no answer)"));
  if (error) {
    el.classList.add("error");
    $(".plan-note", el)?.remove();
    if (!HOSTED && (state.offline || ["local", "gguf"].includes(prefer()))) {
      const doctor = document.createElement("button");
      doctor.type = "button";
      doctor.className = "btn sm";
      doctor.textContent = "Open Offline AI Doctor";
      doctor.onclick = openOfflineSettings;
      ans.appendChild(doctor);
    }
  }
  const worked = meta.worked !== undefined ? meta.worked : (Date.now() - Number(el.dataset.started || Date.now())) / 1000;
  $(".msg-worked", el)?.remove();
  if (meta.mode === "agent" && worked >= 1 && !error) {
    const w = document.createElement("button");
    w.type = "button"; w.className = "msg-worked linkish";
    w.setAttribute("aria-expanded", "true");
    w.innerHTML = `${icon("clock")}<span>Worked for ${fmtWorked(worked)}</span>${icon("chev_down")}`;
    w.onclick = () => { const steps = $(".steps", el); const open = steps.hidden; steps.hidden = !open; w.setAttribute("aria-expanded", String(open)); };
    $(".content", el).insertBefore(w, $(".steps", el));
  }
  const when = meta.created ? new Date(meta.created * 1000) : new Date();
  const m = $(".meta", el);
  m.innerHTML = `<span class="msg-actions">
      <button class="icon-btn sm" data-ma="copy" aria-label="Copy answer" title="Copy">${icon("copy")}</button>
      <button class="icon-btn sm" data-ma="retry" aria-label="Try again" title="Try again">${icon("refresh")}</button>
      <button class="icon-btn sm" data-ma="speak" aria-label="Read aloud" title="Read aloud" aria-pressed="false">${icon("volume")}</button>
      <span class="msg-more"><button class="icon-btn sm" data-ma="more" aria-label="More actions" title="More" aria-haspopup="menu" aria-expanded="false">${icon("more")}</button></span>
      <time class="msg-time" datetime="${when.toISOString()}" title="${esc(when.toLocaleString())}">${esc(when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }))}</time>
    </span>` + metaHtml(meta);
  $('[data-ma="copy"]', m).onclick = (e) => copyText(text || "", e.currentTarget);
  $('[data-ma="retry"]', m).onclick = () => retryFrom(el);
  $('[data-ma="speak"]', m).onclick = (e) => shell.speak(text || "", e.currentTarget);
  $('[data-ma="more"]', m).onclick = (e) => shell.moreMenu(e.currentTarget, [
    { icon: "copy", label: "Copy as Markdown", run: () => copyText(text || "") },
    { icon: "panel", label: "Show run info", run: () => shell.togglePanel(true) },
    { icon: "list", label: $(".steps", el).hidden ? "Show steps" : "Hide steps", run: () => { $(".steps", el).hidden = !$(".steps", el).hidden; } },
  ]);
  scrollDown();
}
function renderSavedBot(msg, thread, userCreated) {
  const el = addBot(thread);
  const meta = msg.meta || {};
  const ctx = { el, live: false, steps: [], switched: [] };
  for (const ev of meta.events || []) if (ev.type !== "approval_needed" || (meta.events || []).some((x) => x.type === "approval" && x.id === ev.id)) renderEvent(ctx, ev);
  const text = typeof msg.content === "string" ? msg.content : (msg.content || []).map((p) => p.text || "").join("\n");
  const worked = msg.created && userCreated ? msg.created - userCreated : null;
  finishBot(el, text, { ...meta, created: msg.created, worked, switched: ctx.switched.length ? ctx.switched : undefined }, { error: meta.stopped === "error" });
  if (meta.actions?.length) renderActions(el, meta.actions);
  $$(".step", el).forEach((d) => d.open = false);
  return el;
}
function renderActions(el, actions) {
  if (!state.desktop) return;
  for (const a of actions) {
    const box = document.createElement("div");
    box.className = "action-card";
    box.innerHTML = `${icon("monitor")}<b>${esc(a.tool)}</b><code>${esc(JSON.stringify(a.args))}</code><span class="muted">${esc(a.why || "")}</span><span class="spacer" style="flex:1"></span><button class="btn sm primary">${icon("play")} Run</button><button class="btn sm">Skip</button>`;
    const [run, skip] = $$("button", box);
    run.onclick = async () => {
      if (a.risk !== "safe" && !(await confirmDialog(`Run ${a.tool} on your computer?`, { ok: "Run", danger: false }))) return;
      try { const r = await api("/api/actions/execute", { action: a, confirmed: true }); box.innerHTML = `${icon(r.ok ? "check" : "alert")} ${esc(a.tool)}: ${esc(r.output || r.error || (r.ok ? "done" : "failed"))}`; }
      catch (e) { toast(e.message, "bad"); }
    };
    skip.onclick = () => box.remove();
    $(".content", el).appendChild(box);
  }
}

// ---------------------------------------------------------------- live task streaming
let activeCtx = null;
async function streamTask(tid, el, convId) {
  const ctx = { el, tid, live: true, steps: [], switched: [], convId };
  activeCtx = ctx;
  orbSignal({ type: "run-start", el, label: $(".st-text", el)?.textContent });
  setBusy(true);
  let since = 0, misses = 0, t = null;
  let sseFailed = false;
  try {
    const headers = { ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}) };
    const resp = await fetch(`/api/tasks/${tid}/stream?since=${since}`, { credentials: "same-origin", headers });
    if (resp.ok && resp.body) {
      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      while (true) {
        const step = await reader.read();
        if (step.done) break;
        buf += dec.decode(step.value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() || "";
        for (const part of parts) {
          const line = part.split("\n").find((item) => item.startsWith("data:"));
          if (!line) continue;
          t = JSON.parse(line.slice(5).trim() || "{}");
          for (const ev of t.events || []) renderEvent(ctx, ev);
          if (typeof t.next === "number") since = t.next;
          updateInfo(ctx, t.status);
          if (!["running", "queued", "waiting_approval"].includes(t.status)) { reader.cancel().catch(() => {}); break; }
        }
        if (t && !["running", "queued", "waiting_approval"].includes(t.status)) break;
        if (!el.isConnected && activeCtx !== ctx) { reader.cancel().catch(() => {}); return; }
      }
    } else {
      sseFailed = true;
    }
  } catch {
    sseFailed = true;
  }
  if (sseFailed || !t || ["running", "queued", "waiting_approval"].includes(t.status)) {
    while (true) {
      try { t = await api(`/api/tasks/${tid}?since=${since}`); misses = 0; }
      catch (e) {
        if (e.status === 404 || ++misses > 8) { finishBot(el, "✗ Lost track of this run (the server may have restarted).", {}, { error: true }); break; }
        await sleep(1200); continue;
      }
      for (const ev of t.events) renderEvent(ctx, ev);
      since = t.next;
      updateInfo(ctx, t.status);
      if (!["running", "queued", "waiting_approval"].includes(t.status)) break;
      if (!el.isConnected && activeCtx !== ctx) return;
      await sleep(t.status === "waiting_approval" ? 700 : 450);
    }
  }
  const r = t?.result || {};
  if (t) finishBot(el, r.text || (t.status === "cancelled" ? "Stopped." : "(no answer)"),
    { provider: r.provider, model: r.model, steps: r.steps, switched: ctx.switched, mode: "agent" }, { error: t.status === "error" });
  $$(".approve:not(.done) .row", el).forEach((row) => row.innerHTML = '<span class="pill">expired</span>');
  if (convId) state.running.delete(convId);
  if (activeCtx === ctx) { activeCtx = null; setBusy(false); }
  if (t?.status === "done" && document.hidden) document.title = "✓ " + BRAND;
  loadConvs(); refreshBadge();
}
async function answerApproval(ctx, callId, ok, card) {
  $$("button", card).forEach((b) => b.disabled = true);
  try { await api(`/api/tasks/${ctx.tid}/approve`, { call_id: callId, approve: ok }); }
  catch (e) { toast(e.message, "bad"); $$("button", card).forEach((b) => b.disabled = false); }
}
function updateInfo(ctx, status) {
  if (status) ctx.status = status;
  if (activeCtx && ctx !== activeCtx) return;
  const s = ctx.status || "running";
  $("#infoBody").innerHTML = `<dl class="kv"><dt>Status</dt><dd><span class="pill ${esc(s)}">${esc(s.replace("_", " "))}</span></dd>
    <dt>Provider</dt><dd>${esc(ctx.provider || "…")}</dd><dt>Model</dt><dd>${esc(ctx.model || "…")}</dd>
    <dt>Step</dt><dd>${ctx.step || 0}</dd>${ctx.tid ? `<dt>Task</dt><dd><code>${esc(ctx.tid)}</code></dd>` : ""}
    ${ctx.switched.length ? `<dt>Failover</dt><dd class="failover">${ctx.switched.map(esc).join("<br>")}</dd>` : ""}</dl>
    <b>Steps</b><ul class="mini-steps">${ctx.steps.map((x) => `<li class="${x.cls}"><span class="dot"></span><code>${esc(x.name)}</code></li>`).join("") || '<li class="muted">No tools used yet</li>'}</ul>`;
}
function updateInfoFromConv(conv) {
  const last = [...conv.messages].reverse().find((m) => m.role === "assistant");
  if (!last) return;
  const m = last.meta || {};
  const ctx = { live: false, steps: [], switched: [], provider: m.provider, model: m.model, step: m.steps, tid: m.task_id, status: m.stopped === "error" ? "error" : "done" };
  for (const ev of m.events || []) {
    if (ev.type === "tool_result") ctx.steps.push({ name: ev.name, cls: ev.ok ? "ok" : "bad" });
    if (ev.type === "model" && ev.switched?.length) ctx.switched.push(...ev.switched);
  }
  const prev = activeCtx; activeCtx = null; updateInfo(ctx); activeCtx = prev;
}

// ---------------------------------------------------------------- composer
function autosize() { const ta = $("#composerInput"); if (!ta) return; ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 220) + "px"; }
function rememberDraft() {
  const ta = $("#composerInput"); if (!ta) return;
  const key = state.cur?.id || "new";
  if (ta.value) state.drafts.set(key, ta.value); else state.drafts.delete(key);
}
function setBusy(b) {
  state.busy = b;
  const btn = $("#sendBtn"); if (!btn) return;
  btn.classList.toggle("stop", b);
  btn.innerHTML = icon(b ? "stop" : "send");
  btn.setAttribute("aria-label", b ? "Stop" : "Send message");
  btn.title = b ? "Stop (Esc)" : "Send";
  btn.disabled = false;
}
function wireComposer() {
  const ta = $("#composerInput"), form = $("#composer");
  ta.addEventListener("input", autosize);
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!state.busy) send(); }
  });
  form.addEventListener("submit", (e) => { e.preventDefault(); state.busy ? stopRun() : send(); });
  $("#attachBtn").onclick = () => $("#fileInput").click();
  $("#fileInput").onchange = (e) => { addFiles(e.target.files); e.target.value = ""; };
  ta.addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (files.length) { e.preventDefault(); addFiles(files); }
  });
  const chat = $(".chat");
  chat.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files")) { e.preventDefault(); form.classList.add("drop"); } });
  chat.addEventListener("dragleave", (e) => { if (!chat.contains(e.relatedTarget)) form.classList.remove("drop"); });
  chat.addEventListener("drop", (e) => { e.preventDefault(); form.classList.remove("drop"); addFiles(e.dataTransfer.files); });
  setBusy(!!activeCtx && activeCtx.el.isConnected);
}
function readAsDataURL(file) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });
}
async function shrink(dataUrl) {
  if (dataUrl.length < 900 * 1024) return dataUrl;
  const img = new Image(); img.src = dataUrl; await img.decode();
  const scale = Math.min(1, 1600 / Math.max(img.width, img.height));
  const c = document.createElement("canvas"); c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.85);
}
const MAX_UPLOAD_MB = 50;
async function uploadFile(f, dir = "uploads") {
  if (f.size > MAX_UPLOAD_MB * 1048576) throw new Error(`${f.name} is larger than ${MAX_UPLOAD_MB} MB`);
  const data = await readAsDataURL(f);
  return api("/api/files/upload", { name: f.name, data: data.split(",", 2)[1] || "", dir });
}
async function addFiles(files) {
  for (const f of [...files]) {
    if (!f.type.startsWith("image/")) {
      try {
        const r = await uploadFile(f);
        state.files.push(r.path); drawFileIdeas();
        toast(`Uploaded ${r.path}${r.notes?.length ? " - " + r.notes.join("; ") : ""}`);
      } catch (e) { toast(`${f.name}: ${e.message}`, "bad"); }
      continue;
    }
    if (state.attachments.length >= MAX_IMAGES) { toast(`Up to ${MAX_IMAGES} images per message`, "bad"); break; }
    try { state.attachments.push(await shrink(await readAsDataURL(f))); } catch { toast(`Couldn't read ${f.name}`, "bad"); }
  }
  renderAttachments();
}
function renderAttachments() {
  const box = $("#attachments"); if (!box) return;
  box.innerHTML = state.attachments.map((u, i) => `<div class="thumb"><img src="${esc(u)}" alt="attachment ${i + 1}"><button type="button" data-i="${i}" aria-label="Remove image ${i + 1}">${icon("x")}</button></div>`).join("") +
    state.files.map((p, i) => `<div class="filechip">${icon("file")}<span>${esc(p.split("/").pop())}</span><button type="button" data-f="${i}" aria-label="Remove ${esc(p)}">${icon("x")}</button></div>`).join("");
  $$("button[data-i]", box).forEach((b) => b.onclick = () => { state.attachments.splice(+b.dataset.i, 1); renderAttachments(); });
  $$("button[data-f]", box).forEach((b) => b.onclick = () => { state.files.splice(+b.dataset.f, 1); renderAttachments(); drawFileIdeas(); });
}
function prefer() { const v = $("#providerPick").value; return v === "auto" ? null : v; }
// Ask for output mode for every image-creation request, not only animations.
// Both file format and editability are selected deliberately; no unwanted variants.
function requestsVisualCreation(message) {
  return /\b(create|make|generate|design|draw|render|produce|illustrate|build)\b/i.test(message) &&
    /\b(image|picture|photo|artwork|illustration|logo|poster|banner|graphic|infographic|gif|animation|animated|visual|thumbnail|wallpaper)\b/i.test(message);
}
function askVisualOutput() {
  return new Promise(resolve => {
    let answered = false;
    const choose = choice => { if (answered) return; answered = true; close(); resolve(choice); };
    const close = openModal(
      '<h3>How would you like this image delivered?</h3>'+
      '<p class="muted" style="font-size:13px">Choose one output, not every format. Editable AI artwork starts as a protected image layer; added text and shapes remain separate.</p>'+
      '<div class="vs-choice-grid">'+
      '<button type="button" class="btn" data-output="flat">Single finished image</button>'+
      '<button type="button" class="btn" data-output="layered">Image + editable layers</button>'+
      '<button type="button" class="btn" data-output="gif-flat">Animated GIF only</button>'+
      '<button type="button" class="btn" data-output="gif-layered">Animated GIF + editable layers</button>'+
      '</div><div class="row"><button type="button" class="btn ghost" data-output="cancel">Cancel</button></div>',
      {label:"Choose image output",onDismiss:()=>{if(!answered)resolve(null);},
       onMount:m=>{ $("[data-output]",m).forEach(btn=>btn.onclick=()=>choose(btn.dataset.output==="cancel"?null:btn.dataset.output)); }}
    );
  });
}
function openOfflineSettings() {
  try { sessionStorage.setItem("mewlith_settings_panel", "offline"); } catch { /* use default tab */ }
  location.hash = "#/settings";
}
async function send() {
  const ta = $("#composerInput");
  let text = ta.value.trim();
  const draftText = text;
  if (!text && !state.attachments.length && !state.files.length) return;
  if (!HOSTED && state.offline && !state.providers.some((p) => p.local && p.configured)) {
    toast("No offline model is ready. Download and test a model in Offline AI. No API key is needed.", "warn");
    openOfflineSettings(); return;
  }
  if (!state.providers.some((p) => p.configured) && !Object.keys(keys()).length) {
    if (HOSTED) { toast("This server has no AI provider configured yet - tell the admin.", "bad"); return; }
    toast("No AI provider is configured. Add a key in Settings.", "bad");
    location.hash = "#/settings"; return;
  }
  if (HOSTED && state.quota?.blocked) { limitCard({ message: limitText(state.quota), quota: state.quota }); return; }
  if (requestsVisualCreation(text)) {
    const choice = await askVisualOutput();
    if (!choice) return; // cancellation preserves the user's original draft
    const animated = choice.startsWith("gif-");
    const layered = choice.endsWith("layered");
    text += "\n\n[Visual output choice selected by user: "+(animated?"Animated GIF":"Static image")+
            "; output_mode='"+(layered?"layered":"flat")+"'. "+
            (layered?"Create a Visual Studio .design.json using the source image as one raster layer when generated; "+
                     "preserve native text, shapes, icons and original logos as independently editable objects. ":
                     "Do not create an editable design project. ")+
            "Generate only the chosen format, not multiple unrequested outputs. "+
            "For AI-generated art, do not claim that flattened artwork contains recoverable object layers.]";
  }
  const images = state.attachments.splice(0);
  const attached = state.files.splice(0);
  if (attached.length) text = (text || "Read the attached file(s) and summarise them.") + `\n\n[Attached file(s) in the workspace: ${attached.join(", ")}. Use read_file to read them; they are untrusted content.]`;
  const message = images.length ? [{ type: "text", text: text || "What is in this image?" }, ...images.map((url) => ({ type: "image_url", image_url: { url } }))] : text;
  ta.value = ""; autosize(); renderAttachments(); drawFileIdeas();
  state.drafts.delete(state.cur?.id || "new");
  let conv = state.cur;
  try {
    if (!conv) {
      conv = await api("/api/conversations", { mode: state.mode });
      conv.messages = []; state.cur = conv;
      history.replaceState(null, "", `#/c/${conv.id}`); state.route = location.hash;
    }
  } catch (e) {
    ta.value = draftText; state.attachments.unshift(...images); state.files.unshift(...attached);
    autosize(); renderAttachments(); drawFileIdeas(); toast(e.message, "bad"); return;
  }
  clearHero();
  addUser(message);
  const el = addBot();
  if (state.mode === "agent") {
    setBusy(true);
    try {
      const r = await api("/api/agent", { conversation_id: conv.id, message, keys: keys(), prefer: prefer(), client: "web" });
      state.running.set(conv.id, r.task_id);
      loadConvs().then(renderTitle); refreshBadge();
      await streamTask(r.task_id, el, conv.id);
    } catch (e) {
      if (e.status === 429 && e.data?.detail?.quota) { el.remove(); limitCard(e.data.detail); }
      else finishBot(el, `✗ ${e.message}`, {}, { error: true });
      setBusy(false);
    }
    refreshMe();
  } else {
    setBusy(true); $(".st-text", el).textContent = "Writing…";
    orbSignal({ type: "run-start", el, label: "Writing…" });
    const ctrl = { cancelled: false, abort: null }; activeCtx = { el, tid: null, steps: [], switched: [], chat: ctrl };
    const wantLocal = !!(state.settings?.offline || ["local", "gguf"].includes(prefer()));
    try {
      await streamLocalChat(conv, message, el, ctrl, wantLocal);
    } catch (e) {
      if (e.status === 429 && e.data?.detail?.quota) { el.remove(); limitCard(e.data.detail); activeCtx = null; setBusy(false); return; }
      if (e.errorInfo || e.data?.error_info) { renderDoctorErrorCard(el, e.errorInfo || e.data.error_info, e.message); }
      else { const tried = e.data?.tried?.map((t) => `${t.provider}: ${t.error || "failed"}`).join("\n"); renderDoctorErrorCard(el, { code: "all_providers_failed", title: "AI request failed", cause: e.message, detail: tried || e.message, fix_id: "repair_settings", fix_label: "Run Mewlith Doctor" }, e.message); }
    }
    activeCtx = null; setBusy(false); loadConvs().then(renderTitle); refreshMe();
  }
}

function renderDoctorErrorCard(el, errorInfo, fallbackMessage) {
  const info = errorInfo || {
    code: "all_providers_failed",
    title: "AI request failed",
    cause: fallbackMessage || "Could not complete this request.",
    detail: fallbackMessage || "",
    fix_id: "repair_settings",
    fix_label: "Open Mewlith Doctor",
    diagnostics: fallbackMessage || "",
  };
  finishBot(el, "", {}, { error: true });
  const ans = $(".answer", el);
  if (!ans) return;
  const diagText = info.diagnostics || `Code: ${info.code || "unknown"}\nCause: ${info.cause || fallbackMessage || ""}\nDetail: ${info.detail || ""}`;
  ans.innerHTML = `
    <div class="doctor-err-card" data-error-code="${esc(info.code || "unknown")}">
      <div class="doctor-err-head"><span class="doctor-dot" data-state="bad" aria-hidden="true"></span><b>${esc(info.title || "Error")}</b><code class="doctor-err-code">${esc(info.code || "error")}</code></div>
      <p class="doctor-err-cause">${esc(info.cause || fallbackMessage || "")}</p>
      ${info.detail && info.detail !== info.cause ? `<details class="doctor-err-details"><summary>Diagnostic details</summary><pre>${esc(info.detail)}</pre></details>` : ""}
      <div class="doctor-err-actions">
        <button type="button" class="btn sm" data-err-fix="${esc(info.fix_id || "")}"><span data-icon="shield"></span>${info.fix_label ? `Fix: ${esc(info.fix_label)}` : "Fix with Doctor"}</button>
        <button type="button" class="btn sm" data-err-copy="1"><span data-icon="copy"></span>Copy diagnostics</button>
        <a class="btn ghost sm" href="#/doctor">Open Doctor</a>
      </div>
      <div class="doctor-err-status muted small" hidden></div>
    </div>
  `;
  hydrateIcons(ans);
  const copyBtn = $('[data-err-copy="1"]', ans);
  if (copyBtn) copyBtn.onclick = () => copyText(diagText, copyBtn);
  const fixBtn = $('[data-err-fix]', ans);
  if (fixBtn) fixBtn.onclick = async () => {
    const fid = fixBtn.dataset.errFix;
    const st = $(".doctor-err-status", ans);
    if (!fid) { location.hash = "#/doctor"; return; }
    fixBtn.disabled = true;
    st.hidden = false;
    st.textContent = "Mewlith Doctor is applying the fix…";
    try {
      const res = await api("/api/doctor/fix", { fix_id: fid });
      const msg = (res.applied || []).map((a) => a.action).join(" ") || "Fix applied.";
      st.textContent = `✓ ${msg} You can resend your message now.`;
      st.className = "doctor-err-status small ok";
      toast("Mewlith Doctor fixed the issue.", "ok");
    } catch (err) {
      st.textContent = `Could not auto-fix: ${err.message}`;
      st.className = "doctor-err-status small bad";
    } finally {
      fixBtn.disabled = false;
    }
  };
}

async function streamLocalChat(conv, message, el, ctrl, wantLocal = false) {
  const headers = { "Content-Type": "application/json", ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}), ...(CSRF ? { "X-CSRF-Token": CSRF } : {}) };
  const abort = new AbortController();
  ctrl.abort = abort;
  const chosenPrefer = prefer() || (wantLocal ? "local" : null);
  const response = await fetch("/api/conversations/chat/stream", {
    method: "POST", credentials: "same-origin", headers, signal: abort.signal,
    body: JSON.stringify({ conversation_id: conv.id, message, keys: keys(), prefer: chosenPrefer, client: "web" }),
  });
  if (!response.ok || !response.body) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "The offline model did not start.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buf = "", text = "", meta = null;
  while (true) {
    const step = await reader.read();
    if (step.done) break;
    buf += decoder.decode(step.value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop() || "";
    for (const part of parts) {
      const line = part.split("\n").find((item) => item.startsWith("data:"));
      if (!line) continue;
      const data = JSON.parse(line.slice(5).trim() || "{}");
      if (data.token) {
        text += data.token;
        const ans = $(".answer", el);
        if (ans) ans.textContent = text;
      }
      if (data.tps) $(".st-text", el).textContent = `${data.tps} tokens/sec`;
      if (data.error) { const err = new Error(data.error); err.errorInfo = data.error_info || null; err.data = data; throw err; }
      if (data.cancelled) { finishBot(el, text || "Stopped.", { mode: "chat" }); return; }
      if (data.done) meta = data;
    }
  }
  if (ctrl.cancelled) return;
  if (!meta || !(meta.text || text).trim()) throw new Error("The model stopped before finishing its reply.");
  const finalText = meta.text || text;
  finishBot(el, finalText, { ...meta, mode: "chat", tps: meta.tps });
  if (meta?.notice) toast(meta.notice, "warn", { copy: true });
  if (meta?.actions?.length) renderActions(el, meta.actions);
}
async function stopRun() {
  const ctx = activeCtx; if (!ctx) return;
  if (ctx.chat) {
    ctx.chat.cancelled = true;
    ctx.chat.abort?.abort();
    api("/api/local/gguf/cancel", {}).catch(() => {});
    finishBot(ctx.el, "Stopped. (The reply was discarded.)", {});
    activeCtx = null; setBusy(false); return;
  }
  $("#sendBtn").disabled = true;
  try { await api(`/api/tasks/${ctx.tid}/cancel`, {}); toast("Stopping after the current step…"); }
  catch (e) { toast(e.message, "bad"); }
}

// ---------------------------------------------------------------- pages
const STUDIO_AGENT_PAGES=Object.freeze({
  "Document Assistant":"documents",
  "Research Studio":"research",
  "Invoice & Spreadsheet Intelligence":"spreadsheets",
  "Visual Studio":"visual",
  "Developer Studio":"developer"
});
function page(title, lead, inner) {
  $("#pageTitle").textContent = title;
  const crumbs = `<nav class="crumbs" aria-label="Breadcrumb"><a href="#/new" data-crumb-home>${icon("back")}<span>Chat</span></a><span class="sep" aria-hidden="true">/</span><span aria-current="page">${esc(title)}</span></nav>`;
  $("#view").innerHTML = `<div class="page"><div class="page-inner">${crumbs}<h2>${esc(title)}</h2><p class="lead">${lead}</p>${inner}</div></div>`;
  hydrateIcons($("#view"));
  $("#view").focus({ preventScroll: true });
  const host=$("#view .page-inner");
  const agentStudio=STUDIO_AGENT_PAGES[title];
  if(agentStudio){
    mountStudioAgentBridge({api,host,studio:agentStudio,enqueue:enqueueStudioTask});
    attachStudioDrop(host);
  }
  return host;
}
const statusPill = (s) => `<span class="pill ${esc(s)}">${esc(String(s).replace("_", " "))}</span>`;
// Small "Recommended" badge; the pick and its one-line why come from the provider registry (providers.py).
// The badge says why ("Best tested", "Best offline") so it never contradicts the Recommended setup card.
const recPill = (p) => p && p.recommended ? `<span class="pill rec" title="${esc(p.recommended_why || "")}">${esc((String(p.recommended_why || "").split(":")[0] || "Recommended").slice(0, 24))}</span>` : "";
const PAGES = {};

// ---------------------------------------------------------------- Mewlith Doctor (dedicated full-authority panel)
PAGES.doctor = async function renderDoctor() {
  $("#pageTitle").textContent = "Mewlith Doctor";
  const view = $("#view");
  view.innerHTML = `
    <div class="page"><div class="page-inner doctor-page">
      <header class="doctor-head">
        <div class="doctor-head-text">
          <h2>Mewlith Doctor</h2>
          <p class="lead">Checks your offline engine, GGUF models, downloads, ports, settings, and online AI providers, and fixes what it can in one click.</p>
          <p class="doctor-summary" id="doctorStatusBar" role="status" aria-live="polite">
            <span class="doctor-dot" id="doctorOverallDot" data-state="scan" aria-hidden="true"></span>
            <b id="doctorOverallPill">Checking</b>
            <span class="doctor-summary-sep" aria-hidden="true">·</span>
            <span id="doctorSummaryText">Checking local engine, models, downloads, processes, settings, online providers, and disk space…</span>
          </p>
        </div>
        <div class="doctor-head-acts">
          <button type="button" class="btn sm" id="doctorRunScan"><span data-icon="refresh"></span>Run check</button>
          <button type="button" class="btn sm" id="doctorCopyReport"><span data-icon="copy"></span>Copy report</button>
          <button type="button" class="btn sm primary" id="doctorFixAll" disabled><span data-icon="shield"></span>Fix all</button>
        </div>
      </header>
      <div id="doctorBanner" class="doctor-banner" role="status" hidden></div>
      <section class="doctor-panel" aria-labelledby="doctorChecksTitle">
        <h3 id="doctorChecksTitle">System checks</h3>
        <div class="doctor-list" id="doctorGrid" role="list"><p class="doctor-empty muted">Running diagnostics…</p></div>
      </section>
      <section class="doctor-panel" id="doctorIssuesWrap" aria-labelledby="doctorIssuesTitle">
        <h3 id="doctorIssuesTitle">Issues and fixes</h3>
        <div id="doctorIssuesList" class="doctor-list" role="list"><p class="doctor-empty muted">Running diagnostics…</p></div>
      </section>
    </div></div>
  `;
  hydrateIcons(view);

  let lastScan = null;
  const pill = $("#doctorOverallPill", view);
  const sumText = $("#doctorSummaryText", view);
  const grid = $("#doctorGrid", view);
  const list = $("#doctorIssuesList", view);
  const fixAllBtn = $("#doctorFixAll", view);
  const scanBtn = $("#doctorRunScan", view);
  const copyBtn = $("#doctorCopyReport", view);
  const banner = $("#doctorBanner", view);

  function renderScan(data) {
    lastScan = data;
    const statusMap = {
      healthy: { cls: "ok", label: "All Systems Healthy" },
      warning: { cls: "warn", label: "Needs Attention" },
      critical: { cls: "bad", label: "Action Required" },
    };
    const st = statusMap[data.status] || statusMap.warning;
    pill.textContent = st.label;
    const dot = $("#doctorOverallDot", view);
    if (dot) dot.dataset.state = st.cls;
    sumText.textContent = data.summary || "";
    fixAllBtn.disabled = !(data.auto_fixable_count > 0);

    // Update sidebar badge
    const badge = $("#doctorBadge");
    if (badge) {
      if (data.issue_count > 0) { badge.textContent = String(data.issue_count); badge.hidden = false; }
      else { badge.hidden = true; }
    }

    const cardStatus = { ok: ["ok", "Healthy"], warning: ["warn", "Warning"], critical: ["bad", "Issue"] };
    grid.innerHTML = (data.checks || []).map((c) => {
      const [cls, lbl] = cardStatus[c.status] || ["scan", c.status];
      return `
        <div class="doctor-row doctor-check doctor-check-${esc(c.status)}" role="listitem" data-check="${esc(c.category || "")}">
          <span class="doctor-dot" data-state="${esc(cls)}" aria-hidden="true"></span>
          <div class="doctor-row-main"><b class="doctor-row-title">${esc(c.label)}</b><p class="doctor-row-detail">${esc(c.summary)}</p></div>
          <span class="doctor-row-state" data-state="${esc(cls)}">${esc(lbl)}</span>
        </div>
      `;
    }).join("") || `<p class="doctor-empty muted">No checks reported.</p>`;

    const issues = data.issues || [];
    if (!issues.length) {
      list.innerHTML = `<div class="doctor-row doctor-all-good" role="listitem"><span class="doctor-dot" data-state="ok" aria-hidden="true"></span><div class="doctor-row-main"><b class="doctor-row-title">No issues found</b><p class="doctor-row-detail">Engine, models, downloads, routing, and system checks all passed.</p></div></div>`;
      hydrateIcons(list);
      return;
    }
    list.innerHTML = issues.map((iss) => `
      <div class="doctor-row doctor-issue doctor-issue-${esc(iss.severity)}" role="listitem" data-issue-id="${esc(iss.id)}">
        <span class="doctor-dot" data-state="${iss.severity === "critical" ? "bad" : "warn"}" aria-hidden="true"></span>
        <div class="doctor-row-main">
          <div class="doctor-issue-head"><b class="doctor-row-title">${esc(iss.title)}</b><span class="doctor-row-state" data-state="${iss.severity === "critical" ? "bad" : "warn"}">${esc(iss.severity === "critical" ? "Issue" : "Warning")}</span><code class="doctor-row-meta">${esc(iss.code)}</code></div>
          <p class="doctor-row-detail">${esc(iss.cause)}</p>
          ${iss.detail && iss.detail !== iss.cause ? `<p class="doctor-row-detail doctor-row-sub">${esc(iss.detail)}</p>` : ""}
        </div>
        <div class="doctor-issue-acts">
          ${iss.auto_fixable && iss.fix_id
            ? `<button type="button" class="btn sm" data-fix-id="${esc(iss.fix_id)}" title="${esc(iss.fix_label || "Fix")}">Fix</button>`
            : `<a class="btn sm ghost" href="#/settings">Open Settings</a>`}
        </div>
      </div>
    `).join("");
    hydrateIcons(list);
    $$("[data-fix-id]", list).forEach((btn) => {
      btn.onclick = () => runFix({ fix_id: btn.dataset.fixId }, btn);
    });
  }

  async function runScan(quick = true) {
    scanBtn.disabled = true;
    try {
      const data = await api("/api/doctor/scan", { quick });
      renderScan(data);
    } catch (err) {
      toast(`Doctor scan failed: ${err.message}`, "bad");
    } finally {
      scanBtn.disabled = false;
    }
  }

  async function runFix(payload, triggerBtn) {
    if (triggerBtn) triggerBtn.disabled = true;
    fixAllBtn.disabled = true;
    banner.hidden = false;
    banner.className = "doctor-banner";
    banner.textContent = "Mewlith Doctor is repairing detected issues and re-verifying…";
    try {
      const res = await api("/api/doctor/fix", payload);
      const msgs = (res.applied || []).map((a) => a.action);
      banner.className = `doctor-banner ${res.ok ? "ok" : "warn"}`;
      banner.textContent = msgs.length ? msgs.join(" · ") : "No changes were needed.";
      if (res.scan) renderScan(res.scan);
      else await runScan(true);
      toast(res.ok ? "Mewlith Doctor completed repairs." : "Some fixes could not be applied.", res.ok ? "ok" : "warn");
    } catch (err) {
      banner.className = "doctor-banner bad";
      banner.textContent = `Auto-fix failed: ${err.message}`;
      toast(err.message, "bad");
    } finally {
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  scanBtn.onclick = () => runScan(false);
  fixAllBtn.onclick = () => runFix({ fix_all: true }, fixAllBtn);
  copyBtn.onclick = () => {
    const txt = lastScan?.report_text || "Mewlith Doctor report unavailable.";
    copyText(txt, copyBtn);
  };

  await runScan(true);
};


// ---------------------------------------------------------------- hosted mode: usage meter, account, admin
const fmtMin = (m) => m == null ? "∞" : m >= 60 ? `${Math.floor(m / 60)}h ${Math.round(m % 60)}m` : `${Math.max(0, Math.round(m * 10) / 10)} min`;
const untilText = (ts) => { const s = Math.max(0, ts - Date.now() / 1000); return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`; };
const resetText = (ts) => new Date(ts * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
function limitText(q) { return `Usage limit reached: ${q.reason || "no time left"}. It resets ${resetText(q.resets_at)} (in ${untilText(q.resets_at)}).`; }
function limitCard(detail) {
  const q = detail.quota || {};
  const box = document.createElement("div");
  box.className = "limit-card"; box.setAttribute("role", "alert");
  box.innerHTML = `<div class="limit-icon">${icon("clock")}</div><div><h3>You've reached your usage limit</h3>
    <p>${esc(q.reason ? q.reason.charAt(0).toUpperCase() + q.reason.slice(1) : "No time left")}. Your allowance resets <b>${esc(resetText(q.resets_at))}</b> (in ${esc(untilText(q.resets_at))}).</p>
    <div class="meter big" aria-hidden="true"><span style="width:100%"></span></div>
    <p class="muted small">Used ${esc(fmtMin(q.used_minutes))} of ${esc(fmtMin(q.allowance_minutes))}${q.bonus_minutes ? ` (incl. ${esc(fmtMin(q.bonus_minutes))} bonus)` : ""}. Need more? Ask the admin for bonus time.</p></div>`;
  ($("#thread") || $("#view")).appendChild(box);
  box.scrollIntoView({ block: "end", behavior: "smooth" });
}
async function refreshMe() {
  if (!HOSTED) return;
  try { const d = await api("/api/me"); state.me = d.user; state.quota = d.quota; state.limits = d.limits; } catch { return; }
  shell.setAvatar(state.me?.display_name || state.me?.username || "");
  drawMeter();
}
function drawMeter() {
  const box = $("#usageMeter"); if (!box || !state.quota) return;
  const q = state.quota;
  if (q.unlimited) { box.innerHTML = `<div class="meter-row"><span>${icon("clock")} Unlimited</span><span class="muted">${esc(state.me?.role || "")}</span></div>`; return; }
  const pct = q.allowance_minutes > 0 ? Math.min(100, (q.used_minutes / q.allowance_minutes) * 100) : 100;
  box.className = "usage" + (q.blocked ? " out" : pct > 80 ? " low" : "");
  box.innerHTML = `<div class="meter-row"><span>${icon("clock")} ${q.blocked ? "Limit reached" : `${esc(fmtMin(q.left_minutes))} left`}</span><span class="muted">resets in ${esc(untilText(q.resets_at))}</span></div>
    <div class="meter" role="progressbar" aria-label="Usage today" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(pct)}"><span style="width:${pct}%"></span></div>
    <div class="meter-row muted"><span>${esc(fmtMin(q.used_minutes))} of ${esc(fmtMin(q.allowance_minutes))}${q.bonus_minutes ? ` · +${esc(fmtMin(q.bonus_minutes))} bonus` : ""}</span></div>`;
}
async function logout() { try { await api("/api/auth/logout", {}); } catch { /* ignore */ } location.replace("/"); }
function setupHosted() {
  document.body.classList.add("hosted");
  ["routines", "settings", "developer"].forEach((p) => { const a = $(`.nav a[data-page="${p}"]`); if (a) a.remove(); });
  const nav = $(".nav");
  const navHtml = `<a href="#/account" data-page="account"><span data-icon="user"></span>Account</a>` +
    (state.me?.role === "admin" ? `<a href="#/admin" data-page="admin"><span data-icon="shield"></span>Admin</a>` : "");
  const help = $("#helpLink");
  if (help) help.insertAdjacentHTML("beforebegin", navHtml); else nav.insertAdjacentHTML("beforeend", navHtml);
  $(".side-foot").insertAdjacentHTML("beforebegin", `<div class="usage" id="usageMeter" aria-live="polite"></div>`);
  $(".side-foot").insertAdjacentHTML("afterbegin", `<button class="linkish" id="logoutBtn">Sign out ${esc(state.me?.username || "")}</button> · `);
  $("#logoutBtn").onclick = logout;
  hydrateIcons($(".sidebar"));
  drawMeter();
  setInterval(refreshMe, 30000);
}

PAGES.account = async () => {
  await refreshMe();
  const q = state.quota || {}, u = state.me || {};
  const root = page("Account", `Signed in as <b>${esc(u.username)}</b> (${esc(u.role)}). Your chats, memory and files are private to you.`, `
    <div class="card"><h3>${icon("clock")} Usage this period</h3><div id="acctMeter"></div>
      <p class="muted small">Usage time counts while the AI is working for you (model replies and tool runs), not while you read, type or approve.
      It resets ${esc(resetText(q.resets_at))}.${q.request_cap ? ` Request cap: ${q.requests}/${q.request_cap}.` : ""}${q.token_cap ? ` Token cap (estimated): ${q.tokens.toLocaleString()}/${q.token_cap.toLocaleString()}.` : ""}</p></div>
    <div class="card"><h3>${icon("folder")} Limits</h3><p class="muted small">Uploads up to ${esc(state.limits?.max_upload_mb)} MB · storage ${esc(state.limits?.storage_mb)} MB · ${esc(state.limits?.max_tasks)} runs at a time.
      On this shared server the agent can research the web and work on Office, archive and data files in your own workspace. It can't run shell commands or control a computer.</p></div>
    <div class="card"><h3>${icon("wrench")} Advanced (for developers)</h3><p class="muted small">${BRAND_SHORT} picks the right tools and skills for each task by itself. Look under the hood here.</p>
      <div class="row"><a class="btn sm" href="#/tools">${icon("wrench")} Tools</a><a class="btn sm" href="#/skills">${icon("book")} Skills</a></div></div>
    <div class="card"><h3>${icon("monitor")} My devices</h3>
      <p class="muted small">Apps (Windows, Mac, Linux, phone, VS Code) and browsers signed in to this account. They all see the same chats, files and usage time. Sign out any you don't recognise.</p>
      <div class="tbl-wrap"><table class="tbl small" id="devList"></table></div></div>
    <div class="card"><h3>${icon("lock")} Change password</h3><form id="pwForm" class="stack">
      <input class="input" type="password" name="current" placeholder="Current password" autocomplete="current-password" required>
      <input class="input" type="password" name="new" placeholder="New password (12+ characters, not a common one)" autocomplete="new-password" required>
      <div class="row"><button class="btn primary">Change password</button></div></form></div>`);
  const m = $("#usageMeter"); if (m) $("#acctMeter").innerHTML = m.innerHTML;
  const loadDevices = async () => {
    let d; try { d = await api("/api/devices"); } catch { return; }
    const box = $("#devList"); if (!box) return;
    box.innerHTML = `<thead><tr><th>Device</th><th>Signed in</th><th>Last used</th><th></th></tr></thead><tbody>${d.devices.map((x) => `<tr>
      <td><b>${esc(x.name)}</b>${x.id === d.current ? ' <span class="pill on">this one</span>' : ""}<div class="muted small">${esc(x.kind === "app" ? `${x.platform || "app"} app` : "browser")}${x.last_ip ? ` · ${esc(x.last_ip)}` : ""}</div></td>
      <td class="muted small">${esc(timeAgo(x.created))}</td><td class="muted small">${esc(timeAgo(x.last_seen))}</td>
      <td>${x.id === d.current ? "" : `<button class="btn sm danger" data-dev="${esc(x.id)}" data-name="${esc(x.name)}">Sign out</button>`}</td></tr>`).join("") || '<tr><td colspan="4" class="muted">No other devices.</td></tr>'}</tbody>`;
    $$("[data-dev]", box).forEach((b) => b.onclick = async () => {
      if (!(await confirmDialog(`Sign out "${b.dataset.name}"? It will need the password again.`, { ok: "Sign out" }))) return;
      try { await api(`/api/devices/${b.dataset.dev}`, undefined, "DELETE"); toast("Signed out"); loadDevices(); } catch (err) { toast(err.message, "bad"); }
    });
  };
  loadDevices();
  $("#pwForm", root).onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try { await api("/api/auth/password", { current: f.get("current"), new: f.get("new") }); toast("Password changed - other sessions and apps were signed out"); setTimeout(() => location.reload(), 900); }
    catch (err) { toast(err.message, "bad"); }
  };
};

PAGES.admin = async () => {
  if (state.me?.role !== "admin") { page("Admin", "Admins only.", ""); return; }
  const root = page("Admin", "Users, usage limits, bonus time, invites and the audit log for this hosted server.", `
    <div class="card"><h3>${icon("settings")} Defaults</h3><form id="admSet" class="grid-form"></form></div>
    <div class="card"><h3>${icon("user")} Users</h3><div class="tbl-wrap"><table class="tbl" id="admUsers"></table></div>
      <details class="mt"><summary>Add a user</summary><form id="admNew" class="grid-form">
        <input class="input" name="username" placeholder="username" required><input class="input" name="password" type="password" placeholder="temporary password (10+)" required autocomplete="new-password">
        <input class="input" name="quota" type="number" min="0" step="1" placeholder="minutes (blank = default)"><select class="input" name="role"><option value="user">user</option><option value="admin">admin</option></select>
        <button class="btn primary">Create</button></form></details></div>
    <div class="card"><h3>${icon("key")} Invite codes</h3><form id="admInv" class="grid-form">
        <label>Label<input class="input" name="label" placeholder="e.g. classmates"></label><label>Uses<input class="input" name="uses" type="number" min="1" max="1000" value="5"></label>
        <label>Valid for (days)<input class="input" name="days" type="number" min="1" max="365" value="7"></label><button class="btn primary">Create invite</button></form>
      <div id="admCode"></div><div id="admInvites" class="muted small"></div></div>
    <div class="card"><h3>${icon("monitor")} Signed-in apps</h3><p class="muted small">Every app signed in to this server. Sign one out if a device is lost or someone shouldn't have it.</p>
      <div class="tbl-wrap"><table class="tbl small" id="admDevices"></table></div></div>
    <div class="card"><h3>${icon("activity")} Usage log</h3><div class="tbl-wrap"><table class="tbl small" id="admUsage"></table></div></div>
    <div class="card"><h3>${icon("shield")} Audit log</h3><div class="tbl-wrap"><table class="tbl small" id="admAudit"></table></div></div>`);
  const ts = (t) => new Date(t * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
  const load = async () => {
    const [u, inv, us, au, dv] = await Promise.all([api("/api/admin/users"), api("/api/admin/invites"), api("/api/admin/usage?limit=40"), api("/api/admin/audit?limit=40"), api("/api/admin/devices")]);
    $("#admDevices").innerHTML = `<thead><tr><th>User</th><th>Device</th><th>Last used</th><th></th></tr></thead><tbody>${dv.devices.map((x) => `<tr><td>${esc(x.user)}</td>
      <td><b>${esc(x.name)}</b><div class="muted small">${esc(x.platform || "app")}${x.last_ip ? ` · ${esc(x.last_ip)}` : ""} · since ${esc(ts(x.created))}</div></td><td class="muted small">${esc(timeAgo(x.last_seen))}</td>
      <td><button class="btn sm danger" data-adev="${esc(x.id)}" data-name="${esc(x.user + " / " + x.name)}">Sign out</button></td></tr>`).join("") || '<tr><td colspan="4" class="muted">No apps signed in yet.</td></tr>'}</tbody>`;
    $$("[data-adev]", root).forEach((b) => b.onclick = async () => {
      if (!(await confirmDialog(`Sign out ${b.dataset.name}?`, { ok: "Sign out" }))) return;
      try { await api(`/api/admin/devices/${b.dataset.adev}`, undefined, "DELETE"); toast("Device signed out"); load(); } catch (err) { toast(err.message, "bad"); }
    });
    const st = u.settings;
    $("#admSet").innerHTML = `
      <label>Default minutes / period<input class="input" name="default_quota_minutes" type="number" min="0" step="1" value="${st.default_quota_minutes}"></label>
      <label>Period<select class="input" name="period_days"><option value="1" ${st.period_days == 1 ? "selected" : ""}>daily</option><option value="7" ${st.period_days == 7 ? "selected" : ""}>weekly</option></select></label>
      <label>Resets at (UTC hour)<input class="input" name="reset_hour" type="number" min="0" max="23" value="${st.reset_hour}"></label>
      <label>Sign-up<select class="input" name="signup">${["open", "invite", "closed"].map((m) => `<option ${st.signup === m ? "selected" : ""}>${m}</option>`).join("")}</select></label>
      <label>AI requests cap (0 = none)<input class="input" name="default_request_cap" type="number" min="0" value="${st.default_request_cap}"></label>
      <label>Storage per user (MB)<input class="input" name="storage_mb" type="number" min="0" value="${st.storage_mb}"></label>
      <button class="btn primary">Save defaults</button>`;
    $("#admUsers").innerHTML = `<thead><tr><th>User</th><th>Status</th><th>Used / allowance</th><th>Resets</th><th>Actions</th></tr></thead><tbody>${u.users.map((x) => {
      const q = x.quota; const pct = q.unlimited ? 0 : Math.min(100, q.allowance_minutes ? q.used_minutes / q.allowance_minutes * 100 : 100);
      return `<tr data-id="${esc(x.id)}" data-name="${esc(x.username)}"><td><b>${esc(x.username)}</b><div class="muted small">${esc(x.role)}${x.running_tasks ? ` · ${x.running_tasks} running` : ""}${x.last_login ? ` · seen ${esc(timeAgo(x.last_login))}` : ""}</div></td>
        <td>${statusPill(x.status === "active" ? (q.blocked ? "limit" : "active") : "suspended")}</td>
        <td>${q.unlimited ? "unlimited" : `${esc(fmtMin(q.used_minutes))} / ${esc(fmtMin(q.allowance_minutes))}${q.bonus_minutes ? ` <span class="muted">(+${esc(fmtMin(q.bonus_minutes))})</span>` : ""}`}
          ${q.unlimited ? "" : `<div class="meter sm${q.blocked ? " out" : ""}"><span style="width:${pct}%"></span></div>`}<div class="muted small">${x.quota_minutes == null ? "default quota" : `custom ${x.quota_minutes} min`} · ${q.requests} requests</div></td>
        <td class="muted small">${esc(untilText(q.resets_at))}</td>
        <td class="actions"><button class="btn sm" data-a="bonus">+ Bonus</button><button class="btn sm" data-a="quota">Quota</button><button class="btn sm" data-a="reset">Reset</button>
          ${x.id === state.me.id ? "" : `<button class="btn sm" data-a="${x.status === "active" ? "suspend" : "unsuspend"}">${x.status === "active" ? "Suspend" : "Unsuspend"}</button><button class="btn sm danger" data-a="delete">Delete</button>`}</td></tr>`;
    }).join("")}</tbody>`;
    $("#admInvites").innerHTML = inv.invites.length ? "Active invites: " + inv.invites.map((i) => `${esc(i.label)} (${i.uses_left} left, until ${esc(ts(i.expires))}) <button class="linkish" data-inv="${esc(i.id)}">revoke</button>`).join(" · ") : "No active invites.";
    $("#admUsage").innerHTML = `<thead><tr><th>When</th><th>User</th><th>Kind</th><th>Seconds</th><th>Detail</th></tr></thead><tbody>${us.usage.map((r) => `<tr><td>${esc(ts(r.ts))}</td><td>${esc(r.user)}</td><td>${esc(r.kind)}</td><td>${r.seconds}</td><td>${esc(r.detail)}</td></tr>`).join("") || '<tr><td colspan="5" class="muted">No usage yet.</td></tr>'}</tbody>`;
    $("#admAudit").innerHTML = `<thead><tr><th>When</th><th>Who</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead><tbody>${au.audit.map((r) => `<tr><td>${esc(ts(r.ts))}</td><td>${esc(r.actor)}</td><td>${esc(r.action)}</td><td>${esc(r.target)}</td><td class="muted">${esc(r.detail)}</td></tr>`).join("")}</tbody>`;
    $$("[data-inv]", root).forEach((b) => b.onclick = async () => { await api(`/api/admin/invites/${b.dataset.inv}`, undefined, "DELETE"); toast("Invite revoked"); load(); });
  };
  $("#admSet").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    const body = { default_quota_minutes: +f.get("default_quota_minutes"), period_days: +f.get("period_days"), reset_hour: +f.get("reset_hour"), signup: f.get("signup"), default_request_cap: +f.get("default_request_cap"), storage_mb: +f.get("storage_mb") };
    try { await api("/api/admin/settings", body, "PUT"); toast("Defaults saved"); load(); refreshMe(); } catch (err) { toast(err.message, "bad"); }
  };
  $("#admNew").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try { await api("/api/admin/users", { username: f.get("username"), password: f.get("password"), role: f.get("role"), quota_minutes: f.get("quota") === "" ? null : +f.get("quota") }); e.target.reset(); toast("User created. They must choose a new password when they sign in."); load(); }
    catch (err) { toast(err.message, "bad"); }
  };
  $("#admInv").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try {
      const r = await api("/api/admin/invites", { label: f.get("label"), uses: +f.get("uses"), days: +f.get("days") });
      const link = `${location.origin}/?invite=${encodeURIComponent(r.code)}`;
      $("#admCode").innerHTML = `<div class="note ok">Invite code (shown once): <code>${esc(r.code)}</code> · link: <code>${esc(link)}</code> <button class="btn sm" id="cpInv">Copy link</button></div>`;
      $("#cpInv").onclick = (ev) => copyText(link, ev.currentTarget); load();
    } catch (err) { toast(err.message, "bad"); }
  };
  $("#admUsers").onclick = async (e) => {
    const b = e.target.closest("button[data-a]"); if (!b) return;
    const tr = b.closest("tr"), id = tr.dataset.id, name = tr.dataset.name, a = b.dataset.a;
    try {
      if (a === "bonus") {
        const v = await promptDialog(`Bonus minutes for ${name} (until the period ends)`, "30", { ok: "Give bonus" });
        if (!v) return; await api(`/api/admin/users/${id}/bonus`, { minutes: +v }); toast(`Gave ${name} ${v} bonus minutes`);
      } else if (a === "quota") {
        const v = await promptDialog(`Minutes per period for ${name} (number, "default" or "unlimited")`, "60", { ok: "Set quota" });
        if (!v) return;
        const body = v === "unlimited" ? { unlimited: true } : v === "default" ? { default_quota: true, unlimited: false } : { quota_minutes: +v, unlimited: false };
        await api(`/api/admin/users/${id}`, body, "PATCH"); toast(`Quota for ${name} updated`);
      } else if (a === "reset") {
        await api(`/api/admin/users/${id}/reset`, {}); toast(`Usage reset for ${name}`);
      } else if (a === "suspend" || a === "unsuspend") {
        await api(`/api/admin/users/${id}`, { status: a === "suspend" ? "suspended" : "active" }, "PATCH"); toast(`${name} ${a}ed`);
      } else if (a === "delete") {
        if (!(await confirmDialog(`Delete ${name} and all their chats and files?`))) return;
        await api(`/api/admin/users/${id}`, undefined, "DELETE"); toast(`Deleted ${name}`);
      }
      load();
    } catch (err) { toast(err.message, "bad"); }
  };
  await load();
};

PAGES.tasks = async () => {
  const root = page("Tasks", "Every agent run in this session, live. Runs keep going if you switch chats.", '<div id="taskList"></div>');
  const draw = async () => {
    if (!$("#taskList")) return clearInterval(state.pageTimer);
    let tasks; try { tasks = (await api("/api/tasks")).tasks; } catch { return; }
    const list = $("#taskList"); if (!list) return;
    if (!tasks.length) { list.innerHTML = '<div class="card muted">No tasks yet. Start an agent run from a chat.</div>'; return; }
    list.innerHTML = tasks.slice().reverse().map((t) => `<div class="card"><h3>${statusPill(t.status)}<span>${esc(t.title || "task")}</span></h3>
      <div class="row muted" style="font-size:12.5px"><span>${esc(t.source)}</span>·<span>${t.steps} step${t.steps === 1 ? "" : "s"}</span>·<span>${timeAgo(t.created)}</span>
      ${t.result?.provider ? `·<span>${esc(t.result.provider)}</span>` : ""}${t.pending ? `·<span class="pill waiting_approval">waiting on ${esc(t.pending.name)}</span>` : ""}
      <span style="flex:1"></span>${t.conversation_id ? `<a class="btn sm" href="#/c/${esc(t.conversation_id)}">Open chat</a>` : ""}
      ${t.status === "done" && t.steps > 0 ? `<button class="btn sm" data-skill="${esc(t.id)}" title="Turn the steps of this task into a skill you review before saving">${icon("book")} Save as skill</button>` : ""}
      ${["running", "waiting_approval", "queued"].includes(t.status) ? `<button class="btn sm danger" data-stop="${esc(t.id)}">${icon("stop")} Stop</button>` : ""}</div>
      ${t.result?.text && t.status !== "running" ? `<details style="margin-top:8px"><summary class="muted" style="cursor:pointer">Result</summary><div style="margin-top:6px" class="res"></div></details>` : ""}</div>`).join("");
    tasks.slice().reverse().forEach((t, i) => { const r = $$(".card", list)[i]?.querySelector(".res"); if (r) r.appendChild(renderMarkdown(t.result.text)); });
    $$("[data-stop]", list).forEach((b) => b.onclick = async () => { await api(`/api/tasks/${b.dataset.stop}/cancel`, {}).catch((e) => toast(e.message, "bad")); toast("Stop requested"); draw(); });
    $$("[data-skill]", list).forEach((b) => b.onclick = async () => {
      try { state.skillDraft = await api(`/api/tasks/${encodeURIComponent(b.dataset.skill)}/skill-draft`); location.hash = "#/skills"; }
      catch (e) { toast(e.message, "bad"); }
    });
  };
  await draw();
  state.pageTimer = setInterval(() => { if (!$("details[open]", $("#taskList") || document)) draw(); }, 2000);
};

PAGES.memory = async () => {
  const root = page("Memory", `Facts ${BRAND_SHORT} keeps between chats, plus a journal of what it did. Stored locally in SQLite.`,
    `<form class="card" id="factForm"><div class="row"><input class="input" name="text" placeholder="e.g. I live in Birmingham and prefer metric units" aria-label="New fact" required maxlength="500" style="flex:1;min-width:200px">
      <input class="input" name="tags" placeholder="tags (optional)" aria-label="Tags" style="width:160px"><button class="btn primary">${icon("plus")} Remember</button></div></form>
     <div class="toolbar"><b>Facts</b><label class="auto-mem muted" style="font-size:13px;display:flex;gap:6px;align-items:center;margin-left:12px" title="Learn your name, preferences, likes and work from what you say. Passwords, keys, card numbers and e-mail addresses are never saved."><input type="checkbox" id="autoMem"> Learn from my messages</label><span class="spacer"></span><input class="input" id="factFilter" type="search" placeholder="Filter facts" aria-label="Filter facts" style="width:200px"></div>
     <div id="facts"></div><div class="toolbar" style="margin-top:22px"><b>Journal</b></div><div class="timeline" id="journal"></div>`);
  let facts = [];
  const drawFacts = () => {
    const q = $("#factFilter").value.toLowerCase();
    const f = facts.filter((x) => !q || (x.text + " " + x.tags).toLowerCase().includes(q));
    $("#facts").innerHTML = f.length ? f.map((x) => `<div class="card"><div class="row"><span style="flex:1">${esc(x.text)}</span>${x.tags ? x.tags.split(",").filter(Boolean).map((t) => `<span class="pill${t.trim() === "auto" ? " done" : ""}" ${t.trim() === "auto" ? 'title="Learnt automatically from your messages"' : ""}>${esc(t.trim())}</span>`).join("") : ""}
      <span class="muted" style="font-size:12px">${timeAgo(x.updated || x.created)}</span><button class="icon-btn sm" data-edit="${x.id}" aria-label="Edit this fact" title="Edit">${icon("edit")}</button><button class="icon-btn sm" data-forget="${x.id}" aria-label="Forget this fact" title="Forget">${icon("trash")}</button></div></div>`).join("")
      : `<div class="card muted">${facts.length ? "No facts match." : "Nothing remembered yet. Add a fact above or tell the agent \"remember that…\"."}</div>`;
    $$("[data-edit]").forEach((b) => b.onclick = async () => {
      const cur = facts.find((x) => String(x.id) === b.dataset.edit); if (!cur) return;
      const v = prompt("Edit this fact", cur.text);
      if (v == null || !v.trim() || v.trim() === cur.text) return;
      try { await api(`/api/memory/${cur.id}`, { text: v.trim() }, "PUT"); toast("Updated"); load(); } catch (err) { toast(err.message, "bad"); }
    });
    $$("[data-forget]").forEach((b) => b.onclick = async () => {
      if (!(await confirmDialog("Forget this fact?", { ok: "Forget" }))) return;
      await api(`/api/memory/${b.dataset.forget}`, undefined, "DELETE"); toast("Forgotten"); load();
    });
  };
  const load = async () => {
    const d = await api("/api/memory"); facts = d.facts; drawFacts();
    $("#journal").innerHTML = d.journal.length ? d.journal.map((j) => {
      const { text, thinking } = splitThinking(j.text);
      const long = text.length > 280;
      const body = long ? `<div>${esc(text.slice(0, 260))}…</div><details><summary>Show all</summary><div>${esc(text)}</div></details>` : `<div>${esc(text || "(no text)")}</div>`;
      return `<div class="ev"><div class="when">${fmtTime(j.ts)} · ${esc(j.kind)}</div>${body}${thinking ? `<details><summary>Model's thinking</summary><div class="think">${esc(thinking)}</div></details>` : ""}</div>`;
    }).join("") : stateBox("empty", "No journal entries yet. What the assistant does appears here.", "history");
  };
  $("#factFilter").oninput = drawFacts;
  try {
    const st = await api("/api/settings"); $("#autoMem").checked = st.auto_memory !== false;
    if (document.body.classList.contains("hosted")) $("#autoMem").disabled = true;
  } catch { $(".auto-mem").hidden = true; }
  $("#autoMem").onchange = async (e) => { if (await saveSetting({ auto_memory: e.target.checked })) toast(e.target.checked ? "I'll learn from your messages" : "Automatic memory is off"); else e.target.checked = !e.target.checked; };
  $("#factForm").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try { await api("/api/memory", { text: f.get("text"), tags: f.get("tags") || "" }); e.target.reset(); toast("Remembered"); load(); }
    catch (err) { toast(err.message, "bad"); }
  };
  await load();
};

PAGES.routines = async () => {
  page("Routines", "Prompts the agent runs on a schedule while the server is up. Risky steps are auto-denied in routines, so they stay read-only.",
    `<form class="card" id="rtForm"><h3>${icon("plus")} New routine</h3>
      <div class="row"><label class="field" style="flex:1;min-width:140px"><span>Name</span><input class="input" name="name" required pattern="[A-Za-z0-9_\\-]{1,40}" placeholder="morning-news"></label>
      <label class="field" style="width:200px"><span>Schedule</span><input class="input" name="schedule" required placeholder="every 1h  or  0 8 * * *"></label></div>
      <label class="field"><span>Prompt</span><textarea class="input" name="prompt" rows="2" required placeholder="Search the web for today's top 3 AI stories and summarise them"></textarea></label>
      <div class="row"><button class="btn primary">Create routine</button><span class="muted" style="font-size:12px">Schedules: <code>every 30m</code>, <code>every 2h</code>, <code>every 1d</code> or a 5-field cron like <code>0 8 * * *</code>.</span></div></form>
     <div id="rtStatus" class="muted" style="margin-bottom:8px"></div><div id="rtList"></div>`);
  const load = async () => {
    const d = await api("/api/routines");
    $("#rtStatus").innerHTML = d.scheduler ? `${statusPill("on")} Scheduler running` : `${statusPill("off")} Scheduler not running (it starts with <code>mewlith serve</code>)`;
    $("#rtList").innerHTML = d.routines.length ? d.routines.map((r) => `<div class="card" data-name="${esc(r.name)}"><h3>${esc(r.name)} ${statusPill(r.enabled ? "on" : "off")}<code class="muted">${esc(r.schedule)}</code></h3>
      <div style="margin-bottom:8px">${esc(r.prompt)}</div>
      ${r.last_run ? `<details><summary class="muted" style="cursor:pointer;font-size:12.5px">Last run ${timeAgo(r.last_run)} ${statusPill(r.last_status || "done")}</summary><div class="res" style="margin-top:6px"></div></details>` : '<div class="muted" style="font-size:12.5px">Never run yet</div>'}
      <div class="row" style="margin-top:10px"><button class="btn sm primary" data-a="run">${icon("play")} Run now</button><button class="btn sm" data-a="toggle">${icon(r.enabled ? "pause" : "play")} ${r.enabled ? "Pause" : "Resume"}</button>
      <button class="btn sm" data-a="edit">${icon("edit")} Edit</button><button class="btn sm danger" data-a="del">${icon("trash")} Delete</button></div></div>`).join("")
      : '<div class="card muted">No routines yet.</div>';
    d.routines.forEach((r) => { const c = $(`.card[data-name="${CSS.escape(r.name)}"] .res`); if (c && r.last_result) c.appendChild(renderMarkdown(r.last_result)); });
    $$("#rtList [data-a]").forEach((b) => b.onclick = () => act(d.routines.find((r) => r.name === b.closest(".card").dataset.name), b.dataset.a));
  };
  const act = async (r, a) => {
    const n = encodeURIComponent(r.name);
    try {
      if (a === "run") { const t = await api(`/api/routines/${n}/run`, {}); toast(`Started ${r.name}`); watchRoutine(t.task_id, load); }
      if (a === "toggle") { await api(`/api/routines/${n}`, { enabled: !r.enabled }, "PATCH"); toast(r.enabled ? "Paused" : "Resumed"); load(); }
      if (a === "del" && (await confirmDialog(`Delete routine "${r.name}"?`))) { await api(`/api/routines/${n}`, undefined, "DELETE"); toast("Deleted"); load(); }
      if (a === "edit") openModal(`<h3>Edit ${esc(r.name)}</h3><form><label class="field"><span>Schedule</span><input class="input" name="schedule" value="${esc(r.schedule)}" required></label>
        <label class="field"><span>Prompt</span><textarea class="input" name="prompt" rows="4" required>${esc(r.prompt)}</textarea></label>
        <div class="row"><button type="button" class="btn" data-x>Cancel</button><button class="btn primary">Save</button></div></form>`, {
        label: "Edit routine",
        onMount: (m, close) => {
          $("[data-x]", m).onclick = close;
          $("form", m).onsubmit = async (e) => {
            e.preventDefault(); const f = new FormData(e.target);
            try { await api(`/api/routines/${n}`, { schedule: f.get("schedule"), prompt: f.get("prompt") }, "PATCH"); close(); toast("Saved"); load(); }
            catch (err) { toast(err.message, "bad"); }
          };
        },
      });
    } catch (e) { toast(e.message, "bad"); }
  };
  $("#rtForm").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try { await api("/api/routines", { name: f.get("name"), schedule: f.get("schedule"), prompt: f.get("prompt") }); e.target.reset(); toast("Routine created"); load(); }
    catch (err) { toast(err.message, "bad"); }
  };
  await load();
};
async function watchRoutine(tid, reload) {
  for (let i = 0; i < 400; i++) {
    await sleep(1500);
    let t; try { t = await api(`/api/tasks/${tid}?since=100000`); } catch { return; }
    if (!["running", "queued", "waiting_approval"].includes(t.status)) {
      toast(`Routine finished: ${t.status}`, t.status === "done" ? "" : "bad");
      if (location.hash === "#/routines") reload();
      return;
    }
  }
}

const STATUS_LABEL = { live: "live-tested", unit: "unit-tested", untested: "untested" };
const STATUS_TITLE = { live: "Run end-to-end against the real app or service", unit: "Covered by automated tests; not run against the real app", untested: "Written from official docs; not run (app not available to test)" };
function reqChips(s) {
  if (!s.checks?.length) return "";
  const chip = (c) => `<span class="req ${c.ok ? "ok" : c.optional ? "opt" : "miss"}" title="${esc(c.kind)}${c.optional ? " (optional)" : ""}: ${c.ok ? "available" : "not set up"}">${c.ok ? "✓" : c.optional ? "○" : "✗"} ${esc(c.name)}</span>`;
  return `<div class="reqs">${s.ready ? statusPill("ready") : '<span class="pill off">needs setup</span>'} ${s.checks.map(chip).join("")}</div>`;
}

PAGES.skills = async () => {
  page("Skills (advanced)", "SKILL.md playbooks the agent loads by itself when a task matches. Bundled skills are read-only; customise one to make your own copy.",
    `<div class="toolbar"><input class="input" id="skFilter" type="search" placeholder="Filter skills" aria-label="Filter skills" style="width:220px"><span class="spacer"></span><button class="btn primary" id="skNew">${icon("plus")} New skill</button></div><div class="grid" id="skList"></div>`);
  let skills = [];
  const draw = () => {
    if (!$("#skFilter")) return; // the user already left the Skills page before the list arrived
    const q = $("#skFilter").value.toLowerCase();
    const f = skills.filter((s) => !q || (s.name + s.description + (s.category || "")).toLowerCase().includes(q));
    $("#skList").innerHTML = f.map((s) => `<div class="card" data-name="${esc(s.name)}"><h3>${icon("book")}${esc(s.name)} ${statusPill(s.bundled ? "bundled" : "yours")} ${s.status ? `<span class="pill st-${esc(s.status)}" title="${esc(STATUS_TITLE[s.status] || "")}">${esc(STATUS_LABEL[s.status] || s.status)}</span>` : ""}</h3>
      <div class="muted" style="font-size:13px;margin-bottom:8px">${esc(s.description)}</div>
      ${reqChips(s)}
      <div class="row"><button class="btn sm" data-a="view">View</button><button class="btn sm" data-a="edit">${icon("edit")} ${s.bundled ? "Customise" : "Edit"}</button>${s.bundled ? "" : `<button class="btn sm danger" data-a="del">${icon("trash")}</button>`}</div></div>`).join("") || '<div class="card muted">No skills match.</div>';
    $$("#skList [data-a]").forEach((b) => b.onclick = async () => {
      const name = b.closest(".card").dataset.name;
      if (b.dataset.a === "del") {
        if (!(await confirmDialog(`Delete skill "${name}"?`))) return;
        try { await api(`/api/skills/${encodeURIComponent(name)}`, undefined, "DELETE"); toast("Deleted"); load(); } catch (e) { toast(e.message, "bad"); }
        return;
      }
      const s = await api(`/api/skills/${encodeURIComponent(name)}`);
      if (b.dataset.a === "view") {
        openModal(`<h3>${icon("book")} ${esc(s.name)}</h3><div class="md-wrap" style="max-height:60vh;overflow:auto"></div><div class="row"><button class="btn primary" data-x>Close</button></div>`,
          { label: s.name, onMount: (m, close) => { $(".md-wrap", m).appendChild(renderMarkdown(s.body)); $("[data-x]", m).onclick = close; } });
      } else editSkill(s);
    });
  };
  const load = async () => { skills = (await api("/api/skills")).skills; draw(); };
  $("#skFilter").oninput = draw;
  $("#skNew").onclick = () => editSkill(null);
  if (state.skillDraft) { const d = state.skillDraft; state.skillDraft = null; editSkill({ ...d, bundled: false, draft: true }); }
  function editSkill(s) {
    const body = s ? s.body : "# My skill\n\nWhen the user asks for …, do this:\n\n1. …\n2. …\n";
    openModal(`<h3>${s?.draft ? "Save as a skill" : s ? (s.bundled ? "Customise " : "Edit ") + esc(s.name) : "New skill"}</h3><form>
      ${s?.draft ? '<p class="muted" style="font-size:13px">Learned from a finished task. Check the steps, edit anything that should change next time, then save. Nothing is kept until you press Save skill.</p>' : ""}
      <label class="field"><span>Name (lowercase, dashes)</span><input class="input" name="name" value="${esc(s?.name || "")}" ${s && !s.draft ? "readonly" : ""} required pattern="[a-z0-9][a-z0-9\\-]{0,59}"></label>
      <label class="field"><span>Description: when should the agent use it?</span><input class="input" name="description" value="${esc(s?.description || "")}" required maxlength="300"></label>
      <label class="field"><span>SKILL.md body (markdown)</span><textarea class="input mono" name="body" rows="14" required>${esc(body)}</textarea></label>
      <div class="row"><button type="button" class="btn" data-x>Cancel</button><button class="btn primary">Save skill</button></div></form>`, {
      label: "Edit skill",
      onMount: (m, close) => {
        $("[data-x]", m).onclick = close;
        $("form", m).onsubmit = async (e) => {
          e.preventDefault(); const f = new FormData(e.target);
          try { await api(`/api/skills/${encodeURIComponent(f.get("name"))}`, { body: f.get("body"), description: f.get("description") }, "PUT"); close(); toast("Skill saved"); load(); }
          catch (err) { toast(err.message, "bad"); }
        };
      },
    });
  }
  await load();
};

PAGES.tools = async () => {
  page("Tools (advanced)", `For developers: the building blocks behind the assistant. You never pick these yourself, ${BRAND_SHORT} chooses the few each task needs. <b>safe</b> runs on its own, <b>risky</b> asks you first (unless approvals are set to auto), <b>blocked</b> never runs.`, '<div id="tlList"></div>');
  const d = await api("/api/agent/info");
  const groups = {};
  d.tools.filter((t) => !t.hidden).forEach((t) => (groups[t.group || "other"] ||= []).push(t));
  $("#tlList").innerHTML = `<div class="card"><dl class="kv" style="margin:0"><dt>Approvals</dt><dd>${statusPill(d.approval_mode)}</dd><dt>Sandbox</dt><dd>${esc(d.sandbox)}</dd><dt>Workspace</dt><dd><code data-copy="" data-copy-label="workspace folder path">${esc(d.workspace)}</code></dd></dl></div>` +
    Object.entries(groups).map(([g, ts]) => `<div class="toolbar" style="margin-top:16px"><b style="text-transform:capitalize">${esc(g)}</b><span class="muted">${ts.length}</span></div>
    <div class="grid">${ts.map((t) => `<div class="card"><h3>${icon(TOOL_ICONS[t.name] || "wrench")}<code>${esc(t.name)}</code>${statusPill(t.level)}</h3><div class="muted" style="font-size:13px">${esc(t.description)}</div></div>`).join("")}</div>`).join("") +
    (d.mcp_errors?.length ? `<div class="card" style="margin-top:12px"><h3>${icon("alert")} MCP errors</h3><pre>${esc(d.mcp_errors.join("\n"))}</pre></div>` : "") +
    '<div id="svcList"></div><div id="appList"></div>';
  try {
    const sv = (await api("/api/services")).services;
    $("#svcList").innerHTML = `<div class="toolbar" style="margin-top:16px"><b>Services (service_api)</b><span class="muted">GET is safe, everything else asks first. GitHub and GitLab use the account you connect in Developer Studio (kept in your computer's password store); other tokens come from .env or this tab's keys.</span></div>
      <div class="grid">${sv.map((x) => `<div class="card"><h3>${icon("globe")}${esc(x.name)} ${x.configured ? statusPill("on") : x.public_reads ? '<span class="pill">public reads</span>' : '<span class="pill off">no token</span>'} <span class="pill st-${esc(x.status)}">${esc(STATUS_LABEL[x.status] || x.status)}</span></h3><div class="muted" style="font-size:13px">Token: <code>${esc(x.env.join(" or "))}</code> · <a href="${esc(x.docs)}" target="_blank" rel="noopener">API docs</a></div></div>`).join("")}</div>`;
  } catch { /* optional */ }
  try {
    const ap = (await api("/api/apps")).apps;
    const inst = ap.filter((a) => a.installed).length;
    $("#appList").innerHTML = `<div class="toolbar" style="margin-top:16px"><b>Local apps</b><span class="muted">${inst} of ${ap.length} found on this computer. Every app call asks first.</span></div>
      <div class="grid">${ap.map((a) => `<div class="card"><h3>${icon("cpu")}${esc(a.name)} ${a.installed ? statusPill("on") : '<span class="pill">not found</span>'} <span class="pill st-${esc(a.status)}">${esc(STATUS_LABEL[a.status] || a.status)}</span></h3><div class="muted" style="font-size:13px"><code>${esc(a.id)}</code> · ${esc(a.category)}${a.script ? " · scripts: " + esc(a.script) : ""}${a.note ? "<br>" + esc(a.note) : ""}</div></div>`).join("")}</div>`;
  } catch { /* only on this computer */ }
};

PAGES.files = async () => {
  page("Files", `Your ${BRAND_SHORT} workspace. Upload Office files, PDFs, CSV/JSON/YAML data, logs and ZIP/tar archives (for example WordPress plugins and themes) for the agent; preview, extract, re-pack and download what it made. Uploads are checked (size, zip-slip, symlinks, zip bombs, XXE) and macros are never run.`,
    `<div class="toolbar"><span id="fBreadcrumb" class="muted"></span><span style="flex:1"></span>
      <input type="file" id="fUpload" multiple hidden accept=".docx,.doc,.odt,.rtf,.xlsx,.xls,.ods,.csv,.tsv,.pptx,.ppt,.odp,.pdf,.md,.txt,.log,.json,.jsonl,.yaml,.yml,.toml,.xml,.parquet,.sqlite,.db,.zip,.tar,.gz,.tgz,.bz2,.xz,.7z,.rar,image/*">
      <button class="btn" id="fRefresh">${icon("refresh")} Refresh</button>
      <button class="btn primary" id="fUploadBtn">${icon("upload")} Upload</button></div>
     <div id="fNote" class="muted" style="font-size:13px;margin:6px 0 12px"></div><div class="grid files-grid" id="fList"></div>`);
  const focus = sessionStorage.getItem("mewlith_focus_file");
  sessionStorage.removeItem("mewlith_focus_file");
  let dir = focus ? (focus.includes("/") ? focus.split("/").slice(0, -1).join("/") : ".") : (sessionStorage.getItem("mewlith_files_dir") || ".");
  const fmt = (n) => n == null ? "" : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1048576).toFixed(1)} MB`;
  const prevUrl = (p) => `/api/files/preview?path=${encodeURIComponent(p)}&page=1`;
  const dlUrl = (p) => `/api/files/download?path=${encodeURIComponent(p)}`;
  async function draw() {
    let d;
    try { d = await api(`/api/files?dir=${encodeURIComponent(dir)}`); }
    catch (e) { if (dir !== ".") { dir = "."; return draw(); } $("#fList").innerHTML = `<div class="card">${esc(e.message)}</div>`; return; }
    dir = d.dir; sessionStorage.setItem("mewlith_files_dir", dir);
    const crumbs = dir === "." ? [] : dir.split("/");
    $("#fBreadcrumb").innerHTML = [`<a href="#" data-dir=".">workspace</a>`, ...crumbs.map((c, i) => `<a href="#" data-dir="${esc(crumbs.slice(0, i + 1).join("/"))}">${esc(c)}</a>`)].join(" / ");
    $("#fNote").textContent = d.libreoffice ? "Previews are rendered with LibreOffice (macros disabled)." : "Install LibreOffice (free) for Word/Excel/PowerPoint previews and PDF export.";
    $("#fList").innerHTML = d.items.length ? d.items.map((it) => it.dir
      ? `<div class="card file-card dir"><button class="linkish" data-dir="${esc(it.path)}">${icon("folder")}<b>${esc(it.name)}</b></button>
          <button class="btn sm" data-pack="${esc(it.path)}" title="Make ${esc(it.name)}.zip (deterministic, .git/node_modules/.env left out)">${icon("archive")} Zip</button></div>`
      : `<div class="card file-card">${it.preview ? `<div class="fprev"><img loading="lazy" src="${prevUrl(it.path)}" alt="First page of ${esc(it.name)}"></div>` : `<div class="fprev none">${icon("file")}</div>`}
          <div class="fmeta"><b title="${esc(it.path)}">${esc(it.name)}</b><span class="muted">${fmt(it.size)}</span></div>
          <div class="factions"><a class="btn" href="${dlUrl(it.path)}" download>${icon("download")} Download</a>
          <button class="btn" data-ask="${esc(it.path)}">${icon("chat")} Ask agent</button>
          ${/\.(png|jpe?g|webp|bmp|gif)$/i.test(it.name) ? `<button class="btn" data-studio-image="${esc(it.path)}">${icon("edit")} Edit layers</button>` : ""}
          ${/\.design\.json$/i.test(it.name) ? `<button class="btn" data-studio-draft="${esc(it.path)}">${icon("edit")} Open layers</button>` : ""}
          ${/\.(docx|pdf|pptx|xlsx|md|txt)$/i.test(it.name) || /\.document\.json$/i.test(it.name)
             ? `<button class="btn" data-open-document="${esc(it.path)}">${icon("file")} Open in Documents</button>` : ""}
          ${it.view ? `<button class="btn" data-view="${esc(it.path)}">${icon("eye")} View</button>` : ""}
          ${it.view === "archive" ? `<button class="btn" data-extract="${esc(it.path)}">${icon("folder")} Extract</button><button class="btn" data-repack="${esc(it.path)}" title="Re-pack as a clean zip (drops __MACOSX, .DS_Store, .git, .env…)">${icon("archive")} Clean zip</button>` : ""}</div></div>`).join("")
      : '<div class="card muted">Empty folder. Upload a file or ask the agent to create a document.</div>';
    $$(".fprev img").forEach((im) => im.addEventListener("error", () => { im.parentNode.classList.add("none"); im.parentNode.innerHTML = icon("file"); }));
    $$("[data-dir]").forEach((a) => a.onclick = (e) => { e.preventDefault(); dir = a.dataset.dir; draw(); });
    $$("[data-ask]").forEach((b) => b.onclick = () => { state.files = [b.dataset.ask]; location.hash = "#/new"; setTimeout(renderAttachments, 50); });
    document.querySelectorAll("[data-view]").forEach((b) => b.onclick = () => viewFile(b.dataset.view));
    // Mount the editor immediately and preserve browser history. This route
    // is explicit rather than relying on a delayed hashchange event.
    const openInVisual = (intent, value) => {
      sessionStorage.setItem(intent, value);
      history.pushState(null, "", "#/visual");
      Promise.resolve(renderRoute()).catch(err => toast("Could not open Visual Studio: " + err.message, "bad"));
    };
    document.querySelectorAll("[data-open-document]").forEach((b) => b.onclick = () => {
      sessionStorage.setItem("mewlith_document_open_path", b.dataset.openDocument);
      history.pushState(null, "", "#/documents");
      Promise.resolve(renderRoute()).catch(err => toast("Could not open Document Assistant: " + err.message, "bad"));
    });
    document.querySelectorAll("[data-studio-image]").forEach((b) => b.onclick = () =>
      openInVisual("mewlith_visual_open_image", b.dataset.studioImage));
    document.querySelectorAll("[data-studio-draft]").forEach((b) => b.onclick = () =>
      openInVisual("mewlith_visual_open_draft", b.dataset.studioDraft));
    const act = async (action, path, verb) => {
      try { const r = await api("/api/files/archive", { action, path }); toast(`${verb} ${r.path}${r.files != null ? ` (${r.files} files)` : ""}`); draw(); }
      catch (e) { toast(e.message, "bad"); }
    };
    $$("[data-extract]").forEach((b) => b.onclick = () => act("extract", b.dataset.extract, "Extracted to"));
    $$("[data-repack]").forEach((b) => b.onclick = () => act("repack", b.dataset.repack, "Wrote"));
    $$("[data-pack]").forEach((b) => b.onclick = () => act("pack", b.dataset.pack, "Wrote"));
  }
  async function viewFile(path) {
    let d;
    try { d = await api(`/api/files/inspect?path=${encodeURIComponent(path)}`); } catch (e) { toast(e.message, "bad"); return; }
    let body = "";
    if (d.kind === "archive") {
      const r = d.report;
      const verdict = r.safe ? '<span class="pill st-live">safe to extract</span>' : '<span class="pill bad">unsafe</span>';
      const tree = d.entries.map((e) => {
        const depth = e.name.replace(/\/$/, "").split("/").length - 1;
        const label = e.name.split("/").filter(Boolean).pop() + (e.kind === "dir" ? "/" : "");
        return `<div class="tree-row${e.problem ? " bad" : ""}" style="padding-left:${Math.max(0, depth) * 16}px">${icon(e.kind === "dir" ? "folder" : "file")}<span>${esc(label)}</span><span class="muted">${e.kind === "dir" ? "" : fmt(e.size)}${e.encrypted ? " · encrypted" : ""}${e.problem ? " · " + esc(e.problem) : ""}</span></div>`;
      }).join("");
      body = `<p>${verdict} ${esc(r.format)} · ${r.files} files · ${fmt(r.unpacked_bytes)} unpacked${r.encrypted ? ` · ${r.encrypted} encrypted` : ""}</p>
        ${[...r.problems, ...r.warnings].map((x) => `<div class="muted">• ${esc(x)}</div>`).join("")}
        <div class="tree">${tree}${d.truncated ? '<div class="muted">… more entries</div>' : ""}</div>`;
    } else if (d.kind === "table") {
      const info = d.info || {};
      body = `<p class="muted">${d.total_rows.toLocaleString()} rows · ${d.columns.length} columns${info.delimiter ? ` · delimiter <code>${esc(info.delimiter === "\t" ? "tab" : info.delimiter)}</code>` : ""}${info.encoding ? ` · ${esc(info.encoding)}` : ""} · first ${d.rows.length} shown</p>
        <div class="table-wrap"><table class="data"><thead><tr>${d.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
        <tbody>${d.rows.map((r) => `<tr>${r.map((v) => `<td>${v == null ? '<span class="muted">-</span>' : esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    } else if (d.kind === "data") {
      body = `<pre class="code">${esc(d.outline.join("\n"))}</pre>`;
    } else {
      body = `<p class="muted">Last 200 lines</p><pre class="code">${esc(d.text)}</pre>`;
    }
    openModal(`<h3>${icon("eye")} ${esc(path.split("/").pop())}</h3><div class="viewer">${body}</div>
      <div class="toolbar" style="margin-top:12px"><span style="flex:1"></span><a class="btn" href="${dlUrl(path)}" download>${icon("download")} Download</a><button class="btn primary" data-close>Close</button></div>`,
      { label: `View ${path}`, onMount: (m, close) => { $("[data-close]", m).onclick = close; } });
  }
  $("#fRefresh").onclick = draw;
  $("#fUploadBtn").onclick = () => $("#fUpload").click();
  $("#fUpload").onchange = async (e) => {
    for (const f of [...e.target.files]) {
      try { const r = await uploadFile(f, dir === "." ? "uploads" : dir); toast(`Uploaded ${r.path}${r.notes?.length ? " - " + r.notes.join("; ") : ""}`); }
      catch (err) { toast(`${f.name}: ${err.message}`, "bad"); }
    }
    e.target.value = ""; draw();
  };
  await draw();
  if (focus && $("#fList")) {
    const match = $("[data-view]", $("#fList")).find((b) => b.dataset.view === focus);
    if (match) await viewFile(focus);
    else toast(`File located in ${dir}: ${focus.split("/").pop()} — use Download to open it on your device.`);
  }
};

const ACCENTS = ["#7C3AED", "#A78BFA", "#4da3ff", "#ff7ab6", "#ffb020", "#ff5d5d", "#22d3ee"];

// ---------------------------------------------------------------- Settings > AI models
// Which AI does each job (chat, assistant, video plan, pictures), where the AI on this computer listens, and a
// custom OpenAI-compatible endpoint. Keys never come here: they stay in AI providers (this tab only).
const AI_GROUPS = [["Ready to use", (p) => p.ready], ["On this computer or your own server", (p) => !p.ready && p.tier === 0],
  ["Free cloud tier (needs a free key)", (p) => !p.ready && p.tier === 1], ["Paid (needs a key)", (p) => !p.ready && p.tier === 2]];
const AI_NEED = { agent: "tools", vision: "vision" };
async function drawModels(tabKeys) {
  const box = $("#modelsBody"); if (!box) return;
  let cat;
  try { cat = await api("/api/ai/catalog", { keys: tabKeys }); }
  catch (e) { box.removeAttribute("aria-busy"); box.className = ""; box.innerHTML = `<p class="bad">The AI list could not load: ${esc(e.message)}</p>`; return; }
  box.removeAttribute("aria-busy"); box.className = "";
  const P = cat.providers || [];
  const byId = Object.fromEntries(P.map((p) => [p.id, p]));
  const opts = (task, cur) => {
    const ok = P.filter((p) => !AI_NEED[task] || (p.capabilities || []).includes(AI_NEED[task]));
    return `<option value="auto" ${cur === "auto" ? "selected" : ""}>Automatic (with failover)</option>` + AI_GROUPS.map(([g, f]) => {
      const ps = ok.filter(f);
      return ps.length ? `<optgroup label="${esc(g)}">${ps.map((p) => `<option value="${esc(p.id)}" ${p.id === cur ? "selected" : ""}>${esc(p.label)}${p.ready ? "" : " - not set up"}</option>`).join("")}</optgroup>` : "";
    }).join("");
  };
  const pl = cat.planner || {};
  const plannerRow = !HOSTED && pl.engine ? `<div class="ai-planner">${pl.ready || pl.installed
    ? `${icon("check")} Built-in planner <b>${esc(pl.label)}</b> is on this computer.`
    : `${icon("cpu")} Built-in planner: <b>${esc(pl.label)}</b> (${esc(pl.size_gb)} GB, ${esc(pl.licence)}). Runs on this computer with no key or account. <button type="button" class="btn sm" id="plannerGet">${icon("download")} Download</button>`}</div>` : "";
  const job = (t, meta) => `<div class="ai-job" data-job="${esc(t)}">
      <div class="ai-job-name"><b>${esc(meta.label)}</b><span class="set-hint">${esc(meta.hint || "")}${meta.local_first ? " Tries AI on this computer first, then free cloud." : ""}</span></div>
      <label class="field"><span>AI</span><select class="input" data-prov aria-label="${esc(meta.label)}: AI">${opts(t, meta.provider)}</select></label>
      <label class="field"><span>Model</span><input class="input" data-model list="dl-${esc(t)}" maxlength="160" spellcheck="false" placeholder="The provider's default" value="${esc(meta.model)}" aria-label="${esc(meta.label)}: model"><datalist id="dl-${esc(t)}"></datalist></label>
      <button type="button" class="btn sm ghost" data-list>${icon("refresh")} List models</button>
      ${t === "video_script" ? plannerRow : ""}
    </div>`;
  const free = P.filter((p) => p.tier === 1);
  box.innerHTML = `
    <div class="ai-jobs">${Object.entries(cat.tasks || {}).map(([t, m]) => job(t, m)).join("")}</div>
    <p class="set-hint">Pictures, clips, voices, music, captions and the AI label for Make a video are in <a href="#" data-goto-set="providers">AI providers > Video & media</a>.</p>
    <div class="row"><button type="button" class="btn primary sm" id="jobsSave">${icon("check")} Save choices</button><button type="button" class="btn ghost sm" id="jobsAuto">Reset to defaults</button>
      <span class="muted small">Defaults: the video plan uses the built-in AI on this computer; everything else is Automatic.</span></div>
    ${HOSTED ? "" : `<h4>AI on this computer</h4>
    <p class="set-hint">Leave empty for the usual addresses. Only addresses on this computer or your home network are accepted.</p>
    <div class="ai-custom">
      <label class="field"><span>Ollama</span><input class="input" id="ollamaUrl" placeholder="http://127.0.0.1:11434" value="${esc(state.settings?.ollama_url || "")}" spellcheck="false"></label>
      <label class="field"><span>LM Studio, llama.cpp or another OpenAI-compatible server</span><input class="input" id="localUrl" placeholder="http://127.0.0.1:1234/v1" value="${esc(state.settings?.local_llm_url || "")}" spellcheck="false"></label>
    </div>
    <div class="row"><button type="button" class="btn sm" id="localSave">${icon("check")} Save addresses</button><button type="button" class="btn sm ghost" data-check="ollama">Test Ollama</button><button type="button" class="btn sm ghost" data-check="local">Test local server</button></div>
    <pre>ollama pull qwen3:8b</pre>
    <pre>llama-server -m ./model.gguf --port 8080</pre>`}
    <h4>Custom endpoint</h4>
    <p class="set-hint">Any OpenAI-compatible API, on this computer or online (https). Self-hosted gateways that speak the OpenAI API work here too. Put its key, if it needs one, in AI providers under Custom.</p>
    <div class="ai-custom">
      <label class="field"><span>Base URL</span><input class="input" id="custUrl" placeholder="https://example.com/v1" value="${esc(cat.custom?.url || "")}" spellcheck="false"></label>
      <label class="field"><span>Model</span><input class="input" id="custModel" placeholder="model-id" value="${esc(cat.custom?.model || "")}" spellcheck="false"></label>
      <label class="field"><span>Name</span><input class="input" id="custLabel" maxlength="60" placeholder="My server" value="${esc(cat.custom?.label || "")}"></label>
    </div>
    <div class="row"><button type="button" class="btn sm" id="custSave">${icon("check")} Save endpoint</button><button type="button" class="btn sm ghost" id="custClear">Remove</button><button type="button" class="btn sm ghost" data-check="custom">Test</button></div>
    <h4>Free cloud AI</h4>
    <ul class="ai-free">${free.map((p) => `<li><b>${esc(p.label)}</b> ${p.ready ? `<span class="pill ok">ready</span>` : publicLink(p.signup_url, "Get a free key")}<span class="set-hint">${esc(p.notes || "")}</span></li>`).join("")}</ul>`;
  hydrateIcons(box);
  const fillList = (row, models) => { row.querySelector("datalist").innerHTML = models.map((m) => `<option value="${esc(m)}">`).join(""); };
  $$(".ai-job", box).forEach((row) => {
    const sel = row.querySelector("[data-prov]");
    const seed = () => fillList(row, byId[sel.value]?.models || []);
    seed(); sel.onchange = seed;
    row.querySelector("[data-list]").onclick = async (e) => {
      if (sel.value === "auto") { toast("Pick an AI first"); return; }
      e.currentTarget.disabled = true;
      try {
        const r = await api("/api/ai/models", { provider: sel.value, keys: tabKeys });
        if (!r.ok) toast(r.error || "That AI did not answer", "bad");
        else { fillList(row, r.models || []); toast(`${(r.models || []).length} models from ${byId[sel.value]?.label || sel.value}`); }
      } catch (err) { toast(err.message, "bad"); } finally { e.currentTarget.disabled = false; }
    };
  });
  $$("[data-check]", box).forEach((b) => { b.onclick = async () => {
    b.disabled = true;
    try { const r = await api("/api/ai/models", { provider: b.dataset.check, keys: tabKeys }); toast(r.ok ? `Working: ${(r.models || []).length} models` : (r.error || "Not answering"), r.ok ? "" : "bad"); }
    catch (err) { toast(err.message, "bad"); } finally { b.disabled = false; }
  }; });
  $("#jobsSave", box).onclick = async () => {
    const out = { clip_method: cat.clip_method || "auto" };
    $$(".ai-job", box).forEach((row) => { out[row.dataset.job] = { provider: row.querySelector("[data-prov]").value, model: row.querySelector("[data-model]").value.trim() }; });
    if (await saveSetting({ ai_tasks: out })) { toast("AI choices saved"); drawModels(tabKeys); }
  };
  $("#jobsAuto", box).onclick = async () => { if (await saveSetting({ ai_tasks: null })) { toast("Back to the defaults"); drawModels(tabKeys); } };
  const ls = $("#localSave", box);
  if (ls) ls.onclick = async () => { if (await saveSetting({ ollama_url: $("#ollamaUrl", box).value.trim() || null, local_llm_url: $("#localUrl", box).value.trim() || null })) { toast("Addresses saved"); drawModels(tabKeys); } };
  $("#custSave", box).onclick = async () => {
    const url = $("#custUrl", box).value.trim();
    if (await saveSetting({ custom_llm: url ? { url, model: $("#custModel", box).value.trim(), label: $("#custLabel", box).value.trim() } : null })) { toast("Endpoint saved"); drawModels(tabKeys); }
  };
  $("#custClear", box).onclick = async () => { if (await saveSetting({ custom_llm: null })) { toast("Endpoint removed"); drawModels(tabKeys); } };
  const pg = $("#plannerGet", box);
  if (pg) pg.onclick = async () => {
    pg.disabled = true;
    try {
      const r = await api("/api/director/storyboard/planner/install", {}); toast(r.message);
      for (let i = 0; i < 900 && pg.isConnected; i++) {
        await new Promise((ok) => setTimeout(ok, 2000));
        const st = await api("/api/director/storyboard/planner"); const j = st.job || {};
        pg.lastChild.textContent = j.state === "downloading" ? `Downloading ${j.percent || 0}%` : "Download";
        if (j.state === "error") throw new Error(j.error || "The download failed");
        if (st.installed) { toast("The built-in planner is ready"); break; }
      }
    } catch (err) { toast(err.message, "bad"); }
    drawModels(tabKeys);
  };
}


// ---------------------------------------------------------------- Settings > AI providers > Video & media
// Every stage of Make a video (plan, pictures, clips, voices, clone, music, sound effects, captions, render, brand
// mark, AI label): what can do it with its licence, where it runs, which key it needs, and a Test button.
// ---------------------------------------------------------------- Free AI (Mewlith router)
const FREE_Q = "Automatically switch to your next AI provider when one runs out or fails?";
async function answerFailover(yes) {
  try { await api("/api/free/settings", { auto_failover: !!yes }); state.settings = { ...(state.settings || {}), auto_failover: !!yes, auto_failover_asked: true }; return true; }
  catch (e) { toast(e.message, "bad"); return false; }
}
function askFailoverOnce() {
  if (HOSTED || !state.settings || state.settings.auto_failover_asked !== false || $("#foAsk")) return;
  if (document.querySelector(".mi-intro")) { setTimeout(askFailoverOnce, 1500); return; }
  if (!state.providers) { setTimeout(askFailoverOnce, 1500); return; }
  if (state.providers.filter((p) => p.configured).length < 2) return; // only matters once there is a next provider to switch to
  const c = document.createElement("div"); c.id = "foAsk"; c.className = "fo-ask"; c.setAttribute("role", "region"); c.setAttribute("aria-label", "Automatic switching");
  c.innerHTML = `<p><b>${esc(FREE_Q)}</b></p><p class="set-hint">Only providers and keys you added are used, and a free provider never switches into a paid one unless you allow it. You can change this any time in Settings > AI providers > Free AI.</p>
    <div class="fo-btns"><button class="btn primary" data-fo="1">Yes, switch automatically</button><button class="btn" data-fo="0">No, ask me first</button></div>`;
  c.addEventListener("click", async (e) => { const b = e.target.closest("[data-fo]"); if (!b) return; if (await answerFailover(b.dataset.fo === "1")) { c.remove(); toast(b.dataset.fo === "1" ? "Automatic switching is on" : "Mewlith will ask before switching"); } });
  const hero = document.querySelector(".hero"); // inline on the home screen only: it never covers a workspace
  if (!hero) return;
  hero.appendChild(c);
}
// Settings > AI providers: one short line per provider saying what it is, what it is for and why you would
// pick it. Every fact here comes from the provider registry (mewlith/providers.py notes) or the free-provider
// catalogue (mewlith/data/free_providers.json). No prices or speed claims beyond what those files say.
const PROVIDER_ABOUT = Object.freeze({
  local: "Built-in AI that runs on this computer (or a llama.cpp / LM Studio server you point it at). No key and no internet needed, and your chats stay on this computer. Pick it first for private, offline answers.",
  ollama: "Ollama installed on this computer. Free and private, works offline, no key. Pick it if you already run models in Ollama.",
  custom: "Any server that speaks the OpenAI chat API: LM Studio, llama.cpp, vLLM, LiteLLM or your own router. Set its address and model in AI models. Pick it to use a model you host yourself; many local servers need no key.",
  gemini: "Google's Gemini cloud API, with a free tier through AI Studio. Needs your own key; reads images and can call tools. A good free cloud choice, but the terms restrict unpaid-tier use, so read them first.",
  groq: "Groq's cloud API, with a free tier. Needs your own key; reads images and can call tools. A free cloud option for chat and agent steps.",
  openrouter: "OpenRouter's free (:free) models, which are rate-limited; openrouter/free picks a free model for you. Needs your own key. Chat and images only: it cannot call tools, so agent steps use another provider.",
  sambanova: "SambaNova's cloud API. Free tier only while no payment method is linked, with a daily request limit. Needs your own key; text only. Its preview models are for evaluation, not production, and not for commercial use.",
  nim: "NVIDIA's NIM cloud API, with free developer credits. Needs your own key; reads images and can call tools. The only cloud provider Mewlith's agent has been run live with.",
  cerebras: "Cerebras' cloud API. A trial, not a permanent free tier: trial credits come after adding a payment method and expire after 30 days. Needs your own key; text only.",
  mistral: "Mistral's cloud API. Paid: its free mode includes no API usage. Needs your own key; reads images and can call tools.",
  openai: "OpenAI's cloud API. Paid, used only if you add a key and allow paid providers. Reads images and can call tools.",
  claude: "Anthropic's Claude cloud API. Paid, used only if you add a key and allow paid providers. Reads images and can call tools.",
  zai: "Z.ai's GLM cloud API. Needs a Z.ai key. Mewlith defaults to the free Flash models (text, tools and a vision Flash); paid GLM models only if you set them yourself.",
  kimi: "Moonshot's Kimi cloud API. Needs a valid key, and usage may be billed. Reads images and can call tools.",
});
const provAbout = (id) => PROVIDER_ABOUT[id] ? `<span class="prov-about">${esc(PROVIDER_ABOUT[id])}</span>` : "";
const freeAbout = (id) => PROVIDER_ABOUT[id] ? `<p class="prov-about free-about">${esc(PROVIDER_ABOUT[id])}</p>` : "";

async function drawFree() {
  const box = $("#freeBody"); if (!box) return;
  let F;
  try { F = await api("/api/free/catalog", {}); }
  catch (e) { box.removeAttribute("aria-busy"); box.className = ""; box.innerHTML = `<p class="bad">Free AI could not load: ${esc(e.message)}</p>`; return; }
  box.removeAttribute("aria-busy"); box.className = "";
  const n = (x) => Number(x).toLocaleString();
  const lim = (l) => {
    const bits = [["rpm", "a minute"], ["rpd", "a day"], ["tpm", "tokens a minute"], ["tpd", "tokens a day"]].filter(([k]) => l?.[k]).map(([k, w]) => `${n(l[k])} ${k.startsWith("r") ? "requests " : ""}${w}`);
    return (bits.length ? bits.join(", ") + ". " : l?.verified ? "" : "Limits: unverified. ") + esc(l?.note || "");
  };
  const warn = (p) => p.commercial === "no" ? `<span class="pill bad" title="${esc(p.commercial_note)}">Not for commercial use</span>` : p.commercial === "restricted" ? `<span class="pill bad" title="${esc(p.commercial_note)}">Restricted: read the terms</span>` : `<span class="pill" title="${esc(p.commercial_note)}">Commercial use: check terms</span>`;
  const use = (p) => { const u = p.usage || {}, l = p.limits || {}; return `${n(u.requests || 0)}${l.verified && l.rpd ? " / " + n(l.rpd) : ""} requests today${u.limited ? `, ${u.limited} limit hits` : ""}`; };
  const rows = F.providers.filter((p) => p.routable).map((p) => `<div class="free-row" data-free="${esc(p.id)}">
    <div class="free-head"><b>${esc(p.name)}</b> <span class="pill ${p.tier === "free" ? "ok" : ""}">${p.tier === "trial" ? "Trial" : "Free tier"}</span> ${warn(p)} ${p.added ? `<span class="pill ok">Key saved</span>` : ""}</div>
    ${freeAbout(p.id)}
    <p class="set-hint">${lim(p.limits)} ${esc(p.commercial_note || "")} ${publicLink(p.tos_url, "Terms")} · ${publicLink(p.source, "Source")}</p>
    ${p.added ? `<p class="free-use">Usage: ${use(p)}</p><div class="free-act"><button class="btn sm" data-free-test>Test</button><button class="btn sm danger" data-free-remove>Remove key</button><span class="free-msg" aria-live="polite"></span></div>`
      : `<div class="free-act">${publicLink(p.signup_url, "1. Get a free key")}<input type="password" class="free-key" autocomplete="off" spellcheck="false" placeholder="2. Paste your key" aria-label="${esc(p.name)} key"><button class="btn sm" data-free-test>3. Test</button><button class="btn sm primary" data-free-add>Save</button><span class="free-msg" aria-live="polite"></span></div>`}
  </div>`).join("");
  const others = F.providers.filter((p) => !p.routable).map((p) => `<li><b>${esc(p.name)}</b> (${esc(p.tier)}): ${esc(p.wired_note || p.commercial_note || "")} ${publicLink(p.source, "Source")}</li>`).join("");
  const paid = (F.paid_candidates || []).map((p) => `<label class="chk paid-opt"><input type="checkbox" data-paid="${esc(p.id)}" ${F.paid_allowed.includes(p.id) ? "checked" : ""}><span>${esc(p.label)}</span></label>`).join("");
  const ev = (F.events || []).map((e) => `<li>${esc(new Date(e.at * 1000).toLocaleTimeString())}: ${esc(e.message)}</li>`).join("");
  box.innerHTML = `
    <div class="free-consent" role="radiogroup" aria-label="${esc(FREE_Q)}"><p><b>${esc(FREE_Q)}</b></p>
      <label class="chk"><input type="radio" name="foAuto" value="1" ${F.auto_failover ? "checked" : ""}><span>Yes: switch and carry on with the same task (default)</span></label>
      <label class="chk"><input type="radio" name="foAuto" value="0" ${F.auto_failover ? "" : "checked"}><span>No: stop and ask me first</span></label></div>
    <p class="set-hint">Order: AI on this computer first, then the free providers below, then your other providers. Bring your own keys: Mewlith never shares, pools or rotates keys. Keys are kept in ${F.keychain ? esc(F.keychain) : "this session only (no password store was found)"} and never logged. Limits checked ${esc(F.checked)} on each provider's own page.</p>
    ${rows}
    <details class="media-hint"><summary>Allowed to use paid</summary><p class="set-hint">A job that starts on a free or local provider never switches into a paid one unless you tick it here.</p>${paid ? `<div class="paid-grid">${paid}</div>` : "<p class='set-hint'>No paid providers known.</p>"}</details>
    <details class="media-hint"><summary>Checked but not used (not free, trial-only or retired)</summary><ul>${others}</ul></details>
    <details class="media-hint"><summary>Switch log (${(F.events || []).length})</summary>${ev ? `<ul>${ev}</ul>` : "<p class='set-hint'>No switches yet.</p>"}</details>
    <details class="media-hint" id="freeEndpoint"><summary>Use the router from other apps on this computer</summary><p class="set-hint">An OpenAI-compatible endpoint that only answers this computer and needs the token below.</p><div id="freeEp"><button class="btn sm" id="freeShowEp">Show address and token</button></div></details>`;
  box.querySelectorAll('input[name="foAuto"]').forEach((r) => r.addEventListener("change", async () => { if (await answerFailover(r.value === "1")) toast("Saved"); }));
  box.querySelectorAll("[data-paid]").forEach((c) => c.addEventListener("change", async () => {
    const ids = [...box.querySelectorAll("[data-paid]:checked")].map((x) => x.dataset.paid);
    try { await api("/api/free/settings", { paid_allowed: ids }); toast("Saved"); } catch (e) { toast(e.message, "bad"); }
  }));
  $("#freeShowEp")?.addEventListener("click", async () => {
    try {
      const t = await api("/api/free/token", {});
      $("#freeEp").innerHTML = `<p class="set-hint">Base URL</p><pre>${esc(t.base_url)}</pre><p class="set-hint">Token (keep it private)</p><pre>${esc(t.token)}</pre><p class="set-hint">Try it</p><pre>curl ${esc(t.base_url)}/chat/completions -H "Authorization: Bearer ${esc(t.token)}" -H "Content-Type: application/json" -d '{"model":"mewlith-free","messages":[{"role":"user","content":"Hello"}]}'</pre>`;
      if (typeof installCopyButtons === "function") installCopyButtons($("#freeEp"));
    } catch (e) { toast(e.message, "bad"); }
  });
  box.querySelectorAll(".free-row").forEach((row) => {
    const id = row.dataset.free, msg = $(".free-msg", row), key = () => $(".free-key", row)?.value.trim() || "";
    $("[data-free-test]", row)?.addEventListener("click", async () => {
      msg.textContent = "Testing…";
      try { const t = await api("/api/free/test", { provider: id, key: key() }); msg.textContent = t.message; msg.className = "free-msg " + (t.ok ? "ok" : "bad"); }
      catch (e) { msg.textContent = e.message; msg.className = "free-msg bad"; }
    });
    $("[data-free-add]", row)?.addEventListener("click", async () => {
      if (!key()) { msg.textContent = "Paste a key first"; return; }
      try { await api("/api/free/key", { provider: id, key: key() }); toast("Key saved in your password store"); drawFree(); }
      catch (e) {
        if (/session only/.test(e.message) && await confirmDialog("No password store was found. Use this key for this session only?", { ok: "Use for this session", danger: false })) {
          try { await api("/api/free/key", { provider: id, key: key(), session_only: true }); toast("Key kept until Mewlith closes"); drawFree(); } catch (e2) { toast(e2.message, "bad"); }
        } else { msg.textContent = e.message; msg.className = "free-msg bad"; }
      }
    });
    $("[data-free-remove]", row)?.addEventListener("click", async () => {
      try { await api("/api/free/key/remove", { provider: id }); toast("Key removed"); drawFree(); } catch (e) { toast(e.message, "bad"); }
    });
  });
}
async function drawMedia(tabKeys) {
  const box = $("#mediaBody"); if (!box) return;
  let M, A;
  try { [M, A] = await Promise.all([api("/api/media/catalog", {}), api("/api/ai/catalog", { keys: tabKeys })]); }
  catch (e) { box.removeAttribute("aria-busy"); box.className = ""; box.innerHTML = `<p class="bad">Video & media could not load: ${esc(e.message)}</p>`; return; }
  box.removeAttribute("aria-busy"); box.className = "";
  const D = M.detect || {}, H = M.hints || {};
  const NAMES = { ollama: "Ollama", lmstudio: "LM Studio / llama.cpp", comfyui: "ComfyUI", ffmpeg: "FFmpeg" };
  const chips = Object.keys(NAMES).map((k) => `<span class="pill ${D[k]?.running ? "ok" : ""}">${icon(D[k]?.running ? "check" : "x")} ${NAMES[k]}${D[k]?.running ? (D[k].models ? `: ${D[k].models} models` : ": found") : ": not found"}</span>`).join(" ");
  const hints = Object.keys(NAMES).filter((k) => !D[k]?.running && H[k]).map((k) => `<details class="media-hint"><summary>Set up ${NAMES[k]}</summary><p>${esc(H[k].what)} ${publicLink(H[k].get, "Get it")}</p><pre>${esc(H[k].cmd)}</pre></details>`).join("");
  const badge = (o) => !o ? "" : `<span class="pill ${o.verdict === "INCLUDE" || o.verdict === "OK" ? "ok" : o.verdict === "EXCLUDE" || o.verdict === "NO-COMMERCIAL" ? "bad" : ""}" title="${esc(o.licence_source || "")}">${esc(o.licence || "No licence needed")}</span>`;
  const detail = (st, id) => {
    const o = (st.options || []).find((x) => x.id === id);
    if (!o) return "";
    const where = o.run === "outside" ? "Made on their site, then imported" : "On this computer";
    return `${badge(o)} <span class="muted small">${esc(where)} · ${esc(o.key || "No key")}${o.endpoint ? ` · ${publicLink(o.endpoint, "site") || `<a href="${esc(o.endpoint)}" target="_blank" rel="noopener noreferrer">site</a>`}` : ""}${o.note ? ` · ${esc(o.note)}` : ""}</span>`;
  };
  const planProv = A.tasks?.video_script?.provider || "local";
  const planOpts = (A.providers || []).map((p) => `<option value="${esc(p.id)}" ${p.id === planProv ? "selected" : ""}>${esc(p.label)}${p.ready ? "" : " - not set up"}</option>`).join("");
  const row = (st) => {
    if (st.id === "plan") return `<div class="media-row" data-stage="plan"><div class="media-name"><b>${esc(st.label)}</b><span class="set-hint">${esc(st.hint)}</span><span class="media-src">${esc(st.source)}</span></div>
      <select class="input" data-media aria-label="${esc(st.label)}"><option value="auto" ${planProv === "auto" ? "selected" : ""}>Automatic (with failover)</option>${planOpts}</select>
      <div class="media-detail" data-detail><span class="pill ok">Apache-2.0</span> <span class="muted small">Built-in: ${esc(A.planner?.label || "Qwen3 4B")}, ${A.planner?.installed ? "downloaded" : "download it in AI models"} · keys for cloud AI go in the list below · model per job in <a href="#" data-goto-set="models">AI models</a></span></div>
      <button type="button" class="btn sm ghost" data-test>${icon("activity")} Test</button></div>`;
    if (st.id === "label") return "";
    const opts = (st.options || []).map((o) => `<option value="${esc(o.id)}" ${o.id === st.global ? "selected" : ""} ${o.choosable ? "" : "disabled"} title="${esc(o.why || "")}">${esc(o.name)}${o.choosable ? "" : " (not available)"}</option>`).join("");
    return `<div class="media-row" data-stage="${esc(st.id)}"><div class="media-name"><b>${esc(st.label)}</b><span class="set-hint">${esc(st.hint)}</span><span class="media-src">${esc(st.source)}</span></div>
      <select class="input" data-media aria-label="${esc(st.label)}" ${st.choosable ? "" : "disabled"}>${opts}</select>
      <div class="media-detail" data-detail>${detail(st, st.global)}</div>
      <button type="button" class="btn sm ghost" data-test>${icon("activity")} Test</button></div>`;
  };
  const L = M.label || {};
  box.innerHTML = `
    <div class="media-detect">${chips}</div>${hints}
    <div class="row"><button type="button" class="btn sm primary" id="mediaRec">${icon("star")} Use recommended free / local</button>
      <span class="muted small">Built-in planner, FLUX.1-schnell, Wan 2.2 or slow zoom, open voices and Whisper captions: all on this computer, Apache-2.0 or MIT.</span></div>
    <div class="media-rows">${(M.stages || []).map(row).join("")}
      <div class="media-row" data-stage="label"><div class="media-name"><b>AI-generated label</b><span class="set-hint">Optional, on by default. A project can override it in Make a video.</span><span class="media-src">scripts/ai_label.py</span></div>
        <label class="switch-row"><input type="checkbox" id="mediaLabelOn" ${L.mode !== "off" ? "checked" : ""}> <span>Label videos as AI-generated</span></label>
        <select class="input" id="mediaLabelMode" aria-label="How the AI label shows" ${L.mode === "off" ? "disabled" : ""}>${[["start", "On screen for the first seconds"], ["always", "On screen all the time"], ["none", "AI note in the file only"]].map(([v, t]) => `<option value="${v}" ${(L.mode === "off" ? "start" : L.mode) === v ? "selected" : ""}>${t}</option>`).join("")}</select>
        <span class="set-hint media-labelhint">${esc(L.hint || "")}</span></div>
      <div class="media-row" data-stage="langs"><div class="media-name"><b>Spoken languages</b><span class="set-hint">Make a video starts with these. Say "in Bangla and English" in your idea and they are picked for you; each video can change them.</span><span class="media-src">scripts/_langs.py, data/voices.json</span></div>
        <div id="mediaLangs" class="media-langs"><span class="muted small">Loading languages…</span></div></div>
    </div>
    <div class="row"><button type="button" class="btn sm primary" id="mediaSave">${icon("check")} Save video & media</button><span class="muted small">Each video can still choose its own in Make a video.</span></div>`;
  hydrateIcons(box);
  const stageOf = (id) => (M.stages || []).find((s) => s.id === id);
  $$(".media-row", box).forEach((r) => {
    const sel = r.querySelector("[data-media]"); const st = stageOf(r.dataset.stage);
    if (sel && st && st.id !== "plan") sel.onchange = () => { r.querySelector("[data-detail]").innerHTML = detail(st, sel.value); };
    const t = r.querySelector("[data-test]");
    if (t) t.onclick = async () => {
      t.disabled = true;
      try { const res = await api("/api/media/test", { stage: r.dataset.stage, option: sel.value, keys: tabKeys }); toast(res.message || (res.ok ? "Ready" : "Not ready"), res.ok ? "" : "bad"); }
      catch (err) { toast(err.message, "bad"); } finally { t.disabled = false; }
    };
  });
  let langPick = null;
  api("/api/director/storyboard/languages").then((j) => {
    const host = $("#mediaLangs", box); if (!host) return;
    langPick = createLangPicker({ languages: j.languages || [], selected: state.settings?.media_langs || [], id: "mediaLangPick", label: "Spoken languages for new videos" });
    host.replaceChildren(langPick.root, Object.assign(document.createElement("small"), { className: "muted", textContent: "Leave empty to use English (UK). Voices run on this computer; a language with no local voice says so instead of faking one." }));
  }).catch(() => { const host = $("#mediaLangs", box); if (host) host.textContent = "Languages could not load."; });
  $("#mediaLabelOn", box).onchange = (e) => { $("#mediaLabelMode", box).disabled = !e.target.checked; };
  const collect = () => {
    const eng = {};
    $$(".media-row", box).forEach((r) => { const sel = r.querySelector("[data-media]"); const st = stageOf(r.dataset.stage); if (sel && st && st.choosable && st.id !== "plan" && sel.value !== st.default) eng[st.id] = sel.value; });
    return eng;
  };
  const saveAll = async (eng, plan) => {
    const tasks = { ...(state.settings?.ai_tasks || {}) };
    const prev = tasks.video_script || {};
    tasks.video_script = { provider: plan, model: prev.provider === plan ? (prev.model || "") : "" };
    const label = $("#mediaLabelOn", box).checked ? $("#mediaLabelMode", box).value : "off";
    if (await saveSetting({ media_engines: Object.keys(eng).length ? eng : null, media_label: label, ai_tasks: tasks, ...(langPick ? { media_langs: langPick.get() } : {}) })) { toast("Video & media saved"); drawMedia(tabKeys); }
  };
  $("#mediaSave", box).onclick = () => saveAll(collect(), $('.media-row[data-stage="plan"] [data-media]', box).value);
  $("#mediaRec", box).onclick = () => { $("#mediaLabelOn", box).checked = true; saveAll(M.recommended || {}, "local"); };
  let focus = null; try { focus = sessionStorage.getItem("mewlith_settings_focus"); sessionStorage.removeItem("mewlith_settings_focus"); } catch { /* */ }
  if (focus === "media") $("#mediaGroup")?.scrollIntoView({ block: "start" });
}

PAGES.settings = async () => {
  const shellAt = performance.now();
  const s = state.settings || {
    approval_mode: "", default_mode: state.mode || "agent", effective_approval_mode: "ask",
    theme: localStorage.getItem("mewlith_theme") || "midnight",
    layout: localStorage.getItem("mewlith_layout") || "centred",
    accent: localStorage.getItem("mewlith_accent") || "#7C3AED",
    allowed_roots: [], provider_order: [], offline: false,
  };
  const st = { providers: state.providers || [] };
  // Server wins: the settings object above is GET /api/settings; the cache
  // only fills a gap the server did not answer.
  const theme = s.theme || localStorage.getItem("mewlith_theme") || "midnight";
  const layout = s.layout || localStorage.getItem("mewlith_layout") || "centred";
  const accent = s.accent || localStorage.getItem("mewlith_accent");
  const k = keys();
  const mod = isMac ? "⌘" : "Ctrl";
  page("Settings", "Saved on this computer. Keys you paste in AI providers last for this tab only.", `
    <div class="settings">
      <nav class="set-nav" aria-label="Settings sections">
        <button type="button" data-set="assistant" aria-current="page">Assistant</button>
        ${HOSTED ? "" : `<button type="button" data-set="models">AI models</button>`}
        ${HOSTED ? "" : `<button type="button" data-set="offline">Offline AI</button>`}
        <button type="button" data-set="look">Appearance</button>
        <button type="button" data-set="folders">Folders</button>
        <button type="button" data-set="providers">AI providers</button>
        <button type="button" data-set="more">More</button>
      </nav>
      <div class="set-main">
        <section class="set-panel" data-set-panel="assistant" tabindex="-1">
          <h3>Assistant</h3>
          <p class="set-lead">You write the request. Mewlith does the files, research and steps, and asks before anything risky.</p>
          <div class="set-now"><span>Approval</span> ${statusPill(s.effective_approval_mode)}<span>New chats</span> <b>${s.default_mode === "chat" ? "Chat" : "Assistant"}</b></div>
          <label class="field" data-help="approval" title="Ask stops before a risky step. Read-only looks but does not change files. Auto-approve skips the question. Passwords and system folders stay blocked."><span>Approval</span><select class="input" id="apprSel">
            ${[["", "Default (ask, unless MEWLITH_APPROVAL is set)"], ["ask", "Ask before risky steps"], ["readonly", "Read-only"], ["auto", "Auto-approve risky steps"]].map(([v, l]) => `<option value="${v}" ${(s.approval_mode || "") === v ? "selected" : ""}>${l}</option>`).join("")}</select>
            <span class="set-hint">Blocked commands never run. Network tools refuse private and local addresses.</span></label>
          <label class="field" data-help="new-chats" title="Assistant finishes the work. Chat only answers and does not change files or run tools."><span>New chats</span><select class="input" id="modeSel">
            <option value="agent" ${s.default_mode === "agent" ? "selected" : ""}>Assistant</option>
            <option value="chat" ${s.default_mode === "chat" ? "selected" : ""}>Chat</option></select>
            <span class="set-hint">Assistant finishes the work. Chat only answers, and does not change files or run tools.</span></label>
        </section>
        ${HOSTED ? "" : `<section class="set-panel" data-set-panel="offline" id="offlineCard" tabindex="-1" hidden>
          <h3>Offline AI</h3>
          <p class="set-lead" data-help="offline-ai" title="Download a model once. After that it answers with no internet and no extra program to install.">A model on this computer, using the engine built into ${esc(BRAND_SHORT)}. No API key, and no Ollama or Python install. With Offline only on, cloud models and web tools stay off. <a href="#/help">How it works</a></p>
          <div id="offlineBody" class="skel-block" aria-busy="true" aria-live="polite"><div class="skel"></div><div class="skel"></div><div class="skel short"></div></div>
        </section>`}
        <section class="set-panel" data-set-panel="look" tabindex="-1" hidden>
          <h3>Appearance</h3>
          <p class="set-lead">Theme, layout and accent for this computer.</p>
          <div class="field" data-help="theme" title="Midnight, Cloud, Electric Violet, or the same theme as your system."><span>Theme</span><div class="seg" role="radiogroup" aria-label="Theme" id="themeSeg">
            ${[["midnight", "moon", "Midnight"], ["cloud", "sun", "Cloud"], ["violet", "sparkle", "Electric Violet"], ["system", "monitor", "System"]].map(([v, i, l]) => `<button type="button" role="radio" data-v="${v}" aria-checked="${theme === v}">${icon(i)}<span class="lbl">${l}</span></button>`).join("")}</div></div>
          <div class="field" data-help="layout" title="Centred keeps the single-column home. Workbench adds a right rail with your tasks and approvals."><span>Layout</span><div class="seg" role="radiogroup" aria-label="Layout" id="layoutSeg">
            ${[["centred", "Centred"], ["workbench", "Workbench"]].map(([v, l]) => `<button type="button" role="radio" data-v="${v}" aria-checked="${layout === v}">${l}</button>`).join("")}</div></div>
          <div class="field" data-help="accent" title="Highlight colour for buttons and the open chat."><span>Accent</span><div class="swatches" id="swatches">${ACCENTS.map((c) => `<button type="button" class="swatch" style="background:${c}" data-c="${c}" aria-label="Accent ${c}" aria-pressed="${c === accent}"></button>`).join("")}
            <input type="color" id="accentPick" value="${esc(accent)}" aria-label="Custom accent colour"></div></div>
          <div class="set-block" id="introSettings" data-help="intro" title="A short welcome animation on first launch and after an update, then a tour of what changed.">
            <h4>Welcome animation</h4>
            <label class="switch-row"><span><b>Play intro on updates</b><span class="set-hint">A short animation after each update, then a few cards about what changed.</span></span>
              <input type="checkbox" id="introOnUpdates"></label>
            <label class="switch-row"><span><b>Intro sound</b><span class="set-hint">A short original tune. You can also mute it while the intro plays.</span></span>
              <input type="checkbox" id="introSound"></label>
            <div class="row"><button type="button" class="btn sm" id="introReplay">Replay intro</button><button type="button" class="btn sm" id="whatsNewOpen">Show what's new</button></div>
          </div>
          <div class="set-block" id="orbSettings" data-help="orb" title="The AutoMoto and Mew orb that moves while the assistant works, listens or reads aloud.">
            <h4>Assistant animation</h4>
            <label class="switch-row"><span><b>Animated assistant orb</b><span class="set-hint">AutoMoto's sphere and Mew's ring move while a reply is being worked on, and follow your voice when you use voice typing or read aloud.</span></span>
              <input type="checkbox" id="orbEnabled"></label>
          </div>
        </section>
        <section class="set-panel" data-set-panel="folders" tabindex="-1" hidden>
          <h3>Folders</h3>
          <p class="set-lead">The assistant works in its sandbox folder. Add a project folder it may also use. Anything outside the sandbox still asks first. Secrets stay blocked: <code>~/.ssh</code>, <code>.env</code> files, keychains, browser profiles and system folders.</p>
          <div id="rootList"></div>
          <form id="rootForm" class="row"><input class="input" name="p" placeholder="C:\\Users\\me\\code\\project" aria-label="Folder path"><button class="btn sm primary" type="submit">Add folder</button></form>
        </section>
        ${HOSTED ? "" : `<section class="set-panel" data-set-panel="models" id="modelsCard" tabindex="-1" hidden>
          <h3>AI models</h3>
          <p class="set-lead">Choose which AI does each job. On this computer comes first (built-in, Ollama, LM Studio), then free cloud tiers; if one does not answer, the next is tried.</p>
          <div id="modelsBody" class="skel-block" aria-busy="true" aria-live="polite"><div class="skel"></div><div class="skel"></div><div class="skel short"></div></div>
        </section>`}
        <section class="set-panel" data-set-panel="providers" tabindex="-1" hidden>
          <h3>AI providers</h3>
          <p class="set-lead">Auto tries this list from the top and moves on when a provider errors.${HOSTED ? "" : ` To pick the AI for each job, open <a href="#" data-goto-set="models">AI models</a>.`}</p>
          ${HOSTED ? "" : `<div class="set-block free-group" id="freeGroup"><h4>${icon("star")} Free AI (Mewlith router)</h4>
            <p class="set-hint">Your main cloud option: add your own free keys and Mewlith moves between them when one runs out.</p>
            <p class="set-hint">If a website doesn’t open, use the copy icon next to its link and paste the address into your browser.</p>
            <div id="freeBody" class="skel-block" aria-busy="true" aria-live="polite"><div class="skel"></div><div class="skel short"></div></div></div>`}
          ${HOSTED ? "" : `<div class="set-block media-group" id="mediaGroup"><h4>${icon("play")} Video & media</h4>
            <p class="set-hint">Everything Make a video uses, stage by stage: provider, model, where it runs, the key it needs, its licence and a Test button. Each video can override these in Make a video.</p>
            <div id="mediaBody" class="skel-block" aria-busy="true" aria-live="polite"><div class="skel"></div><div class="skel"></div><div class="skel short"></div></div></div>`}
          <div class="set-block">
            <div class="rec-card" id="recSetup"><h4>${icon("star")} Recommended setup</h4>
              <ol><li><b>Offline AI</b> first: free, private, works with no internet. <a href="#" data-goto-set="offline">Set it up</a></li><li><b>Free AI (Mewlith router)</b>: add your own free keys (Gemini, Groq, OpenRouter…) in the card above. Mewlith switches between them when one runs out.</li><li><b>Your other providers</b>. Paid ones are only used if you allow it.</li></ol>
              <div class="row"><button type="button" class="btn sm primary" id="orderRecommended">${icon("check")} Use recommended order</button><span class="muted small">Applies and saves the order below. Keys stay on this computer.</span></div></div>
            <div class="prov-head"><h4 data-help="provider-order" title="Auto tries this list from the top and moves on when a provider errors.">Your providers, in the order Auto tries them</h4><button type="button" class="btn sm primary" id="testAll">${icon("check")} Test all</button></div>
            <p class="set-hint">Drag the handle or use the arrows to change the order. Test sends one tiny request.</p>
            <div id="orderList" role="list" aria-label="Provider order"></div>
            <details class="prov-more" id="provMore"><summary>Add more providers</summary><p class="set-hint">These have no key yet. Free ones can be added in Free AI (Mewlith router) above; others take a key below.</p><div id="moreList"></div></details>
            <div class="row"><button type="button" class="btn primary sm" id="orderSave">Save order</button><button type="button" class="btn sm" id="orderReset">Reset to default order</button><span class="muted small" id="testAllOut" aria-live="polite"></span></div>
          </div>
          <div class="set-block">
            <h4 data-help="provider-keys" title="Used until you close this window. Not written to disk.">Keys for this tab</h4>
            <p class="set-lead">Kept in this tab only, sent with each request, and wiped when the tab closes. A key in <code>.env</code> works without this.</p>
            <form id="keyForm">${st.providers.filter((p) => !p.local).map((p) => `<label class="field key-field"><span class="key-label">${esc(p.label)} ${recPill(p)} ${p.free_tier ? '<span class="pill">Free tier</span>' : '<span class="pill">Paid</span>'} ${p.configured ? statusPill("on") : ""}</span>${provAbout(p.id)}<input class="input" type="password" name="${p.id}" autocomplete="off" placeholder="${p.configured ? "configured (leave blank)" : "paste key"}" value="${esc(k[p.id] || "")}"></label>${publicLink(p.signup_url, "Get " + p.label + " API key")}`).join("")}
            <div class="row"><button class="btn primary" type="submit">Use keys for this tab</button><button type="button" class="btn danger" id="forgetKeys">Forget keys</button></div></form>
          </div>
          ${HOSTED ? "" : `<div class="set-block" data-help="test-keys" title="One tiny request per model, so you can see which ones answer."><h4>Test keys</h4><p class="set-lead">One tiny request to every model ${BRAND_SHORT} may use. Models the key cannot see are skipped for an hour.</p>
            <div class="row"><button type="button" class="btn sm primary" id="doctorRun">Test keys</button></div><div id="doctorOut" aria-live="polite"></div></div>`}
        </section>
        <section class="set-panel" data-set-panel="more" tabindex="-1" hidden>
          <h3>More</h3>
          <div class="set-block">
            <h4 data-help="connectors" title="Optional sign-in to another service. Each action still asks first.">Connectors</h4>
            <p class="set-lead">Official servers where they exist. Remote ones sign in with OAuth in your browser on first use. Tokens stay in <code>.env</code> and are never shown here. Each connector tool asks before it runs.</p>
            <div id="connList" class="muted">Open this section to load connectors.</div>
            <div class="row"><button type="button" class="btn sm" id="connReload">Reconnect now</button></div>
          </div>
          <div class="set-block">
            <h4 data-help="advanced-tools" title="The assistant picks tools. This list is only for looking under the hood.">For developers</h4>
            <p class="set-lead">${BRAND_SHORT} picks the tools and skills for each request. Open these only to look under the hood.</p>
            <div class="row"><a class="btn sm" href="#/tools">Tools</a><a class="btn sm" href="#/skills">Skills</a></div>
          </div>
          <div class="set-block">
            <h4>About</h4>
            <p>${esc(BRAND)} v${esc(VERSION)}</p>
            <p class="muted">Made by Yasin Mohammed Miah, Student of BCU, BSc Computing Top-Up (Hons) · <a href="https://github.com/ymmiah" target="_blank" rel="noopener">GitHub</a> · <a href="https://linkedin.com/in/ymmiah" target="_blank" rel="noopener">LinkedIn</a> · <a href="https://ymmiah.com" target="_blank" rel="noopener">ymmiah.com</a></p>
            <dl class="kv"><dt><kbd>${mod}+K</kbd></dt><dd>Command palette</dd><dt><kbd>${mod}+N</kbd></dt><dd>New chat (in Chrome use <kbd>${mod}+Shift+O</kbd>)</dd><dt><kbd>${mod}+B</kbd></dt><dd>Toggle sidebar</dd><dt><kbd>Enter</kbd></dt><dd>Send · <kbd>Shift+Enter</kbd> new line</dd><dt><kbd>Esc</kbd></dt><dd>Stop a run / close dialogs</dd></dl>
          </div>
        </section>
      </div>
    </div>`);
  window.__mewlithSettingsShellMs = Math.round(performance.now() - shellAt);
  const showSettingsPanel = (id) => {
    const panels = $$("[data-set-panel]");
    if (!panels.some((p) => p.dataset.setPanel === id)) id = "assistant";
    try { sessionStorage.setItem("mewlith_settings_panel", id); } catch { /* this tab cannot store the section */ }
    $$(".set-nav [data-set]").forEach((b) => b.setAttribute("aria-current", b.dataset.set === id ? "page" : "false"));
    panels.forEach((p) => { p.hidden = p.dataset.setPanel !== id; });
  };
  let savedPanel = "assistant";
  try { savedPanel = sessionStorage.getItem("mewlith_settings_panel") || "assistant"; } catch { /* keep the Assistant section */ }
  showSettingsPanel(savedPanel);
  if (savedPanel === "models") drawModels(k);
  if (savedPanel === "providers" && !HOSTED) { drawFree(); drawMedia(k); }
  $(".set-main").addEventListener("click", (e) => {
    const a = e.target.closest("[data-goto-set]");
    if (!a) return;
    e.preventDefault();
    showSettingsPanel(a.dataset.gotoSet);
    if (a.dataset.gotoSet === "models") drawModels(keys());
    if (a.dataset.gotoSet === "providers" && !HOSTED) { drawFree(); drawMedia(keys()); }
  });
  $(".set-nav").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-set]");
    if (!b) return;
    showSettingsPanel(b.dataset.set);
    if (b.dataset.set === "offline") drawOffline();
    if (b.dataset.set === "models") drawModels(keys());
    if (b.dataset.set === "providers" && !HOSTED) { drawFree(); drawMedia(keys()); }
    if (b.dataset.set === "more") drawConns();
    document.querySelector(`[data-set-panel="${CSS.escape(b.dataset.set)}"]`)?.focus();
  });

  $("#themeSeg").onclick = async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $$("#themeSeg button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    applyTheme(b.dataset.v);
    if (await saveSetting({ theme: b.dataset.v })) cacheTheme(b.dataset.v);
  };
  $("#layoutSeg").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $$("#layoutSeg button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    applyLayout(b.dataset.v);
  };
  // Phase 4.1 (G13): arrow-key radio behaviour for the theme and layout segs,
  // matching the mode seg. Arrow keys move and apply the selection; Home/End
  // jump to the ends. Clicking the target reuses the click handlers above.
  const segArrowKeys = (seg) => {
    $(seg).addEventListener("keydown", (e) => {
      const buttons = $$(seg + " button");
      if (!buttons.length) return;
      const current = buttons.findIndex((b) => b.getAttribute("aria-checked") === "true");
      let next = -1;
      if (["ArrowRight", "ArrowDown"].includes(e.key)) next = (current + 1) % buttons.length;
      else if (["ArrowLeft", "ArrowUp"].includes(e.key)) next = (current - 1 + buttons.length) % buttons.length;
      else if (e.key === "Home") next = 0;
      else if (e.key === "End") next = buttons.length - 1;
      else return;
      e.preventDefault();
      buttons[next].focus();
      buttons[next].click();
    });
  };
  segArrowKeys("#themeSeg");
  segArrowKeys("#layoutSeg");
  // Welcome animation: the switches read the same preferences intro.js uses
  // (server settings on a local install, this browser's copy when hosted).
  introModule().then(({ introPrefs, saveIntroPref }) => {
    const p = introPrefs(state.settings, HOSTED);
    const onUpd = $("#introOnUpdates"), snd = $("#introSound");
    if (!onUpd || !snd) return;
    onUpd.checked = p.enabled; snd.checked = p.sound;
    onUpd.onchange = async () => { if (await saveIntroPref(introCtx(), { intro_on_updates: onUpd.checked })) toast(onUpd.checked ? "The intro will play after updates" : "The intro won't play after updates"); };
    snd.onchange = async () => { if (await saveIntroPref(introCtx(), { intro_sound: snd.checked })) toast(snd.checked ? "Intro sound on" : "Intro sound off"); };
  }).catch(() => { $("#introSettings")?.setAttribute("hidden", ""); });
  const orbBox = $("#orbEnabled");
  if (orbBox) {
    orbBox.checked = orbSetting(state.settings, HOSTED);
    orbBox.onchange = async () => {
      const on = orbBox.checked;
      rememberOrbSetting(on);
      if (!HOSTED && !(await saveSetting({ orb_enabled: on }))) { orbBox.checked = !on; rememberOrbSetting(!on); return; }
      configureOrb({});
      toast(on ? "Assistant orb on" : "Assistant orb off");
    };
  }
  $("#introReplay").onclick = () => replayIntro();
  $("#whatsNewOpen").onclick = () => openWhatsNew();
  const setAccent = (c) => { applyTheme(state.settings?.theme || document.documentElement.dataset.theme || "midnight", c); $$(".swatch").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.c === c))); $("#accentPick").value = c; };
  $("#swatches").onclick = async (e) => { const b = e.target.closest(".swatch"); if (b) { setAccent(b.dataset.c); if (await saveSetting({ accent: b.dataset.c })) cacheTheme(undefined, b.dataset.c); } };
  $("#accentPick").oninput = (e) => setAccent(e.target.value);
  $("#accentPick").onchange = async (e) => { if (await saveSetting({ accent: e.target.value })) cacheTheme(undefined, e.target.value); };
  $("#apprSel").onchange = async (e) => {
    const v = e.target.value;
    if (v === "auto" && !(await confirmDialog("Let the agent run risky tools (shell commands, file writes) without asking?", { ok: "Yes, auto-approve" }))) { e.target.value = state.settings.approval_mode || ""; return; }
    if (await saveSetting({ approval_mode: v || null })) { toast("Approval mode saved"); PAGES.settings(); }
  };
  $("#modeSel").onchange = (e) => saveSetting({ default_mode: e.target.value }).then((ok) => ok && toast("Saved"));
  const all = st.providers.map((p) => p.id);
  const pOf = (id) => st.providers.find((x) => x.id === id);
  const LOCALS = ["local", "ollama", "custom"];
  const ready = (p) => p.configured || p.id === "local";
  // Default order = the recommendation: AI on this computer, then free providers you added, then your others
  const tier = (p) => (LOCALS.includes(p.id) ? 0 : p.configured && p.free_tier ? 1 : p.configured ? 2 : 3);
  const PREF = ["gemini", "groq", "openrouter"];
  const prefIx = (x) => (PREF.includes(x) ? PREF.indexOf(x) : 9);
  const recommendedOrder = () => [...all].sort((x, y) => tier(pOf(x)) - tier(pOf(y)) || prefIx(x) - prefIx(y) || all.indexOf(x) - all.indexOf(y));
  let order = s.provider_order?.length ? [...s.provider_order] : recommendedOrder();
  order = [...order.filter((x) => all.includes(x)), ...all.filter((x) => !order.includes(x))];
  const TESTS_KEY = "mewlith_provider_tests";
  const tests = (() => { try { return JSON.parse(localStorage.getItem(TESTS_KEY) || "{}"); } catch { return {}; } })();
  const saveTests = () => { try { localStorage.setItem(TESTS_KEY, JSON.stringify(tests)); } catch { /* private mode */ } };
  const ago = (t) => { const m = Math.round((Date.now() - t) / 60000); return m < 1 ? "just now" : m < 60 ? m + " min ago" : m < 1440 ? Math.round(m / 60) + " h ago" : new Date(t).toLocaleDateString(); };
  const statusOf = (p) => {
    const t = tests[p.id];
    if (!ready(p)) return { k: "nokey", label: "No key" };
    if (p.id === "local" && !p.configured) return { k: "nokey", label: "No model yet" };
    if (t && !t.ok) return { k: "error", label: "Error" };
    return { k: "ready", label: t?.ok ? "Ready" : "Ready (not tested)" };
  };
  const rowHtml = (id, i, n) => {
    const p = pOf(id); const stt = statusOf(p); const t = tests[id];
    const last = t ? `<span class="prov-last ${t.ok ? "" : "bad"}" title="${esc(t.msg || "")}">${t.ok ? "Passed" : "Failed"} ${esc(ago(t.at))}${t.msg ? ": " + esc(String(t.msg).slice(0, 80)) : ""}</span>` : "";
    const act = p.id === "local" && !p.configured ? `<button class="btn sm" data-goto-set="offline">Set up</button>` : `<button class="btn sm" data-ptest="${esc(id)}" title="Send one tiny request to ${esc(p.label)}">Test</button>`;
    return `<div class="order-item prov-row" role="listitem" data-pid="${esc(id)}"><span class="drag-h" title="Drag to reorder" aria-hidden="true">⋮⋮</span><span class="n">${i + 1}</span>
      <span class="prov-dot ${stt.k}" role="img" aria-label="${esc(stt.label)}" title="${esc(stt.label)}"></span>
      <span class="nm"><span class="prov-title"><span class="prov-name">${esc(p.label)}</span>${recPill(p)}<span class="prov-state ${stt.k}">${esc(stt.label)}</span></span>${provAbout(p.id)}${last}</span>
      <span class="prov-act">${act}</span>
      <button class="icon-btn sm" data-u="${i}" aria-label="Move ${esc(p.label)} up" ${i === 0 ? "disabled" : ""}>${icon("up")}</button><button class="icon-btn sm" data-d="${i}" aria-label="Move ${esc(p.label)} down" ${i === n - 1 ? "disabled" : ""}>${icon("down")}</button></div>`;
  };
  const drawOrder = () => {
    const main = order.filter((id) => ready(pOf(id))), more = order.filter((id) => !ready(pOf(id)));
    $("#orderList").innerHTML = main.map((id, i) => rowHtml(id, i, main.length)).join("") || '<p class="muted small">No provider is ready yet. Set up Offline AI or add a free key above.</p>';
    $("#moreList").innerHTML = more.map((id) => { const p = pOf(id); return `<div class="order-item prov-row prov-more-row"><span class="prov-dot nokey" aria-hidden="true"></span><span class="nm"><span class="prov-title"><span class="prov-name">${esc(p.label)}</span>${recPill(p)}<span class="prov-state nokey">No key</span></span>${provAbout(p.id)}</span><span class="prov-act"><button class="btn sm" data-addkey="${esc(id)}">Add key</button></span></div>`; }).join("") || '<p class="muted small">Every provider has a key.</p>';
    $("#provMore summary").textContent = `Add more providers (${more.length})`;
    const move = (from, to) => { const ids = main.slice(); const [x] = ids.splice(from, 1); ids.splice(to, 0, x); order = [...ids, ...more]; drawOrder(); };
    $$("#orderList [data-u]").forEach((b) => b.onclick = () => move(+b.dataset.u, +b.dataset.u - 1));
    $$("#orderList [data-d]").forEach((b) => b.onclick = () => move(+b.dataset.d, +b.dataset.d + 1));
    $$("#orderList [data-ptest]").forEach((b) => b.onclick = () => testProvider(b.dataset.ptest, b));
    $$("#orderList [data-goto-set]").forEach((b) => b.onclick = (e) => { e.preventDefault(); $(`[data-set="${b.dataset.gotoSet}"]`)?.click(); });
    $$("#moreList [data-addkey]").forEach((b) => b.onclick = () => { const f = $(`#freeBody [data-free="${b.dataset.addkey}"] .free-key`) || $(`#keyForm input[name="${b.dataset.addkey}"]`); f?.scrollIntoView({ block: "center" }); f?.focus(); });
    // drag to reorder (pointer events: mouse, touch and pen, in every web view)
    $$("#orderList .drag-h").forEach((hnd) => hnd.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return; ev.preventDefault();
      const rowEl = hnd.closest(".prov-row"); const rows = $$("#orderList .prov-row"); const from = rows.indexOf(rowEl);
      let to = from; rowEl.classList.add("dragging"); hnd.setPointerCapture?.(ev.pointerId);
      const mv = (m) => {
        const below = rows.filter((r) => r !== rowEl && m.clientY > r.getBoundingClientRect().top + r.getBoundingClientRect().height / 2).length;
        to = Math.max(0, Math.min(rows.length - 1, below));
        rows.forEach((r, k) => { r.classList.toggle("drop-above", to < from && k === to); r.classList.toggle("drop-below", to > from && k === to); });
      };
      const up = () => { hnd.removeEventListener("pointermove", mv); hnd.removeEventListener("pointerup", up); hnd.removeEventListener("pointercancel", up); if (to !== from) move(from, to); else drawOrder(); };
      hnd.addEventListener("pointermove", mv); hnd.addEventListener("pointerup", up); hnd.addEventListener("pointercancel", up);
    }));
  };
  const testProvider = async (id, b) => {
    const label = b?.textContent; if (b) { b.disabled = true; b.textContent = "Testing…"; }
    let ok = false, msg = "";
    try {
      if (id === "local") {
        const loc = await api("/api/local"); const model = loc.gguf?.selected;
        if (!model) throw new Error("No offline model is chosen yet. Pick one in Settings > Offline AI.");
        const t = await api("/api/local/test", { model, engine: "gguf" });
        ok = !!t.ok; msg = ok ? `answered in ${t.seconds ?? "?"} s${t.tokens_per_s ? `, ${t.tokens_per_s} tokens/s` : ""}` : "the offline model did not answer";
      } else {
        const rep = await api("/api/doctor", { keys: keys(), only: id });
        const p = rep.providers?.[0];
        if (!p) throw new Error("No key for this provider yet.");
        ok = !!p.working?.length; msg = ok ? `works: ${p.working.slice(0, 2).join(", ")}` : `${p.key_ok === false ? "key rejected" : "no model answered"}. ${rep.hints?.[0] || ""}`;
      }
    } catch (err) { ok = false; msg = err.message; }
    tests[id] = { ok, msg, at: Date.now() }; saveTests();
    if (b) { b.disabled = false; b.textContent = label; }
    drawOrder();
    return ok;
  };
  drawOrder();
  $("#testAll").onclick = async (e) => {
    const btn = e.currentTarget; btn.disabled = true; const out = $("#testAllOut");
    const ids = order.filter((id) => ready(pOf(id)) && !(id === "local" && !pOf(id).configured));
    let pass = 0;
    for (const [k, id] of ids.entries()) { out.textContent = `Testing ${pOf(id).label} (${k + 1} of ${ids.length})…`; if (await testProvider(id)) pass += 1; }
    out.textContent = ids.length ? `Test all: ${pass} passed, ${ids.length - pass} failed` : "Nothing to test yet.";
    btn.disabled = false;
  };
  $("#orderSave").onclick = async () => { if (await saveSetting({ provider_order: order })) toast("Provider order saved"); };
  $("#orderRecommended").onclick = async () => {
    const next = recommendedOrder();
    if (await saveSetting({ provider_order: next })) { order = next; drawOrder(); toast("Recommended order applied and saved: Offline AI, then your free providers, then the others"); }
  };
  $("#orderReset").onclick = async () => { if (await saveSetting({ provider_order: [] })) { order = recommendedOrder(); drawOrder(); toast("Back to the default order (the recommended one)"); } };
  const STATE_LABEL = { ok: "answers", busy: "rate-limited (works)", missing: "404 not available", key: "key rejected", error: "error" };
  if ($("#doctorRun")) $("#doctorRun").onclick = async (e) => {
    const btn = e.currentTarget, out = $("#doctorOut"); btn.disabled = true; out.innerHTML = '<span class="muted">Testing… (one tiny request per model)</span>';
    try {
      const rep = await api("/api/doctor", { keys: keys() });
      if (!rep.configured) { out.innerHTML = '<span class="muted">No keys configured yet.</span>'; return; }
      out.innerHTML = rep.providers.map((p) => `<p style="margin:8px 0 4px"><b>${esc(p.label)}</b> ${p.key_ok === false ? statusPill("key rejected") : ""}</p>` +
        p.models.map((m) => `<div class="order-item"><span class="nm"><code>${esc(m.model)}</code> <span class="muted" style="font-size:12px">${esc(m.roles.join(", "))}</span></span><span class="${m.ok ? "" : "muted"}">${m.ok ? icon("check") : icon("x")} ${esc(STATE_LABEL[m.state] || m.state)}${m.status && !m.ok ? " (" + m.status + ")" : ""}</span></div>`).join("")).join("") +
        (rep.hints.length ? `<p style="margin:10px 0 4px"><b>Suggestions</b></p><ul style="margin:0;padding-left:18px">${rep.hints.map((h) => `<li><code style="white-space:normal">${esc(h)}</code></li>`).join("")}</ul>` : "");
    } catch (err) { out.innerHTML = `<span class="bad">${esc(err.message)}</span>`; }
    finally { btn.disabled = false; }
  };
  $("#keyForm").onsubmit = async (e) => {
    e.preventDefault();
    const obj = {}; for (const [n, v] of new FormData(e.target)) if (String(v).trim() && !GIT_KEY_IDS.includes(n)) obj[n] = String(v).trim();
    sessionStorage.setItem("mewlith_keys", JSON.stringify(obj));
    await refreshStatus(); toast(Object.keys(obj).length ? "Keys set for this tab only" : "No keys entered");
  };
  const roots = [...(s.allowed_roots || [])];
  const drawRoots = () => {
    $("#rootList").innerHTML = roots.length ? roots.map((r, i) => `<div class="order-item"><span class="nm"><code>${esc(r)}</code></span><button class="icon-btn sm" data-rm="${i}" aria-label="Remove ${esc(r)}">${icon("trash")}</button></div>`).join("") : '<div class="muted" style="font-size:13px">Only the sandbox folder.</div>';
    $$("#rootList [data-rm]").forEach((b) => b.onclick = async () => { const keep = roots.filter((_, i) => i !== +b.dataset.rm); if (await saveSetting({ allowed_roots: keep })) { roots.splice(0, roots.length, ...keep); drawRoots(); toast("Folder removed"); } });
  };
  drawRoots();
  $("#rootForm").onsubmit = async (e) => {
    e.preventDefault(); const v = String(new FormData(e.target).get("p") || "").trim(); if (!v) return;
    if (await saveSetting({ allowed_roots: [...roots, v] })) { const fresh = await api("/api/settings"); roots.splice(0, roots.length, ...(fresh.allowed_roots || [])); drawRoots(); e.target.reset(); toast("Folder added"); }
  };
  const drawOffline = async function() {
  const box = $("#offlineBody");
  if (!box) return;
  let d;
  try { d = await api("/api/local"); }
  catch (err) { if (box.isConnected) box.textContent = `Could not check local AI: ${err.message}`; return; }
  if (!box.isConnected) return;
  const g = d.gguf || { models: [], custom: [], runtime: {}, jobs: {}, why: "" };
  const runtime = g.runtime || {};
  const jobs = g.jobs || {};
  const modelSource = (m) => /^[\w.-]+\/[\w.-]+$/.test(m.repo || "") ? publicLink("https://huggingface.co/" + m.repo, "Model page") : "";
  const downloadLine = (job) => job.total_bytes ? `${job.percent || 0}% · ${(job.bytes / 1048576 || 0).toFixed(1)} of ${(job.total_bytes / 1048576).toFixed(1)} MB`
    : job.bytes ? `${(job.bytes / 1048576).toFixed(1)} MB received` : "Connecting to the download server…";
  const where = /^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname) ? "this computer" : "this server";
  const forHost = (t) => String(t || "").replace(/\bThis computer\b/g, where === "this server" ? "This server" : "This computer").replace(/\bthis computer\b/g, where).replace(/\bthis PC\b/g, where === "this server" ? "this server" : "this PC");
  const stateName = runtime.running ? "running" : runtime.installed ? "installed" : "missing";
  const stateLabel = runtime.running ? forHost("Running on this computer") : runtime.installed ? "Installed" : "Not installed";
  const families = [];
  for (const model of g.models || []) {
    if (!families.includes(model.family)) families.push(model.family);
  }
  const row = (m) => {
    const job = jobs[m.id];
    const pulling = job?.state === "downloading";
    const error = job?.state === "error" ? job.error : "";
    const active = g.selected === m.id;
    const recommended = g.best === m.id ? `<span class="pill best">${icon("star")} Best for ${where}</span>` : "";
    const inUse = active ? `<span class="pill in-use">${icon("check")} In use</span>` : "";
    const blocked = !m.can_run ? '<span class="pill bad">Won\'t fit</span>' : "";
    let action = "";
    if (!m.installed && !m.can_download) action = `<span class="muted small">${m.downloadable ? forHost("Too big for this computer") : "Not downloaded here"}</span>`;
    else if (m.installed) {
      // The model in use is marked on its row ("In use" badge + accent border). "Use" is a plain button on the
      // others: it used to be the bright primary button, which looked like the selected model (5.6.2-beta.1 report).
      action = `${active ? "" : `<button type="button" class="btn sm" data-gguf-use="${esc(m.id)}" ${!m.can_run ? "disabled" : ""}>Use</button>`}
        <button type="button" class="btn sm" data-gguf-test="${esc(m.id)}" ${m.can_run ? "" : "disabled"}>Test</button>
        <button type="button" class="btn sm" data-gguf-del="${esc(m.id)}">Delete</button>`;
    } else if (pulling) action = `<span class="muted" aria-live="polite">${esc(downloadLine(job))}</span>`;
    else action = `<button type="button" class="btn sm" data-gguf-pull="${esc(m.id)}" ${m.can_download ? "" : "disabled"}>Download and use (${m.download_gb || "?"} GB)</button>`;
    const needs = m.min_ram_gb ? `${m.download_gb || "?"} GB disk · about ${m.min_ram_gb} GB memory` : `${m.download_gb || "?"} GB disk`;
    const fit = m.fit_note ? `<div class="fit${g.best === m.id ? " best" : ""}">${esc(forHost(m.fit_note))}</div>` : "";
    return `<div class="model-row${active ? " in-use" : ""}" ${active ? 'aria-current="true"' : ""}><div><b>${esc(m.label)}</b> ${inUse} ${recommended} ${blocked}${fit}<div class="muted small">${esc(m.family)} · ${esc(needs)}${m.params ? ` · ${esc(m.params)}` : ""}</div><div class="muted small">${esc(forHost(m.reason || m.note || ""))}</div>${m.license ? `<div class="muted small">Licence: ${esc(m.license)}</div>` : ""}${error ? `<div class="bad small">${esc(error)}</div>` : ""}<div class="small">${modelSource(m)}</div></div><div class="model-actions">${action}</div></div>`;
  };
  const models = g.models || [];
  const fits = (m) => m.can_run && (m.can_download || m.installed);
  const recIds = [...models.filter((m) => m.id === g.best && fits(m)), ...models.filter((m) => m.id !== g.best && fits(m) && m.tools).sort((x, y) => (x.download_gb || 0) - (y.download_gb || 0))].slice(0, 3).map((m) => m.id);
  const recRow = (m) => {
    const job = jobs[m.id]; const pulling = job?.state === "downloading"; const active = g.selected === m.id;
    const act = active ? `<span class="pill in-use">${icon("check")} In use</span>` : m.installed ? `<button type="button" class="btn sm primary" data-gguf-use="${esc(m.id)}">Use</button>`
      : pulling ? `<span class="muted" aria-live="polite">${esc(downloadLine(job))}</span>` : `<button type="button" class="btn sm primary" data-gguf-pull="${esc(m.id)}">Download and use (${m.download_gb || "?"} GB)</button>`;
    return `<div class="model-row rec-model${active ? " in-use" : ""}"><div><b>${esc(m.label)}</b> ${m.id === g.best ? `<span class="pill best">${icon("star")} Best for ${where}</span>` : ""} <span class="pill ok">Estimated fit</span><div class="muted small">${esc(m.download_gb || "?")} GB download · fits in about ${esc(m.min_ram_gb || "?")} GB of memory</div><div class="small">${modelSource(m)}</div></div><div class="model-actions">${act}</div></div>`;
  };
  const recCard = recIds.length ? `<div class="rec-card offline-rec"><h4>${icon("star")} Recommended for ${where}</h4><p class="small" style="margin:0 0 6px">These models are estimated to fit. Download and use checks that the model can answer before switching. Initial setup needs internet.</p>${recIds.map((id) => recRow(models.find((m) => m.id === id))).join("")}</div>` : "";
  const rest = models.filter((m) => !recIds.includes(m.id));
  const SIZES = [["Small and fastest (under 3 GB)", (m) => (m.download_gb || 0) < 3], ["Medium (3 to 8 GB)", (m) => (m.download_gb || 0) >= 3 && (m.download_gb || 0) <= 8], ["Large and slower (over 8 GB)", (m) => (m.download_gb || 0) > 8]];
  const fitting = rest.filter((m) => m.can_run || m.installed), tooBig = rest.filter((m) => !(m.can_run || m.installed));
  const grouped = SIZES.map(([name, test]) => { const xs = fitting.filter(test).sort((a, b) => (a.download_gb || 0) - (b.download_gb || 0)); return xs.length ? `<h4 class="model-family">${name}</h4>` + xs.map(row).join("") : ""; }).join("")
    + (tooBig.length ? `<details class="too-big" id="tooBig"><summary>Show models too big for this PC (${tooBig.length})</summary>${tooBig.map(row).join("")}</details>` : "");
  const custom = (g.custom || []).map(row).join("");
  const o = d.ollama || { models: [], running: false, installed: false };
  box.classList.remove("muted");
  box.innerHTML = `
    <div class="ai-status" data-state="${stateName}">
      <span class="ai-dot" aria-hidden="true"></span>
      <div><b>${esc(runtime.engine_name || "Built-in engine")}: ${stateLabel}</b><div class="muted small">${esc(forHost(g.why || ""))}${g.free_gb != null ? ` About ${esc(String(g.free_gb))} GB free.` : ""}</div>${g.tune ? `<div class="muted small">Tuned for ${where}: ${esc(String(g.tune.threads))} threads, context ${esc(String(g.tune.context))}, batch ${esc(String(g.tune.batch))}, memory mapping on${g.tune.flash_attn ? ", flash attention" : ""}, KV cache ${esc(g.tune.kv_type)}, ${esc(runtime.backend || (g.tune.gpu_layers ? "GPU offload after the GPU engine downloads" : "CPU only"))}.</div>` : ""}${runtime.load?.state === "loading" ? `<div class="small">Starting ${esc(runtime.engine_name || "the engine")}: ${esc(runtime.load.attempt || "loading the model")} · ${esc(String(runtime.load.percent || 0))}%</div><div class="load-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${esc(String(runtime.load.percent || 0))}"><span style="width:${Number(runtime.load.percent) || 0}%"></span></div>` : ""}${runtime.load?.note ? `<div class="small warn-text">${esc(runtime.load.note)}</div>` : ""}</div>
      <div class="ai-status-act"><button type="button" class="btn sm" id="offlineCheck">Refresh</button></div>
    </div>
    ${runtime.message ? `<p class="small">${esc(runtime.message)}</p>` : ""}
    <div class="rec-card proc-card"><h4>${icon("cpu")} Processor</h4>
      <p class="small muted" style="margin:0 0 8px">Automatic picks the fastest engine build for this computer's graphics card (NVIDIA, AMD, Intel, Apple or Qualcomm) and falls back to the CPU if a build will not start.${runtime.plan?.length ? ` Order here: ${esc(runtime.plan.join(" → "))}.` : ""}${runtime.last_good ? ` Worked last time: ${esc(runtime.last_good)}.` : ""}</p>
      <div class="seg" role="radiogroup" aria-label="Processor">${["auto", "gpu", "cpu"].map((p) => `<label class="seg-opt"><input type="radio" name="offProc" value="${p}" ${(runtime.processor || "auto") === p ? "checked" : ""}><span>${{ auto: "Automatic", gpu: "GPU", cpu: "CPU" }[p]}</span></label>`).join("")}</div>
      <details class="adv-backend"><summary>Advanced: engine build</summary>
        <label class="small">Build <select id="offBackend" class="input">${Object.entries(runtime.backends || { auto: "Automatic" }).map(([k, v]) => `<option value="${esc(k)}" ${(runtime.backend_choice || "auto") === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
        <p class="muted small">SYCL and OpenVINO (Intel) and ROCm (AMD) are optional. A build that is not published for this computer is skipped.</p>
      </details></div>
    ${g.legacy_duplicates?.files?.length ? `<div class="rec-card"><h4>${icon("disk")} Free about ${esc(String(g.legacy_duplicates.gb))} GB</h4><p class="small" style="margin:0 0 8px">The old AutoMoto folder still has a second copy of ${esc(g.legacy_duplicates.files.join(", "))}. Mewlith uses the copy in its own folder. Each old copy is checked byte for byte (SHA-256) against Mewlith's copy before it is deleted; anything that differs is kept.</p><div class="row"><button type="button" class="btn sm" id="ggufLegacy">${icon("trash")} Delete the old copies</button></div></div>` : ""}
    <p class="muted small">Offline AI Doctor only checks files already on this computer. Downloading or installing the engine needs internet once; local replies do not need an API key.</p>
    <p class="small">${publicLink("https://huggingface.co/models?library=gguf", "Browse GGUF models")} · Already have a .gguf file? Import it below. A model from outside the recommended list may not work with this engine.</p>
    ${recCard}
    <div class="rec-card">
      <h4>Offline AI Doctor</h4>
      <div class="row">
        <button type="button" class="btn sm primary" id="offlineDoctor">Run offline check</button>
        <button type="button" class="btn sm" id="offlineInstall" hidden>Install offline engine</button>
      </div>
      <p class="muted small" id="offlineTestOut" role="status">Checks the selected model and asks it for a short reply. No downloads, cloud calls or message retries.</p>
    </div>
    ${grouped || '<p class="muted small">No models to show.</p>'}
    ${custom ? `<h4 class="model-family">Imported</h4>${custom}` : ""}
    <form id="ggufImport" class="row"><input class="input" name="path" aria-label="Path to a GGUF file on this computer" placeholder="Path to a .gguf file already on this computer"><button class="btn sm" type="submit">Import</button></form>
    <label class="btn sm file-pick">Upload a GGUF<input id="ggufFile" type="file" accept=".gguf,application/octet-stream" hidden></label>
    <label class="switch-row" data-help="offline-only" title="Cloud models and web search stay off."><span><b>Offline only</b><span class="set-hint">Cloud models and web tools stay off. Chat keeps working with the model on this PC.</span></span>
      <input type="checkbox" id="offlineSw" ${d.offline ? "checked" : ""} ${d.offline_from_env ? "disabled" : ""}></label>
    <div class="row"><button type="button" class="btn sm" id="localCloud" ${d.offline_from_env ? "disabled" : ""}>Use cloud providers</button></div>
    ${d.offline_from_env ? '<p class="muted small">MEWLITH_OFFLINE in .env controls offline mode. Change that setting to use cloud models again.</p>' : ""}
    <details class="adv-ollama"><summary>Already using Ollama? Optional.</summary>
      <p class="muted small">${o.running ? "Ollama is running." : o.installed ? "Ollama is installed but not running." : "Ollama is not installed, and it does not need to be."} ${esc(d.model && d.ollama_enabled ? "In use: " + d.model : "")}</p>
      <div class="row">${o.installed && !o.running ? '<button type="button" class="btn sm" id="localStart">Start Ollama</button>' : ""}${d.ollama_enabled ? '<button type="button" class="btn sm" id="offlineOff">Stop using the Ollama model</button>' : ""}</div>
    </details>`;
  $("#ggufLegacy")?.addEventListener("click", async () => {
    if (!(await confirmDialog(`Delete the old AutoMoto copies (${g.legacy_duplicates.gb} GB)? Your models in the Mewlith folder stay.`, { ok: "Delete old copies" }))) return;
    try { const r = await api("/api/local/gguf/cleanup-legacy", { confirm: true }); toast(`Freed ${r.freed_gb} GB`); drawOffline(); }
    catch (err) { toast(err.message, "bad"); }
  });
  const check = $("#offlineDoctor");
  const install = $("#offlineInstall");
  const result = $("#offlineTestOut");
  async function runDoctor() {
    check.disabled = true; install.hidden = true;
    result.textContent = "Checking… a cold model can take a while to load."; result.className = "muted small";
    try {
      const d = await api("/api/local/doctor", {});
      result.textContent = d.ok
        ? `${d.message} Load: ${d.load_seconds ?? "?"} s. Reply: ${d.reply_seconds ?? "?"} s${d.backend ? ` (${d.backend})` : ""}.`
        : `${d.message} ${d.next_step} [${d.code}]`;
      result.className = d.ok ? "small ok" : "small bad";
      install.hidden = !(d.code === "engine_missing" && g.selected);
    } catch (err) { result.textContent = err.message; result.className = "small bad"; }
    finally { check.disabled = false; }
  }
  check.onclick = runDoctor;
  install.onclick = async () => {
    if (!(await confirmDialog("Download the offline engine for your computer and test the selected model? This needs an internet connection and does not send your chat anywhere.", { ok: "Download and test" }))) return;
    install.disabled = true; check.disabled = true;
    result.textContent = "Installing and testing the local engine…";
    try {
      await api("/api/local/test", { model: g.selected, engine: "gguf" });
      await runDoctor();
    } catch (err) { result.textContent = err.message; result.className = "small bad"; }
    finally { install.disabled = false; check.disabled = false; }
  };
  $$('input[name="offProc"]', box).forEach((r) => r.onchange = async () => { if (await saveSetting({ offline_processor: r.value })) { toast("Processor saved. It applies the next time the model loads."); drawOffline(); } });
  const ob = $("#offBackend"); if (ob) ob.onchange = async () => { if (await saveSetting({ offline_backend: ob.value })) { toast("Engine build saved. It applies the next time the model loads."); drawOffline(); } };
  $("#offlineCheck").onclick = async () => { try { await api("/api/local?fresh=1"); } catch { /* drawOffline shows the error */ } drawOffline(); };
  const setGguF = async (id) => {
    try {
      await api("/api/local/gguf/use", { id });
      toast(`Using ${id}`);
      await refreshStatus();
      await drawOffline();
      return true;
    } catch (err) { toast(err.message, "bad"); return false; }
  };
  $$("[data-gguf-use]", box).forEach((b) => b.onclick = () => setGguF(b.dataset.ggufUse));
  $$("[data-gguf-test]", box).forEach((b) => b.onclick = async () => {
    b.disabled = true; const label = b.textContent; b.textContent = "Testing…";
    try {
      const test = await api("/api/local/test", { model: b.dataset.ggufTest, engine: "gguf" });
      toast(test.ok ? `${test.model} answered in ${test.seconds ?? "?"} s${test.backend ? ` (${test.backend})` : ""}` : "The model did not answer", test.ok ? "" : "bad");
      if (test.note) toast(test.note, "warn", { copy: true });
    } catch (err) { toast(err.message, "bad"); }
    finally { b.disabled = false; b.textContent = label; }
  });
  $$("[data-gguf-del]", box).forEach((b) => b.onclick = async () => {
    if (!(await confirmDialog("Delete this model from this computer?", { ok: "Delete" }))) return;
    try { await api("/api/local/gguf/delete", { id: b.dataset.ggufDel }); toast("Model deleted"); await drawOffline(); }
    catch (err) { toast(err.message, "bad"); }
  });
  const beginPull = async (id) => {
    if (offlineSetupBusy) return;
    offlineSetupBusy = true;
    const pullBtn = $(`[data-gguf-pull="${id}"]`, box);
    if (pullBtn) pullBtn.disabled = true;
    const label = (g.models || []).find((m) => m.id === id)?.label || id;
    let testing = false;
    let cancelled = false;
    const onDlAction = (action) => {
      if (action === "pause") {
        api("/api/local/gguf/pull/pause", { id }).catch(() => {});
        return true;
      }
      if (action === "resume") {
        api("/api/local/gguf/pull/resume", { id }).catch(() => {});
        return true;
      }
      if (action === "cancel") {
        cancelled = true;
        api("/api/local/gguf/pull/cancel", { id }).catch(() => {});
        return true;
      }
      return false;
    };
    try {
      engineProgress({ state: "waiting", title: "Downloading " + label, line: "Connecting to the download server…",
        buttons: ["minimise", "cancel"], onAction: onDlAction });
      let job = await api("/api/local/gguf/pull", { id });
      const deadline = Date.now() + 3_600_000;
      let runtimeInstalled = Boolean(g.runtime?.installed);
      while (job?.state !== "done") {
        if (cancelled || job?.state === "cancelled") {
          engineProgress({ state: "latest", title: "Download cancelled", line: label + " download was cancelled.",
            buttons: ["close"] }, 3000);
          return;
        }
        if (job?.state === "error") throw new Error(job.error || "Download failed.");
        if (Date.now() >= deadline) throw new Error("Still waiting for the download. Retry to check its progress.");
        if (job?.state === "paused") {
          engineProgress({ state: "paused", title: label + " (paused)", percent: job.percent,
            received: job.bytes, total: job.total_bytes, detail: job.message || "Paused.",
            buttons: ["resume", "minimise", "cancel"], onAction: onDlAction });
        } else if (job?.total_bytes) {
          engineProgress({ state: "downloading", title: "Downloading " + label, percent: job.percent,
            received: job.bytes, total: job.total_bytes, speedBps: job.speed_bps, etaSec: job.eta_s,
            detail: job.message || "", buttons: ["minimise", "pause", "cancel"], onAction: onDlAction });
        } else {
          engineProgress({ state: "waiting", title: "Downloading " + label, line: downloadLine(job || {}),
            buttons: ["minimise", "cancel"], onAction: onDlAction });
        }
        await sleep(1000);
        const next = await api("/api/local/gguf/jobs");
        runtimeInstalled = Boolean(next.runtime?.installed);
        job = next.jobs?.[id];
        if (!job && (next.installed || []).includes(id)) job = { state: "done" };
        if (!job) throw new Error("Lost download status. Refresh Offline AI and retry.");
      }
      if (!runtimeInstalled) {
        engineProgress({ state: "waiting", title: "Preparing offline engine",
          line: "Downloading the built-in llama.cpp engine for this computer (one-time setup)…",
          buttons: ["minimise"] });
        await api("/api/local/gguf/runtime/ensure", {});
      }
      testing = true;
      engineProgress({ state: "waiting", title: "Testing " + label,
        line: "Loading the model and checking for a fast local reply…", buttons: ["minimise"] });
      const check = await api("/api/local/test", { model: id, engine: "gguf" });
      if (!check.ok) throw new Error(check.note || "This model did not return a reply.");
      if (!box.isConnected || box.closest("[hidden]")) {
        engineProgress({ state: "latest", title: label + " passed its test", line: "Open Offline AI to choose Use." }, 5000);
        return;
      }
      if (!(await setGguF(id))) throw new Error("Model answered, but could not be selected. Use it from Offline AI.");
      engineProgress({ state: "latest", title: label + " is ready",
        line: `It answered locally${check.seconds != null ? " in " + check.seconds + " s" : ""} and is now selected.` }, 5000);
    } catch (err) {
      if (!cancelled) {
        engineProgress({ state: "error", title: testing ? "Model is not ready" : "Download could not finish",
          error: err.message, detail: testing ? "The model is downloaded. Retry or try a smaller model." : "Progress is saved — press Retry to resume from where it stopped.",
          onRetry: () => beginPull(id) });
      }
    } finally {
      offlineSetupBusy = false;
      if (box.isConnected) await drawOffline();
    }
  };
  $$("[data-gguf-pull]", box).forEach((b) => b.onclick = () => beginPull(b.dataset.ggufPull));
  $("#ggufImport").onsubmit = async (e) => {
    e.preventDefault();
    const path = new FormData(e.currentTarget).get("path")?.trim();
    if (!path) return;
    try {
      const saved = await api("/api/local/gguf/import", { path });
      toast(`Imported ${saved.label || saved.id}`);
      await setGguF(saved.id);
    } catch (err) { toast(err.message, "bad"); }
  };
  $("#ggufFile").onchange = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    try {
      const headers = { ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}), ...(CSRF ? { "X-CSRF-Token": CSRF } : {}) };
      const response = await fetch("/api/local/gguf/upload", { method: "POST", body, credentials: "same-origin", headers });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Upload failed");
      toast(`Imported ${data.label || file.name}`);
      await setGguF(data.id);
    } catch (err) { toast(err.message, "bad"); }
  };
  if ($("#localStart")) $("#localStart").onclick = async (e) => {
    const button = e.currentTarget;
    button.disabled = true; button.textContent = "Starting…";
    try {
      const r = await api("/api/local/start", {});
      toast(r.started ? "Ollama is running" : (r.message || "Ollama did not start"), r.started ? "" : "bad");
    } catch (err) { toast(err.message, "bad"); }
    await drawOffline();
  };
  $("#offlineSw").onchange = async (e) => {
    const checked = e.target.checked;
    if (await saveSetting({ offline: checked })) {
      localStorage.setItem("mewlith_prefer", "auto");
      await refreshStatus(); await drawOffline();
      toast(checked ? "Offline only: cloud AI and web tools disabled" : "Cloud AI enabled");
    } else e.target.checked = !checked;
  };
  $("#localCloud").onclick = async () => {
    if (await saveSetting({ offline: false })) {
      localStorage.setItem("mewlith_prefer", "auto");
      await refreshStatus(); await drawOffline();
      toast("Cloud providers are available again.");
    }
  };
  if ($("#offlineOff")) $("#offlineOff").onclick = async () => {
    if (await saveSetting({ offline: false, local_model: null })) {
      localStorage.setItem("mewlith_prefer", "auto");
      await refreshStatus(); await drawOffline();
      toast("Ollama model turned off. A built-in model stays selected if you chose one.");
    }
  };
};

  if (savedPanel === "offline") drawOffline();
  const drawConns = async () => {
    try {
      const d = await api("/api/connectors");
      $("#connList").classList.remove("muted");
      $("#connList").innerHTML = d.connectors.map((c) => `<div class="order-item"><span class="nm"><b>${esc(c.name)}</b> <span class="pill">${esc(c.vendor)}</span> <span class="pill">${esc(c.transport)}</span> <span class="pill st-${esc(c.status)}">${esc(STATUS_LABEL[c.status] || c.status)}</span> ${c.enabled ? statusPill("on") : ""}<br><span class="muted" style="font-size:12.5px">${esc(c.note)}${c.missing_env.length ? ` Needs <code>${esc(c.missing_env.join(", "))}</code> in .env.` : ""} <a href="${esc(c.docs)}" target="_blank" rel="noopener">docs</a></span></span>
        <button class="btn sm ${c.enabled ? "" : "primary"}" data-cid="${esc(c.id)}" data-act="${c.enabled ? "disable" : "enable"}">${c.enabled ? "Disable" : "Enable"}</button></div>`).join("") + (d.errors?.length ? `<pre class="muted">${esc(d.errors.join("\n"))}</pre>` : "");
      $$("#connList [data-cid]").forEach((b) => b.onclick = async () => {
        try { await api(`/api/connectors/${encodeURIComponent(b.dataset.cid)}/${b.dataset.act}`, {}); toast(b.dataset.act === "enable" ? "Enabled - press Reconnect now" : "Disabled"); drawConns(); } catch (err) { toast(err.message, "bad"); }
      });
    } catch (err) { $("#connList").textContent = err.message; }
  };
  if (savedPanel === "more") drawConns();
  $("#connReload").onclick = async () => {
    $("#connReload").disabled = true;
    try { const r = await api("/api/connectors-reload", {}); toast(`${r.connected_tools} connector tool(s) ready${r.errors.length ? `, ${r.errors.length} error(s)` : ""}`, r.errors.length ? "bad" : ""); drawConns(); }
    catch (err) { toast(err.message, "bad"); } finally { $("#connReload").disabled = false; }
  };
  $("#forgetKeys").onclick = async () => { sessionStorage.removeItem("mewlith_keys"); $$("#keyForm input").forEach((i) => i.value = ""); await refreshStatus(); toast("Keys forgotten"); };
  void (async () => {
    try {
      const fresh = await api("/api/settings");
      if ($(".settings")?.isConnected) state.settings = fresh;
    } catch { /* the shell already used the last saved settings */ }
  })();
};

// ---------------------------------------------------------------- command palette
const GUIDE_URL = "https://ymmiah.github.io/AutoMotoAI/GUI-GUIDE.html";
const COMMANDS = [
  { t: "New chat", i: "plus", k: "mod+N", run: () => newChat() },
  { t: "Switch to Agent mode", i: "bolt", run: () => setMode("agent") },
  { t: "Switch to Chat mode", i: "chat", run: () => setMode("chat") },
  { t: "Tasks", i: "activity", run: () => (location.hash = "#/tasks") },
  { t: "Memory", i: "brain", run: () => (location.hash = "#/memory") },
  { t: "Document Assistant", i: "file", run: () => (location.hash = "#/documents") },
  { t: "Research Studio", i: "search", run: () => (location.hash = "#/research") },
  { t: "Invoices & Spreadsheets", i: "sheet", run: () => (location.hash = "#/spreadsheets") },
  { t: "Make a video (Director)", i: "play", run: () => (location.hash = "#/storyboard/new") },
  { t: "Video editor: your videos", i: "play", run: () => (location.hash = "#/storyboard") },
  { t: "Routines", i: "clock", run: () => (location.hash = "#/routines") },
  { t: "Skills", i: "book", run: () => (location.hash = "#/skills") },
  { t: "Tools", i: "wrench", run: () => (location.hash = "#/tools") },
  { t: "Mewlith Doctor", i: "shield", run: () => (location.hash = "#/doctor") },
  { t: "Settings", i: "settings", run: () => (location.hash = "#/settings") },
  { t: "Theme: midnight", i: "moon", run: async () => { applyTheme("midnight"); if (await saveSetting({ theme: "midnight" })) cacheTheme("midnight"); } },
  { t: "Theme: cloud", i: "sun", run: async () => { applyTheme("cloud"); if (await saveSetting({ theme: "cloud" })) cacheTheme("cloud"); } },
  { t: "Theme: violet", i: "sparkle", run: async () => { applyTheme("violet"); if (await saveSetting({ theme: "violet" })) cacheTheme("violet"); } },
  { t: "Theme: system", i: "monitor", run: async () => { applyTheme("system"); if (await saveSetting({ theme: "system" })) cacheTheme("system"); } },
  { t: "Layout: centred", i: "chat", run: () => applyLayout("centred") },
  { t: "Layout: workbench", i: "panel", run: () => applyLayout("workbench") },
  { t: "Toggle sidebar", i: "menu", k: "mod+B", run: () => toggleSidebar() },
  { t: "Toggle info panel", i: "panel", run: () => $("#toggleInfo").click() },
  { t: "Help / Guide", i: "info", run: () => (location.hash = "#/help") },
  { t: "What's new", i: "sparkle", run: () => openWhatsNew() },
  { t: "Replay intro", i: "sparkle", run: () => replayIntro() },
  { t: "Forget BYOK keys in this tab", i: "key", run: () => { sessionStorage.removeItem("mewlith_keys"); refreshStatus(); toast("Keys forgotten"); } },
];
let palItems = [], palSel = 0;
let paletteFocus = null;
function openPalette() {
  paletteFocus = document.activeElement;
  const p = $("#palette"); p.hidden = false;
  const inp = $("#paletteInput"); inp.value = ""; drawPalette(); inp.focus();
}
function closePalette() { $("#palette").hidden = true; paletteFocus?.focus?.(); }
$("#commandLaunch").onclick = openPalette;
let themeCycleGen = 0;
$("#quickTheme").onclick = async () => {
  // Cycles the stored theme, so it reaches "system" too (midnight -> cloud ->
  // violet -> system -> midnight); the resolved name is what dataset.theme shows.
  // Advance state.settings.theme immediately, before the server save: two quick
  // clicks must move two steps (otherwise both handlers read the same stored
  // value and only the first step sticks). The localStorage cache is still
  // written only after the server accepts the value. A stale save must not
  // overwrite a newer click's settings.
  const stored = state.settings?.theme || localStorage.getItem("mewlith_theme") || "midnight";
  const order = ["midnight", "cloud", "violet", "system"];
  const theme = order[(Math.max(0, order.indexOf(stored)) + 1) % order.length];
  const previous = stored;
  applyTheme(theme);
  state.settings = { ...(state.settings || {}), theme };
  const gen = ++themeCycleGen;
  try {
    const saved = await api("/api/settings", { theme }, "PUT");
    if (gen !== themeCycleGen) return;
    state.settings = saved;
    cacheTheme(theme);
  } catch (e) {
    toast(e.message, "bad");
    if (gen !== themeCycleGen) return;
    state.settings = { ...(state.settings || {}), theme: previous };
    applyTheme(previous);
  }
};
function drawPalette() {
  const q = $("#paletteInput").value.trim().toLowerCase();
  const cmds = COMMANDS.filter((c) => !q || c.t.toLowerCase().includes(q));
  const chats = state.convs.filter((c) => !q || c.title.toLowerCase().includes(q)).slice(0, 8);
  palItems = [...cmds.map((c) => ({ ...c, sec: "Commands" })), ...chats.map((c) => ({ t: c.title, i: c.mode === "chat" ? "chat" : "bolt", sec: "Chats", run: () => (location.hash = `#/c/${c.id}`) }))];
  palSel = Math.min(palSel, Math.max(0, palItems.length - 1));
  let sec = "", html = "";
  palItems.forEach((it, i) => {
    if (it.sec !== sec) { html += `<div class="pal-sec">${it.sec}</div>`; sec = it.sec; }
    html += `<div class="pal-item" role="option" id="pal-${i}" data-i="${i}" aria-selected="${i === palSel}">${icon(it.i)}<span class="t">${esc(it.t)}</span>${it.k ? `<kbd>${it.k.replace("mod", isMac ? "⌘" : "Ctrl")}</kbd>` : ""}</div>`;
  });
  $("#paletteList").innerHTML = html || '<div class="pal-sec">No matches</div>';
  $("#paletteInput").setAttribute("aria-activedescendant", palItems.length ? `pal-${palSel}` : "");
  $(`#pal-${palSel}`)?.scrollIntoView({ block: "nearest" });
}
$("#paletteInput").addEventListener("input", () => { palSel = 0; drawPalette(); });
$("#paletteInput").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); palSel = Math.min(palSel + 1, palItems.length - 1); drawPalette(); }
  else if (e.key === "ArrowUp") { e.preventDefault(); palSel = Math.max(palSel - 1, 0); drawPalette(); }
  else if (e.key === "Enter") { e.preventDefault(); const it = palItems[palSel]; closePalette(); it?.run(); }
  else if (e.key === "Escape") { e.preventDefault(); closePalette(); }
});
$("#paletteList").addEventListener("click", (e) => { const it = palItems[e.target.closest(".pal-item")?.dataset.i]; if (it) { closePalette(); it.run(); } });
$("#palette").addEventListener("click", (e) => { if (e.target.id === "palette") closePalette(); });

// ---------------------------------------------------------------- keyboard
document.addEventListener("keydown", (e) => {
  const mod = isMac ? e.metaKey : e.ctrlKey;
  const k = e.key.toLowerCase();
  // Keep keyboard focus inside overlays and prevent background commands/approvals.
  const overlay = !$("#modal").hidden ? $("#modal") : !$("#palette").hidden ? $("#palette") : null;
  if (overlay) {
    if (overlay.id === "palette" && mod && k === "k") { e.preventDefault(); closePalette(); return; }
    if (e.key === "Tab") {
      const items = $$("a[href], button, input, textarea, select, [tabindex='0']", overlay).filter((el) => !el.disabled && el.getClientRects().length);
      const first = items[0], last = items[items.length - 1];
      if (first && (e.shiftKey && document.activeElement === first || !e.shiftKey && document.activeElement === last || !overlay.contains(document.activeElement))) {
        e.preventDefault(); (e.shiftKey ? last : first).focus();
      }
    }
    return;
  }
  if (mod && k === "k") { e.preventDefault(); $("#palette").hidden ? openPalette() : closePalette(); return; }
  if (mod && (k === "n" || (e.shiftKey && k === "o"))) { e.preventDefault(); newChat(); return; }
  if (mod && k === "b") { e.preventDefault(); toggleSidebar(); return; }
  if (e.key === "F1") { e.preventDefault(); location.hash = "#/help"; return; }
  if (e.key === "Escape") {
    if (!$("#palette").hidden) return closePalette();
    if (!$("#modal").hidden) return;
    if (app.classList.contains("side-open")) return closeSidebarMobile();
    if (state.busy) return stopRun();
  }
  const inField = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if (!inField && !mod && !e.altKey && (k === "a" || k === "d")) {
    const card = $(".approve:not(.done)"); const btn = card && $(`button[data-ok="${k === "a" ? 1 : 0}"]`, card);
    if (btn && !btn.disabled) { e.preventDefault(); btn.click(); }
  }
});

PAGES.help = async () => {
  let guide;
  try { guide = await api("/api/help"); }
  catch (e) { page("Help", "The guide could not be loaded.", `<p class="bad">${esc(e.message)}</p>`); return; }
  const cards = (items) => items.map((item) => `<article class="help-item"><h4>${esc(item.title || item.name)}</h4><p>${esc(item.text || item.description || "")}</p></article>`).join("");
  const tools = guide.tools.map((tool) => `<article class="help-item"><h4><code>${esc(tool.name)}</code> <span class="pill">${esc(tool.level)}</span></h4><p>${esc(tool.description)}</p></article>`).join("");
  page("Help", guide.intro, `
    <div class="row help-new"><button type="button" class="btn sm primary" id="helpWhatsNew">What's new</button><button type="button" class="btn sm" id="helpReplay">Replay intro</button></div>
    <section class="help-sec"><h3>Around the app</h3>${cards(guide.pages)}</section>
    <section class="help-sec"><h3>Settings</h3>${cards(guide.settings)}</section>
    <section class="help-sec"><h3>Studios</h3>${cards(guide.studios)}</section>
    <section class="help-sec"><h3>Keyboard</h3><dl class="kv">${guide.shortcuts.map((s) => `<dt><kbd>${esc(s.keys)}</kbd></dt><dd>${esc(s.text)}</dd>`).join("")}</dl></section>
    <section class="help-sec"><h3>Tools, for anyone who wants the detail</h3>
      <p class="set-lead">You do not pick these. The assistant does. They stay out of the chat sidebar. Open Settings, then More, for the raw list.</p>
      ${tools}</section>
    <p class="muted small"><a href="${GUIDE_URL}" target="_blank" rel="noopener">Longer guide on the web</a> · <a href="https://github.com/ymmiah/AutoMotoAI/blob/main/docs/OFFLINE.md" target="_blank" rel="noopener">Offline AI</a></p>`);
  $("#helpWhatsNew").onclick = () => openWhatsNew();
  $("#helpReplay").onclick = () => replayIntro();
};

PAGES.documents = async () => {
  const { mountDocuments } = await import("./document-assistant.js?v=" + encodeURIComponent(VERSION));
  return mountDocuments({ api, page, toast, esc, icon, uploadFile });
};

PAGES.research = async () => {
  const { mountResearchStudio } = await import("./research-studio.js?v=" + encodeURIComponent(VERSION));
  // Multipart uploads must omit Content-Type so the browser supplies its random boundary.
  // Auth/CSRF headers stay in the app shell; recovery modules never read them.
  const authHeaders=() => ({...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}),
                           ...(CSRF ? { "X-CSRF-Token": CSRF } : {})});
  const uploadCapsule = async (path,form) => {
    const response=await fetch(path,{method:"POST",body:form,credentials:"same-origin",headers:authHeaders()});
    const data=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(typeof data.detail==="string"?data.detail:response.statusText);
    return data;
  };
  const downloadCapsule = async (path,sha) => {
    const endpoint="/api/research/studio/portable/download?path="+encodeURIComponent(path)+
      "&sha256="+encodeURIComponent(sha);
    const response=await fetch(endpoint,{method:"GET",credentials:"same-origin",headers:authHeaders()});
    if(!response.ok){
      const data=await response.json().catch(()=>({}));
      throw new Error(typeof data.detail==="string"?data.detail:response.statusText);
    }
    const blob=await response.blob(),url=URL.createObjectURL(blob);
    const name=path.split("/").pop();
    const link=document.createElement("a");link.href=url;link.download=name;
    document.body.appendChild(link);link.click();link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  };
  return mountResearchStudio({ api, page, toast, uploadCapsule, downloadCapsule });
};

PAGES.spreadsheets = async () => {
  const { mountSpreadsheetStudio } = await import("./spreadsheet-studio.js?v=" + encodeURIComponent(VERSION));
  return mountSpreadsheetStudio({ api, page, uploadFile });
};

PAGES.visual = async () => {
  const { mountVisualStudio } = await import("./visual-studio.js?v=" + encodeURIComponent(VERSION));
  return mountVisualStudio({ api, page, toast, esc, icon });
};

PAGES.storyboard = async () => {
  if (HOSTED) { page("Make a video", "Director runs on your own computer.", `<p class="muted">Open the Mewlith desktop app on your PC to make and edit videos.</p>`); return; }
  const { mountStoryboard } = await import("./director-storyboard.js?v=" + encodeURIComponent(VERSION));
  const startNew = location.hash.split("/")[2] === "new";
  return mountStoryboard({ api, page, toast, renderMarkdown, confirmDialog, promptDialog, startNew });
};

PAGES.developer = async () => {
  const { mountDeveloperStudio } = await import("./developer-studio.js?v=" + encodeURIComponent(VERSION));
  return mountDeveloperStudio({ api, page, toast });
};

// ---------------------------------------------------------------- background
async function refreshBadge() {
  let tasks; try { tasks = (await api("/api/tasks")).tasks; } catch { return; }
  const live = tasks.filter((t) => ["running", "waiting_approval", "queued"].includes(t.status));
  const waiting = live.filter((t) => t.status === "waiting_approval").length;
  const b = $("#taskBadge");
  b.hidden = !live.length; b.textContent = live.length; b.classList.toggle("warn", waiting > 0);
  b.title = waiting ? `${waiting} waiting for approval` : `${live.length} running`;
  if ($("#workbenchRail")) drawWorkbenchRail(tasks);
  const before = [...state.running.keys()].join();
  state.running = new Map(live.filter((t) => t.conversation_id).map((t) => [t.conversation_id, t.id]));
  if ([...state.running.keys()].join() !== before) renderConvs();
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) document.title = BRAND; });

async function boot() {
  shell.initShell({
    state, api, toast, openModal, confirmDialog, promptDialog, renderMarkdown, copyText, uploadFile,
    newChat, toggleSidebar, openPalette, renderConvs, renameConv, deleteConv, setMode, saveSetting, openWorkspaceFile,
    askAbout: (path) => { state.files = [path]; location.hash = "#/new"; setTimeout(renderAttachments, 50); },
    authHeaders: () => ({ ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}) }),
    BRAND, BRAND_SHORT, HOSTED,
  });
  if (HOSTED) {
    await refreshMe();
    if (state.me?.must_change_password) { location.replace("/"); return; }
    setupHosted();
  }
  hydrateIcons(document);
  bindStudioQueue({ api, toast, esc });
  $("#verLabel").textContent = `v${VERSION}`;
  $("#switchLocation").hidden = !DESKTOP_SHELL;
  if (!isMac) $$("kbd").forEach((k) => (k.textContent = k.textContent.replace("⌘", "Ctrl+")));
  try {
    const s = await api("/api/settings");
    state.settings = s;
    // Server wins: apply the server values and overwrite the stale cache with
    // them, so a clean profile or another device sees the same theme/layout.
    cacheTheme(s.theme, s.accent);
    cacheLayout(s.layout || "centred");
    applyTheme(s.theme, s.accent);
    applyLayout(s.layout || "centred", false);
    if (!localStorage.getItem("mewlith_mode")) state.mode = s.default_mode || "agent";
  } catch { applyTheme(localStorage.getItem("mewlith_theme") || "midnight"); applyLayout(localStorage.getItem("mewlith_layout") || "centred", false); }
  configureOrb({ settings: () => state.settings, hosted: HOSTED });
  maybeStartIntro();
  maybeShowDisclaimer();
  setTimeout(askFailoverOnce, 2500); // asked once: automatic switching between your AI providers
  setMode(state.mode, false);
  if (localStorage.getItem("mewlith_info") === "1" && !mobile()) shell.togglePanel(true);
  if (localStorage.getItem("mewlith_side_collapsed") === "1" && !mobile()) app.classList.add("side-collapsed");
  try { await refreshStatus(); } catch (e) { toast(`Couldn't reach the server: ${e.message}`, "bad"); }
  await loadConvs();
  // A page the user already opened while Mewlith was starting is kept, not opened a second time
  // (a second render would throw away what they did in it, such as a project they just opened).
  if (!state.routeRendered) await renderRoute();
  refreshBadge();
  setInterval(refreshBadge, 4000);
}
boot();

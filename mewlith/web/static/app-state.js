// @ts-check
// Shared GUI state and page metadata (MEW-02). The server is the source of
// truth for mode, preferred provider, theme and layout (GET /api/state, see
// boot in app.js); localStorage only caches theme/layout for the pre-paint
// in theme-boot.js, plus the hosted-mode exception documented in app.js.

// Auth: the HttpOnly session cookie set by the one-time launch link (the page never sees a token).
export const TOKEN = document.querySelector('meta[name="mewlith-token"]')?.getAttribute("content") || "";
export const VERSION = document.querySelector('meta[name="mewlith-version"]')?.getAttribute("content") || "";
// Product name from ONE place (mewlith/brand.py, env MEWLITH_BRAND_NAME / MEWLITH_BRAND_SHORT).
export const BRAND = document.querySelector('meta[name="mewlith-brand"]')?.getAttribute("content") || "Mewlith";
export const BRAND_SHORT = document.querySelector('meta[name="mewlith-brand-short"]')?.getAttribute("content") || "AutoMoto";
// Hosted (multi-user) mode: a per-session CSRF token is put in the page; the session itself is an HttpOnly cookie.
export const CSRF = document.querySelector('meta[name="mewlith-csrf"]')?.getAttribute("content") || "";
export const HOSTED = document.querySelector('meta[name="mewlith-mode"]')?.getAttribute("content") === "multiuser";
// Director makes videos on the person's own computer, so the hosted service hides its menu entries.
if (HOSTED) document.querySelectorAll('a[href^="#/storyboard"]').forEach((a) => { /** @type {HTMLElement} */ (a).hidden = true; });
export const DESKTOP_SHELL = document.querySelector('meta[name="mewlith-shell"]')?.getAttribute("content") === "desktop";
// Launch intro: was this profile used before the intro existed? Read before boot
// writes any cache, so an existing user's first intro counts as an update.
// mewlith_mode is deliberately not a signal any more: mode lives on the server.
export const INTRO_PRIOR_USE = (() => {
  try { return ["mewlith_theme", "mewlith_layout"].some((k) => localStorage.getItem(k) !== null); }
  catch { return false; }
})();

export const isMac = /Mac|iPhone|iPad/.test(navigator.platform);
export const MAX_IMAGES = 4;

/** @type {any} */
export const state = {
  // mode/preferredProvider are filled from GET /api/state in boot(); "agent"
  // and "auto" are only the pre-boot paint defaults.
  convs: [], cur: null, mode: "agent", preferredProvider: "auto", preferredModel: "",
  providers: [], desktop: false, offline: false, settings: null, attachments: [], files: [], running: new Map(),
  route: "", pageTimer: null, busy: false, me: null, quota: null, drafts: new Map(),
};

/** Page renderers, registered by the feature modules. @type {Record<string, () => any>} */
export const PAGES = {};

// AI provider keys only. GitHub/GitLab tokens never live in browser storage: they are kept in the OS
// keychain by the engine (Developer Studio > Tools > Connect GitHub or GitLab), so any old entry is dropped.
export const GIT_KEY_IDS = ["github", "gitlab", "gh", "github_token", "gitlab_token"];
/** @returns {Record<string, string>} */
export const keys = () => {
  let k = /** @type {any} */ ({});
  try { k = JSON.parse(sessionStorage.getItem("mewlith_keys") || "{}") || {}; } catch { return {}; }
  if (GIT_KEY_IDS.some((id) => id in k)) {
    for (const id of GIT_KEY_IDS) delete k[id];
    try { sessionStorage.setItem("mewlith_keys", JSON.stringify(k)); } catch { /* storage unavailable */ }
  }
  return k;
};
keys();

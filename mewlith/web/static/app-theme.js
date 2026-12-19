// @ts-check
// Theme, layout, launch intro and download progress (MEW-02). The server
// (GET /api/state) wins for theme/layout; localStorage is a pre-paint cache
// only (theme-boot.js paints from it before this module loads), refreshed
// from the server on boot and after a successful save. Logic never reads
// the cache back.
import { $, h } from "./app-dom.js";
import { state, VERSION, HOSTED, INTRO_PRIOR_USE } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, saveSetting, drawWorkbenchRail) @returns {any} */

export function createTheme(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const saveSetting = (...a) => ctx.saveSetting(...a);
  const drawWorkbenchRail = (...a) => ctx.drawWorkbenchRail(...a);
  // ---------------------------------------------------------------- theme
  // Theme names are midnight | cloud | violet | system. dataset.theme always holds
  // the resolved name (midnight/cloud/violet); "system" is stored, never applied.
  // Legacy stored values ("dark"/"light") resolve to midnight/cloud.
  //
  // Single source of truth: resolution and accent contrast live in theme-boot.js
  // (window.MewlithTheme) and are used here, never re-implemented. The fallbacks
  // below only run if theme-boot.js failed to load at all.
  // Server wins: GET /api/state is the source of truth; localStorage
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
    if (state.settings?.theme === "system") applyTheme("system");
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
  let progressCard = null, progressTimer = 0;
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
  const currentLayout = () => document.documentElement.dataset.layout || "centred"; // applied layout only; the cache is pre-paint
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
      chat.appendChild(h("aside", { class: "workbench-rail", id: "workbenchRail", "aria-label": "Workbench" }));
      drawWorkbenchRail();
    }
  }
  // Crossing the 1100px breakpoint shows or hides the rail without a reload.
  matchMedia("(max-width: 1100px)").addEventListener("change", syncWorkbenchRail);


  // Quick theme button: cycles the stored theme (midnight -> cloud -> violet
  // -> system), advancing state.settings immediately so two quick clicks move
  // two steps; the cache is written only after the server accepts the value.
  let themeCycleGen = 0;
  function wireQuickTheme() {
    $("#quickTheme").onclick = async () => {
      const stored = state.settings?.theme || "midnight";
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
  }

  return { resolveTheme, resolveLayout, applyTheme, cacheTheme, cacheLayout, applyLayout, currentLayout, railNarrow, syncWorkbenchRail, maybeStartIntro, maybeShowDisclaimer, introModule, introCtx, openWhatsNew, replayIntro, engineProgress, wireQuickTheme };
}

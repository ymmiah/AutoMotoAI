// @ts-check
// Mewlith GUI - vanilla ES module, no build step, no CDN.
// MEW-02: this file is only the composition root. Each feature lives in a
// flat app-*.js module (each under 500 lines) built by a createX(ctx)
// factory; cross-module calls go through the late-bound ctx object below,
// the same pattern shell.js and the studios already use. No module imports
// app.js, so there are no cycles. Plain relative imports: static_assets
// versions them; dynamic studio imports keep their ?v= pattern.
import * as shell from "./shell.js";
import { hydrateIcons } from "./icons.js";
import { bindStudioQueue } from "./studio-queue.js";
import { configureOrb } from "./orb-bridge.js";
import { $, esc } from "./app-dom.js";
import { state, TOKEN, VERSION, BRAND, BRAND_SHORT, HOSTED, DESKTOP_SHELL, isMac } from "./app-state.js";
import { createApi } from "./app-api.js";
import { createUi } from "./app-ui.js";
import { createExternal } from "./app-external.js";
import { createTheme } from "./app-theme.js";
import { createSidebar } from "./app-sidebar.js";
import { createAbout } from "./app-about.js";
import { createChat } from "./app-chat.js";
import { createChatRun } from "./app-chat-run.js";
import { createChatComposer } from "./app-chat-composer.js";
import { createDoctor } from "./app-doctor.js";
import { createHosted } from "./app-hosted.js";
import { createLibrary } from "./app-library.js";
import { createFiles } from "./app-files.js";
import { createSettingsModels } from "./app-settings-models.js";
import { createSettingsProviders } from "./app-settings-providers.js";
import { createSettingsOffline } from "./app-settings-offline.js";
import { createSettings } from "./app-settings.js";
import { mewlithEnterpriseHas, refreshEnterpriseStatus } from "./app-settings-enterprise.js";
import { createRouter } from "./app-router.js";
import { createPalette } from "./app-palette.js";

/** @type {any} late-bound helpers shared by every app-* module */
const ctx = {};
const add = (/** @type {any} */ part) => Object.assign(ctx, part);

add(createApi(ctx));
add(createUi(ctx));
add(createExternal(ctx));
add(createTheme(ctx));
add(createSidebar(ctx));
add(createAbout(ctx));
add(createChat(ctx));
add(createChatRun(ctx));
add(createChatComposer(ctx));
add(createDoctor(ctx));
add(createHosted(ctx));
add(createLibrary(ctx));
add(createFiles(ctx));
add(createSettingsModels(ctx));
add(createSettingsProviders(ctx));
add(createSettingsOffline(ctx));
add(createSettings(ctx));
add(createRouter(ctx));
add(createPalette(ctx));
ctx.wireQuickTheme();

// Window hooks other surfaces call (desktop shell, help links).
window.__mewlithOpenExternal = ctx.openExternalWithPrompt;
window.mewlithAbout = ctx.openAbout;
window.mewlithUpdates = ctx.openUpdates;
// Enterprise feature gate for future panels: false until a verified licence unlocks the feature.
window.mewlithEnterpriseHas = mewlithEnterpriseHas;
void refreshEnterpriseStatus(ctx.api);
window.addEventListener("mewlith-enterprise-changed", () => { void refreshEnterpriseStatus(ctx.api); });

// ---------------------------------------------------------------- background
async function refreshBadge() {
  let tasks; try { tasks = (await ctx.api("/api/tasks")).tasks; } catch { return; }
  const live = tasks.filter((t) => ["running", "waiting_approval", "queued"].includes(t.status));
  const waiting = live.filter((t) => t.status === "waiting_approval").length;
  const b = $("#taskBadge");
  b.hidden = !live.length; b.textContent = live.length; b.classList.toggle("warn", waiting > 0);
  b.title = waiting ? `${waiting} waiting for approval` : `${live.length} running`;
  if ($("#workbenchRail")) ctx.drawWorkbenchRail(tasks);
  const before = [...state.running.keys()].join();
  state.running = new Map(live.filter((t) => t.conversation_id).map((t) => [t.conversation_id, t.id]));
  if ([...state.running.keys()].join() !== before) ctx.renderConvs();
}
ctx.refreshBadge = refreshBadge;
document.addEventListener("visibilitychange", () => { if (!document.hidden) document.title = BRAND; });

/**
 * Apply the server bootstrap state (GET /api/state). The server wins over
 * localStorage; the theme/layout cache is only a pre-paint hint and is
 * overwritten with the server values here.
 * @param {any} boot
 */
function applyBootState(boot) {
  const s = boot.settings || {};
  state.settings = s;
  const theme = boot.theme?.stored ?? s.theme;
  const accent = boot.theme?.accent ?? s.accent;
  const layout = boot.theme?.layout ?? s.layout ?? "centred";
  ctx.cacheTheme(theme, accent);
  ctx.cacheLayout(layout);
  ctx.applyTheme(theme, accent);
  ctx.applyLayout(layout, false);
  const mode = boot.mode ?? s.mode ?? boot.default_mode ?? s.default_mode;
  state.mode = mode === "chat" ? "chat" : "agent";
  state.preferredProvider = boot.provider?.preferred ?? s.preferred_provider ?? "auto";
  state.preferredModel = s.preferred_model || "";
}

/**
 * One-time migration of the old localStorage picks to server settings
 * (local mode only; PUT /api/settings is local-only, so hosted keeps the
 * keys — the documented exception). Each key is removed only after its
 * PUT succeeds, so a failed save retries on the next boot.
 * @param {any} boot
 */
async function migrateLocalPicks(boot) {
  if (HOSTED) {
    // Hosted exception: mode/preferred provider stay in this browser.
    try {
      const mode = localStorage.getItem("mewlith_mode");
      if (mode === "agent" || mode === "chat") state.mode = mode;
      const prefer = localStorage.getItem("mewlith_prefer");
      if (prefer) state.preferredProvider = prefer;
      const model = localStorage.getItem("mewlith_model");
      if (model) state.preferredModel = model;
    } catch { /* storage unavailable */ }
    return;
  }
  const s = boot.settings || {};
  try {
    const mode = localStorage.getItem("mewlith_mode");
    if (s.mode == null && (mode === "agent" || mode === "chat")) {
      state.settings = await ctx.api("/api/settings", { mode }, "PUT");
      state.mode = mode;
      localStorage.removeItem("mewlith_mode");
    } else if (mode != null && s.mode != null) {
      localStorage.removeItem("mewlith_mode"); // server already has it; drop the stale copy
    }
  } catch { /* keep the key; retry next boot */ }
  try {
    const prefer = localStorage.getItem("mewlith_prefer");
    if (s.preferred_provider == null && prefer) {
      state.settings = await ctx.api("/api/settings", { preferred_provider: prefer }, "PUT");
      state.preferredProvider = prefer;
      localStorage.removeItem("mewlith_prefer");
    } else if (prefer != null && s.preferred_provider != null) {
      localStorage.removeItem("mewlith_prefer");
    }
  } catch { /* keep the key; retry next boot */ }
}

async function boot() {
  shell.initShell({
    state, api: ctx.api, toast: ctx.toast, mwDialog: ctx.mwDialog, dialogContent: ctx.dialogContent,
    confirmDialog: ctx.confirmDialog, promptDialog: ctx.promptDialog,
    renderMarkdown: ctx.renderMarkdown, copyText: ctx.copyText, uploadFile: ctx.uploadFile,
    newChat: ctx.newChat, toggleSidebar: ctx.toggleSidebar, openPalette: ctx.openPalette,
    renderConvs: ctx.renderConvs, renameConv: ctx.renameConv, deleteConv: ctx.deleteConv,
    setMode: ctx.setMode, saveSetting: ctx.saveSetting, openWorkspaceFile: ctx.openWorkspaceFile, renderRoute: ctx.renderRoute,
    askAbout: (path) => { state.files = [path]; location.hash = "#/new"; setTimeout(ctx.renderAttachments, 50); },
    authHeaders: () => ({ ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}) }),
    BRAND, BRAND_SHORT, HOSTED,
  });
  if (HOSTED) {
    await ctx.refreshMe();
    if (state.me?.must_change_password) { location.replace("/"); return; }
    ctx.setupHosted();
  }
  hydrateIcons(document);
  bindStudioQueue({ api: ctx.api, toast: ctx.toast, esc });
  $("#verLabel").textContent = `v${VERSION}`;
  $("#switchLocation").hidden = !DESKTOP_SHELL;
  if (!isMac) document.querySelectorAll("kbd").forEach((k) => (k.textContent = k.textContent.replace("⌘", "Ctrl+")));
  try {
    const bootState = await ctx.api("/api/state");
    applyBootState(bootState);
    await migrateLocalPicks(bootState);
  } catch {
    // Older server without /api/state, or the server is unreachable: fall
    // back to the settings read, then to the pre-paint cache, so the page
    // still paints (original boot-failure behaviour).
    try {
      const s = await ctx.api("/api/settings");
      applyBootState({ settings: s, mode: s.mode, default_mode: s.default_mode,
        provider: { preferred: s.preferred_provider },
        theme: { stored: s.theme, accent: s.accent, layout: s.layout } });
      await migrateLocalPicks({ settings: s });
    } catch {
      try {
        ctx.applyTheme(localStorage.getItem("mewlith_theme") || "midnight");
        ctx.applyLayout(localStorage.getItem("mewlith_layout") || "centred", false);
      } catch { /* storage unavailable */ }
    }
  }
  configureOrb({ settings: () => state.settings, hosted: HOSTED });
  ctx.maybeStartIntro();
  ctx.maybeShowDisclaimer();
  setTimeout(ctx.askFailoverOnce, 2500); // asked once: automatic switching between your AI providers
  setTimeout(ctx.askFreeAIOnce, 2500); // asked once: free public AI, which may keep what is sent
  ctx.setMode(state.mode, false);
  if (localStorage.getItem("mewlith_info") === "1" && !ctx.mobile()) shell.togglePanel(true);
  if (localStorage.getItem("mewlith_side_collapsed") === "1" && !ctx.mobile()) ctx.app.classList.add("side-collapsed");
  try { await ctx.refreshStatus(); } catch (e) { ctx.toast(`Couldn't reach the server: ${e.message}`, "bad"); }
  await ctx.loadConvs();
  // A page the user already opened while Mewlith was starting is kept, not opened a second time
  // (a second render would throw away what they did in it, such as a project they just opened).
  if (!state.routeRendered) await ctx.renderRoute();
  refreshBadge();
  setInterval(refreshBadge, 4000);
}
boot();

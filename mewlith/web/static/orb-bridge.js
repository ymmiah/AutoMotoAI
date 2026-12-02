// The chat's link to the animated assistant orb. Tiny and always loaded; the orb
// itself (orb.js, orb-logic.js, orb.css, particles.js) loads only the first time
// something needs it, and never when the orb is switched off or under browser
// automation (unless the URL has ?orb=force), so tests and screenshots don't change.
//
// SPDX-License-Identifier: AGPL-3.0-only (commercial licence available; see COMMERCIAL-LICENSE.md)

const VER = document.querySelector('meta[name="mewlith-version"]')?.content || "";
const LS_KEY = "mewlith_orb";
let cfg = { settings: null, hosted: false };
let mod = null;

const param = () => { try { return new URLSearchParams(location.search).get("orb") || ""; } catch { return ""; } };
function lsGet() { try { return localStorage.getItem(LS_KEY); } catch { return null; } }

/** The "Animated assistant orb" switch: server setting on a local install, this browser's copy when hosted. */
export function orbSetting(settings = cfg.settings, hosted = cfg.hosted) {
  if (typeof settings === "function") settings = settings();
  if (!hosted && typeof settings?.orb_enabled === "boolean") return settings.orb_enabled;
  return lsGet() !== "0";
}

export function orbAllowed() {
  const p = param();
  if (p === "off") return false;
  if (p === "force" || p === "force-3d") return true;
  if (navigator.webdriver) return false;
  return orbSetting();
}

/** Called at boot ({ settings: () => current settings, hosted }) and whenever the switch changes. Turning the orb off removes it at once. */
export function configureOrb(next) {
  cfg = { ...cfg, ...next };
  if (!orbAllowed() && mod) mod.then((m) => m.shutdown()).catch(() => {});
}

/** Save the switch (hosted accounts keep it in this browser). */
export function rememberOrbSetting(on) {
  try { localStorage.setItem(LS_KEY, on ? "1" : "0"); } catch { /* storage blocked */ }
  configureOrb({});
}

/**
 * Tell the orb what the chat is doing. Events (see orb-logic.js reduce):
 *   { type: "run-start", el }  { type: "run-label", el, label }  { type: "run-agents", el, agents }
 *   { type: "run-step", el, agent }  { type: "run-end", el }
 *   { type: "listen-start", id, stop }  { type: "listen-end", id }  { type: "voice-pulse" }
 *   { type: "speak-start", id, stop }  { type: "speak-end", id }
 * Order is kept while orb.js loads. Never throws.
 */
export function orbSignal(ev) {
  if (!ev || !orbAllowed()) return;
  // Nothing to show yet: don't load anything just because a run ended or a word was read.
  if (!mod && !/-start$/.test(ev.type)) return;
  if (!mod) mod = import(`./orb.js?v=${encodeURIComponent(VER)}`);
  mod.then((m) => m.signal(ev)).catch(() => { /* the chat works the same without the orb */ });
}

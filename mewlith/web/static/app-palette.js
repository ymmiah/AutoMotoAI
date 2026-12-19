// @ts-check
// Command palette and global keyboard shortcuts (MEW-02).
import { $, $$, h, iconNode } from "./app-dom.js";
import { state, isMac } from "./app-state.js";

/** @param {any} ctx late-bound helpers @returns {any} */

export function createPalette(ctx) {
  const newChat = (...a) => ctx.newChat(...a);
  const setMode = (...a) => ctx.setMode(...a);
  const applyTheme = (...a) => ctx.applyTheme(...a);
  const saveSetting = (...a) => ctx.saveSetting(...a);
  const cacheTheme = (...a) => ctx.cacheTheme(...a);
  const applyLayout = (...a) => ctx.applyLayout(...a);
  const toggleSidebar = (...a) => ctx.toggleSidebar(...a);
  const openWhatsNew = (...a) => ctx.openWhatsNew(...a);
  const replayIntro = (...a) => ctx.replayIntro(...a);
  const refreshStatus = (...a) => ctx.refreshStatus(...a);
  const toast = (...a) => ctx.toast(...a);
  const closeSidebarMobile = (...a) => ctx.closeSidebarMobile(...a);
  const stopRun = (...a) => ctx.stopRun(...a);
  const app = ctx.app; // element, set by app-sidebar before this factory runs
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
  function drawPalette() {
    const q = $("#paletteInput").value.trim().toLowerCase();
    const cmds = COMMANDS.filter((c) => !q || c.t.toLowerCase().includes(q));
    const chats = state.convs.filter((c) => !q || c.title.toLowerCase().includes(q)).slice(0, 8);
    palItems = [...cmds.map((c) => ({ ...c, sec: "Commands" })), ...chats.map((c) => ({ t: c.title, i: c.mode === "chat" ? "chat" : "bolt", sec: "Chats", run: () => (location.hash = `#/c/${c.id}`) }))];
    palSel = Math.min(palSel, Math.max(0, palItems.length - 1));
    const nodes = [];
    let sec = "";
    palItems.forEach((it, i) => {
      if (it.sec !== sec) { nodes.push(h("div", "pal-sec", it.sec)); sec = it.sec; }
      nodes.push(h("div", { class: "pal-item", role: "option", id: `pal-${i}`, dataset: { i },
        "aria-selected": String(i === palSel) },
        iconNode(it.i), h("span", "t", it.t),
        it.k ? h("kbd", null, it.k.replace("mod", isMac ? "⌘" : "Ctrl")) : null));
    });
    $("#paletteList").replaceChildren(...(nodes.length ? nodes : [h("div", "pal-sec", "No matches")]));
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

  return { openPalette, closePalette };
}

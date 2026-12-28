// @ts-check
// Sidebar and mode/provider picks (MEW-02). Mode and preferred provider are
// server settings now (saveSetting); hosted mode is the documented
// exception and keeps them in localStorage, because the hosted settings
// endpoint is per-account UI only and mode/provider are per-device there.
import * as shell from "./shell.js";
import { $, $$, h, iconNode, optionNode } from "./app-dom.js";
import { state, PAGES, BRAND_SHORT, HOSTED, keys } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, promptDialog, confirmDialog, renderTitle, renderRoute, saveSetting) @returns {any} */

export function createSidebar(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const promptDialog = (...a) => ctx.promptDialog(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const renderTitle = (...a) => ctx.renderTitle(...a);
  const renderRoute = (...a) => ctx.renderRoute(...a);
  const saveSetting = (...a) => ctx.saveSetting(...a);
  async function refreshStatus() {
    const [st, full] = await Promise.all([api("/api/status", { keys: keys() }), api("/api/status")]);
    state.providers = st.providers; state.offline = !!st.offline; state.desktop = full.desktop;
    const pick = $("#providerPick");
    const saved = state.preferredProvider || "auto";
    pick.replaceChildren(optionNode("auto", "Auto · best available"),
      ...st.providers.map((p) => optionNode(p.id,
        `${p.label}${p.recommended ? " · Recommended" : ""}${p.supports_vision ? " 👁" : ""}${p.configured ? "" : " (no key)"}`,
        p.configured ? {} : { disabled: true })));
    pick.value = st.providers.some((p) => p.id === saved && p.configured) ? saved : "auto";
    pick.title = st.providers.filter((p) => p.configured).map((p) => `${p.label}: ${p.agent_model}`).join("\n") || "No keys yet";
    await shell.fillComposerModels();
    shell.syncComposerChips();
    return st;
  }
  $("#providerPick").addEventListener("change", (e) => {
    state.preferredProvider = e.target.value;
    // Hosted keeps the pick on this device; locally it is a server setting.
    if (HOSTED) { try { localStorage.setItem("mewlith_prefer", e.target.value); } catch { /* storage unavailable */ } }
    else saveSetting({ preferred_provider: e.target.value });
  });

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
  function convRowNode(c) {
    const active = state.cur?.id === c.id ? " active" : "";
    const act = (name, ico, label, title) => h("button", { class: "icon-btn sm", dataset: { act: name }, "aria-label": label, title }, iconNode(ico));
    return h("div", { class: `conv${active}`, role: "listitem", tabindex: "0", dataset: { id: c.id }, title: c.title },
      state.running.has(c.id) ? h("span", { class: "running", "aria-label": "running" }) : iconNode("chat"),
      h("span", "t", c.title),
      shell.isUnread(c) ? h("span", { class: "unread", "aria-label": "new reply" }) : null,
      h("span", "acts",
        act("project", "folder", "Move chat to a project", "Move to project"),
        act("rename", "edit", "Rename chat"),
        act("delete", "trash", "Delete chat")));
  }
  // shell.js renders project chats from an HTML string; serialise the node.
  const convRow = (c) => convRowNode(c).outerHTML;
  function renderConvs(scrollOnly = false) {
    const list = $("#convList");
    if (!list) return;
    if (!scrollOnly) { shell.noteConvs(state.convs); shell.renderProjects(convRow); }
    // Chats filed in a project live under that project; a search shows every match.
    const inProject = $("#convSearch").value.trim() ? new Set() : shell.projectChatIds();
    const convs = state.convs.filter((c) => !inProject.has(c.id));
    if (!convs.length) {
      list.dataset.virtual = "0";
      list.replaceChildren(h("div", "empty-list", $("#convSearch").value ? "No chats match." : "No chats yet. Start one!"));
      return;
    }
    const items = convEntries(convs);
    const scroll = $("#sideScroll");
    const virtual = items.length > CONV_VIRTUAL && scroll;
    const row = (it) => it.kind === "group" ? h("div", "group-label", it.label) : convRowNode(it.conv);
    if (!virtual) {
      list.dataset.virtual = "0";
      list.replaceChildren(...items.map(row));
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
    list.replaceChildren(
      ...(padTop ? [h("div", { class: "conv-spacer", style: `height:${padTop}px` })] : []),
      ...items.slice(start, end).map(row),
      ...(padBot ? [h("div", { class: "conv-spacer", style: `height:${padBot}px` })] : []));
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
  const consumeDeveloperLeave = () => { const ok = developerLeaveApproved; developerLeaveApproved = false; return ok; };
  async function newChat() {
    // Reject navigation before changing the URL. Reverting a hashchange after
    // source edits can race another render and detach the live editor.
    if (state.route.startsWith("#/developer") && typeof window.__mewlithDevConfirmLeave === "function") {
      if (!await window.__mewlithDevConfirmLeave()) return;
      // Avoid showing the same confirmation a second time in renderRoute.
      developerLeaveApproved = true;
    }
    closeSidebarMobile();
    if (location.hash === "#/new") renderRoute(); else location.hash = "#/new";
  }

  function setMode(m, persist = true) {
    state.mode = m === "chat" ? "chat" : "agent";
    const seg = $("#modeSeg");
    if (seg) $$("button", seg).forEach((b) => b.setAttribute("aria-checked", String(b.dataset.mode === state.mode)));
    if (persist) {
      // Hosted keeps the mode on this device; locally it is a server setting.
      if (HOSTED) { try { localStorage.setItem("mewlith_mode", m); } catch { /* storage unavailable */ } }
      else saveSetting({ mode: m });
    }
    const ta = $("#composerInput");
    if (ta) ta.placeholder = `Message ${BRAND_SHORT}…`;
    if (persist && state.cur?.id) api(`/api/conversations/${state.cur.id}`, { mode: "agent" }, "PATCH").catch(() => {});
    shell.syncComposerChips();
  }
  const modeSeg = $("#modeSeg");
  if (modeSeg) {
    modeSeg.addEventListener("click", (e) => { const b = e.target.closest("button[data-mode]"); if (b) setMode(b.dataset.mode); });
    modeSeg.addEventListener("keydown", (e) => {
      if (["ArrowLeft", "ArrowRight"].includes(e.key)) { setMode(state.mode === "agent" ? "chat" : "agent"); $(`#modeSeg [data-mode="${state.mode}"]`)?.focus(); }
    });
  }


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

  return { refreshStatus, loadConvs, renderConvs, renameConv, deleteConv, toggleSidebar, closeSidebarMobile, syncInfoScrim, newChat, setMode, syncRail, mobile, app, consumeDeveloperLeave };
}

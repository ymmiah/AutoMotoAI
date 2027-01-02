// @ts-check
// Router and page shell (MEW-02). page(title, lead, inner): lead may be a
// string (shown as text) or a Node; inner may be a Node/fragment (all
// internal callers) or an HTML string (studio compatibility only — studios
// receive page in their ctx and pass markup; that parse is allowlisted).
import { icon, hydrateIcons } from "./icons.js";
import { mountStudioAgentBridge } from "./studio-agent-bridge.js";
import { attachStudioDrop, enqueueStudioTask } from "./studio-queue.js";
import { $, $$, h, frag, esc, iconNode } from "./app-dom.js";
import { state, PAGES, VERSION, HOSTED } from "./app-state.js";

const GUIDE_URL = "https://ymmiah.github.io/AutoMotoAI/GUI-GUIDE.html";
const STUDIO_AGENT_PAGES = Object.freeze({
  "Document Assistant": "documents",
  "Research Studio": "research",
  "Invoice & Spreadsheet Intelligence": "spreadsheets",
  "Visual Studio": "visual",
  "Developer Studio": "developer",
});

/** @param {any} ctx late-bound helpers @returns {any} */
export function createRouter(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const rememberDraft = (...a) => ctx.rememberDraft(...a);
  const syncRail = (...a) => ctx.syncRail(...a);
  const closeSidebarMobile = (...a) => ctx.closeSidebarMobile(...a);
  const openConv = (...a) => ctx.openConv(...a);
  const renderConvs = (...a) => ctx.renderConvs(...a);
  const renderChat = (...a) => ctx.renderChat(...a);
  const consumeDeveloperLeave = (...a) => ctx.consumeDeveloperLeave(...a);
  const uploadFile = (...a) => ctx.uploadFile(...a);
  const renderMarkdown = (...a) => ctx.renderMarkdown(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const promptDialog = (...a) => ctx.promptDialog(...a);
  const openWhatsNew = (...a) => ctx.openWhatsNew(...a);
  const replayIntro = (...a) => ctx.replayIntro(...a);
  const authHeaders = (...a) => ctx.authHeaders(...a);

  function page(title, lead, inner) {
    $("#pageTitle").textContent = title;
    const crumbs = h("nav", { class: "crumbs", "aria-label": "Breadcrumb" },
      h("a", { href: "#/new", dataset: { crumbHome: "" } }, iconNode("back"), h("span", null, "Chat")),
      h("span", { class: "sep", "aria-hidden": "true" }, "/"),
      h("span", { "aria-current": "page" }, title));
    const leadNode = h("p", "lead");
    if (lead instanceof Node) leadNode.append(lead); else leadNode.textContent = lead ?? "";
    const host = h("div", "page-inner", crumbs, h("h2", null, title), leadNode);
    if (inner instanceof Node) host.append(inner);
    else if (inner != null) {
      // Allowlisted: studios pass HTML strings through their ctx contract.
      const slot = document.createElement("template");
      (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(slot, String(inner)) : (slot.textContent = ''));
      host.append(slot.content);
    }
    $("#view").replaceChildren(h("div", "page", host));
    hydrateIcons($("#view"));
    $("#view").focus({ preventScroll: true });
    const agentStudio = STUDIO_AGENT_PAGES[title];
    if (agentStudio) {
      mountStudioAgentBridge({ api, host, studio: agentStudio, enqueue: enqueueStudioTask });
      attachStudioDrop(host);
    }
    return host;
  }

  async function renderRoute() {
    // A source editor with unsaved changes must explicitly approve navigation.
    const destination = location.hash || "#/new";
    if (state.route.startsWith("#/developer") && !destination.startsWith("#/developer")
       && typeof window.__mewlithDevConfirmLeave === "function"
       && !consumeDeveloperLeave() && !await window.__mewlithDevConfirmLeave()) {
      history.replaceState(null, "", state.route || "#/developer");
      return;
    }
    state.routeRendered = true;
    rememberDraft();
    clearInterval(state.pageTimer);
    const hash = location.hash || "#/new";
    state.route = hash;
    const [, pg, id] = hash.split("/");
    $$(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === pg));
    syncRail(pg);
    const chatish = pg === "c" || pg === "new" || !PAGES[pg];
    const modeSeg = $("#modeSeg");
    if (modeSeg) modeSeg.style.visibility = chatish ? "" : "hidden";
    const picker = $(".picker");
    if (picker) picker.style.visibility = chatish ? "" : "hidden";
    closeSidebarMobile();
    if (pg === "c" && id) return openConv(id);
    state.cur = null; renderConvs();
    if (PAGES[pg]) return PAGES[pg]();
    return renderChat(null);
  }
  window.addEventListener("hashchange", renderRoute);
  window.addEventListener("popstate", renderRoute);

  PAGES.help = async () => {
    let guide;
    try { guide = await api("/api/help"); }
    catch (e) { page("Help", "The guide could not be loaded.", h("p", "bad", e.message)); return; }
    const cards = (items) => items.map((item) => h("article", "help-item",
      h("h4", null, item.title || item.name), h("p", null, item.text || item.description || "")));
    const tools = guide.tools.map((tool) => h("article", "help-item",
      h("h4", null, h("code", null, tool.name), " ", h("span", "pill", tool.level)),
      h("p", null, tool.description)));
    const section = (title, ...children) => h("section", "help-sec", h("h3", null, title), ...children);
    page("Help", guide.intro, frag(
      h("div", "row help-new",
        h("button", { type: "button", class: "btn sm primary", id: "helpWhatsNew" }, "What's new"),
        h("button", { type: "button", class: "btn sm", id: "helpReplay" }, "Replay intro")),
      section("Around the app", cards(guide.pages)),
      section("Settings", cards(guide.settings)),
      section("Studios", cards(guide.studios)),
      section("Keyboard", h("dl", "kv", guide.shortcuts.flatMap((s) =>
        [h("dt", null, h("kbd", null, s.keys)), h("dd", null, s.text)]))),
      section("Tools, for anyone who wants the detail",
        h("p", "set-lead", "You do not pick these. The assistant does. They stay out of the chat sidebar. Open Settings, then More, for the raw list."),
        tools),
      h("p", "muted small",
        h("a", { href: GUIDE_URL, target: "_blank", rel: "noopener" }, "Longer guide on the web"),
        " · ",
        h("a", { href: "https://github.com/ymmiah/AutoMotoAI/blob/main/docs/OFFLINE.md", target: "_blank", rel: "noopener" }, "Offline AI"))));
    $("#helpWhatsNew").onclick = () => openWhatsNew();
    $("#helpReplay").onclick = () => replayIntro();
  };

  PAGES.documents = async () => {
    if (location.hash.split("/")[2] !== "advanced") { // the simple screen: ask, get a document, change it
      const { mountSimpleDocuments } = await import("./document-simple.js?v=" + encodeURIComponent(VERSION));
      return mountSimpleDocuments({ api, toast, uploadFile });
    }
    const { mountDocuments } = await import("./document-assistant.js?v=" + encodeURIComponent(VERSION));
    const result = await mountDocuments({ api, page, toast, esc, icon, uploadFile });
    const bar = document.querySelector(".da-toolbar");
    if (bar && !bar.querySelector("[data-simple]")) {
      bar.prepend(h("a", { class: "btn", href: "#/documents", dataset: { simple: "" } }, iconNode("back"), h("span", null, "Simple view")));
    }
    return result;
  };

  PAGES.research = async () => {
    const { mountResearchStudio } = await import("./research-studio.js?v=" + encodeURIComponent(VERSION));
    // Multipart uploads must omit Content-Type so the browser supplies its random boundary.
    // Auth/CSRF headers stay in the app shell; recovery modules never read them.
    const uploadCapsule = async (path, form) => {
      const response = await fetch(path, { method: "POST", body: form, credentials: "same-origin", headers: authHeaders(true) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : response.statusText);
      return data;
    };
    const downloadCapsule = async (path, sha) => {
      const endpoint = "/api/research/studio/portable/download?path=" + encodeURIComponent(path) +
        "&sha256=" + encodeURIComponent(sha);
      const response = await fetch(endpoint, { method: "GET", credentials: "same-origin", headers: authHeaders(true) });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(typeof data.detail === "string" ? data.detail : response.statusText);
      }
      const blob = await response.blob(), url = URL.createObjectURL(blob);
      const name = path.split("/").pop();
      const link = document.createElement("a"); link.href = url; link.download = name;
      document.body.appendChild(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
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
    if (HOSTED) {
      page("Make a video", "Director runs on your own computer.",
        h("p", "muted", "Open the Mewlith desktop app on your PC to make and edit videos."));
      return;
    }
    const { mountStoryboard } = await import("./director-storyboard.js?v=" + encodeURIComponent(VERSION));
    const startNew = location.hash.split("/")[2] === "new";
    return mountStoryboard({ api, page, toast, renderMarkdown, confirmDialog, promptDialog, startNew });
  };

  PAGES.developer = async () => {
    const { mountDeveloperStudio } = await import("./developer-studio.js?v=" + encodeURIComponent(VERSION));
    return mountDeveloperStudio({ api, page, toast });
  };

  return { page, renderRoute };
}

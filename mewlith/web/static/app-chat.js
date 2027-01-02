// @ts-check
// Chat view (MEW-02): hero ideas, workbench rail, conversation rendering,
// message bubbles, step cards and output-file cards. All dynamic content is
// built as DOM nodes (app-dom.js), never as HTML strings.
import * as shell from "./shell.js";
import { TOOL_ICONS } from "./icons.js";
import { mwCopyBtn } from "./ui-kit.js";
import { $, $$, h, iconNode, statusPillNode } from "./app-dom.js";
import { state, PAGES, BRAND_SHORT, HOSTED, isMac } from "./app-state.js";

/** @param {any} ctx late-bound helpers @returns {any} */

export function createChat(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const timeAgo = (...a) => ctx.timeAgo(...a);
  const autosize = (...a) => ctx.autosize(...a);
  const setMode = (...a) => ctx.setMode(...a);
  const renderConvs = (...a) => ctx.renderConvs(...a);
  const renameConv = (...a) => ctx.renameConv(...a);
  const streamTask = (...a) => ctx.streamTask(...a);
  const renderSavedBot = (...a) => ctx.renderSavedBot(...a);
  const updateInfoFromConv = (...a) => ctx.updateInfoFromConv(...a);
  const wireComposer = (...a) => ctx.wireComposer(...a);
  const renderAttachments = (...a) => ctx.renderAttachments(...a);
  const mobile = (...a) => ctx.mobile(...a);
  const currentLayout = (...a) => ctx.currentLayout(...a);
  const syncWorkbenchRail = (...a) => ctx.syncWorkbenchRail(...a);
  const railNarrow = (...a) => ctx.railNarrow(...a);
  let IDEAS = [
    { icon: "file", title: "Summarise my file", subtitle: "Attach a document, PDF, spreadsheet or slides file and get a summary.", prompt: "Summarise the attached file.", attach: true },
    { icon: "edit", title: "Make a report", subtitle: "A tidy report with headings and a table of contents.", prompt: "Make a report about the benefits of regular exercise for students, with headings, a table of contents and references." },
    { icon: "sheet", title: "Analyse my spreadsheet or CSV", subtitle: "Totals, trends and a chart.", prompt: "Analyse the attached data and give me the key insights with a chart.", attach: true },
    { icon: "terminal", title: "Fix my code", subtitle: "Paste an error or attach your code.", prompt: "Here is my code and the error I get. Find the bug, fix it and explain:\n\n" },
    { icon: "globe", title: "Research a topic", subtitle: "Up-to-date answer with links.", prompt: "Research the latest news about renewable energy in the UK and give me 5 bullets with links." },
    { icon: "slides", title: "Make slides", subtitle: "A clean deck with speaker notes.", prompt: "Make a 6-slide presentation about time management for students, with speaker notes." },
    { icon: "archive", title: "Unzip & edit a WordPress plugin", subtitle: "Check, fix and repackage it.", prompt: "Check the attached WordPress plugin zip, fix any problems and repackage it.", attach: true },
    { icon: "brain", title: "Remember something", subtitle: "A preference for future chats.", prompt: "Remember that I prefer short answers with bullet points." },
  ];
  const CAP_ICONS = { word: "file", sheet: "sheet", slides: "slides", pdf: "file", data: "sheet", archive: "archive", wordpress: "archive", code: "terminal", web: "globe", image: "image", media: "play", memory: "brain" };
  const ideaChip = (s, i, cls = "chip") => h("button", { type: "button", class: cls, dataset: { i } },
    iconNode(s.icon || CAP_ICONS[s.capability] || "sparkle"),
    h("span", null, h("b", null, s.title), s.subtitle ? h("small", null, s.subtitle) : null));
  function useIdea(s) {
    const ta = $("#composerInput"); if (!ta) return;
    ta.value = s.prompt; autosize();
    if (s.attach && !state.files.length) $("#fileInput").click(); else ta.focus();
  }
  function drawHeroIdeas() {
    const box = $(".hero .chips"); if (!box) return;
    const filter = $(".idea-filters [aria-pressed='true']")?.dataset.filter || "all";
    const groups = { create: ["file", "edit", "slides"], analyse: ["sheet", "globe"], automate: ["terminal", "archive", "brain"] };
    box.replaceChildren(...IDEAS.map((s, i) => ({ s, i })).filter(({ s }) => filter === "all" || groups[filter]?.includes(s.icon || CAP_ICONS[s.capability]))
      .map(({ s, i }) => ideaChip(s, i)));
    $$(".chip", box).forEach((b) => b.onclick = () => useIdea(IDEAS[b.dataset.i]));
  }
  // Four quick prompts under the hero heading; each drops its text into the composer.
  const SUGGESTIONS = [
    { title: "Summarise my file", prompt: "Summarise the attached file.", attach: true },
    { title: "Make a report", prompt: "Make a report about the benefits of regular exercise for students, with headings, a table of contents and references." },
    { title: "Fix my code", prompt: "Here is my code and the error I get. Find the bug, fix it and explain:\n\n" },
    { title: "Analyse my spreadsheet", prompt: "Analyse the attached data and give me the key insights with a chart.", attach: true },
  ];
  function drawHeroSuggest() {
    const box = $(".hero-suggest"); if (!box) return;
    box.replaceChildren(...SUGGESTIONS.map((s, i) => h("button", { type: "button", class: "suggest", dataset: { i } }, s.title)));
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
    const taskRow = (t) => h("a", { class: "wb-task", href: t.conversation_id ? `#/c/${t.conversation_id}` : "#/tasks" },
      h("span", "wb-task-t", t.title || "task"), statusPillNode(t.status), h("span", "muted small", timeAgo(t.created)));
    const convRow = (c) => h("a", { class: "wb-task", href: `#/c/${c.id}` },
      h("span", "wb-task-t", c.title || "Untitled chat"), h("span", "muted small", timeAgo(c.created)));
    rail.replaceChildren(
      h("h3", null, "Pick up where you left off"),
      ...(recent.length ? recent.map(taskRow)
        : convs.length ? convs.map(convRow)
        : [h("p", "muted wb-empty", "No tasks yet — send a request to see progress here.")]),
      ...(waiting.length ? [h("div", "wb-wait", h("b", null, "Waiting for you"),
        waiting.slice(0, 2).flatMap((t) => [
          h("p", null, t.pending.name || t.title || "Approval needed"),
          h("div", "row",
            h("button", { class: "btn primary sm", dataset: { approve: t.id, call: t.pending.id } }, "Approve"),
            h("button", { class: "btn sm", dataset: { deny: t.id, call: t.pending.id } }, "Edit")),
        ]))] : []),
      h("h3", null, "Studios"),
      h("div", "wb-studios", WB_STUDIOS.filter(([r]) => !(HOSTED && r.startsWith("storyboard")))
        .map(([r, i, l]) => h("a", { class: "wb-studio", href: `#/${r}` }, iconNode(i), l))));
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
    if (!state.files.length) { box.replaceChildren(); return; }
    let ideas = [];
    try { ideas = (await api("/api/ideas", { files: state.files })).ideas || []; } catch { /* optional */ }
    box.replaceChildren(...(ideas.length ? [h("span", "muted small", "Ideas for your file:"), ...ideas.map((s, i) => ideaChip(s, i, "idea"))] : []));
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
      await restoreManagedArtifacts(id);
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
    $("#pageTitle").replaceChildren(h("button", { class: "btn ghost sm", id: "titleBtn", title: "Rename chat",
      style: "font-size:15px;font-weight:600;max-width:100%;overflow:hidden;text-overflow:ellipsis" }, state.cur.title));
    $("#titleBtn").onclick = () => renameConv(state.cur.id);
  }

  // The chat shell: same ids/classes as the old template, built as nodes.
  function publicAiNoticeNode() {
    if (HOSTED || state.offline) return null;
    if (state.settings && state.settings.free_public_ai === false) return null;
    try { if (localStorage.getItem("mewlith_public_ai_notice_dismissed") === "1") return null; } catch {}
    const bar = h("div", { class: "public-ai-notice", id: "publicAiNotice", role: "note" },
      h("span", "public-ai-notice__text",
        "Free public AI is on by default (no API key needed). Public providers may log prompts — avoid sending private information."),
      h("span", "public-ai-notice__actions",
        h("a", { class: "public-ai-notice__link", href: "#/settings" }, "Settings"),
        h("button", { type: "button", class: "public-ai-notice__dismiss", "aria-label": "Dismiss notice" }, "Got it")));
    const btn = $(".public-ai-notice__dismiss", bar);
    if (btn) btn.onclick = () => {
      try { localStorage.setItem("mewlith_public_ai_notice_dismissed", "1"); } catch {}
      bar.remove();
    };
    return bar;
  }
  function chatViewNode(isHero) {
    const rail = isHero && currentLayout() === "workbench" && !railNarrow()
      ? h("aside", { class: "workbench-rail", id: "workbenchRail", "aria-label": "Workbench" }) : null;
    return h("div", "chat",
      h("div", "chat-main",
        h("div", { class: "messages", id: "msgs", role: "log", "aria-live": "polite", "aria-label": "Conversation" },
          h("div", { class: "thread", id: "thread" })),
        h("button", { type: "button", class: "jump-latest", id: "jumpLatest", hidden: true }, "Latest reply ↓"),
        h("div", "composer-wrap",
          !isHero ? publicAiNoticeNode() : null,
          h("div", { class: "file-ideas", id: "fileIdeas", "aria-live": "polite" }),
          h("form", { class: "composer", id: "composer", "aria-label": "Message composer" },
            h("div", { class: "attachments", id: "attachments", "aria-label": "Attachments" }),
            h("label", { class: "sr", for: "composerInput" }, "Message"),
            h("textarea", { id: "composerInput", rows: "1",
              placeholder: `Message ${BRAND_SHORT}…` }),
            h("div", "bar",
              h("input", { type: "file", id: "fileInput", multiple: true, hidden: true,
                accept: "image/*,.docx,.doc,.odt,.rtf,.xlsx,.xls,.ods,.csv,.tsv,.pptx,.ppt,.odp,.pdf,.md,.txt,.log,.json,.jsonl,.yaml,.yml,.toml,.xml,.parquet,.sqlite,.db,.zip,.tar,.gz,.tgz,.bz2,.xz,.7z,.rar" }),
              h("button", { type: "button", class: "icon-btn", id: "attachBtn", "aria-label": "Attach image or file",
                title: "Attach an image, document, spreadsheet, slides or PDF file (or paste / drop)" }, iconNode("plus")),
              h("button", { type: "button", class: "cmp-chip", id: "approvalChip", "aria-haspopup": "menu", "aria-expanded": "false",
                title: "How the assistant works and when it asks you" },
                iconNode("shield"), h("span", "cmp-label", "Assistant"), iconNode("chev_down")),
              h("div", { class: "am-dd cmp-dd", role: "menu", id: "approvalMenu", "aria-label": "Mode and approvals", hidden: true }),
              h("span", "hint", `Enter to send · Shift+Enter new line · ${isMac ? "⌘" : "Ctrl"}+K commands`),
              h("div", "composer-actions",
                h("label", { class: "sr", for: "modelPick" }, "Model"),
                h("select", { class: "cmp-model", id: "modelPick", title: "Which AI answers first" }),
                h("button", { type: "button", class: "icon-btn", id: "micBtn", "aria-label": "Dictate", title: "Voice typing", "aria-pressed": "false" }, iconNode("mic")),
                h("button", { type: "submit", class: "send", id: "sendBtn", "aria-label": "Send message", title: "Send (Enter)" }, iconNode("send"))))),
          h("div", "footer-note",
            h("a", { href: "#/files" }, "Browse files"), " · ",
            h("a", { href: "#/memory" }, "Saved memory"),
            ` · ${BRAND_SHORT} can make mistakes. Risky actions always ask you first.`))),
      rail);
  }
  function heroNode(ready) {
    const filterBtn = (f, label) => h("button", { type: "button", dataset: { filter: f }, "aria-pressed": String(f === "all") }, label);
    return h("div", "hero",
      h("div", "workspace-label", h("span", { class: "workspace-dot", "aria-hidden": "true" }),
        HOSTED ? "YOUR CONNECTED WORKSPACE" : "YOUR PERSONAL WORKSPACE"),
      h("h2", null, "A little idea.", h("br"), h("span", null, "A lot of possibility.")),
      h("p", null, "Tell me what you need.", h("br"), "I'll gather the files, do the steps, and finish it. You don't pick the tools."),
      h("div", "workspace-status",
        h("a", { href: `#/${HOSTED ? "account" : "settings"}`, class: ready ? "ready" : "needs-setup" },
          iconNode(ready ? "check" : "settings"),
          ready ? `${ready} AI provider${ready === 1 ? "" : "s"} configured` : "Set up your first AI"),
        h("a", { href: "#/tasks" }, iconNode("activity"), "Follow your tasks"),
        h("a", { href: "#/files" }, iconNode("folder"), "Your files"),
        HOSTED ? null : h("a", { href: "#/storyboard/new", class: "make-video" }, iconNode("play"), "Make a video")),
      h("div", { class: "hero-suggest", role: "group", "aria-label": "Suggestions" }),
      h("div", "ideas-heading", h("h3", null, "A good place to start"), h("span", null, "Choose an idea, then make it your own")),
      h("div", { class: "idea-filters", role: "group", "aria-label": "Filter starting ideas" },
        filterBtn("all", "Explore all"), filterBtn("create", "Create"), filterBtn("analyse", "Analyse"), filterBtn("automate", "Automate")),
      h("div", { class: "chips", "aria-label": "Starting ideas" }));
  }
  function renderChat(conv) {
    renderTitle();
    const isHero = !conv || !conv.messages?.length;
    $("#view").replaceChildren(chatViewNode(isHero));
    const thread = $("#thread");
    if (isHero) {
      const ready = state.providers.filter((p) => p.configured && !["keyless", "kilo", "ovh", "llm7", "aihorde", "freeai", "pollinations", "apisfreellm", "flm", "blockrun", "mlvoca"].includes(p.id)).length;
      $("#msgs").replaceChildren(heroNode(ready));
      $$(".idea-filters button").forEach((btn) => btn.onclick = () => {
        $$(".idea-filters button").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
        drawHeroIdeas();
      });
      drawHeroIdeas(); loadIdeas(); drawHeroSuggest();
      $(".chat")?.classList.add("chat--hero");
      if ($("#workbenchRail")) drawWorkbenchRail();
      $("#infoBody").replaceChildren(h("p", "muted", "Send a request to see progress here, in plain language."));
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
    const button = $("#jumpLatest");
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
    const button = $("#jumpLatest");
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
    if (!$("#thread")) $("#msgs").replaceChildren(h("div", { class: "thread", id: "thread" }));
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
    const d = h("div", "msg user", h("div", null,
      h("div", "bubble", text),
      files.length ? h("div", "att-files", files.map((f) =>
        h("span", "filechip", iconNode("file"), h("span", null, f.split("/").pop())))) : null,
      imgs.length ? h("div", "imgs", imgs.map((u) => h("img", { src: u, alt: "attached image" }))) : null));
    thread.appendChild(d);
    scrollDown(true);
    return d;
  }
  function addBot(thread = ensureThread()) {
    const d = h("div", "msg bot",
      h("div", { class: "avatar", "aria-hidden": "true" }, "A"),
      h("div", "content",
        h("div", "steps"),
        h("div", "answer", h("div", "status-line",
          h("span", { class: "typing", "aria-label": "working" }, h("i"), h("i"), h("i")),
          h("span", "st-text", "Thinking…"))),
        h("div", "meta")));
    d.dataset.started = String(Date.now());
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
    office_read: "Reading your file", office_create_docx: "Writing your document", office_create_xlsx: "Building your spreadsheet",
    office_create_pptx: "Building your slides", remember: "Saving to memory", recall: "Checking my memory", load_skill: "Getting the playbook",
    more_tools: "Getting more abilities", library_add: "Saving to your library", library_search: "Searching your library",
    discover: "Checking developer sites", read_feed: "Reading the feed", project_inspect: "Inspecting the project",
    page_inspect: "Inspecting the page", server_setup: "Preparing your server setup" };
  const stepLabel = (name, args) => STEP_FALLBACK[name] || String(name || "step").replace(/^mcp__\w+?__/, "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  function stepCard(ev) {
    const label = ev.label || stepLabel(ev.name, ev.args);
    const file = argSummary(ev.args);
    const d = h("details", { class: "step run", dataset: { id: ev.id } },
      h("summary", null,
        h("span", "ico", iconNode(TOOL_ICONS[ev.name] || "wrench")),
        h("span", "nm", label),
        file ? h("span", "arg", file) : null,
        h("span", "st", h("span", { class: "spin", "aria-label": "running" })),
        h("span", "chev", iconNode("chev"))),
      h("div", "body", h("div", "lab", "Details"), h("pre", null, pretty(ev.args)), h("div", "out")));
    return d;
  }
  function setStepStatus(card, cls, node) {
    card.classList.remove("run", "ok", "bad", "wait"); card.classList.add(cls);
    $(".st", card).replaceChildren(...(Array.isArray(node) ? node : [node]));
  }
  // ctx: { el, tid, live, steps:[], provider, model, switched:[] }
  // ---------------------------------------------------------------- output file cards
  // Every file the agent made shows as a card under the answer: icon, name, type, size, a check mark when
  // Mewlith opened it successfully, and Preview / Open / Save as (Download in a browser) / Show in folder.
  // Open / Show in folder / Save as act on the computer running Mewlith, so they only show for a local client.
  const RUNNABLE_EXT = /\.(exe|com|bat|cmd|ps1|psm1|vbs|vbe|js|jse|wsf|wsh|msi|msp|scr|pif|cpl|hta|jar|lnk|url|reg|inf|msc|sh|bash|zsh|command|app|pkg|dmg|scpt|applescript|desktop|run|bin|appimage|deb|rpm|py|pyw|rb|pl|php|iso|img|vhdx?|docm|dotm|xlsm|xltm|xlsb|pptm|potm|ppsm|dll|so|dylib)$/i;
  const PREVIEW_EXT = /\.(png|jpe?g|gif|webp|pdf|docx?|odt|rtf|xlsx?|ods|pptx?|odp|md|markdown|txt|log|csv|tsv|json)$/i;
  const FILE_TYPES = [[/\.(pptx?|odp|pptm)$/i, "Slides", "slides"], [/\.(docx?|odt|rtf|docm)$/i, "Document", "file"],
    [/\.(xlsx?|ods|xlsm)$/i, "Spreadsheet workbook", "sheet"], [/\.(csv|tsv)$/i, "Table (CSV)", "sheet"], [/\.pdf$/i, "PDF", "file"],
    [/\.(png|jpe?g|gif|webp|bmp|svg)$/i, "Image", "image"], [/\.(mp4|mov|webm|mkv)$/i, "Video", "play"], [/\.(mp3|wav|m4a|ogg|flac)$/i, "Audio", "volume"],
    [/\.(md|markdown)$/i, "Markdown", "file"], [/\.(txt|log)$/i, "Text", "file"], [/\.(zip|7z|gz|tar|rar)$/i, "Archive", "archive"],
    [/\.(html?|css|js|ts|py|json|xml|ya?ml)$/i, "Code", "code"]];
  function fileType(name) {
    for (const [re, label, ico] of /** @type {any[]} */ (FILE_TYPES)) if (re.test(name)) return { label, ico };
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
    const status = f.verified === true && f.type && f.type !== "file"
      ? h("span", { class: "out-ok", title: "Mewlith opened this file and it is valid" }, iconNode("check"), " Checked")
      : bad ? h("span", { class: "out-bad", title: f.problem || "" }, iconNode("alert"), " " + (f.problem || "Does not open")) : null;
    const href = `/api/files/download?path=${encodeURIComponent(f.path)}`;
    const outBtn = (action, ico, label, hidden = false) =>
      h("button", { type: "button", class: "btn sm", dataset: { out: action }, hidden }, iconNode(ico), " " + label);
    card.replaceChildren(
      h("div", { class: "out-ico", "aria-hidden": "true" }, iconNode(t.ico)),
      h("div", "out-meta",
        h("button", { type:"button", class:"out-name btn sm out-open", title: name }, name),
        h("div", "out-sub", h("span", null, t.label), f.bytes != null ? h("span", null, fmtBytes(f.bytes)) : null, status),
        h("div", "out-path", h("code", null, f.path))),
      h("div", "out-actions",
        PREVIEW_EXT.test(name) ? outBtn("preview", "eye", "Preview") : null,
        outBtn("open", RUNNABLE_EXT.test(name) ? "shield" : "external", "Open", true),
        h("a", { class: "btn sm", dataset: { out: "download" }, href, download: name }, iconNode("download"), " Download"),
        outBtn("save", "download", "Save as…", true),
        outBtn("reveal", "folder", "Show in folder", true)));
    $(".out-path", card).appendChild(mwCopyBtn({ getText: () => f.path, label: "file path", small: true, cls: "out-copy" }));
    card.querySelector(".out-open")?.addEventListener("click", () => shell.openPreview(f.path,{name,bytes:f.bytes??null}));
    card.querySelector('[data-out="preview"]')?.addEventListener("click", () => shell.openPreview(f.path, { name, bytes: f.bytes ?? null }));
    for (const a of ["open", "save", "reveal"]) card.querySelector(`[data-out="${a}"]`).addEventListener("click", (e) => fileAction(f.path, a, e.currentTarget));
    fileActions().then((cap) => {
      $('[data-out="open"]', card).hidden = !cap.open;
      $('[data-out="reveal"]', card).hidden = !cap.reveal;
      // Desktop app: the computer's own Save dialog (WebView downloads have no "Save as"). Browser: a normal download.
      const desk = !!(cap.local && cap.desktop);
      $('[data-out="save"]', card).hidden = !desk;
      $('[data-out="download"]', card).hidden = desk;
    });
    return card;
  }
  async function restoreManagedArtifacts(id) {
    let cursor=null;
    try {
      do {
        const result=await api(`/api/conversations/${encodeURIComponent(id)}/artifacts?limit=100`+(cursor?"&after_id="+encodeURIComponent(cursor):""));
        if(state.cur?.id!==id)return;
        for(const item of result.items||[]) renderManagedArtifact(item);
        cursor=result.next_id;
      } while(cursor);
    } catch { /* Experimental route disabled or not available. Legacy cards remain. */ }
  }
  function renderManagedArtifact(a) {
    if(!a||a.scope_id!==state.cur?.id||typeof a.artifact_id!=="string"||!$("#thread"))return;
    if(!/^[a-f0-9]{32}$/.test(a.artifact_id))return;
    let box=$("#managed-artifacts");
    if(!box) {
      box=h("section",{id:"managed-artifacts",class:"out-files","aria-label":"Managed files"},h("div","out-head",iconNode("folder")," ",h("b",null,"Managed files")),h("div",{class:"out-list",role:"list"}));
      $("#thread").appendChild(box);
    }
    const host=$(".out-list",box);
    let card=$$("[data-managed-artifact]",host).find(c=>c.dataset.managedArtifact===a.artifact_id);
    if(card&&Number(card.dataset.updated)>Number(a.updated))return;
    if(!card){card=h("div",{class:"out-card",role:"listitem",dataset:{managedArtifact:a.artifact_id}});host.appendChild(card);}
    card.dataset.updated=String(a.updated);
    const rev=a.revision, ready=a.state==="ready"&&rev?.number>0;
    const studioSources = new Set(["document_create","document_export","spreadsheet_export","invoice_export","visual_export","visual_document_export","commercial_export","finance_export","research_export","invoice_record_export","director_render","developer_research_zip"]);
    const status=ready?(studioSources.has(a.source_tool)?"Studio export · ":"")+"Verified bytes · revision "+rev.number:a.state==="generating"?"Generating"+(a.progress==null?"":" "+a.progress+"%"):a.state==="failed"?"File generation failed":"Cancelled";
    const open=h("button",{type:"button",class:"out-name out-open",disabled:!ready},a.name);
    if(ready)open.addEventListener("click",()=>shell.openManagedPreview(a.scope_id,a.artifact_id,rev.number,a.name,rev.byte_size));
    const url=`/api/conversations/${encodeURIComponent(a.scope_id)}/artifacts/${encodeURIComponent(a.artifact_id)}/external-copy?revision=${rev?.number||0}`;
    const save=ready?h("a",{class:"btn sm",href:url,download:"",title:"Save the exact verified revision as a separate copy. Does not open an external app."},iconNode("download")," Save r"+rev.number):null;
    const versions=h("button",{type:"button",class:"btn sm",disabled:!ready||rev?.number<2},"Versions");
    versions.addEventListener("click",async()=>{
      try{
        const data=await api(`/api/conversations/${encodeURIComponent(a.scope_id)}/artifacts/${encodeURIComponent(a.artifact_id)}/revisions`);
        if(!card.isConnected||state.cur?.id!==a.scope_id)return;
        const select=h("select",{class:"input","aria-label":"Select artifact revision"},...data.revisions.map(r=>h("option",{value:r.number},"Revision "+r.number)));
        select.value=String(rev.number);
        select.addEventListener("change",()=>{
          const selected=data.revisions.find(r=>String(r.number)===select.value);
          if(!selected||!save)return;
          save.href=`/api/conversations/${encodeURIComponent(a.scope_id)}/artifacts/${encodeURIComponent(a.artifact_id)}/external-copy?revision=${selected.number}`;
          save.replaceChildren(iconNode("download")," Save r"+selected.number);
        });
        const show=h("button",{type:"button",class:"btn sm"},"Open revision");
        show.onclick=()=>{const selected=data.revisions.find(r=>String(r.number)===select.value);if(selected)shell.openManagedPreview(a.scope_id,a.artifact_id,selected.number,a.name,selected.byte_size);};
        versions.replaceWith(select,show);
      }catch(e){toast("Revision history unavailable: "+e.message,"warn");}
    });
    card.replaceChildren(h("div","out-ico",iconNode(fileType(a.name).ico)),h("div","out-meta",open,h("div","out-sub",status,ready?" · "+fmtBytes(rev.byte_size):"")),h("div","out-actions",save,ready&&rev.number>1?versions:null));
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
    box.replaceChildren(
      h("div", "out-head", iconNode("folder"), " ", h("b", null, "Files made"), " ", h("span", "muted", String(list.length))),
      h("div", { class: "out-list", role: "list" }));
    const host = $(".out-list", box);
    for (const f of list) if (f?.path) host.appendChild(outputCard(f));
  }

  return { drawWorkbenchRail, drawFileIdeas, openConv, renderTitle, renderChat, scrollDown, openWorkspaceFile, clearHero, ensureThread, addUser, addBot, stepCard, setStepStatus, renderOutputFiles, renderManagedArtifact, pretty, stepLabel };
}

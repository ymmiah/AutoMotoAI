// @ts-check
// Settings page shell (MEW-02): sections, appearance, folders and
// connectors. Provider order lives in app-settings-providers.js, Offline AI
// in app-settings-offline.js, AI models/Free/Video in app-settings-models.js.
import { configureOrb, orbSetting, rememberOrbSetting } from "./orb-bridge.js";
import { $, $$, h, frag, iconNode, statusPillNode, recPillNode, optionNode } from "./app-dom.js";
import { enterpriseSection } from "./app-settings-enterprise.js";
import { state, PAGES, BRAND, BRAND_SHORT, VERSION, HOSTED, isMac, keys } from "./app-state.js";

/** @param {any} ctx late-bound helpers @returns {any} */

export function createSettings(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const page = (...a) => ctx.page(...a);
  const saveSetting = (...a) => ctx.saveSetting(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const applyTheme = (...a) => ctx.applyTheme(...a);
  const cacheTheme = (...a) => ctx.cacheTheme(...a);
  const applyLayout = (...a) => ctx.applyLayout(...a);
  const drawModels = (...a) => ctx.drawModels(...a);
  const drawFree = (...a) => ctx.drawFree(...a);
  const drawMedia = (...a) => ctx.drawMedia(...a);
  const drawOffline = (...a) => ctx.drawOffline(...a);
  const wireProviders = (...a) => ctx.wireProviders(...a);
  const ACCENTS = ctx.ACCENTS; // array, set by app-settings-models before this factory runs
  const provAboutNode = (...a) => ctx.provAboutNode(...a);
  const publicLinkNode = (...a) => ctx.publicLinkNode(...a);
  const introModule = (...a) => ctx.introModule(...a);
  const introCtx = (...a) => ctx.introCtx(...a);
  const replayIntro = (...a) => ctx.replayIntro(...a);
  const openWhatsNew = (...a) => ctx.openWhatsNew(...a);
  const refreshStatus = (...a) => ctx.refreshStatus(...a);
  const STATUS_LABEL = (...a) => ctx.STATUS_LABEL(...a);
  PAGES.settings = async () => {
    const shellAt = performance.now();
    const s = state.settings || {
      approval_mode: "", default_mode: state.mode || "agent", effective_approval_mode: "ask",
      theme: document.documentElement.dataset.theme || "midnight",
      layout: document.documentElement.dataset.layout || "centred",
      accent: "#7C3AED",
      allowed_roots: [], provider_order: [], offline: false,
    };
    const st = { providers: state.providers || [] };
    // Server wins: s is the settings object from GET /api/state. The
    // localStorage theme/layout cache is pre-paint only, never read here.
    const theme = s.theme || "midnight";
    const layout = s.layout || "centred";
    const accent = s.accent || null;
    const k = keys();
    const mod = isMac ? "⌘" : "Ctrl";
    const skel = (id) => h("div", { id, class: "skel-block", "aria-busy": "true", "aria-live": "polite" },
      h("div", "skel"), h("div", "skel"), h("div", "skel short"));
    const panel = (name, title, ...children) => h("section",
      { class: "set-panel", dataset: { setPanel: name }, tabindex: "-1", ...(name === "offline" ? { id: "offlineCard" } : {}),
        ...(name === "models" ? { id: "modelsCard" } : {}), hidden: name !== "assistant" },
      h("h3", null, title), ...children);
    const seg = (id, label, options) => h("div", { class: "seg", role: "radiogroup", "aria-label": label, id }, options);
    const segField = (help, title, label, control) =>
      h("div", { class: "field", dataset: { help }, title }, h("span", null, label), control);
    const switchRow = (id, title, hint) => h("label", "switch-row",
      h("span", null, h("b", null, title), h("span", "set-hint", hint)),
      h("input", { type: "checkbox", id }));
    const navBtn = (name, label) => h("button",
      { type: "button", dataset: { set: name }, ...(name === "assistant" ? { "aria-current": "page" } : {}) }, label);
    page("Settings", "Saved on this computer. Keys you paste in AI providers last for this tab only.",
      h("div", "settings",
        h("nav", { class: "set-nav", "aria-label": "Settings sections" },
          navBtn("assistant", "Assistant"),
          HOSTED ? null : navBtn("models", "AI models"),
          HOSTED ? null : navBtn("offline", "Offline AI"),
          navBtn("look", "Appearance"), navBtn("folders", "Folders"),
          navBtn("providers", "AI providers"), HOSTED ? null : navBtn("phone", "Phone"), navBtn("more", "More")),
        h("div", "set-main",
          panel("assistant", "Assistant",
            h("p", "set-lead", "You write the request. Mewlith does the files, research and steps, and asks before anything risky."),
            h("div", "set-now", h("span", null, "Approval"), " ", statusPillNode(s.effective_approval_mode),
              h("span", null, "Chat"), " ", h("b", null, "One box")),
            h("label", { class: "field", dataset: { help: "approval" },
              title: "Ask stops before a risky step. Read-only looks but does not change files. Auto-approve skips the question. Passwords and system folders stay blocked." },
              h("span", null, "Approval"),
              h("select", { class: "input", id: "apprSel" },
                [["", "Default (ask, unless MEWLITH_APPROVAL is set)"], ["ask", "Ask before risky steps"],
                 ["readonly", "Read-only"], ["auto", "Auto-approve risky steps"]]
                  .map(([v, l]) => optionNode(v, l, (s.approval_mode || "") === v ? { selected: true } : {}))),
              h("span", "set-hint", "Blocked commands never run. Network tools refuse private and local addresses.")),
            h("div", { class: "field", dataset: { help: "new-chats" },
              title: "One chat box answers questions and does the steps. Risky steps still ask first." },
              h("span", null, "Chat"),
              h("p", "set-hint", "One chat box. A question gets an answer. A task does the steps, and risky steps still ask first."))),
          HOSTED ? null : panel("offline", "Offline AI",
            h("p", { class: "set-lead", dataset: { help: "offline-ai" },
              title: "Download a model once. After that it answers with no internet and no extra program to install." },
              `A model on this computer, using the engine built into ${BRAND_SHORT}. No API key, and no Ollama or Python install. With Offline only on, cloud models and web tools stay off. `,
              h("a", { href: "#/help" }, "How it works")),
            skel("offlineBody")),
          panel("look", "Appearance",
            h("p", "set-lead", "Theme, layout and accent for this computer."),
            segField("theme", "Midnight, Cloud, Electric Violet, or the same theme as your system.", "Theme",
              seg("themeSeg", "Theme", [["midnight", "moon", "Midnight"], ["cloud", "sun", "Cloud"],
                ["violet", "sparkle", "Electric Violet"], ["system", "monitor", "System"]]
                .map(([v, i, l]) => h("button", { type: "button", role: "radio", dataset: { v }, "aria-checked": String(theme === v) },
                  iconNode(i), h("span", "lbl", l))))),
            segField("layout", "Centred keeps the single-column home. Workbench adds a right rail with your tasks and approvals.", "Layout",
              seg("layoutSeg", "Layout", [["centred", "Centred"], ["workbench", "Workbench"]]
                .map(([v, l]) => h("button", { type: "button", role: "radio", dataset: { v }, "aria-checked": String(layout === v) }, l)))),
            segField("accent", "Highlight colour for buttons and the open chat.", "Accent",
              h("div", { class: "swatches", id: "swatches" },
                ACCENTS.map((c) => h("button", { type: "button", class: "swatch", style: `background:${c}`,
                  dataset: { c }, "aria-label": `Accent ${c}`, "aria-pressed": String(c === accent) })),
                h("input", { type: "color", id: "accentPick", value: accent || "", "aria-label": "Custom accent colour" }))),
            h("div", { class: "set-block", id: "introSettings", dataset: { help: "intro" },
              title: "A short welcome animation on first launch and after an update, then a tour of what changed." },
              h("h4", null, "Welcome animation"),
              switchRow("introOnUpdates", "Play intro on updates", "A short animation after each update, then a few cards about what changed."),
              switchRow("introSound", "Intro sound", "A short original tune. You can also mute it while the intro plays."),
              h("div", "row",
                h("button", { type: "button", class: "btn sm", id: "introReplay" }, "Replay intro"),
                h("button", { type: "button", class: "btn sm", id: "whatsNewOpen" }, "Show what's new"))),
            h("div", { class: "set-block", id: "orbSettings", dataset: { help: "orb" },
              title: "The AutoMoto and Mew orb that moves while the assistant works, listens or reads aloud." },
              h("h4", null, "Assistant animation"),
              switchRow("orbEnabled", "Animated assistant orb",
                "AutoMoto's sphere and Mew's ring move while a reply is being worked on, and follow your voice when you use voice typing or read aloud."))),
          panel("folders", "Folders",
            h("p", "set-lead", "The assistant works in its sandbox folder. Add a project folder it may also use. Anything outside the sandbox still asks first. Secrets stay blocked: ",
              h("code", null, "~/.ssh"), ", ", h("code", null, ".env"), " files, keychains, browser profiles and system folders."),
            h("div", { id: "rootList" }),
            h("form", { id: "rootForm", class: "row" },
              h("input", { class: "input", name: "p", placeholder: "C:\\Users\\me\\code\\project", "aria-label": "Folder path" }),
              h("button", { class: "btn sm primary", type: "submit" }, "Add folder"))),
          HOSTED ? null : panel("models", "AI models",
            h("p", "set-lead", "Choose which AI does each job. On this computer comes first (built-in, Ollama, LM Studio), then free cloud tiers; if one does not answer, the next is tried."),
            skel("modelsBody")),
          panel("providers", "AI providers",
            h("p", "set-lead", "Auto tries this list from the top and moves on when a provider errors.",
              HOSTED ? null : frag(" To pick the AI for each job, open ",
                h("a", { href: "#", dataset: { gotoSet: "models" } }, "AI models"), ".")),
            HOSTED ? null : h("div", { class: "set-block free-group", id: "freeGroup" },
              h("h4", null, iconNode("star"), " Free AI (Mewlith router)"),
              h("p", "set-hint", "Your main cloud option: add your own free keys and Mewlith moves between them when one runs out."),
              h("p", "set-hint", "If a website doesn’t open, use the copy icon next to its link and paste the address into your browser."),
              skel("freeBody")),
            HOSTED ? null : h("div", { class: "set-block media-group", id: "mediaGroup" },
              h("h4", null, iconNode("play"), " Video & media"),
              h("p", "set-hint", "Everything Make a video uses, stage by stage: provider, model, where it runs, the key it needs, its licence and a Test button. Each video can override these in Make a video."),
              skel("mediaBody")),
            h("div", "set-block",
              h("div", { class: "rec-card", id: "recSetup" },
                h("h4", null, iconNode("star"), " Recommended setup"),
                h("ol", null,
                  h("li", null, h("b", null, "Offline AI"), " first: free, private, works with no internet. ",
                    h("a", { href: "#", dataset: { gotoSet: "offline" } }, "Set it up")),
                  h("li", null, h("b", null, "Free AI (Mewlith router)"),
                    ": add your own free keys (Gemini, Groq, OpenRouter…) in the card above. Mewlith switches between them when one runs out."),
                  h("li", null, h("b", null, "Your other providers"), ". Paid ones are only used if you allow it.")),
                h("div", "row",
                  h("button", { type: "button", class: "btn sm primary", id: "orderRecommended" }, iconNode("check"), " Use recommended order"),
                  h("span", "muted small", "Applies and saves the order below. Keys stay on this computer."))),
              h("div", "prov-head",
                h("h4", { dataset: { help: "provider-order" }, title: "Auto tries this list from the top and moves on when a provider errors." },
                  "Your providers, in the order Auto tries them"),
                h("button", { type: "button", class: "btn sm primary", id: "testAll" }, iconNode("check"), " Test all")),
              h("p", "set-hint", "Drag the handle or use the arrows to change the order. Test sends one tiny request."),
              h("div", { id: "orderList", role: "list", "aria-label": "Provider order" }),
              h("details", { class: "prov-more", id: "provMore" },
                h("summary", null, "Add more providers"),
                h("p", "set-hint", "These have no key yet. Free ones can be added in Free AI (Mewlith router) above; others take a key below."),
                h("div", { id: "moreList" })),
              h("div", "row",
                h("button", { type: "button", class: "btn primary sm", id: "orderSave" }, "Save order"),
                h("button", { type: "button", class: "btn sm", id: "orderReset" }, "Reset to default order"),
                h("span", { class: "muted small", id: "testAllOut", "aria-live": "polite" }))),
            h("div", "set-block",
              h("h4", { dataset: { help: "provider-keys" }, title: "Used until you close this window. Not written to disk." }, "Keys for this tab"),
              h("p", "set-lead", "Kept in this tab only, sent with each request, and wiped when the tab closes. A key in ",
                h("code", null, ".env"), " works without this."),
              h("form", { id: "keyForm" },
                st.providers.filter((p) => !p.local).flatMap((p) => [
                  h("label", "field key-field",
                    h("span", "key-label", p.label + " ", recPillNode(p), " ",
                      h("span", "pill", p.free_tier ? "Free tier" : "Paid"),
                      p.configured ? frag(" ", statusPillNode("on")) : null),
                    provAboutNode(p.id),
                    h("input", { class: "input", type: "password", name: p.id, autocomplete: "off",
                      placeholder: p.configured ? "configured (leave blank)" : "paste key", value: k[p.id] || "" })),
                  publicLinkNode(p.signup_url, "Get " + p.label + " API key"),
                ]),
                h("div", "row",
                  h("button", { class: "btn primary", type: "submit" }, "Use keys for this tab"),
                  h("button", { type: "button", class: "btn danger", id: "forgetKeys" }, "Forget keys")))),
            HOSTED ? null : h("div", { class: "set-block", dataset: { help: "test-keys" },
              title: "One tiny request per model, so you can see which ones answer." },
              h("h4", null, "Test keys"),
              h("p", "set-lead", `One tiny request to every model ${BRAND_SHORT} may use. Models the key cannot see are skipped for an hour.`),
              h("div", "row", h("button", { type: "button", class: "btn sm primary", id: "doctorRun" }, "Test keys")),
              h("div", { id: "doctorOut", "aria-live": "polite" }))),
          HOSTED ? null : panel("phone", "Phone",
            h("p", "set-lead", "Use Mewlith from your phone browser on the same Wi-Fi, until the app is ready. Chat, Files and every editor work the same. Off unless you turn it on."),
            h("div", "set-block", h("div", { id: "lanBox" }, "Open this section to check phone access."))),
          panel("more", "More",
            h("div", "set-block",
              h("h4", { dataset: { help: "connectors" }, title: "Optional sign-in to another service. Each action still asks first." }, "Connectors"),
              h("p", "set-lead", "Official servers where they exist. Remote ones sign in with OAuth in your browser on first use. Tokens stay in ",
                h("code", null, ".env"), " and are never shown here. Each connector tool asks before it runs."),
              h("div", { id: "connList", class: "muted" }, "Open this section to load connectors."),
              h("div", "row", h("button", { type: "button", class: "btn sm", id: "connReload" }, "Reconnect now"))),
            h("div", "set-block",
              h("h4", { dataset: { help: "advanced-tools" }, title: "The assistant picks tools. This list is only for looking under the hood." }, "For developers"),
              h("p", "set-lead", `${BRAND_SHORT} picks the tools and skills for each request. Open these only to look under the hood.`),
              h("div", "row",
                h("a", { class: "btn sm", href: "#/tools" }, "Tools"),
                h("a", { class: "btn sm", href: "#/skills" }, "Skills"))),
            h("div", "set-block",
              h("h4", null, "About"),
              h("p", null, `${BRAND} v${VERSION}`),
              h("p", "muted", "Made by Yasin Mohammed Miah, Student of BCU, BSc Computing Top-Up (Hons) · ",
                h("a", { href: "https://github.com/ymmiah", target: "_blank", rel: "noopener" }, "GitHub"), " · ",
                h("a", { href: "https://linkedin.com/in/ymmiah", target: "_blank", rel: "noopener" }, "LinkedIn"), " · ",
                h("a", { href: "https://ymmiah.com", target: "_blank", rel: "noopener" }, "ymmiah.com")),
              h("dl", "kv",
                h("dt", null, h("kbd", null, `${mod}+K`)), h("dd", null, "Command palette"),
                h("dt", null, h("kbd", null, `${mod}+N`)),
                h("dd", null, "New chat (in Chrome use ", h("kbd", null, `${mod}+Shift+O`), ")"),
                h("dt", null, h("kbd", null, `${mod}+B`)), h("dd", null, "Toggle sidebar"),
                h("dt", null, h("kbd", null, "Enter")),
                h("dd", null, "Send · ", h("kbd", null, "Shift+Enter"), " new line"),
                h("dt", null, h("kbd", null, "Esc")), h("dd", null, "Stop a run / close dialogs")),
            enterpriseSection(ctx))))));
    window.__mewlithSettingsShellMs = Math.round(performance.now() - shellAt);
    if(!HOSTED){
      const look=$('[data-set-panel="look"]');
      api("/api/local/mewpet-preview").then(cap=>{
        if(cap?.enabled===true && look?.isConnected){
          look.append(h("div","set-block",h("h4",null,"MewPet companion (preview)"),
            h("p","set-hint","Try a resizable desktop concept. No real desktop access."),
            h("a",{class:"btn sm",href:"#/mewpet"},"Open MewPet preview")));
        }
      }).catch(()=>{});
    }
    const drawLan = async () => {
      const box = $("#lanBox"); if (!box) return;
      let st; try { st = await api("/api/lan/status"); } catch (e) { box.textContent = e.message; return; }
      const kids = [];
      kids.push(h("label", "switch-row",
        h("span", null, h("b", null, "Phone access on this Wi-Fi"),
          h("span", "set-hint", "Only paired phones from private network addresses. Do not forward ports or use a reverse proxy.")),
        h("input", { type: "checkbox", id: "lanOn", ...(st.enabled ? { checked: "" } : {}) })));
      if (st.enabled) {
        kids.push(h("p", "set-hint", "Warning: use your trusted home Wi-Fi only. The connection is not encrypted. Anyone with the code can use Mewlith as you until you remove their phone."));
        kids.push(h("p", null, st.addresses.length
          ? `On your phone open: ${st.addresses.map((a) => `http://${a}:${st.port}/pair`).join("  or  ")}`
          : "No Wi-Fi address found. Connect this computer to Wi-Fi, then reopen this section."));
        kids.push(h("p", "set-hint", "If the page does not open, restart with: mewlith serve --lan"));
        kids.push(h("div", "row", h("button", { type: "button", class: "btn", id: "lanPair" }, "Show pairing code")));
        kids.push(h("div", { id: "lanPairBox", "aria-live": "polite" }));
        for (const d of st.devices) {
          kids.push(h("div", "row", h("span", null, d.name),
            h("button", { type: "button", class: "btn sm", dataset: { revoke: d.id } }, "Remove phone")));
        }
      }
      box.replaceChildren(...kids);
      $("#lanOn").onchange = async (e) => {
        if (e.target.checked && !(await confirmDialog("Let paired phones on this Wi-Fi use Mewlith as you? Only turn this on on a network you trust.", { ok: "Turn on" }))) { e.target.checked = false; return; }
        await api("/api/lan/enable", { enabled: e.target.checked }); drawLan();
      };
      const pairBtn = $("#lanPair");
      if (pairBtn) pairBtn.onclick = async () => {
        const r = await api("/api/lan/pairing", {});
        const pb = $("#lanPairBox"); pb.replaceChildren();
        if (r.qr_svg) { const img = h("img", { alt: "Pairing QR code", width: "220", height: "220" });
          img.src = "data:image/svg+xml;utf8," + encodeURIComponent(r.qr_svg); pb.append(img); }
        pb.append(h("p", null, "Scan with your phone camera, or type this code: ",
          h("b", { style: "font-size:28px;letter-spacing:4px" }, r.code)),
          h("p", "set-hint", "Code works once and expires in 10 minutes."),
          ...(r.urls || []).map((u) => h("p", null, h("code", null, u))));
      };
      box.querySelectorAll("[data-revoke]").forEach((b) => { b.onclick = async () => {
        await api(`/api/lan/revoke/${b.dataset.revoke}`, {}); toast("Phone removed"); drawLan(); }; });
    };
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
    if (savedPanel === "phone" && !HOSTED) drawLan();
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
      if (b.dataset.set === "phone") drawLan();
      $(`[data-set-panel="${CSS.escape(b.dataset.set)}"]`)?.focus();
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
    wireProviders(s, st);
    const roots = [...(s.allowed_roots || [])];
    const drawRoots = () => {
      $("#rootList").replaceChildren(...(roots.length ? roots.map((r, i) =>
        h("div", "order-item", h("span", "nm", h("code", null, r)),
          h("button", { class: "icon-btn sm", dataset: { rm: i }, "aria-label": `Remove ${r}` }, iconNode("trash"))))
        : [h("div", { class: "muted", style: "font-size:13px" }, "Only the sandbox folder.")]));
      $$("#rootList [data-rm]").forEach((b) => b.onclick = async () => { const keep = roots.filter((_, i) => i !== +b.dataset.rm); if (await saveSetting({ allowed_roots: keep })) { roots.splice(0, roots.length, ...keep); drawRoots(); toast("Folder removed"); } });
    };
    drawRoots();
    $("#rootForm").onsubmit = async (e) => {
      e.preventDefault(); const v = String(new FormData(e.target).get("p") || "").trim(); if (!v) return;
      if (await saveSetting({ allowed_roots: [...roots, v] })) { const fresh = await api("/api/settings"); roots.splice(0, roots.length, ...(fresh.allowed_roots || [])); drawRoots(); e.target.reset(); toast("Folder added"); }
    };
    if (savedPanel === "offline") drawOffline();
    const drawConns = async () => {
      try {
        const d = await api("/api/connectors");
        $("#connList").classList.remove("muted");
        $("#connList").replaceChildren(
          ...d.connectors.map((c) => h("div", "order-item",
            h("span", "nm",
              h("b", null, c.name), " ", h("span", "pill", c.vendor), " ",
              h("span", "pill", c.transport), " ",
              h("span", `pill st-${c.status}`, STATUS_LABEL[c.status] || c.status),
              c.enabled ? frag(" ", statusPillNode("on")) : null,
              h("br"),
              h("span", { class: "muted", style: "font-size:12.5px" }, c.note,
                c.missing_env.length ? frag(" Needs ", h("code", null, c.missing_env.join(", ")), " in .env.") : null,
                " ", h("a", { href: c.docs, target: "_blank", rel: "noopener" }, "docs"))),
            h("button", { class: "btn sm" + (c.enabled ? "" : " primary"),
              dataset: { cid: c.id, act: c.enabled ? "disable" : "enable" } }, c.enabled ? "Disable" : "Enable"))),
          ...(d.errors?.length ? [h("pre", "muted", d.errors.join("\n"))] : []));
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

  return {  };
}

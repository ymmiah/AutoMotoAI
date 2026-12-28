// @ts-check
// Composer and sending (MEW-02): attachments, uploads, agent/chat send,
// the Doctor error card and stopping a run.
import { $, $$, h, iconNode, setIcon } from "./app-dom.js";
import { mwToolbar, mwCopyBtn } from "./ui-kit.js";
import { state, HOSTED, MAX_IMAGES, keys } from "./app-state.js";

/** @param {any} ctx late-bound helpers @returns {any} */

export function createChatComposer(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const mwDialog = (...a) => ctx.mwDialog(...a);
  const dialogContent = (...a) => ctx.dialogContent(...a);
  const copyText = (...a) => ctx.copyText(...a);
  const drawFileIdeas = (...a) => ctx.drawFileIdeas(...a);
  const clearHero = (...a) => ctx.clearHero(...a);
  const addUser = (...a) => ctx.addUser(...a);
  const addBot = (...a) => ctx.addBot(...a);
  const streamTask = (...a) => ctx.streamTask(...a);
  const finishBot = (...a) => ctx.finishBot(...a);
  const loadConvs = (...a) => ctx.loadConvs(...a);
  const renderTitle = (...a) => ctx.renderTitle(...a);
  const refreshBadge = (...a) => ctx.refreshBadge(...a);
  const refreshMe = (...a) => ctx.refreshMe(...a);
  const limitCard = (...a) => ctx.limitCard(...a);
  const limitText = (...a) => ctx.limitText(...a);
  const activeRun = (...a) => ctx.activeRun(...a);
  const setActiveRun = (...a) => ctx.setActiveRun(...a);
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
    setIcon(btn, b ? "stop" : "send");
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
    setBusy(!!activeRun() && activeRun().el.isConnected);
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
    box.replaceChildren(
      ...state.attachments.map((u, i) => h("div", "thumb",
        h("img", { src: u, alt: `attachment ${i + 1}` }),
        h("button", { type: "button", dataset: { i }, "aria-label": `Remove image ${i + 1}` }, iconNode("x")))),
      ...state.files.map((p, i) => h("div", "filechip", iconNode("file"), h("span", null, p.split("/").pop()),
        h("button", { type: "button", dataset: { f: i }, "aria-label": `Remove ${p}` }, iconNode("x")))));
    $$("button[data-i]", box).forEach((b) => b.onclick = () => { state.attachments.splice(+b.dataset.i, 1); renderAttachments(); });
    $$("button[data-f]", box).forEach((b) => b.onclick = () => { state.files.splice(+b.dataset.f, 1); renderAttachments(); drawFileIdeas(); });
  }
  function modelChoice() {
    const v = $("#modelPick")?.value || $("#providerPick")?.value || "auto";
    if (!v || v === "auto") return { prefer: null, model: null };
    const cut = v.indexOf("::");
    return cut === -1 ? { prefer: v, model: null } : { prefer: v.slice(0, cut), model: v.slice(cut + 2) || null };
  }
  function prefer() { return modelChoice().prefer; }
  function chosenModel() { return modelChoice().model; }
  // Ask for output mode for every image-creation request, not only animations.
  // Both file format and editability are selected deliberately; no unwanted variants.
  function requestsVisualCreation(message) {
    return /\b(create|make|generate|design|draw|render|produce|illustrate|build)\b/i.test(message) &&
      /\b(image|picture|photo|artwork|illustration|logo|poster|banner|graphic|infographic|gif|animation|animated|visual|thumbnail|wallpaper)\b/i.test(message);
  }
  function askVisualOutput() {
    return new Promise(resolve => {
      let answered = false;
      const choose = choice => { if (answered) return; answered = true; dlg.close(); resolve(choice); };
      const dlg = mwDialog({ content: dialogContent('<h3>How would you like this image delivered?</h3>'+
        '<p class="muted" style="font-size:13px">Choose one output, not every format. Editable AI artwork starts as a protected image layer; added text and shapes remain separate.</p>'+
        '<div class="vs-choice-grid">'+
        '<button type="button" class="btn" data-output="flat">Single finished image</button>'+
        '<button type="button" class="btn" data-output="layered">Image + editable layers</button>'+
        '<button type="button" class="btn" data-output="gif-flat">Animated GIF only</button>'+
        '<button type="button" class="btn" data-output="gif-layered">Animated GIF + editable layers</button>'+
        '</div><div class="row"><button type="button" class="btn ghost" data-output="cancel">Cancel</button></div>'), label:"Choose image output",onDismiss:()=>{if(!answered)resolve(null);},
         onMount:m=>{ $$("[data-output]",m).forEach(btn=>btn.onclick=()=>choose(btn.dataset.output==="cancel"?null:btn.dataset.output)); } });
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
    const picked = modelChoice();
    if (!HOSTED && state.offline && picked.prefer) {
      const chosen = state.providers.find((p) => p.id === picked.prefer);
      if (chosen && !chosen.local) {
        toast("Offline only is on, so that model stays off. Turn Offline only off in Settings, or choose Auto.", "warn");
        openOfflineSettings(); return;
      }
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
        conv = await api("/api/conversations", { mode: "agent" });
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
    // One chat box: a plain question is answered, and a task still runs assistant steps.
    setBusy(true);
    try {
      const r = await api("/api/agent", { conversation_id: conv.id, message, keys: keys(), prefer: picked.prefer, model: picked.model, client: "web" });
      state.running.set(conv.id, r.task_id);
      loadConvs().then(renderTitle); refreshBadge();
      await streamTask(r.task_id, el, conv.id);
    } catch (e) {
      if (e.status === 429 && e.data?.detail?.quota) { el.remove(); limitCard(e.data.detail); }
      else if (e.errorInfo || e.data?.error_info) renderDoctorErrorCard(el, e.errorInfo || e.data.error_info, e.message);
      else finishBot(el, `✗ ${e.message}`, {}, { error: true });
      setBusy(false);
    }
    refreshMe();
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
    ans.replaceChildren(h("div", { class: "doctor-err-card", dataset: { errorCode: info.code || "unknown" } },
      h("div", "doctor-err-head",
        h("span", { class: "doctor-dot", dataset: { state: "bad" }, "aria-hidden": "true" }),
        h("b", null, info.title || "Error"),
        h("code", "doctor-err-code", info.code || "error")),
      h("p", "doctor-err-cause", info.cause || fallbackMessage || ""),
      info.detail && info.detail !== info.cause
        ? h("details", "doctor-err-details", h("summary", null, "Diagnostic details"), h("pre", null, info.detail)) : null,
      h("div", "doctor-err-actions",
        h("button", { type: "button", class: "btn sm", dataset: { errFix: info.fix_id || "" } },
          iconNode("shield"), info.fix_label ? `Fix: ${info.fix_label}` : "Fix with Doctor"),
        h("button", { type: "button", class: "btn sm", dataset: { errCopy: "1" } }, iconNode("copy"), "Copy diagnostics"),
        h("a", { class: "btn ghost sm", href: "#/doctor" }, "Open Doctor")),
      h("div", { class: "doctor-err-status muted small", hidden: true })));
    const fixBtn = $('[data-err-fix]', ans);
    const errActs = $(".doctor-err-actions", ans);
    if (errActs) {
      const fixLabel = fixBtn?.textContent.trim() || "Fix with Doctor";
      errActs.replaceChildren(mwToolbar([
        { label: fixLabel, kind: "primary", onClick: () => fixBtn?.click() },
      ], { label: "Error actions" }), mwCopyBtn({ text: diagText, label: "diagnostics", labelText: "Copy diagnostics", small: true }));
    }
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

  async function stopRun() {
    const ctx = activeRun(); if (!ctx) return;
    $("#sendBtn").disabled = true;
    try { await api(`/api/tasks/${ctx.tid}/cancel`, {}); toast("Stopping after the current step…"); }
    catch (e) { toast(e.message, "bad"); }
  }


  return { autosize, rememberDraft, setBusy, wireComposer, uploadFile, renderAttachments, prefer, chosenModel, openOfflineSettings, send, stopRun };
}

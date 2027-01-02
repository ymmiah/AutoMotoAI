// @ts-check
// Live run rendering (MEW-02): task events, approvals, the finished-answer
// meta row, saved-run replay and task streaming. Dynamic content is built
// as DOM nodes (app-dom.js).
import * as shell from "./shell.js";
import { orbSignal } from "./orb-bridge.js";
import { $, $$, h, frag, iconNode, statusPillNode } from "./app-dom.js";
import { state, BRAND, TOKEN, HOSTED } from "./app-state.js";

/** @param {any} ctx late-bound helpers @returns {any} */

export function createChatRun(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const renderMarkdown = (...a) => ctx.renderMarkdown(...a);
  const copyText = (...a) => ctx.copyText(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const stepCard = (...a) => ctx.stepCard(...a);
  const setStepStatus = (...a) => ctx.setStepStatus(...a);
  const renderOutputFiles = (...a) => ctx.renderOutputFiles(...a);
  const renderManaged = (...a) => ctx.renderManagedArtifact(...a);
  const pretty = (...a) => ctx.pretty(...a);
  const stepLabel = (...a) => ctx.stepLabel(...a);
  const addBot = (...a) => ctx.addBot(...a);
  const scrollDown = (...a) => ctx.scrollDown(...a);
  const autosize = (...a) => ctx.autosize(...a);
  const send = (...a) => ctx.send(...a);
  const prefer = (...a) => ctx.prefer(...a);
  const openOfflineSettings = (...a) => ctx.openOfflineSettings(...a);
  const setBusy = (...a) => ctx.setBusy(...a);
  const sleep = (...a) => ctx.sleep(...a);
  const loadConvs = (...a) => ctx.loadConvs(...a);
  const refreshBadge = (...a) => ctx.refreshBadge(...a);
  const refreshMe = (...a) => ctx.refreshMe(...a);
  const note = (cls, ico, ...children) => h("div", cls, iconNode(ico), " ", ...children);
  function renderEvent(ctx, ev) {
    const steps = $(".steps", ctx.el), st = $(".st-text", ctx.el);
    if(ctx.live && ["artifact.created","artifact.progress","artifact.ready","artifact.revised","artifact.failed","artifact.cancelled"].includes(ev.type)){
      // The durable catalogue is authoritative; never construct a filesystem path from an event.
      renderManaged(ev.artifact);return;
    }
    if (ev.type === "delta") {
      if (!ctx.draft) {
        ctx.draft = h("div", "live-draft");
        ctx.draft.style.whiteSpace = "pre-wrap";
        $(".answer", ctx.el).appendChild(ctx.draft);
      }
      ctx.draft.textContent = (ev.reset ? "" : ctx.draft.textContent) + ev.text;
      if (st) st.textContent = "Writing…";
      scrollDown();
      return;
    }
    // The live text was a draft: a further step replaces it, and finishBot() renders the final answer.
    if (ctx.draft && typeof ctx.draft.remove === "function" && !["model", "verification", "artifacts", "final", "token", "token_reset"].includes(ev.type)) {
      ctx.draft.remove();
      ctx.draft = null;
    }
    const card = () => ev.id && $$(".step", steps).find((c) => c.dataset.id === ev.id);
    switch (ev.type) {
      case "thinking":
        if (typeof ctx.tokenDraft === "string" && ctx.tokenDraft) { ctx.tokenDraft = ""; }
        if (st) st.textContent = ev.step > 1 ? "Continuing…" : "Working on it…";
        break;
      case "token": {
        // Live Agent-mode reply text (final/direct answers stream as the model writes them).
        if (!ctx.live || !ev.text) break;
        // The same streamed text is also delivered as delta events, which paint the live draft.
        // Painting tokens here as well would show the reply twice.
        ctx.tokenDraft = (ctx.tokenDraft || "") + ev.text;
        if (st) st.textContent = "Writing…";
        break;
      }
      case "token_reset": {
        ctx.tokenDraft = "";
        if (!(ctx.draft && typeof ctx.draft.remove === "function")) {
          const ans = $(".answer", ctx.el);
          if (ans && ctx.live) ans.textContent = "";
        }
        break;
      }
      case "model":
        ctx.provider = ev.provider; ctx.model = ev.model; ctx.step = ev.step;
        if (ev.switched?.length) ctx.switched.push(...ev.switched);
        if (ev.switch_note && ctx.live) toast(ev.switch_note);
        break;
      case "say": {
        const n = document.createElement("div"); n.className = "note"; n.appendChild(renderMarkdown(ev.text)); steps.appendChild(n); break;
      }
      case "agents": if (ctx.live) orbSignal({ type: "run-agents", el: ctx.el, agents: ev.team || [ev.lead] }); break;
      case "tool_call": {
        if (ctx.tokenDraft) { ctx.tokenDraft = ""; const a1 = $(".answer", ctx.el); if (a1 && ctx.live && !(ctx.draft && typeof ctx.draft.remove === "function")) a1.textContent = ""; }
        if (ctx.live && ev.agent) orbSignal({ type: "run-step", el: ctx.el, agent: ev.agent });
        const c = stepCard(ev); steps.appendChild(c);
        ctx.steps.push({ id: ev.id, name: ev.name, label: ev.label, cls: "run" });
        if (st) st.textContent = `${ev.label || stepLabel(ev.name, ev.args)}…`;
        break;
      }
      case "approval_needed": {
        const c = card(); if (c) setStepStatus(c, "wait", h("span", "pill waiting_approval", "needs approval"));
        const s = ctx.steps.find((x) => x.id === ev.id); if (s) s.cls = "wait";
        const a = document.createElement("div");
        a.className = "approve"; a.dataset.id = ev.id;
        a.setAttribute("role", "group"); a.setAttribute("aria-label", `Approve ${ev.name}?`);
        const what = (ctx.steps.find((x) => x.id === ev.id) || {}).label || stepLabel(ev.name, ev.args);
        a.append(
          h("div", "ah", iconNode("shield"), ` Allow this: ${what}?`),
          h("div", "why", ev.reason || "This action is marked risky."),
          h("details", "adv", h("summary", null, "Details"), h("pre", null, pretty(ev.args))),
          h("div", "row", ...(ctx.live ? [
            h("button", { class: "btn primary", dataset: { ok: "1" } }, iconNode("check"), " Approve"),
            h("button", { class: "btn", dataset: { ok: "0" } }, iconNode("x"), " Deny"),
            h("span", { class: "muted", style: "font-size:12px" }, "or press A / D"),
          ] : [h("span", "muted", "Waiting…")])));
        steps.appendChild(a);
        if (ctx.live) {
          $$("button", a).forEach((b) => b.onclick = () => answerApproval(ctx, ev.id, b.dataset.ok === "1", a));
          $("button.primary", a).focus({ preventScroll: true });
        }
        if (st) st.textContent = "Waiting for your approval";
        updateInfo(ctx, "waiting_approval");
        break;
      }
      case "approval": {
        const a = $$(".approve", steps).find((x) => x.dataset.id === ev.id);
        if (a) { a.classList.add("done"); $(".row", a).replaceChildren(h("span", ev.approved ? "pill done" : "pill error", ev.approved ? "approved" : "denied")); }
        const c = card(); if (c && ev.approved) setStepStatus(c, "run", h("span", "spin"));
        if (st) st.textContent = ev.approved ? "Approved, running…" : "Denied";
        break;
      }
      case "tool_result": {
        let c = card();
        if (!c) { c = stepCard({ id: ev.id, name: ev.name, args: {} }); steps.appendChild(c); }
        setStepStatus(c, ev.ok ? "ok" : "bad", [
          ev.ms != null ? h("span", { class: "muted", style: "font-size:11px" }, ev.ms < 1000 ? ev.ms + "ms" : (ev.ms / 1000).toFixed(1) + "s") : null,
          iconNode(ev.ok ? "check" : "alert")]);
        $(".out", c).replaceChildren(h("div", "lab", ev.ok ? "Result" : "Error"), h("pre", null, ev.output || ""));
        const s = ctx.steps.find((x) => x.id === ev.id); if (s) s.cls = ev.ok ? "ok" : "bad";
        else ctx.steps.push({ id: ev.id, name: ev.name, cls: ev.ok ? "ok" : "bad" });
        if (st) st.textContent = "Continuing…";
        break;
      }
      case "max_steps": steps.appendChild(note("note warn", "alert", "Step limit reached, summarising.")); break;
      case "quota": steps.appendChild(note("note warn", "clock", ev.text)); refreshMe(); break;
      case "plan": {
        if ($(".plan-note", steps)) break;
        const text = ev.summary || (ev.labels?.length ? `I'll take this from here: ${ev.labels.join(", ")}.` : "");
        if (!text) break;
        const n = note("note plan-note", "sparkle", text);
        steps.appendChild(n);
        if (st) st.textContent = text;
        break;
      }
      case "nudge": steps.appendChild(note("note", "refresh", ev.reason === "unverified" ? "The local model said the work was done before any tool ran. Asking it to call the tool." : "The AI's tool call was broken, asking it to retry properly.")); break;
      case "cancelled": steps.appendChild(note("note warn", "stop", "Stopped by you.")); break;
      case "memory": {
        if (!ev.facts?.length) break;
        steps.appendChild(note("note", "sparkle", `Remembered: ${ev.facts.map((f) => f.text).join(" · ")} `,
          h("a", { href: "#/memory" }, "(edit in Memory)"))); break;
      }
      case "artifacts": {
        if (!ev.files?.length) break;
        renderOutputFiles(ctx.el, ev.files);
        shell.noteFiles(ev.files);
        break;
      }
      case "verify_retry": {
        steps.appendChild(note("note warn verify-note", "shield", "The AI said work was done that no tool confirmed. Mewlith sent it back with the real results.")); break;
      }
      case "verification": {
        const files = ev.files || [];
        if (ev.ok && !files.length) break;
        const n = document.createElement("div"); n.className = "note verify-note" + (ev.ok ? " ok" : " warn");
        n.dataset.verified = ev.ok ? "yes" : "no";
        n.append(iconNode(ev.ok ? "check" : "alert"), " ", ev.ok
          ? `Checked: ${files.filter((f) => f.verified).length} of ${files.length} file${files.length === 1 ? "" : "s"} open correctly.`
          : h("span", null, h("b", null, "Not verified."), " " + (ev.problems || []).slice(0, 3).join(" ")));
        steps.appendChild(n); break;
      }
      case "error": ctx.error = ev.error; break;
    }
    if (ctx.live) { updateInfo(ctx); if (st) orbSignal({ type: "run-label", el: ctx.el, label: st.textContent }); }
    scrollDown();
  }
  const KEYLESS_PUBLIC_IDS = new Set(["keyless", "kilo", "ovh", "llm7", "aihorde", "freeai", "pollinations", "apisfreellm", "flm", "blockrun", "mlvoca"]);
  function providerLabel(id) {
    const hit = (state.providers || []).find((p) => p.id === id);
    return hit?.label || id;
  }
  function metaNode(m) {
    const bits = [];
    if (m.provider) {
      const isPublic = KEYLESS_PUBLIC_IDS.has(String(m.provider).toLowerCase());
      const label = providerLabel(m.provider);
      const modelShort = m.model ? ` · ${String(m.model).split("/").pop()}` : "";
      bits.push(h("span", { class: isPublic ? "meta-provider meta-provider--public" : "meta-provider",
        title: isPublic
          ? `Answered by ${label} (free public AI, no sign-up). Prompts may be logged by the public service.`
          : (m.model || label) },
        label + modelShort,
        isPublic ? h("span", "meta-public-badge", "Free public AI") : null,
        isPublic && !HOSTED ? h("a", { class: "meta-settings-link", href: "#/settings",
          title: "Turn Free public AI on or off in Settings" }, "Settings") : null));
    }
    if (m.steps) bits.push(h("span", null, `${m.steps} step${m.steps === 1 ? "" : "s"}`));
    const fails = m.switched?.length || (m.tried || []).filter((t) => !t.ok).length;
    if (fails) bits.push(h("span", { class: "failover",
      title: (m.switched || (m.tried || []).filter((t) => !t.ok).map((t) => `${t.provider}: ${t.error || ""}`)).join("\n") },
      `failover ×${fails}`));
    if (m.tps) bits.push(h("span", null, `${m.tps} tokens/sec`));
    if (m.mode) bits.push(h("span", null, m.mode === "chat" ? "chat" : "agent"));
    return frag(...bits.flatMap((b, i) => i ? [h("span", "sep", "·"), b] : [b]));
  }
  const fmtWorked = (s) => s < 60 ? `${Math.max(1, Math.round(s))}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
  function retryFrom(el) {
    let prev = el.previousElementSibling;
    while (prev && !prev.classList.contains("user")) prev = prev.previousElementSibling;
    const text = prev ? $(".bubble", prev)?.textContent || "" : "";
    if (!text.trim()) { toast("Nothing to retry here.", "warn"); return; }
    if (state.busy) { toast("Wait for the current reply to finish, or stop it first.", "warn"); return; }
    const ta = $("#composerInput"); if (!ta) return;
    ta.value = text; autosize(); send();
  }
  function finishBot(el, text, meta = {}, { error = false } = {}) {
    const status = $(".st-text", el);
    if (error && status) status.textContent = "Failed";
    orbSignal({ type: "run-end", el });
    const ans = $(".answer", el);
    ans.replaceChildren();
    ans.appendChild(renderMarkdown(text || "(no answer)"));
    if (error) {
      el.classList.add("error");
      $(".plan-note", el)?.remove();
      if (!HOSTED && (state.offline || ["local", "gguf"].includes(prefer()))) {
        const doctor = document.createElement("button");
        doctor.type = "button";
        doctor.className = "btn sm";
        doctor.textContent = "Open Offline AI Doctor";
        doctor.onclick = openOfflineSettings;
        ans.appendChild(doctor);
      }
    }
    const worked = meta.worked !== undefined ? meta.worked : (Date.now() - Number(el.dataset.started || Date.now())) / 1000;
    $(".msg-worked", el)?.remove();
    if (meta.mode === "agent" && worked >= 1 && !error) {
      const w = document.createElement("button");
      w.type = "button"; w.className = "msg-worked linkish";
      w.setAttribute("aria-expanded", "true");
      w.append(iconNode("clock"), h("span", null, `Worked for ${fmtWorked(worked)}`), iconNode("chev_down"));
      w.onclick = () => { const steps = $(".steps", el); const open = steps.hidden; steps.hidden = !open; w.setAttribute("aria-expanded", String(open)); };
      $(".content", el).insertBefore(w, $(".steps", el));
    }
    const when = meta.created ? new Date(meta.created * 1000) : new Date();
    const m = $(".meta", el);
    const maBtn = (name, ico, label, extra = {}) =>
      h("button", { class: "icon-btn sm", dataset: { ma: name }, "aria-label": label, title: label.replace(" answer", ""), ...extra }, iconNode(ico));
    m.replaceChildren(
      h("span", "msg-actions",
        maBtn("copy", "copy", "Copy answer"),
        maBtn("retry", "refresh", "Try again"),
        maBtn("speak", "volume", "Read aloud", { "aria-pressed": "false" }),
        h("span", "msg-more", maBtn("more", "more", "More actions", { title: "More", "aria-haspopup": "menu", "aria-expanded": "false" })),
        h("time", { class: "msg-time", datetime: when.toISOString(), title: when.toLocaleString() },
          when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }))),
      metaNode(meta));
    $('[data-ma="copy"]', m).onclick = (e) => copyText(text || "", e.currentTarget);
    $('[data-ma="retry"]', m).onclick = () => retryFrom(el);
    $('[data-ma="speak"]', m).onclick = (e) => shell.speak(text || "", e.currentTarget);
    $('[data-ma="more"]', m).onclick = (e) => shell.moreMenu(e.currentTarget, [
      { icon: "copy", label: "Copy as Markdown", run: () => copyText(text || "") },
      { icon: "panel", label: "Show run info", run: () => shell.togglePanel(true) },
      { icon: "list", label: $(".steps", el).hidden ? "Show steps" : "Hide steps", run: () => { $(".steps", el).hidden = !$(".steps", el).hidden; } },
    ]);
    scrollDown();
  }
  function renderSavedBot(msg, thread, userCreated) {
    const el = addBot(thread);
    const meta = msg.meta || {};
    const ctx = { el, live: false, steps: [], switched: [] };
    for (const ev of meta.events || []) if (ev.type !== "approval_needed" || (meta.events || []).some((x) => x.type === "approval" && x.id === ev.id)) renderEvent(ctx, ev);
    const text = typeof msg.content === "string" ? msg.content : (msg.content || []).map((p) => p.text || "").join("\n");
    const worked = msg.created && userCreated ? msg.created - userCreated : null;
    finishBot(el, text, { ...meta, created: msg.created, worked, switched: ctx.switched.length ? ctx.switched : undefined }, { error: meta.stopped === "error" });
    if (meta.actions?.length) renderActions(el, meta.actions);
    $$(".step", el).forEach((d) => d.open = false);
    return el;
  }
  function renderActions(el, actions) {
    if (!state.desktop) return;
    for (const a of actions) {
      const box = document.createElement("div");
      box.className = "action-card";
      box.append(iconNode("monitor"), h("b", null, a.tool), h("code", null, JSON.stringify(a.args)),
        h("span", "muted", a.why || ""), h("span", { class: "spacer", style: "flex:1" }),
        h("button", { class: "btn sm primary" }, iconNode("play"), " Run"),
        h("button", { class: "btn sm" }, "Skip"));
      const [run, skip] = $$("button", box);
      run.onclick = async () => {
        if (a.risk !== "safe" && !(await confirmDialog(`Run ${a.tool} on your computer?`, { ok: "Run", danger: false }))) return;
        try { const r = await api("/api/actions/execute", { action: a, confirmed: true }); box.replaceChildren(iconNode(r.ok ? "check" : "alert"), ` ${a.tool}: ${r.output || r.error || (r.ok ? "done" : "failed")}`); }
        catch (e) { toast(e.message, "bad"); }
      };
      skip.onclick = () => box.remove();
      $(".content", el).appendChild(box);
    }
  }

  // ---------------------------------------------------------------- live task streaming
  let activeCtx = null;
  const activeRun = () => activeCtx;
  const setActiveRun = (ctx) => { activeCtx = ctx; };
  async function streamTask(tid, el, convId) {
    const ctx = { el, tid, live: true, steps: [], switched: [], convId };
    activeCtx = ctx;
    orbSignal({ type: "run-start", el, label: $(".st-text", el)?.textContent });
    setBusy(true);
    let since = 0, misses = 0, t = null;
    let sseFailed = false;
    try {
      const headers = { ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}) };
      const resp = await fetch(`/api/tasks/${tid}/stream?since=${since}`, { credentials: "same-origin", headers });
      if (resp.ok && resp.body) {
        const reader = resp.body.getReader();
        const dec = new TextDecoder();
        let buf = "";
        while (true) {
          const step = await reader.read();
          if (step.done) break;
          buf += dec.decode(step.value, { stream: true });
          const parts = buf.split("\n\n");
          buf = parts.pop() || "";
          for (const part of parts) {
            const line = part.split("\n").find((item) => item.startsWith("data:"));
            if (!line) continue;
            t = JSON.parse(line.slice(5).trim() || "{}");
            for (const ev of t.events || []) renderEvent(ctx, ev);
            if (typeof t.next === "number") since = t.next;
            updateInfo(ctx, t.status);
            if (!["running", "queued", "waiting_approval"].includes(t.status)) { reader.cancel().catch(() => {}); break; }
          }
          if (t && !["running", "queued", "waiting_approval"].includes(t.status)) break;
          if (!el.isConnected && activeCtx !== ctx) { reader.cancel().catch(() => {}); return; }
        }
      } else {
        sseFailed = true;
      }
    } catch {
      sseFailed = true;
    }
    if (sseFailed || !t || ["running", "queued", "waiting_approval"].includes(t.status)) {
      while (true) {
        try { t = await api(`/api/tasks/${tid}?since=${since}`); misses = 0; }
        catch (e) {
          if (e.status === 404 || ++misses > 8) { finishBot(el, "✗ Lost track of this run (the server may have restarted).", {}, { error: true }); break; }
          await sleep(1200); continue;
        }
        for (const ev of t.events) renderEvent(ctx, ev);
        since = t.next;
        updateInfo(ctx, t.status);
        if (!["running", "queued", "waiting_approval"].includes(t.status)) break;
        if (!el.isConnected && activeCtx !== ctx) return;
        await sleep(t.status === "waiting_approval" ? 700 : 450);
      }
    }
    const r = t?.result || {};
    if (t) finishBot(el, r.text || (t.status === "cancelled" ? "Stopped." : "(no answer)"),
      { provider: r.provider, model: r.model, steps: r.steps, switched: ctx.switched, mode: "agent" }, { error: t.status === "error" });
    $$(".approve:not(.done) .row", el).forEach((row) => row.replaceChildren(h("span", "pill", "expired")));
    if (convId) state.running.delete(convId);
    if (activeCtx === ctx) { activeCtx = null; setBusy(false); }
    if (t?.status === "done" && document.hidden) document.title = "✓ " + BRAND;
    loadConvs(); refreshBadge();
  }
  async function answerApproval(ctx, callId, ok, card) {
    $$("button", card).forEach((b) => b.disabled = true);
    try { await api(`/api/tasks/${ctx.tid}/approve`, { call_id: callId, approve: ok }); }
    catch (e) { toast(e.message, "bad"); $$("button", card).forEach((b) => b.disabled = false); }
  }
  function updateInfo(ctx, status) {
    if (status) ctx.status = status;
    if (activeCtx && ctx !== activeCtx) return;
    const s = ctx.status || "running";
    const kv = (term, value) => [h("dt", null, term), h("dd", null, value)];
    $("#infoBody").replaceChildren(
      h("dl", "kv",
        ...kv("Status", statusPillNode(s)),
        ...kv("Provider", ctx.provider || "…"),
        ...kv("Model", ctx.model || "…"),
        ...kv("Step", String(ctx.step || 0)),
        ...(ctx.tid ? kv("Task", h("code", null, ctx.tid)) : []),
        ...(ctx.switched.length ? [h("dt", null, "Failover"),
          h("dd", "failover", ...ctx.switched.flatMap((x, i) => i ? [h("br"), x] : [x]))] : [])),
      h("b", null, "Steps"),
      h("ul", "mini-steps", ctx.steps.length
        ? ctx.steps.map((x) => h("li", x.cls, h("span", "dot"), h("code", null, x.name)))
        : h("li", "muted", "No tools used yet")));
  }
  function updateInfoFromConv(conv) {
    const last = [...conv.messages].reverse().find((m) => m.role === "assistant");
    if (!last) return;
    const m = last.meta || {};
    const ctx = { live: false, steps: [], switched: [], provider: m.provider, model: m.model, step: m.steps, tid: m.task_id, status: m.stopped === "error" ? "error" : "done" };
    for (const ev of m.events || []) {
      if (ev.type === "tool_result") ctx.steps.push({ name: ev.name, cls: ev.ok ? "ok" : "bad" });
      if (ev.type === "model" && ev.switched?.length) ctx.switched.push(...ev.switched);
    }
    const prev = activeCtx; activeCtx = null; updateInfo(ctx); activeCtx = prev;
  }


  return { renderEvent, finishBot, renderSavedBot, renderActions, streamTask, updateInfo, updateInfoFromConv, activeRun, setActiveRun };
}

// @ts-check
// Library pages (MEW-02): Tasks, Memory, Routines, Skills and Tools.
import { icon, TOOL_ICONS } from "./icons.js";
import { $, $$, esc, h, frag, iconNode, statusPillNode } from "./app-dom.js";
import { state, PAGES, BRAND_SHORT } from "./app-state.js";
import { mwPrompt } from "./ui-kit.js";

/** @param {any} ctx late-bound helpers @returns {any} */

export function createLibrary(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const page = (...a) => ctx.page(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const mwDialog = (...a) => ctx.mwDialog(...a);
  const dialogContent = (...a) => ctx.dialogContent(...a);
  const renderMarkdown = (...a) => ctx.renderMarkdown(...a);
  const timeAgo = (...a) => ctx.timeAgo(...a);
  const fmtTime = (...a) => ctx.fmtTime(...a);
  const sleep = (...a) => ctx.sleep(...a);
  const saveSetting = (...a) => ctx.saveSetting(...a);
  // Text a model wrote while "thinking" (<think>...</think>, or an unclosed <think>) is not shown as the answer.
  function splitThinking(text) {
    const raw = String(text || "");
    const parts = []; let rest = raw.replace(/<think>([\s\S]*?)<\/think>/gi, (_, x) => { parts.push(x.trim()); return ""; });
    const open = rest.search(/<think>/i);
    if (open >= 0) { parts.push(rest.slice(open + 7).trim()); rest = rest.slice(0, open); }
    return { text: rest.trim(), thinking: parts.filter(Boolean).join("\n\n") };
  }
  const stateBox = (kind, text, ico) => h("div", `state ${kind}`,
    iconNode(ico || (kind === "error" ? "warn_circle" : kind === "loading" ? "refresh" : "info")),
    h("div", null, text));

  PAGES.tasks = async () => {
    const root = page("Tasks", "Every agent run in this session, live. Runs keep going if you switch chats.", h("div", { id: "taskList" }));
    const draw = async () => {
      if (!$("#taskList")) return clearInterval(state.pageTimer);
      let tasks; try { tasks = (await api("/api/tasks")).tasks; } catch { return; }
      const list = $("#taskList"); if (!list) return;
      if (!tasks.length) { list.replaceChildren(h("div", "card muted", "No tasks yet. Start an agent run from a chat.")); return; }
      list.replaceChildren(...tasks.slice().reverse().map((t) => h("div", "card",
        h("h3", null, statusPillNode(t.status), h("span", null, t.title || "task")),
        h("div", { class: "row muted", style: "font-size:12.5px" },
          h("span", null, t.source), "·",
          h("span", null, `${t.steps} step${t.steps === 1 ? "" : "s"}`), "·",
          h("span", null, timeAgo(t.created)),
          t.result?.provider ? frag("·", h("span", null, t.result.provider)) : null,
          t.pending ? frag("·", h("span", "pill waiting_approval", `waiting on ${t.pending.name}`)) : null,
          h("span", { style: "flex:1" }),
          t.conversation_id ? h("a", { class: "btn sm", href: `#/c/${t.conversation_id}` }, "Open chat") : null,
          t.status === "done" && t.steps > 0
            ? h("button", { class: "btn sm", dataset: { skill: t.id },
                title: "Turn the steps of this task into a skill you review before saving" }, iconNode("book"), " Save as skill") : null,
          ["running", "waiting_approval", "queued"].includes(t.status)
            ? h("button", { class: "btn sm danger", dataset: { stop: t.id } }, iconNode("stop"), " Stop") : null),
        t.result?.text && t.status !== "running"
          ? h("details", { style: "margin-top:8px" },
              h("summary", { class: "muted", style: "cursor:pointer" }, "Result"),
              h("div", { style: "margin-top:6px", class: "res" })) : null)));
      tasks.slice().reverse().forEach((t, i) => { const r = $$(".card", list)[i]?.querySelector(".res"); if (r) r.appendChild(renderMarkdown(t.result.text)); });
      $$("[data-stop]", list).forEach((b) => b.onclick = async () => { await api(`/api/tasks/${b.dataset.stop}/cancel`, {}).catch((e) => toast(e.message, "bad")); toast("Stop requested"); draw(); });
      $$("[data-skill]", list).forEach((b) => b.onclick = async () => {
        try { state.skillDraft = await api(`/api/tasks/${encodeURIComponent(b.dataset.skill)}/skill-draft`); location.hash = "#/skills"; }
        catch (e) { toast(e.message, "bad"); }
      });
    };
    await draw();
    state.pageTimer = setInterval(() => { if (!$("details[open]", $("#taskList") || document)) draw(); }, 2000);
  };

  PAGES.memory = async () => {
    const root = page("Memory", `Facts ${BRAND_SHORT} keeps between chats, plus a journal of what it did. Stored locally in SQLite.`, frag(
      h("form", { class: "card", id: "factForm" }, h("div", "row",
        h("input", { class: "input", name: "text", placeholder: "e.g. I live in Birmingham and prefer metric units",
          "aria-label": "New fact", required: true, maxlength: "500", style: "flex:1;min-width:200px" }),
        h("input", { class: "input", name: "tags", placeholder: "tags (optional)", "aria-label": "Tags", style: "width:160px" }),
        h("button", "btn primary", iconNode("plus"), " Remember"))),
      h("div", "toolbar", h("b", null, "Facts"),
        h("label", { class: "auto-mem muted", style: "font-size:13px;display:flex;gap:6px;align-items:center;margin-left:12px",
          title: "Learn your name, preferences, likes and work from what you say. Passwords, keys, card numbers and e-mail addresses are never saved." },
          h("input", { type: "checkbox", id: "autoMem" }), " Learn from my messages"),
        h("span", "spacer"),
        h("input", { class: "input", id: "factFilter", type: "search", placeholder: "Filter facts", "aria-label": "Filter facts", style: "width:200px" })),
      h("div", { id: "facts" }),
      h("div", { class: "toolbar", style: "margin-top:22px" }, h("b", null, "Journal")),
      h("div", { class: "timeline", id: "journal" }),
      h("div", { class: "toolbar", style: "margin-top:22px" }, h("b", null, "Memory Map & self-learning (MewLoop)"),
        h("span", "spacer"), h("a", { class: "btn", href: "/mewloop" }, "Open Memory Map")),
      h("div", { class: "card", id: "mewloopCard" }, h("div", "muted", "Loading MewLoop status…"))));
    let facts = [];
    const drawFacts = () => {
      const q = $("#factFilter").value.toLowerCase();
      const f = facts.filter((x) => !q || (x.text + " " + x.tags).toLowerCase().includes(q));
      $("#facts").replaceChildren(...(f.length ? f.map((x) => h("div", "card", h("div", "row",
        h("span", { style: "flex:1" }, x.text),
        x.tags ? x.tags.split(",").filter(Boolean).map((tag) => {
          const name = tag.trim();
          return h("span", { class: "pill" + (name === "auto" ? " done" : ""),
            title: name === "auto" ? "Learnt automatically from your messages" : null }, name);
        }) : null,
        h("span", { class: "muted", style: "font-size:12px" }, timeAgo(x.updated || x.created)),
        h("button", { class: "icon-btn sm", dataset: { edit: x.id }, "aria-label": "Edit this fact", title: "Edit" }, iconNode("edit")),
        h("button", { class: "icon-btn sm", dataset: { forget: x.id }, "aria-label": "Forget this fact", title: "Forget" }, iconNode("trash")))))
        : [h("div", "card muted", facts.length ? "No facts match." : 'Nothing remembered yet. Add a fact above or tell the agent "remember that…".')]));
      $$("[data-edit]").forEach((b) => b.onclick = async () => {
        const cur = facts.find((x) => String(x.id) === b.dataset.edit); if (!cur) return;
        const v = /** @type {string|null} */ (/** @type {unknown} */ (await mwPrompt("Edit this fact", cur.text)));
        if (v == null || !v.trim() || v.trim() === cur.text) return;
        try { await api(`/api/memory/${cur.id}`, { text: v.trim() }, "PUT"); toast("Updated"); load(); } catch (err) { toast(err.message, "bad"); }
      });
      $$("[data-forget]").forEach((b) => b.onclick = async () => {
        if (!(await confirmDialog("Forget this fact?", { ok: "Forget" }))) return;
        await api(`/api/memory/${b.dataset.forget}`, undefined, "DELETE"); toast("Forgotten"); load();
      });
    };
    const load = async () => {
      const d = await api("/api/memory"); facts = d.facts; drawFacts();
      $("#journal").replaceChildren(...(d.journal.length ? d.journal.map((j) => {
        const { text, thinking } = splitThinking(j.text);
        const long = text.length > 280;
        return h("div", "ev",
          h("div", "when", `${fmtTime(j.ts)} · ${j.kind}`),
          long ? frag(h("div", null, text.slice(0, 260) + "…"),
              h("details", null, h("summary", null, "Show all"), h("div", null, text)))
            : h("div", null, text || "(no text)"),
          thinking ? h("details", null, h("summary", null, "Model's thinking"), h("div", "think", thinking)) : null);
      }) : [stateBox("empty", "No journal entries yet. What the assistant does appears here.", "history")]));
    };
    $("#factFilter").oninput = drawFacts;
    try {
      const st = await api("/api/settings"); $("#autoMem").checked = st.auto_memory !== false;
      if (document.body.classList.contains("hosted")) $("#autoMem").disabled = true;
    } catch { $(".auto-mem").hidden = true; }
    $("#autoMem").onchange = async (e) => { if (await saveSetting({ auto_memory: e.target.checked })) toast(e.target.checked ? "I'll learn from your messages" : "Automatic memory is off"); else e.target.checked = !e.target.checked; };
    const drawMewloop = async () => {
      const box = $("#mewloopCard"); if (!box) return;
      try {
        const st = await api("/api/hindsight/learn/status");
        const by = st.candidates_by_lifecycle || {};
        const queue = Object.entries(by).map(([k, v]) => `${k} ${v}`).join(", ") || "empty";
        const modes = ["off", "shadow", "active"].map((m) =>
          h("button", { class: "btn" + (st.mode === m ? " primary" : ""), dataset: { mlMode: m } }, m[0].toUpperCase() + m.slice(1)));
        const consents = Object.entries(st.consent || {}).flatMap(([mod, cats]) =>
          Object.entries(cats).map(([cat, on]) => h("label", { style: "display:flex;gap:6px;align-items:center;font-size:13px" },
            h("input", { type: "checkbox", dataset: { mlConsent: `${mod}|${cat}` }, checked: on || undefined }), `${mod} · ${cat}`)));
        box.replaceChildren(
          h("div", "row", h("span", { style: "flex:1" },
            `Mode: ${st.mode} · events ${st.events} · learned today ${st.learned_today} · queue: ${queue}. ` +
            "Recording is off unless you switch a source on. Shadow learns but uses nothing; Active uses approved lessons only.")),
          h("div", { class: "row", style: "margin-top:10px" }, ...modes),
          consents.length ? h("div", { style: "margin-top:10px;display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:6px" }, ...consents) : null);
        $$("[data-ml-mode]", box).forEach((b) => b.onclick = async () => {
          try { await api("/api/hindsight/learn/mode", { mode: b.dataset.mlMode }); toast(`MewLoop mode: ${b.dataset.mlMode}`); drawMewloop(); }
          catch (e) { toast(e.message, "bad"); }
        });
        $$("[data-ml-consent]", box).forEach((c) => c.onchange = async () => {
          const [mod, cat] = c.dataset.mlConsent.split("|");
          try { await api("/api/hindsight/learn/consent", { module: mod, category: cat, enabled: c.checked }); toast(`${mod} · ${cat} ${c.checked ? "on" : "off"}`); }
          catch (e) { toast(e.message, "bad"); c.checked = !c.checked; }
        });
      } catch (e) { box.replaceChildren(h("div", "muted", "MewLoop status unavailable: " + e.message)); }
    };
    $("#factForm").onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target);
      try { await api("/api/memory", { text: f.get("text"), tags: f.get("tags") || "" }); e.target.reset(); toast("Remembered"); load(); }
      catch (err) { toast(err.message, "bad"); }
    };
    await load();
    await drawMewloop();
  };

  PAGES.routines = async () => {
    page("Routines", "Prompts the agent runs on a schedule while the server is up. Risky steps are auto-denied in routines, so they stay read-only.", frag(
      h("form", { class: "card", id: "rtForm" },
        h("h3", null, iconNode("plus"), " New routine"),
        h("div", "row",
          h("label", { class: "field", style: "flex:1;min-width:140px" }, h("span", null, "Name"),
            h("input", { class: "input", name: "name", required: true, pattern: "[A-Za-z0-9_\-]{1,40}", placeholder: "morning-news" })),
          h("label", { class: "field", style: "width:200px" }, h("span", null, "Schedule"),
            h("input", { class: "input", name: "schedule", required: true, placeholder: "every 1h  or  0 8 * * *" }))),
        h("label", "field", h("span", null, "Prompt"),
          h("textarea", { class: "input", name: "prompt", rows: "2", required: true,
            placeholder: "Search the web for today's top 3 AI stories and summarise them" })),
        h("div", "row", h("button", "btn primary", "Create routine"),
          h("span", { class: "muted", style: "font-size:12px" }, "Schedules: ", h("code", null, "every 30m"), ", ",
            h("code", null, "every 2h"), ", ", h("code", null, "every 1d"), " or a 5-field cron like ", h("code", null, "0 8 * * *"), "."))),
      h("div", { id: "rtStatus", class: "muted", style: "margin-bottom:8px" }),
      h("div", { id: "rtList" })));
    const load = async () => {
      const d = await api("/api/routines");
      $("#rtStatus").replaceChildren(d.scheduler
        ? frag(statusPillNode("on"), " Scheduler running")
        : frag(statusPillNode("off"), " Scheduler not running (it starts with ", h("code", null, "mewlith serve"), ")"));
      const rtBtn = (a, ico, label, cls = "btn sm") => h("button", { class: cls, dataset: { a } }, iconNode(ico), " " + label);
      $("#rtList").replaceChildren(...(d.routines.length ? d.routines.map((r) => h("div", { class: "card", dataset: { name: r.name } },
        h("h3", null, r.name + " ", statusPillNode(r.enabled ? "on" : "off"), h("code", "muted", r.schedule)),
        h("div", { style: "margin-bottom:8px" }, r.prompt),
        r.last_run
          ? h("details", null,
              h("summary", { class: "muted", style: "cursor:pointer;font-size:12.5px" },
                `Last run ${timeAgo(r.last_run)} `, statusPillNode(r.last_status || "done")),
              h("div", { class: "res", style: "margin-top:6px" }))
          : h("div", { class: "muted", style: "font-size:12.5px" }, "Never run yet"),
        h("div", { class: "row", style: "margin-top:10px" },
          rtBtn("run", "play", "Run now", "btn sm primary"),
          rtBtn("toggle", r.enabled ? "pause" : "play", r.enabled ? "Pause" : "Resume"),
          rtBtn("edit", "edit", "Edit"),
          rtBtn("del", "trash", "Delete", "btn sm danger"))))
        : [h("div", "card muted", "No routines yet.")]));
      d.routines.forEach((r) => { const c = $(`.card[data-name="${CSS.escape(r.name)}"] .res`); if (c && r.last_result) c.appendChild(renderMarkdown(r.last_result)); });
      $$("#rtList [data-a]").forEach((b) => b.onclick = () => act(d.routines.find((r) => r.name === b.closest(".card").dataset.name), b.dataset.a));
    };
    const act = async (r, a) => {
      const n = encodeURIComponent(r.name);
      try {
        if (a === "run") { const t = await api(`/api/routines/${n}/run`, {}); toast(`Started ${r.name}`); watchRoutine(t.task_id, load); }
        if (a === "toggle") { await api(`/api/routines/${n}`, { enabled: !r.enabled }, "PATCH"); toast(r.enabled ? "Paused" : "Resumed"); load(); }
        if (a === "del" && (await confirmDialog(`Delete routine "${r.name}"?`))) { await api(`/api/routines/${n}`, undefined, "DELETE"); toast("Deleted"); load(); }
        if (a === "edit") mwDialog({ content: dialogContent(`<h3>Edit ${esc(r.name)}</h3><form><label class="field"><span>Schedule</span><input class="input" name="schedule" value="${esc(r.schedule)}" required></label>
          <label class="field"><span>Prompt</span><textarea class="input" name="prompt" rows="4" required>${esc(r.prompt)}</textarea></label>
          <div class="row"><button type="button" class="btn" data-x>Cancel</button><button class="btn primary">Save</button></div></form>`), label: "Edit routine",
          onMount: (m, close) => {
            $("[data-x]", m).onclick = close;
            $("form", m).onsubmit = async (e) => {
              e.preventDefault(); const f = new FormData(e.target);
              try { await api(`/api/routines/${n}`, { schedule: f.get("schedule"), prompt: f.get("prompt") }, "PATCH"); close(); toast("Saved"); load(); }
              catch (err) { toast(err.message, "bad"); }
            };
          }, });
      } catch (e) { toast(e.message, "bad"); }
    };
    $("#rtForm").onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target);
      try { await api("/api/routines", { name: f.get("name"), schedule: f.get("schedule"), prompt: f.get("prompt") }); e.target.reset(); toast("Routine created"); load(); }
      catch (err) { toast(err.message, "bad"); }
    };
    await load();
  };
  async function watchRoutine(tid, reload) {
    for (let i = 0; i < 400; i++) {
      await sleep(1500);
      let t; try { t = await api(`/api/tasks/${tid}?since=100000`); } catch { return; }
      if (!["running", "queued", "waiting_approval"].includes(t.status)) {
        toast(`Routine finished: ${t.status}`, t.status === "done" ? "" : "bad");
        if (location.hash === "#/routines") reload();
        return;
      }
    }
  }

  const STATUS_LABEL = { live: "live-tested", unit: "unit-tested", untested: "untested" };
  const STATUS_TITLE = { live: "Run end-to-end against the real app or service", unit: "Covered by automated tests; not run against the real app", untested: "Written from official docs; not run (app not available to test)" };
  function reqChips(s) {
    if (!s.checks?.length) return null;
    const chip = (c) => h("span", { class: `req ${c.ok ? "ok" : c.optional ? "opt" : "miss"}`,
      title: `${c.kind}${c.optional ? " (optional)" : ""}: ${c.ok ? "available" : "not set up"}` },
      `${c.ok ? "✓" : c.optional ? "○" : "✗"} ${c.name}`);
    return h("div", "reqs", s.ready ? statusPillNode("ready") : h("span", "pill off", "needs setup"),
      " ", s.checks.map(chip));
  }

  PAGES.skills = async () => {
    page("Skills (advanced)", "SKILL.md playbooks the agent loads by itself when a task matches. Bundled skills are read-only; customise one to make your own copy.", frag(
      h("div", "toolbar",
        h("input", { class: "input", id: "skFilter", type: "search", placeholder: "Filter skills", "aria-label": "Filter skills", style: "width:220px" }),
        h("span", "spacer"),
        h("button", { class: "btn primary", id: "skNew" }, iconNode("plus"), " New skill")),
      h("div", { class: "grid", id: "skList" })));
    let skills = [];
    const draw = () => {
      if (!$("#skFilter")) return; // the user already left the Skills page before the list arrived
      const q = $("#skFilter").value.toLowerCase();
      const f = skills.filter((s) => !q || (s.name + s.description + (s.category || "")).toLowerCase().includes(q));
      $("#skList").replaceChildren(...(f.length ? f.map((s) => h("div", { class: "card", dataset: { name: s.name } },
        h("h3", null, iconNode("book"), s.name + " ", statusPillNode(s.bundled ? "bundled" : "yours"),
          s.status ? frag(" ", h("span", { class: `pill st-${s.status}`, title: STATUS_TITLE[s.status] || "" },
            STATUS_LABEL[s.status] || s.status)) : null),
        h("div", { class: "muted", style: "font-size:13px;margin-bottom:8px" }, s.description),
        reqChips(s),
        h("div", "row",
          h("button", { class: "btn sm", dataset: { a: "view" } }, "View"),
          h("button", { class: "btn sm", dataset: { a: "edit" } }, iconNode("edit"), " " + (s.bundled ? "Customise" : "Edit")),
          s.bundled ? null : h("button", { class: "btn sm danger", dataset: { a: "del" } }, iconNode("trash")))))
        : [h("div", "card muted", "No skills match.")]));
      $$("#skList [data-a]").forEach((b) => b.onclick = async () => {
        const name = b.closest(".card").dataset.name;
        if (b.dataset.a === "del") {
          if (!(await confirmDialog(`Delete skill "${name}"?`))) return;
          try { await api(`/api/skills/${encodeURIComponent(name)}`, undefined, "DELETE"); toast("Deleted"); load(); } catch (e) { toast(e.message, "bad"); }
          return;
        }
        const s = await api(`/api/skills/${encodeURIComponent(name)}`);
        if (b.dataset.a === "view") {
          mwDialog({ content: dialogContent(`<h3>${icon("book")} ${esc(s.name)}</h3><div class="md-wrap" style="max-height:60vh;overflow:auto"></div><div class="row"><button class="btn primary" data-x>Close</button></div>`), label: s.name, onMount: (m, close) => { $(".md-wrap", m).appendChild(renderMarkdown(s.body)); $("[data-x]", m).onclick = close; } });
        } else editSkill(s);
      });
    };
    const load = async () => { skills = (await api("/api/skills")).skills; draw(); };
    $("#skFilter").oninput = draw;
    $("#skNew").onclick = () => editSkill(null);
    if (state.skillDraft) { const d = state.skillDraft; state.skillDraft = null; editSkill({ ...d, bundled: false, draft: true }); }
    function editSkill(s) {
      const body = s ? s.body : "# My skill\n\nWhen the user asks for …, do this:\n\n1. …\n2. …\n";
      mwDialog({ content: dialogContent(`<h3>${s?.draft ? "Save as a skill" : s ? (s.bundled ? "Customise " : "Edit ") + esc(s.name) : "New skill"}</h3><form>
        ${s?.draft ? '<p class="muted" style="font-size:13px">Learned from a finished task. Check the steps, edit anything that should change next time, then save. Nothing is kept until you press Save skill.</p>' : ""}
        <label class="field"><span>Name (lowercase, dashes)</span><input class="input" name="name" value="${esc(s?.name || "")}" ${s && !s.draft ? "readonly" : ""} required pattern="[a-z0-9][a-z0-9\\-]{0,59}"></label>
        <label class="field"><span>Description: when should the agent use it?</span><input class="input" name="description" value="${esc(s?.description || "")}" required maxlength="300"></label>
        <label class="field"><span>SKILL.md body (markdown)</span><textarea class="input mono" name="body" rows="14" required>${esc(body)}</textarea></label>
        <div class="row"><button type="button" class="btn" data-x>Cancel</button><button class="btn primary">Save skill</button></div></form>`), label: "Edit skill",
        onMount: (m, close) => {
          $("[data-x]", m).onclick = close;
          $("form", m).onsubmit = async (e) => {
            e.preventDefault(); const f = new FormData(e.target);
            try { await api(`/api/skills/${encodeURIComponent(String(f.get("name")))}`, { body: f.get("body"), description: f.get("description") }, "PUT"); close(); toast("Skill saved"); load(); }
            catch (err) { toast(err.message, "bad"); }
          };
        }, });
    }
    await load();
  };

  PAGES.tools = async () => {
    page("Tools (advanced)",
      frag(`For developers: the building blocks behind the assistant. You never pick these yourself, ${BRAND_SHORT} chooses the few each task needs. `,
        h("b", null, "safe"), " runs on its own, ", h("b", null, "risky"), " asks you first (unless approvals are set to auto), ",
        h("b", null, "blocked"), " never runs."),
      h("div", { id: "tlList" }));
    const d = await api("/api/agent/info");
    const groups = {};
    d.tools.filter((t) => !t.hidden).forEach((t) => (groups[t.group || "other"] ||= []).push(t));
    const toolCard = (ico, title, pill, body) => h("div", "card",
      h("h3", null, iconNode(ico), title, pill ? frag(" ", pill) : null),
      h("div", { class: "muted", style: "font-size:13px" }, body));
    const stPill = (status) => h("span", `pill st-${status}`, STATUS_LABEL[status] || status);
    $("#tlList").replaceChildren(
      h("div", "card", h("dl", { class: "kv", style: "margin:0" },
        h("dt", null, "Approvals"), h("dd", null, statusPillNode(d.approval_mode)),
        h("dt", null, "Sandbox"), h("dd", null, d.sandbox),
        h("dt", null, "Workspace"),
        h("dd", null, h("code", { dataset: { copy: "", copyLabel: "workspace folder path" } }, d.workspace)))),
      ...Object.entries(groups).flatMap(([g, ts]) => [
        h("div", { class: "toolbar", style: "margin-top:16px" },
          h("b", { style: "text-transform:capitalize" }, g), h("span", "muted", String(ts.length))),
        h("div", "grid", ts.map((tool) => toolCard(TOOL_ICONS[tool.name] || "wrench",
          h("code", null, tool.name), statusPillNode(tool.level), tool.description))),
      ]),
      d.mcp_errors?.length
        ? h("div", { class: "card", style: "margin-top:12px" },
            h("h3", null, iconNode("alert"), " MCP errors"), h("pre", null, d.mcp_errors.join("\n"))) : null,
      h("div", { id: "svcList" }), h("div", { id: "appList" }));
    try {
      const sv = (await api("/api/services")).services;
      $("#svcList").replaceChildren(
        h("div", { class: "toolbar", style: "margin-top:16px" }, h("b", null, "Services (service_api)"),
          h("span", "muted", "GET is safe, everything else asks first. GitHub and GitLab use the account you connect in Developer Studio (kept in your computer's password store); other tokens come from .env or this tab's keys.")),
        h("div", "grid", sv.map((x) => toolCard("globe", x.name + " ",
          frag(x.configured ? statusPillNode("on")
            : x.public_reads ? h("span", "pill", "public reads") : h("span", "pill off", "no token"),
            " ", stPill(x.status)),
          frag("Token: ", h("code", null, x.env.join(" or ")), " · ",
            h("a", { href: x.docs, target: "_blank", rel: "noopener" }, "API docs"))))));
    } catch { /* optional */ }
    try {
      const ap = (await api("/api/apps")).apps;
      const inst = ap.filter((a) => a.installed).length;
      $("#appList").replaceChildren(
        h("div", { class: "toolbar", style: "margin-top:16px" }, h("b", null, "Local apps"),
          h("span", "muted", `${inst} of ${ap.length} found on this computer. Every app call asks first.`)),
        h("div", "grid", ap.map((a) => toolCard("cpu", a.name + " ",
          frag(a.installed ? statusPillNode("on") : h("span", "pill", "not found"), " ", stPill(a.status)),
          frag(h("code", null, a.id), ` · ${a.category}` + (a.script ? " · scripts: " + a.script : ""),
            a.note ? frag(h("br"), a.note) : null)))));
    } catch { /* only on this computer */ }
  };

  return { STATUS_LABEL, STATUS_TITLE };
}

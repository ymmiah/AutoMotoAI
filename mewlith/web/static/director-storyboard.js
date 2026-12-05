/* Director Storyboard: make and edit a video without commands.
   Every action calls /api/director/storyboard/*, a thin layer over the same director_* functions the
   assistant uses (no logic is duplicated here). All text from projects, scripts and tool output is put
   on the page with textContent, or through the app's renderMarkdown (DOMPurify) for messages that carry
   copy-ready setup steps. Nothing typed here is ever run as a command. */
import { icon, hydrateIcons } from "./icons.js";

const API = "/api/director/storyboard";
const STEP_LABEL = { clips: "Gather clips and trims", voices: "Record changed lines", cut: "Cut the shots together",
  mix: "Mix voices and music (ducked)", picture: "Put the mix on the picture", loudness: "Set the loudness",
  captions: "Captions", label: "AI label and export" };
const TRANSITIONS = ["cut", "dissolve", "fade_black", "fade_white", "wipe_left", "wipe_right", "slide_left", "slide_right"];
const TIERS = { cpu: "No NVIDIA GPU: shots move with Ken Burns", gpu8: "8 GB GPU", gpu12: "12 GB GPU", gpu24: "24 GB GPU" };
const clone = (v) => JSON.parse(JSON.stringify(v));
const r3 = (n) => Math.round(Number(n) * 1000) / 1000;

/** Build an element. Children that are strings become text nodes (never HTML). */
export function h(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = String(v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(n.dataset, v);
    else n.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) n.append(c.nodeType ? c : document.createTextNode(String(c)));
  return n;
}
const ico = (name) => { const s = h("span", { class: "sb-ico", "aria-hidden": "true" }); s.innerHTML = icon(name); return s; };

/** Pure model helpers (also unit-tested in node). */
export const model = {
  shots(sl) { return (sl.scenes || []).flatMap((sc) => (sc.shots || []).map((sh) => ({ scene: sc.scene_id, shot: sh }))); },
  find(sl, id) { for (const sc of sl.scenes || []) { const i = (sc.shots || []).findIndex((s) => s.shot_id === id); if (i >= 0) return { sc, i }; } return null; },
  /** Move a shot up (-1) or down (+1) inside its scene; returns true when it moved. */
  move(sl, id, dir) {
    const f = model.find(sl, id); if (!f) return false;
    const j = f.i + dir; if (j < 0 || j >= f.sc.shots.length) return false;
    const [s] = f.sc.shots.splice(f.i, 1); f.sc.shots.splice(j, 0, s); model.endCut(sl); return true;
  },
  /** Nothing follows the last shot, so its transition is a cut (the shot list check asks for it). */
  endCut(sl) { const all = model.shots(sl); const last = all[all.length - 1]?.shot; if (last) last.transition_out = { type: "cut", duration_s: 0 }; },
  /** Drop shot `id` before (or after) shot `target`; only inside one scene (shot ids start with their scene id). */
  drop(sl, id, target, after) {
    if (id === target) return false;
    const a = model.find(sl, id), b = model.find(sl, target);
    if (!a || !b || a.sc !== b.sc) return false;
    const [s] = a.sc.shots.splice(a.i, 1);
    const k = a.sc.shots.findIndex((x) => x.shot_id === target);
    a.sc.shots.splice(k + (after ? 1 : 0), 0, s); model.endCut(sl); return true;
  },
  /** Line object for a key: "vo" or "d<N>". */
  line(shot, key) { return key === "vo" ? shot.vo : (shot.dialogue || [])[Number(key.slice(1))]; },
  /** Trim: In stays as given, Out sets duration (Out - In), clamped to the schema (0.5 < d <= 30). */
  trim(shot, inS, outS) {
    const i = Math.max(0, r3(inS || 0)); let d = r3((outS || 0) - i);
    if (!(d > 0.5)) d = 0.51; if (d > 30) d = 30;
    shot.duration_s = d;
    if (shot.source === "footage" && shot.footage) shot.footage.in_s = i;
    return { in_s: i, duration_s: d };
  },
  /** Crossfade every join (not after the last shot) with one dissolve length; 0 = straight cuts. */
  crossfade(sl, seconds) {
    const all = model.shots(sl); const s = Math.max(0, Math.min(3, r3(seconds)));
    all.forEach(({ shot }, i) => {
      shot.transition_out = (i === all.length - 1 || !s) ? { type: "cut", duration_s: 0 } : { type: "dissolve", duration_s: s };
    });
  },
  /** Next free shot id in a scene, e.g. S02-04. */
  nextId(sl, sceneId) {
    const used = new Set(model.shots(sl).map((x) => x.shot.shot_id));
    for (let n = 1; n < 1000; n++) { const id = `${sceneId}-${String(n).padStart(2, "0")}`; if (!used.has(id)) return id; }
    return "";
  },
  addShot(sl, sceneId, lang) {
    const sc = (sl.scenes || []).find((s) => s.scene_id === sceneId); if (!sc) return "";
    const id = model.nextId(sl, sceneId);
    sc.shots.push({ shot_id: id, duration_s: 3, source: "generate", motion: "auto",
      camera: { shot_size: "MS", angle: "eye", lens_mm: 35, movement: "static" },
      action: "Describe what we see in this shot", vo: { lang: lang || "en-GB", text: "New line." },
      transition_out: { type: "cut", duration_s: 0 }, image_prompt: "Describe what we see in this shot", seed: 1000 + sc.shots.length });
    return id;
  },
  remove(sl, id) { const f = model.find(sl, id); if (!f || f.sc.shots.length < 2) return false; f.sc.shots.splice(f.i, 1); model.endCut(sl); return true; },
  voicesFor(voices, lang) {
    const L = voices?.locales || {}; const al = voices?.aliases || {};
    const key = Object.keys(L).find((c) => c.toLowerCase() === String(lang || "").toLowerCase())
      || Object.keys(L).find((c) => c.toLowerCase() === String(al[String(lang || "").toLowerCase()] || "").toLowerCase())
      || Object.keys(L).find((c) => c.split("-")[0].toLowerCase() === String(lang || "").split("-")[0].toLowerCase());
    return key ? { code: key, ...L[key] } : null;
  },
};

export function mountStoryboard({ api, page, toast, renderMarkdown, confirmDialog, promptDialog }) {
  const ask = (t, ok = "OK", danger = false) => (confirmDialog ? confirmDialog(t, { ok, danger }) : Promise.resolve(window.confirm(t)));
  const askText = (t, v, ok) => (promptDialog ? promptDialog(t, v, { ok }) : Promise.resolve(window.prompt(t, v)));
  const host = page("Video storyboard",
    "Every shot as a card: reorder, trim, change a line and its voice, make pictures and clips, then render. It runs on this computer.",
    `<div id="sbRoot" class="sb"></div>`);
  const root = host.querySelector("#sbRoot");
  const S = { tab: "shots", proj: null, sl: null, sha: "", settings: null, trims: {}, dirty: false, voices: null,
    status: null, words: null, sel: new Set(), timer: 0, busy: false, last: {} };
  const md = (text) => { const d = renderMarkdown(String(text || "")); d.classList.add("sb-md"); return d; };
  const q = (s) => root.querySelector(s);
  const media = (file, dl) => `${API}/media?project=${encodeURIComponent(S.proj)}&file=${encodeURIComponent(file)}${dl ? "&download=true" : ""}`;
  const say = (msg, kind = "ok") => {
    const box = q("#sbMsg"); if (!box) return;
    box.replaceChildren(h("div", { class: `sb-note ${kind}`, role: kind === "bad" ? "alert" : "status" },
      h("button", { type: "button", class: "icon-btn sm sb-x", "aria-label": "Dismiss", onclick: () => box.replaceChildren() }, ico("x")), md(msg)));
  };
  const fail = (e) => { toast?.(String(e.message || e).split("\n")[0].slice(0, 140), "bad"); say(e.message || String(e), "bad"); };
  async function call(path, body, method) { return api(API + path, body, method); }

  // ---------- top bar
  root.append(
    h("div", { class: "sb-top" },
      h("div", { class: "sb-open" },
        h("label", { class: "sr", for: "sbProj", text: "Project" }),
        h("select", { id: "sbProj", class: "input", "aria-label": "Project" }),
        h("button", { type: "button", class: "btn sm", id: "sbOpenBtn", onclick: () => openProject(q("#sbProj").value) }, ico("folder"), "Open"),
        h("button", { type: "button", class: "btn sm", id: "sbNewBtn", onclick: newProject }, ico("plus"), "New storyboard")),
      h("div", { class: "sb-chips", id: "sbChips" })),
    h("div", { id: "sbJob", class: "sb-job", hidden: true }),
    h("div", { id: "sbMsg", class: "sb-msgs", "aria-live": "polite" }),
    h("div", { class: "sb-tabs", role: "tablist", "aria-label": "Storyboard" },
      ...[["shots", "grid", "Shots"], ["words", "mic", "Words"], ["settings", "sliders", "Settings"], ["render", "play", "Render"]].map(([k, i, t]) =>
        h("button", { type: "button", role: "tab", class: "sb-tab", id: `sbTab-${k}`, "aria-selected": String(k === S.tab), dataset: { tab: k },
          onclick: () => { S.tab = k; draw(); } }, ico(i), t))),
    h("div", { id: "sbBody", class: "sb-body" }));

  // ---------- data
  async function loadStatus() {
    try { S.status = await call("/status"); } catch (e) { S.status = null; fail(e); }
    drawChips(); drawJob();
  }
  async function loadProjects(pick) {
    let list = [];
    try { list = (await call("/projects")).projects || []; } catch (e) { fail(e); }
    const sel = q("#sbProj"); sel.replaceChildren(h("option", { value: "", text: list.length ? "Choose a project…" : "No projects yet: make a new storyboard" }));
    for (const p of list) sel.append(h("option", { value: p.path, text: p.name }));
    if (pick) sel.value = pick;
  }
  function adopt(v) {
    S.proj = v.project; S.sl = clone(v.shotlist); S.sha = v.sha; S.settings = clone(v.settings); S.view = v;
    S.trims = Object.fromEntries((v.shots || []).filter((s) => s.in_s).map((s) => [s.id, s.in_s]));
    S.dirty = false; S.sel.clear(); sessionStorage.setItem("mewlith_storyboard_project", v.project);
    const sel = q("#sbProj"); if (![...sel.options].some((o) => o.value === v.project)) sel.append(h("option", { value: v.project, text: v.name }));
    sel.value = v.project;
  }
  async function openProject(path) {
    if (!path) { say("Pick a project in the list, or make a new storyboard.", "warn"); return; }
    if (S.dirty && !(await ask("You have unsaved changes. Open another project and drop them?", "Drop changes", true))) return;
    try { adopt(await call(`/project?project=${encodeURIComponent(path)}`)); S.words = null; draw(); } catch (e) { fail(e); }
  }
  async function refresh() {
    if (!S.proj) return;
    if (S.dirty && !(await ask("Load the version saved on disk? Your unsaved changes here are dropped.", "Load from disk", true))) return;
    try { adopt(await call(`/project?project=${encodeURIComponent(S.proj)}`)); draw(); } catch (e) { fail(e); }
  }
  async function save(quiet) {
    if (!S.proj) return false;
    if (!S.dirty) return true;
    try {
      adopt(await call("/project", { project: S.proj, shotlist: S.sl, sha: S.sha, settings: S.settings, trims: S.trims }, "PUT"));
      if (!quiet) toast?.("Saved");
      draw(); return true;
    } catch (e) { fail(e); return false; }
  }
  function touch() { S.dirty = true; const b = q("#sbSave"); if (b) { b.disabled = false; b.classList.add("primary"); } const d = q("#sbDirty"); if (d) d.hidden = false; }
  async function newProject() {
    const name = await askText("Name for the new storyboard (letters, digits, _ and -)", "My_Video", "Create");
    if (!name) return;
    try { const v = await call("/projects", { name: name.trim(), aspect: "16:9", lang: "en-GB" }); await loadProjects(v.project); adopt(v); draw(); say(`Made **${v.name}** with three starter shots. Change the lines, then make pictures and clips.`); }
    catch (e) { fail(e); }
  }

  // ---------- chips + job bar
  function drawChips() {
    const st = S.status, box = q("#sbChips"); box.replaceChildren();
    if (!st) return;
    const t = st.tier || {};
    box.append(h("span", { class: `sb-chip tier-${t.tier || "cpu"}`, title: `${t.why || ""}. ${t.plan || ""}` }, ico("cpu"), `Tier: ${t.tier || "cpu"}`, h("small", { text: TIERS[t.tier] || "" })));
    const m = st.models || {}; const need = Object.entries(m).filter(([, v]) => !v.ready);
    if (need.length) box.append(h("button", { type: "button", class: "sb-chip warn", onclick: showSetup }, ico("warn_circle"), "Set up pictures and clips"));
    if (!st.ffmpeg) box.append(h("button", { type: "button", class: "sb-chip bad", onclick: () => say("FFmpeg is needed to cut and render.\n\n**Windows**\n\n```bat\nwinget install Gyan.FFmpeg\n```\n\n**macOS**\n\n```bash\nbrew install ffmpeg\n```\n\n**Linux**\n\n```bash\nsudo apt install ffmpeg\n```", "warn") }, ico("alert"), "FFmpeg missing"));
  }
  async function showSetup() {
    try { const s = await call(`/setup${S.proj ? `?project=${encodeURIComponent(S.proj)}` : ""}`); say(`${s.visuals}\n\n---\n\n${s.voices}`, "warn"); } catch (e) { fail(e); }
  }
  function drawJob() {
    const st = S.status || {}; const j = st.job || {}; const r = st.render || {};
    const box = q("#sbJob"); box.replaceChildren();
    const live = j.state === "running", rl = r.state === "running";
    box.hidden = !(live || rl);
    if (live) {
      const pct = j.n ? Math.round((100 * j.i) / j.n) : 0;
      box.append(h("div", { class: "sb-jobrow" }, ico("image"),
        h("span", { class: "sb-jobtxt", text: `${j.what || "Making pictures and clips"}${j.shot ? ` — ${j.shot} ${j.stage} ${j.i}/${j.n}` : " — starting"}` }),
        h("progress", { max: "100", value: String(pct), "aria-label": "Picture and clip progress" }),
        h("button", { type: "button", class: "btn sm", id: "sbCancelJob", onclick: async () => { try { say((await call("/cancel", {})).message); } catch (e) { fail(e); } poll(); } }, ico("stop"), "Cancel")));
    }
    if (rl) {
      box.append(h("div", { class: "sb-jobrow" }, ico("play"),
        h("span", { class: "sb-jobtxt", text: `Rendering — ${STEP_LABEL[r.step] || r.step} (${r.i}/${r.n})` }),
        h("progress", { max: String(r.n || 8), value: String(r.i || 0), "aria-label": "Render progress" })));
    }
    if (S.last.job === "running" && j.state && j.state !== "running") { refresh(); say(j.state === "done" ? "Pictures and clips are ready." : j.state === "cancelled" ? "Stopped. Finished takes are kept." : `The picture/clip job stopped (exit ${j.code}). The log is at \`${j.log || "gen/visuals.log"}\`.`, j.state === "done" ? "ok" : "warn"); }
    if (S.last.render === "running" && r.state && r.state !== "running") { if (S.tab === "render") draw(); refresh(); }
    S.last = { job: j.state, render: r.state };
    if ((live || rl) && !S.timer) S.timer = setInterval(poll, 2000);
    if (!(live || rl) && S.timer) { clearInterval(S.timer); S.timer = 0; }
  }
  async function poll() {
    if (!root.isConnected) { clearInterval(S.timer); S.timer = 0; return; }
    try { const r = await call("/job"); S.status = { ...(S.status || {}), ...r }; drawJob(); if (S.tab === "render") drawRenderSteps(); } catch { /* next tick */ }
  }

  // ---------- tabs
  function draw() {
    root.querySelectorAll(".sb-tab").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === S.tab)));
    const body = q("#sbBody"); body.replaceChildren();
    if (!S.proj) {
      body.append(h("div", { class: "sb-empty card" },
        h("h3", { text: "Open or make a storyboard" }),
        h("p", { text: "A storyboard is a Director project: a folder with script/shotlist.json. Pick one above, or make a new one with three starter shots." }),
        h("button", { type: "button", class: "btn primary", onclick: newProject }, ico("plus"), "New storyboard")));
      return;
    }
    ({ shots: drawShots, words: drawWords, settings: drawSettings, render: drawRender })[S.tab]();
    hydrateIcons(body);
  }

  // ---------- shots
  function drawShots() {
    const body = q("#sbBody");
    const sl = S.sl; const assets = Object.fromEntries((S.view.shots || []).map((s) => [s.id, s]));
    const total = model.shots(sl).reduce((a, x) => a + Number(x.shot.duration_s || 0), 0);
    body.append(h("div", { class: "sb-bar" },
      h("span", { class: "sb-meta" }, h("b", { text: sl.title || sl.project }), ` · ${model.shots(sl).length} shots · ${total.toFixed(1)} s · ${sl.aspect} · ${sl.fps} fps`),
      h("span", { class: "sb-gap" }),
      h("span", { class: "pill warn", id: "sbDirty", hidden: !S.dirty, text: "unsaved" }),
      h("button", { type: "button", class: `btn sm${S.dirty ? " primary" : ""}`, id: "sbSave", disabled: !S.dirty, onclick: () => save() }, ico("check"), "Save"),
      h("button", { type: "button", class: "btn sm", onclick: refresh, title: "Reload from disk" }, ico("refresh"), "Reload")));
    // make pictures and clips
    const sel = [...S.sel];
    body.append(h("div", { class: "sb-make card" },
      h("b", { text: "Pictures and clips" }),
      h("label", {}, "Make ", h("select", { class: "input", id: "sbStage" },
        h("option", { value: "all", text: "pictures, then clips" }), h("option", { value: "stills", text: "pictures only" }), h("option", { value: "clips", text: "clips only (from the pictures)" }))),
      h("label", {}, "Motion ", h("select", { class: "input", id: "sbMethod" },
        h("option", { value: "auto", text: "best for this computer" }), h("option", { value: "i2v", text: "image-to-video (GPU)" }), h("option", { value: "kenburns", text: "Ken Burns (any computer)" }))),
      h("label", { class: "sb-check" }, h("input", { type: "checkbox", id: "sbDraft", checked: true }), " Quick draft (832×480, about 3× faster)"),
      h("button", { type: "button", class: "btn sm primary", id: "sbMake", onclick: makeVisuals }, ico("image"), sel.length ? `Make for ${sel.length} selected` : "Make for all shots")));
    for (const sc of sl.scenes || []) {
      body.append(h("div", { class: "sb-scene" }, h("h3", { text: `${sc.scene_id}${sc.title ? ` · ${sc.title}` : ""}` }),
        h("button", { type: "button", class: "btn ghost sm", onclick: () => { const id = model.addShot(S.sl, sc.scene_id, (sl.languages || ["en"])[0]); if (id) { touch(); draw(); } } }, ico("plus"), "Add shot")));
      const grid = h("div", { class: "sb-grid", role: "list", "aria-label": `Shots in ${sc.scene_id}` });
      for (const shot of sc.shots || []) grid.append(card(shot, assets[shot.shot_id] || { assets: {} }));
      body.append(grid);
    }
  }
  function thumb(a, shot) {
    const box = h("div", { class: "sb-thumb" });
    const ar = (S.sl.aspect || "16:9").replace(":", " / ");
    box.style.aspectRatio = ar;
    if (a.clip) {
      box.append(h("video", { src: media(a.clip), poster: a.still ? media(a.still) : undefined, preload: "metadata", muted: true, playsinline: true, controls: true, "aria-label": `Clip for ${shot.shot_id}` }));
    } else if (a.still) {
      box.append(h("img", { src: media(a.still), alt: `Picture for ${shot.shot_id}`, loading: "lazy" }));
    } else {
      box.append(h("div", { class: "sb-nothumb" }, ico("image"), h("span", { text: shot.source === "footage" ? "Your footage" : shot.source === "graphics" ? "Graphics shot" : "No picture yet" })));
    }
    const m = a.clip_meta || {};
    const tag = !a.clip ? (a.still ? "picture" : "") : m.method === "i2v" ? "AI clip" : m.method === "kenburns" ? "Ken Burns" : "clip";
    if (tag) box.append(h("span", { class: `sb-tag ${m.method || ""}`, text: tag }));
    return box;
  }
  function card(shot, info) {
    const a = info.assets || {}; const id = shot.shot_id;
    const c = h("article", { class: "sb-card card", role: "listitem", draggable: "false", dataset: { shot: id }, "aria-label": `Shot ${id}` });
    c.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", id); c.classList.add("drag"); });
    c.addEventListener("dragend", () => { c.classList.remove("drag"); c.draggable = false; });
    c.addEventListener("dragover", (e) => { e.preventDefault(); c.classList.add("over"); });
    c.addEventListener("dragleave", () => c.classList.remove("over"));
    c.addEventListener("drop", (e) => {
      e.preventDefault(); c.classList.remove("over");
      const from = e.dataTransfer.getData("text/plain"); const rect = c.getBoundingClientRect();
      const after = (e.clientX - rect.left) > rect.width / 2;
      if (model.drop(S.sl, from, id, after)) { touch(); draw(); } else if (from !== id) say("Shots move inside their own scene (a shot's id starts with its scene).", "warn");
    });
    const head = h("div", { class: "sb-chead" },
      h("label", { class: "sb-pick", title: "Select for Make" }, h("input", { type: "checkbox", checked: S.sel.has(id), "aria-label": `Select ${id}`, onchange: (e) => { e.target.checked ? S.sel.add(id) : S.sel.delete(id); const b = q("#sbMake"); if (b) b.lastChild.textContent = S.sel.size ? `Make for ${S.sel.size} selected` : "Make for all shots"; } })),
      h("span", { class: "sb-handle", title: "Drag to reorder", "aria-hidden": "true", text: "⠿",
        onpointerdown: () => { c.draggable = true; }, onpointerup: () => { c.draggable = false; } }),
      h("b", { class: "sb-id", text: id }),
      h("span", { class: "sb-dur", text: `${Number(shot.duration_s).toFixed(2)} s` }),
      h("span", { class: "sb-gap" }),
      h("button", { type: "button", class: "icon-btn sm", "aria-label": `Move ${id} earlier`, title: "Earlier", onclick: () => { if (model.move(S.sl, id, -1)) { touch(); draw(); } } }, ico("up")),
      h("button", { type: "button", class: "icon-btn sm", "aria-label": `Move ${id} later`, title: "Later", onclick: () => { if (model.move(S.sl, id, 1)) { touch(); draw(); } } }, ico("down")),
      h("button", { type: "button", class: "icon-btn sm", "aria-label": `Remove ${id}`, title: "Remove shot", onclick: async () => { if (await ask(`Remove shot ${id} from the storyboard? Its files stay on disk.`, "Remove", true) && model.remove(S.sl, id)) { touch(); draw(); } } }, ico("trash")));
    c.append(head, thumb(a, shot));
    // trim
    const inS = shot.source === "footage" ? Number(shot.footage?.in_s || 0) : Number(S.trims[id] || 0);
    const len = a.clip_meta?.length_s;
    const canIn = !!a.clip || shot.source === "footage";
    const trim = h("div", { class: "sb-trim" },
      h("label", {}, "In ", h("input", { type: "number", class: "input", min: "0", step: "0.1", value: String(inS), disabled: !canIn, "aria-label": `In point for ${id} (seconds)`, title: canIn ? "Start this many seconds into the clip" : "Pictures have no in point" })),
      h("label", {}, "Out ", h("input", { type: "number", class: "input", min: "0.6", step: "0.1", value: String(r3(inS + Number(shot.duration_s))), "aria-label": `Out point for ${id} (seconds)` })),
      len ? h("small", { class: "muted", text: `clip ${len} s` }) : null,
      h("label", {}, h("span", { class: "sr", text: "Transition" }), h("select", { class: "input", "aria-label": `Transition after ${id}` },
        ...TRANSITIONS.map((t) => h("option", { value: t, text: t.replace("_", " "), selected: (shot.transition_out?.type || "cut") === t })))));
    const [inI, outI] = trim.querySelectorAll("input");
    const onTrim = () => { const r = model.trim(shot, inI.value, outI.value); if (canIn) { if (shot.source !== "footage") { if (r.in_s) S.trims[id] = r.in_s; else delete S.trims[id]; } } c.querySelector(".sb-dur").textContent = `${r.duration_s.toFixed(2)} s`; touch(); };
    inI.addEventListener("change", onTrim); outI.addEventListener("change", onTrim);
    trim.querySelector("select").addEventListener("change", (e) => { const t = e.target.value; shot.transition_out = t === "cut" ? { type: "cut", duration_s: 0 } : { type: t, duration_s: Number(S.settings?.crossfade_s || 0.3) || 0.3 }; touch(); });
    c.append(trim);
    // lines
    for (const ln of (info.lines || []).length ? info.lines : []) c.append(lineBox(shot, ln, info));
    if (!(info.lines || []).length) c.append(h("p", { class: "muted small", text: "No spoken line in this shot." }));
    // takes + regenerate
    const takes = a.takes || [];
    const tk = h("div", { class: "sb-takes" },
      h("button", { type: "button", class: "btn sm", disabled: shot.source !== "generate", title: "Make a new take of this clip (the current one is kept)", onclick: () => regen(id, "clip") }, ico("refresh"), "New clip"),
      h("button", { type: "button", class: "btn ghost sm", disabled: shot.source !== "generate", onclick: () => regen(id, "still") }, ico("image"), "New picture"));
    if (takes.length) {
      const s = h("select", { class: "input", "aria-label": `Switch take for ${id}` }, h("option", { value: "", text: `Current take (${takes.length} older)` }),
        ...takes.map((t) => h("option", { value: String(t.n), text: `Use take ${t.n}` })));
      s.addEventListener("change", async () => { if (!s.value) return; try { const r = await call("/regenerate", { project: S.proj, shot: id, use_version: Number(s.value) }); say(r.message); if (r.project && !S.dirty) { adopt(r.project); draw(); } else refresh(); } catch (e) { fail(e); } });
      tk.append(s);
    }
    c.append(tk);
    // details
    const det = h("details", { class: "sb-det" }, h("summary", { text: "Picture prompt and motion" }));
    const ip = h("textarea", { class: "input", rows: "3", "aria-label": `Picture prompt for ${id}` }); ip.value = shot.image_prompt || "";
    ip.addEventListener("input", () => { shot.image_prompt = ip.value; shot.action = shot.action && shot.action.length >= 3 ? shot.action : ip.value; touch(); });
    const vp = h("textarea", { class: "input", rows: "2", "aria-label": `Motion prompt for ${id}`, placeholder: "Motion only, e.g. slow push-in, mist drifts" }); vp.value = shot.video_prompt || "";
    vp.addEventListener("input", () => { if (vp.value.trim()) shot.video_prompt = vp.value; else delete shot.video_prompt; touch(); });
    const mo = h("select", { class: "input", "aria-label": `Motion for ${id}` }, ...["auto", "i2v", "kenburns", "still"].map((m) => h("option", { value: m, text: m, selected: (shot.motion || "auto") === m })));
    mo.addEventListener("change", () => { shot.motion = mo.value; touch(); });
    const seed = h("input", { type: "number", class: "input", min: "0", value: String(shot.seed ?? 0), "aria-label": `Seed for ${id}` });
    seed.addEventListener("change", () => { shot.seed = Math.max(0, parseInt(seed.value, 10) || 0); touch(); });
    det.append(h("label", { class: "sb-col" }, "Picture", ip), h("label", { class: "sb-col" }, "Motion prompt", vp),
      h("div", { class: "sb-row" }, h("label", {}, "Motion ", mo), h("label", {}, "Seed ", seed)));
    c.append(det);
    return c;
  }
  function lineBox(shot, ln, info) {
    const obj = model.line(shot, ln.key);
    const box = h("div", { class: "sb-line" });
    const ta = h("textarea", { class: "input", rows: "2", "aria-label": `${ln.who} line in ${shot.shot_id}`, dir: "auto" }); ta.value = obj?.text || "";
    ta.addEventListener("input", () => { if (obj) { obj.text = ta.value; touch(); } });
    const loc = model.voicesFor(S.voices, obj?.lang);
    const langSel = h("select", { class: "input sb-lang", "aria-label": `Language and accent for ${shot.shot_id}` },
      ...Object.entries(S.voices?.locales || {}).map(([code, e]) => h("option", { value: code, text: `${e.name}${e.status === "local" ? "" : " (no local voice)"}`, selected: loc?.code === code })));
    if (!loc && obj?.lang) langSel.prepend(h("option", { value: obj.lang, text: obj.lang, selected: true }));
    const voiceSel = h("select", { class: "input sb-voice", "aria-label": `Voice for ${shot.shot_id}` });
    const fillVoices = () => {
      const L = model.voicesFor(S.voices, langSel.value); voiceSel.replaceChildren(h("option", { value: "", text: "Default voice for this accent" }));
      for (const v of L?.voices || []) voiceSel.append(h("option", { value: v, text: v, selected: obj?.voice === v }));
      if (obj?.voice && ![...voiceSel.options].some((o) => o.value === obj.voice)) voiceSel.append(h("option", { value: obj.voice, text: obj.voice, selected: true }));
      voiceSel.disabled = !(L?.voices || []).length;
      hint.textContent = L ? (L.accents || (L.status === "local" ? "" : "No licensed local voice for this accent: Director gives copy-ready lines and free options instead of faking it.")) : "";
    };
    const hint = h("small", { class: "muted sb-hint" });
    langSel.addEventListener("change", () => { if (obj) { obj.lang = langSel.value; delete obj.voice; touch(); } fillVoices(); });
    voiceSel.addEventListener("change", () => { if (obj) { if (voiceSel.value) obj.voice = voiceSel.value; else delete obj.voice; touch(); } });
    fillVoices();
    const audio = h("audio", { controls: true, preload: "none", class: "sb-audio", hidden: !info.assets?.voice });
    if (info.assets?.voice && ln.key === "vo") audio.src = media(info.assets.voice);
    const prev = h("button", { type: "button", class: "btn sm", onclick: async () => {
      prev.disabled = true; prev.lastChild.textContent = "Speaking…";
      try {
        const r = await call("/preview", { project: S.proj, shot: shot.shot_id, key: ln.key, text: obj.text, lang: obj.lang, voice: obj.voice || "" });
        if (r.file) { audio.src = media(r.file) + `&t=${Date.now()}`; audio.hidden = false; audio.play().catch(() => {}); }
        if (!r.ok) say(r.message, "warn");
      } catch (e) { fail(e); } finally { prev.disabled = false; prev.lastChild.textContent = "Preview"; }
    } }, ico("volume"), "Preview");
    const state = { missing: "not recorded yet", changed: "line changed: re-recorded at render", ready: "recorded" }[info.voice_state] || "";
    box.append(h("div", { class: "sb-who" }, h("b", { text: ln.who }), state ? h("span", { class: `pill ${info.voice_state}`, text: state }) : null),
      ta, h("div", { class: "sb-row" }, langSel, voiceSel), hint, h("div", { class: "sb-row" }, prev, audio));
    return box;
  }
  async function makeVisuals() {
    if (!(await save(true))) return;
    try {
      const r = await call("/visuals", { project: S.proj, stage: q("#sbStage").value, method: q("#sbMethod").value, draft: q("#sbDraft").checked, shots: [...S.sel] });
      say(r.message); await loadStatus();
    } catch (e) { fail(e); }
  }
  async function regen(id, part) {
    if (!(await save(true))) return;
    try { const r = await call("/regenerate", { project: S.proj, shot: id, part, method: "auto" }); say(r.message); await loadStatus(); } catch (e) { fail(e); }
  }

  // ---------- words (pronunciations)
  async function drawWords() {
    const body = q("#sbBody");
    body.append(h("p", { class: "muted", text: "How voices say names, brands and places. Captions keep the normal spelling. Your list is saved in your Mewlith data folder; a project list stays with this project." }));
    const list = h("div", { class: "sb-words", id: "sbWords" }, h("p", { class: "muted", text: "Loading…" }));
    const word = h("input", { class: "input", id: "sbWord", placeholder: "Word or name, e.g. Siobhan", "aria-label": "Word" });
    const sayI = h("input", { class: "input", id: "sbSay", placeholder: "Say it like: shi-VAWN (or IPA /ʃɪˈvɔːn/)", "aria-label": "How to say it" });
    const scope = h("select", { class: "input", id: "sbScope", "aria-label": "Keep it in" }, h("option", { value: "user", text: "My list (all projects)" }), h("option", { value: "project", text: "This project only" }));
    const tv = h("select", { class: "input", id: "sbTestVoice", "aria-label": "Test voice" });
    for (const [code, e] of Object.entries(S.voices?.locales || {})) for (const v of e.voices || []) tv.append(h("option", { value: `${code}|${v}`, text: `${e.name} · ${v}` }));
    tv.value = [...tv.options].find((o) => o.value.startsWith("en-GB|"))?.value || tv.value;
    const audio = h("audio", { controls: true, preload: "none", hidden: true, class: "sb-audio" });
    const act = async (action, w, s) => {
      const [lang, voice] = (tv.value || "en-GB|").split("|");
      try {
        const r = await call("/pronunciations", { action, word: w, say: s || "", scope: scope.value, project: S.proj, voice, lang });
        if (r.file) { audio.src = media(r.file) + `&t=${Date.now()}`; audio.hidden = false; audio.play().catch(() => {}); }
        say(String(r.message || "").replace(/\s*Test it with action=test\.?/, "")); loadWords();
      } catch (e) { fail(e); }
    };
    body.append(h("div", { class: "card sb-addword" }, h("b", { text: "Add or test a word" }),
      h("div", { class: "sb-row" }, word, sayI), h("div", { class: "sb-row" }, scope, tv),
      h("div", { class: "sb-row" },
        h("button", { type: "button", class: "btn sm primary", onclick: () => word.value.trim() && sayI.value.trim() ? act("add", word.value.trim(), sayI.value.trim()) : say("Type the word and how to say it.", "warn") }, ico("plus"), "Add"),
        h("button", { type: "button", class: "btn sm", onclick: () => word.value.trim() ? act("test", word.value.trim(), sayI.value.trim()) : say("Type a word to hear it.", "warn") }, ico("volume"), "Test"), audio)),
      list, h("div", { id: "sbSuggest" }));
    S.wordAct = act;
    loadWords();
  }
  async function loadWords() {
    const list = q("#sbWords"); if (!list) return;
    try { S.words = await call(`/pronunciations?project=${encodeURIComponent(S.proj)}`); } catch (e) { list.replaceChildren(); fail(e); return; }
    list.replaceChildren(h("table", { class: "sb-table" },
      h("thead", {}, h("tr", {}, h("th", { text: "Word" }), h("th", { text: "Said as" }), h("th", { text: "Where" }), h("th", { text: "" }))),
      h("tbody", {}, ...S.words.entries.map((e) => h("tr", {},
        h("td", {}, h("span", { "data-copy": e.word, text: e.word })), h("td", {}, h("span", { "data-copy": e.say, text: e.say })), h("td", {}, h("span", { class: "pill", text: e.scope })),
        h("td", { class: "sb-acts" },
          h("button", { type: "button", class: "icon-btn sm", "aria-label": `Test ${e.word}`, title: "Test", onclick: () => S.wordAct("test", e.word, "") }, ico("volume")),
          e.scope === "built-in" ? null : h("button", { type: "button", class: "icon-btn sm", "aria-label": `Remove ${e.word}`, title: "Remove", onclick: () => S.wordAct("remove", e.word, "") }, ico("trash"))))))),
    h("p", { class: "muted small" }, "Your list: ", h("code", { "data-copy": "", text: S.words.user_file })));
    const sg = q("#sbSuggest"); sg.replaceChildren();
    if (S.words.suggestions?.length) {
      sg.append(h("div", { class: "card" }, h("b", { text: "Names in this script a voice may get wrong" }),
        h("div", { class: "sb-sugg" }, ...S.words.suggestions.slice(0, 30).map((s) => h("button", { type: "button", class: "sb-chip", title: `${s.why}, ${s.count}×`,
          onclick: () => { q("#sbWord").value = s.word; q("#sbSay").focus(); } }, ico("plus"), s.word)))));
    }
    hydrateIcons(q("#sbBody"));
  }

  // ---------- settings
  function drawSettings() {
    const body = q("#sbBody"); const s = S.settings;
    const set = (k, v) => { s[k] = v; touch(); };
    const gl = h("textarea", { class: "input", rows: "5", id: "sbGlossary", placeholder: "One word per line, e.g.\nMewlith\nMulith => Mewlith", "aria-label": "Caption glossary" }); gl.value = s.glossary || "";
    gl.addEventListener("input", () => set("glossary", gl.value));
    const cf = h("input", { type: "number", class: "input", min: "0", max: "3", step: "0.05", value: String(s.crossfade_s), id: "sbCrossfade", "aria-label": "Crossfade seconds" });
    cf.addEventListener("change", () => set("crossfade_s", Math.max(0, Math.min(3, Number(cf.value) || 0))));
    const dk = h("input", { type: "range", min: "0", max: "30", step: "1", value: String(s.duck_db), id: "sbDuck", "aria-label": "Music dip under speech (dB)" });
    const dkv = h("output", { for: "sbDuck", text: `${s.duck_db} dB` });
    dk.addEventListener("input", () => { dkv.textContent = `${dk.value} dB`; set("duck_db", Number(dk.value)); });
    const mu = h("select", { class: "input", id: "sbMusic", "aria-label": "Music" }, h("option", { value: "", text: "No music" }), ...(S.view.music || []).map((m) => h("option", { value: m, text: m, selected: s.music === m })));
    mu.addEventListener("change", () => set("music", mu.value));
    const pl = h("select", { class: "input", id: "sbPlatform", "aria-label": "Loudness for" }, h("option", { value: "", text: "Social (-14 LUFS)" }), ...((S.status?.platforms) || []).map((p) => h("option", { value: p, text: p, selected: s.platform === p })));
    pl.addEventListener("change", () => set("platform", pl.value));
    const ai = h("select", { class: "input", id: "sbAiLabel", "aria-label": "AI label" }, ...[["start", "On screen for the first seconds, and in the file"], ["always", "On screen all the time, and in the file"], ["none", "In the file only"]].map(([v, t]) => h("option", { value: v, text: t, selected: s.ai_label === v })));
    ai.addEventListener("change", () => set("ai_label", ai.value));
    const cap = h("input", { type: "checkbox", id: "sbCaptions", checked: !!s.captions });
    cap.addEventListener("change", () => set("captions", cap.checked));
    body.append(h("div", { class: "sb-settings" },
      h("section", { class: "card" }, h("h3", { text: "Captions" }), h("label", { class: "sb-check" }, cap, " Burn captions into the video (also saved as .srt)"),
        h("label", { class: "sb-col" }, "Glossary: brand words and names spelled your way", gl),
        h("small", { class: "muted", text: "Words in your pronunciation list are added automatically." })),
      h("section", { class: "card" }, h("h3", { text: "Joins" }), h("label", {}, "Crossfade ", cf, " seconds"),
        h("button", { type: "button", class: "btn sm", id: "sbApplyXfade", onclick: () => { model.crossfade(S.sl, s.crossfade_s); touch(); toast?.(s.crossfade_s ? `Every join is now a ${s.crossfade_s} s dissolve` : "Every join is now a cut"); } }, "Apply to every join")),
      h("section", { class: "card" }, h("h3", { text: "Sound" }), h("label", { class: "sb-col" }, "Music", mu),
        h("label", { class: "sb-col" }, "Music dips under speech by ", h("span", { class: "sb-row" }, dk, dkv)),
        h("label", { class: "sb-col" }, "Loudness", pl)),
      h("section", { class: "card" }, h("h3", { text: "AI label" }), ai)),
    h("div", { class: "sb-bar" }, h("span", { class: "sb-gap" }), h("span", { class: "pill warn", id: "sbDirty", hidden: !S.dirty, text: "unsaved" }),
      h("button", { type: "button", class: `btn sm${S.dirty ? " primary" : ""}`, id: "sbSave", disabled: !S.dirty, onclick: () => save() }, ico("check"), "Save")));
  }

  // ---------- render
  function drawRenderSteps() {
    const ul = q("#sbSteps"); if (!ul) return;
    const r = S.status?.render || {};
    const mine = r.project === S.proj;
    ul.replaceChildren(...Object.entries(STEP_LABEL).map(([k, t], i) => {
      const n = i + 1; const st = !mine ? "" : r.state === "done" ? "done" : (r.i || 0) > n ? "done" : r.step === k ? (r.state === "running" ? "now" : r.state) : "";
      return h("li", { class: `sb-step ${st}` }, h("span", { class: "sb-dot", "aria-hidden": "true" }), t, st === "now" ? h("small", { text: " — working…" }) : null);
    }));
    const out = q("#sbOut"); if (!out) return;
    out.replaceChildren();
    if (!mine) return;
    for (const n of r.notes || []) out.append(h("div", { class: "sb-note warn" }, md(n)));
    if (r.state === "error") out.append(h("div", { class: "sb-note bad", role: "alert" }, md(r.error)));
    if (r.state === "cancelled") out.append(h("p", { class: "muted", text: "Stopped. Files already made are kept." }));
    if (r.state === "done" && r.output) {
      const abs = `${S.proj.replace(/[\\/]+$/, "")}/${r.output}`;
      out.append(h("div", { class: "card sb-result" },
        h("video", { src: media(r.output) + `&t=${Math.round(r.finished || 0)}`, controls: true, preload: "metadata", class: "sb-player", "aria-label": "Finished video" }),
        h("div", { class: "sb-row" },
          h("a", { class: "btn sm primary", href: media(r.output, true), download: "" }, ico("download"), "Export (download)"),
          h("button", { type: "button", class: "btn sm", onclick: () => { const v = out.querySelector("video"); v.requestFullscreen?.().catch(() => {}); v.play().catch(() => {}); } }, ico("play"), "Open")),
        h("p", { class: "small" }, "Saved in the project: ", h("code", { "data-copy": "", text: abs }))));
    }
    hydrateIcons(out);
  }
  function drawRender() {
    const body = q("#sbBody"); const r = S.status?.render || {};
    const running = r.state === "running";
    body.append(h("div", { class: "card sb-render" },
      h("p", { text: "Render records any changed lines, cuts every shot with its trims and joins, mixes the voices over the music, sets the loudness, adds captions and the AI label, and saves the video in the project's exports folder." }),
      h("ol", { class: "sb-steps", id: "sbSteps" }),
      h("div", { class: "sb-row" },
        h("button", { type: "button", class: "btn primary", id: "sbRender", disabled: running, onclick: async () => {
          if (!(await save(true))) return;
          try { const st = await call("/render", { project: S.proj }); S.status = { ...(S.status || {}), render: st }; drawJob(); drawRenderSteps(); q("#sbRender").disabled = true; } catch (e) { fail(e); }
        } }, ico("play"), "Render video"),
        h("button", { type: "button", class: "btn", id: "sbStop", disabled: !running, onclick: async () => { try { say((await call("/render/cancel", {})).message); } catch (e) { fail(e); } } }, ico("stop"), "Stop"))),
    h("div", { id: "sbOut" }));
    if (S.view.exports?.length && !(r.project === S.proj && r.output)) {
      body.append(h("div", { class: "card" }, h("b", { text: "Earlier exports" }), h("ul", { class: "sb-exports" },
        ...S.view.exports.map((f) => h("li", {}, h("a", { href: media(f, true), download: "" , text: f }))))));
    }
    drawRenderSteps();
  }

  // ---------- boot
  (async () => {
    await Promise.all([loadStatus(), loadProjects(), call("/voices").then((v) => { S.voices = v; }).catch(fail)]);
    const want = sessionStorage.getItem("mewlith_storyboard_project");
    if (want) { q("#sbProj").value = want; await openProject(want); } else draw();
  })();
  return host;
}

/* Director video editor ("Make a video", #/storyboard).
   Laid out like a familiar video editor: a preview player in the middle, a multi-track timeline (video,
   voice, music, captions) along the bottom, media and tools on the left and the selected clip's settings
   on the right; Export in the top bar. A quick start turns an idea into a drafted video.
   Every action calls /api/director/storyboard/*, a thin layer over the same director_* functions the
   assistant uses (no logic is duplicated here). Text from projects, scripts and tool output is put on the
   page with textContent, or through the app's renderMarkdown (DOMPurify) for messages that carry
   copy-ready setup steps. Nothing typed here is ever run as a command. */
import { icon, hydrateIcons } from "./icons.js";

const API = "/api/director/storyboard";
const STEP_LABEL = { clips: "Gather clips and trims", voices: "Record changed lines", cut: "Cut the shots together",
  mix: "Mix voices and music", picture: "Put the sound on the picture", loudness: "Set the loudness",
  captions: "Captions", label: "AI label and save" };
const TRANSITIONS = ["cut", "dissolve", "fade_black", "fade_white", "wipe_left", "wipe_right", "slide_left", "slide_right"];
const TIERS = { cpu: "No NVIDIA graphics card: shots move with a slow zoom", gpu8: "8 GB graphics card", gpu12: "12 GB graphics card", gpu24: "24 GB graphics card" };
const ASPECTS = [["16:9", "Landscape"], ["9:16", "Portrait"], ["1:1", "Square"]];
const clone = (v) => JSON.parse(JSON.stringify(v));
const r3 = (n) => Math.round(Number(n) * 1000) / 1000;
const PROJECT_KEY = "mewlith_storyboard_project";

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
  /** Add a shot right after `afterId` (same scene); returns the new id. */
  insertAfter(sl, afterId, lang) {
    const f = afterId ? model.find(sl, afterId) : null;
    const sc = f ? f.sc : (sl.scenes || [])[(sl.scenes || []).length - 1]; if (!sc) return "";
    const id = model.addShot(sl, sc.scene_id, lang); if (!id) return "";
    if (f) { const s = sc.shots.pop(); sc.shots.splice(f.i + 1, 0, s); }
    model.endCut(sl); return id;
  },
  /** Where each shot sits on the timeline (seconds from the start). */
  layout(sl) {
    let t = 0;
    return model.shots(sl).map(({ scene, shot }) => { const d = Number(shot.duration_s) || 0; const e = { id: shot.shot_id, scene, shot, start: t, dur: d }; t += d; return e; });
  },
  total(sl) { return model.shots(sl).reduce((a, x) => a + (Number(x.shot.duration_s) || 0), 0); },
  /** Timecode mm:ss.t */
  tc(sec) { const s = Math.max(0, Number(sec) || 0); const m = Math.floor(s / 60); const r = s - m * 60; return `${String(m).padStart(2, "0")}:${r.toFixed(1).padStart(4, "0")}`; },
  /** Snap a time to the grid (and to nearby points), when snapping is on. */
  snap(t, on, points = [], grid = 0.25, near = 0.15) {
    if (!on) return Math.round(t * 100) / 100;
    for (const p of points) if (Math.abs(p - t) <= near) return p;
    return Math.round(t / grid) * grid;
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

/** The spoken lines in a shot, worked out locally (same rule as the server's _lines). */
function linesOf(shot) {
  const out = [];
  if (shot.vo && typeof shot.vo === "object") out.push({ key: "vo", who: "Narrator", ...shot.vo });
  (shot.dialogue || []).forEach((d, i) => { if (d && typeof d === "object") out.push({ key: `d${i}`, who: d.character || "Speaker", ...d }); });
  return out;
}
const ago = (t) => { const s = Math.max(0, Date.now() / 1000 - Number(t || 0)); return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`; };

export function mountStoryboard({ api, page, toast, renderMarkdown, confirmDialog, promptDialog, startNew = false }) {
  const ask = (t, ok = "OK", danger = false) => (confirmDialog ? confirmDialog(t, { ok, danger }) : Promise.resolve(window.confirm(t)));
  const askText = (t, v, ok) => (promptDialog ? promptDialog(t, v, { ok }) : Promise.resolve(window.prompt(t, v)));
  const host = page("Make a video", "Type an idea, or open one of your videos, then edit it like any video editor. It runs on this computer.",
    `<div id="sbRoot" class="ed"></div>`);
  const root = host.querySelector("#sbRoot");
  const S = { proj: null, sl: null, sha: "", settings: null, trims: {}, view: null, voices: null, status: null, words: null,
    sel: null, t: 0, playing: false, zoom: 48, snap: true, panel: "media", sheet: "", rev: 0, saved: 0, saving: false,
    saveErr: "", conflict: false, undo: [], redo: [], timer: 0, saveT: 0, last: {}, projects: [], qs: { aspect: "16:9", seconds: 30, lang: "en-GB", voice: "" } };
  const md = (text) => { const d = renderMarkdown(String(text || "")); d.classList.add("sb-md"); return d; };
  const q = (s) => root.querySelector(s);
  const media = (file, dl, proj) => `${API}/media?project=${encodeURIComponent(proj || S.proj)}&file=${encodeURIComponent(file)}${dl ? "&download=true" : ""}`;
  const say = (msg, kind = "ok") => {
    const box = q("#sbMsg"); if (!box) return;
    box.replaceChildren(h("div", { class: `sb-note ${kind}`, role: kind === "bad" ? "alert" : "status" },
      h("button", { type: "button", class: "icon-btn sm sb-x", "aria-label": "Dismiss", onclick: () => box.replaceChildren() }, ico("x")), md(msg)));
    hydrateIcons(box);
  };
  const fail = (e) => { toast?.(String(e.message || e).split("\n")[0].slice(0, 140), "bad"); say(e.message || String(e), "bad"); };
  async function call(path, body, method) { return api(API + path, body, method); }
  const dirty = () => S.rev !== S.saved;
  const assetsOf = (id) => (S.view?.shots || []).find((s) => s.id === id) || { assets: {}, lines: [] };
  const lang0 = () => (S.sl?.languages || ["en-GB"])[0];

  // ---------- data
  async function loadStatus() {
    try { S.status = await call("/status"); } catch (e) { S.status = null; }
    drawJob(); drawMake();
  }
  async function loadProjects() {
    try { S.projects = (await call("/projects")).projects || []; } catch (e) { S.projects = []; fail(e); }
  }
  function adopt(v, keepSel) {
    S.proj = v.project; S.sl = clone(v.shotlist); S.sha = v.sha; S.settings = clone(v.settings); S.view = v;
    S.trims = Object.fromEntries((v.shots || []).filter((s) => s.in_s).map((s) => [s.id, s.in_s]));
    S.rev = S.saved = 0; S.saveErr = ""; S.conflict = false;
    if (!keepSel || !model.find(S.sl, S.sel)) S.sel = null;
    sessionStorage.setItem(PROJECT_KEY, v.project);
  }
  async function openProject(path) {
    if (!path) return;
    try { adopt(await call(`/project?project=${encodeURIComponent(path)}`)); S.undo = []; S.redo = []; S.t = 0; S.words = null; editor(); }
    catch (e) { sessionStorage.removeItem(PROJECT_KEY); home(); fail(e); }
  }
  async function reload() {
    if (!S.proj) return;
    if (dirty() && !(await ask("Load the version saved on disk? Changes made here since the last save are dropped.", "Load from disk", true))) return;
    try { adopt(await call(`/project?project=${encodeURIComponent(S.proj)}`), true); drawAll(); } catch (e) { fail(e); }
  }
  /** Saves now. Returns true when everything typed so far is on disk. */
  async function save() {
    if (!S.proj) return false;
    clearTimeout(S.saveT); S.saveT = 0;
    if (!dirty()) return true;
    if (S.saving) { await new Promise((r) => setTimeout(r, 150)); return save(); }
    if (S.conflict) return false;
    S.saving = true; drawSave();
    const rev = S.rev;
    try {
      const v = await call("/project", { project: S.proj, shotlist: S.sl, sha: S.sha, settings: S.settings, trims: S.trims }, "PUT");
      S.sha = v.sha; S.view = v; S.saved = rev; S.saveErr = "";
      if (rev === S.rev) { S.sl = clone(v.shotlist); S.settings = clone(v.settings); }
      return rev === S.rev ? true : (S.saving = false, save());
    } catch (e) {
      S.saveErr = String(e.message || e);
      if (/changed on disk|409/i.test(S.saveErr)) { S.conflict = true; say("This video was changed somewhere else (maybe by the assistant). **Reload** to get that version; your changes since the last save are dropped.", "warn"); }
      else fail(e);
      return false;
    } finally { S.saving = false; drawSave(); if (S.proj && !q("#sbInsp")?.contains(document.activeElement)) { drawTimeline(); drawInspector(); } else drawTimeline(); }
  }
  /** Call after every edit: autosaves shortly after the last change. */
  function touch() {
    S.rev += 1; drawSave();
    clearTimeout(S.saveT); S.saveT = setTimeout(() => { save(); }, 1200);
  }
  // undo / redo: whole-project snapshots (small JSON)
  const snap = () => JSON.stringify({ sl: S.sl, trims: S.trims, settings: S.settings });
  function mark() { S.undo.push(snap()); if (S.undo.length > 60) S.undo.shift(); S.redo = []; drawUndo(); }
  function restore(from, to) {
    if (!from.length) return;
    to.push(snap()); const s = JSON.parse(from.pop());
    S.sl = s.sl; S.trims = s.trims; S.settings = s.settings;
    if (!model.find(S.sl, S.sel)) S.sel = null;
    touch(); drawAll();
  }
  const undo = () => restore(S.undo, S.redo);
  const redo = () => restore(S.redo, S.undo);
  /** An edit: snapshot for undo, change, autosave, redraw. */
  function edit(fn, redraw = true) { mark(); const ok = fn(); if (ok === false) { S.undo.pop(); drawUndo(); return false; } touch(); if (redraw) drawAll(); return true; }

  // ---------- home: quick start + your videos
  function home() {
    stop(); S.proj = null; sessionStorage.removeItem(PROJECT_KEY);
    root.className = "ed ed-homeview";
    const qs = S.qs;
    const idea = h("textarea", { class: "input ed-idea", id: "qsIdea", rows: "4", maxlength: "2000", dir: "auto",
      placeholder: "What is the video about? e.g. A calm morning by the sea: waves, a fox on the dunes, coffee on a terrace, mist over a lake.", "aria-label": "Your idea" });
    const seg = (name, opts, cur, set) => h("div", { class: "ed-seg", role: "radiogroup", "aria-label": name },
      ...opts.map(([v, t]) => h("button", { type: "button", role: "radio", class: "ed-segb", "aria-checked": String(String(v) === String(cur)), dataset: { v: String(v) },
        onclick: (e) => { set(v); e.currentTarget.parentNode.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b === e.currentTarget))); } }, t)));
    const langSel = h("select", { class: "input", id: "qsLang", "aria-label": "Language and accent" });
    const voiceSel = h("select", { class: "input", id: "qsVoice", "aria-label": "Voice" });
    const fillLang = () => {
      langSel.replaceChildren(...Object.entries(S.voices?.locales || { "en-GB": { name: "English (UK)", status: "local" } }).map(([code, e]) =>
        h("option", { value: code, text: `${e.name}${e.status === "local" ? "" : " (no local voice)"}`, selected: code === qs.lang })));
      fillVoice();
    };
    const fillVoice = () => {
      const L = model.voicesFor(S.voices, langSel.value || qs.lang);
      voiceSel.replaceChildren(h("option", { value: "", text: "Default voice" }), ...(L?.voices || []).map((v) => h("option", { value: v, text: v, selected: v === qs.voice })));
    };
    langSel.addEventListener("change", () => { qs.lang = langSel.value; qs.voice = ""; fillVoice(); });
    voiceSel.addEventListener("change", () => { qs.voice = voiceSel.value; });
    const go = h("button", { type: "button", class: "btn primary ed-go", id: "qsGo", onclick: () => quickStart(idea.value) }, ico("sparkle"), "Make my video");
    idea.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) go.click(); });
    const grid = h("div", { class: "ed-videos", id: "sbVideos" });
    root.replaceChildren(
      h("div", { id: "sbMsg", class: "sb-msgs", "aria-live": "polite" }),
      h("section", { class: "ed-quick card", "aria-labelledby": "qsTitle" },
        h("div", { class: "ed-quick-head" }, h("span", { class: "ed-quick-ico" }, ico("sparkle")),
          h("div", {}, h("h3", { id: "qsTitle", text: "Make a video from an idea" }),
            h("p", { class: "muted", text: "Director writes the lines and plans the shots, then opens the editor. Change anything before you make pictures and export." }))),
        idea,
        h("div", { class: "ed-quick-opts" },
          h("div", { class: "ed-opt" }, h("span", { class: "ed-optl", text: "Shape" }), seg("Shape", ASPECTS.map(([a, t]) => [a, `${t} ${a}`]), qs.aspect, (v) => { qs.aspect = v; })),
          h("div", { class: "ed-opt" }, h("span", { class: "ed-optl", text: "Length" }), seg("Length", [[15, "15 s"], [30, "30 s"], [60, "1 min"]], qs.seconds, (v) => { qs.seconds = v; })),
          h("div", { class: "ed-opt ed-opt-voice" }, h("span", { class: "ed-optl", text: "Voice" }), h("div", { class: "ed-row" }, langSel, voiceSel))),
        h("div", { class: "ed-quick-go" }, go,
          h("button", { type: "button", class: "btn ghost", id: "qsBlank", onclick: blank }, ico("plus"), "Start with a blank video"),
          h("small", { class: "muted", id: "qsHint", text: "Uses the AI you set up in Mewlith; with none, each sentence you type becomes a line." }))),
      h("section", { class: "ed-yours" }, h("div", { class: "ed-yours-head" }, h("h3", { text: "Your videos" })), grid));
    fillLang();
    drawVideos();
    hydrateIcons(root);
    if (startNew) setTimeout(() => idea.focus(), 50);
  }
  function drawVideos() {
    const grid = q("#sbVideos"); if (!grid) return;
    if (!S.projects.length) { grid.replaceChildren(h("p", { class: "muted", text: "No videos yet. Type an idea above to make your first one." })); return; }
    grid.replaceChildren(...S.projects.map((p) => {
      const th = h("div", { class: "ed-vthumb" });
      th.style.aspectRatio = String(p.aspect || "16:9").replace(":", " / ");
      if (p.thumb) th.append(h("img", { src: media(p.thumb, false, p.path), alt: "", loading: "lazy" })); else th.append(ico("play"));
      return h("button", { type: "button", class: "ed-video", dataset: { path: p.path }, "aria-label": `Open ${p.title || p.name}`, onclick: () => openProject(p.path) },
        th, h("b", { text: p.title || p.name }),
        h("small", { class: "muted", text: `${p.shots ?? "?"} shots · ${p.seconds ? `${Math.round(p.seconds)} s` : "?"} · ${p.aspect || ""} · ${ago(p.modified)}` }));
    }));
  }
  async function quickStart(idea) {
    idea = String(idea || "").trim();
    if (idea.length < 3) { say("Type a few words about the video first.", "warn"); q("#qsIdea")?.focus(); return; }
    const go = q("#qsGo"); go.disabled = true; go.lastChild.textContent = "Writing the lines and shots…";
    try {
      const v = await call("/quickstart", { idea, aspect: S.qs.aspect, lang: S.qs.lang, voice: S.qs.voice, seconds: Number(S.qs.seconds) });
      adopt(v); S.undo = []; S.redo = []; S.t = 0; S.sel = model.shots(S.sl)[0]?.shot.shot_id || null;
      editor();
      say(v.drafted_by === "ai" ? "Drafted with your AI. Read the lines, change anything, then use **Make** to create the pictures and clips, and **Export**."
        : "Drafted from your words (no AI is set up, or it did not answer). Each sentence is a line; change anything, then **Make** pictures and clips, and **Export**.");
    } catch (e) { fail(e); } finally { if (go.isConnected) { go.disabled = false; go.lastChild.textContent = "Make my video"; } }
  }
  async function blank() {
    const name = await askText("Name for the new video (letters, digits, _ and -)", "My_Video", "Create");
    if (!name) return;
    try { const v = await call("/projects", { name: name.trim(), aspect: S.qs.aspect, lang: S.qs.lang }); adopt(v); S.undo = []; S.redo = []; editor(); say(`Made **${v.name}** with three starter shots.`); }
    catch (e) { fail(e); }
  }

  // ---------- editor layout
  function editor() {
    root.className = "ed ed-editing";
    const sl = S.sl;
    const title = h("input", { class: "ed-title", id: "edTitle", "aria-label": "Video name", maxlength: "120", spellcheck: "false" });
    title.value = sl.title || S.view.name;
    let tMark = false;
    title.addEventListener("focus", () => { tMark = false; });
    title.addEventListener("input", () => { if (!tMark) { mark(); tMark = true; } S.sl.title = title.value; touch(); });
    const aspect = h("div", { class: "ed-seg sm", role: "radiogroup", "aria-label": "Shape", id: "edAspect" },
      ...ASPECTS.map(([a, t]) => h("button", { type: "button", role: "radio", class: "ed-segb", title: t, dataset: { v: a }, "aria-checked": String((sl.aspect || "16:9") === a),
        onclick: () => { if ((S.sl.aspect || "16:9") === a) return; edit(() => { S.sl.aspect = a; }); say(`Shape set to ${t} ${a}. Make the pictures again so they fit the new shape (old ones are cropped).`, "warn"); } }, a)));
    const tabs = [["media", "folder", "Media"], ["make", "sparkle", "Make"], ["voices", "mic", "Voices"], ["text", "edit", "Text"]];
    root.replaceChildren(
      h("header", { class: "ed-top" },
        h("button", { type: "button", class: "btn ghost sm", id: "edHome", title: "All your videos", onclick: async () => { await save(); await loadProjects(); home(); } }, ico("back"), h("span", { class: "ed-hide-s", text: "Videos" })),
        title,
        h("span", { class: "ed-save", id: "edSave", role: "status", "aria-live": "polite" }),
        h("span", { class: "ed-gap" }),
        h("button", { type: "button", class: "icon-btn", id: "edUndo", "aria-label": "Undo", title: "Undo (Ctrl+Z)", onclick: undo }, ico("back")),
        h("button", { type: "button", class: "icon-btn", id: "edRedo", "aria-label": "Redo", title: "Redo (Ctrl+Shift+Z)", onclick: redo }, ico("forward")),
        aspect,
        h("button", { type: "button", class: "icon-btn", id: "edGear", "aria-label": "Settings", title: "Sound, captions, transitions, words", onclick: () => openDrawer() }, ico("settings")),
        h("button", { type: "button", class: "btn primary ed-export", id: "edExport", onclick: () => openExport() }, ico("download"), "Export")),
      h("div", { id: "sbJob", class: "ed-job", hidden: true }),
      h("div", { id: "sbMsg", class: "sb-msgs", "aria-live": "polite" }),
      h("div", { class: "ed-main" },
        h("aside", { class: "ed-left", id: "edLeft", "aria-label": "Media and tools" },
          h("div", { class: "ed-tabs", role: "tablist", "aria-label": "Tools" }, ...tabs.map(([k, i, t]) =>
            h("button", { type: "button", role: "tab", class: "ed-tab", id: `edTab-${k}`, dataset: { tab: k }, "aria-selected": String(S.panel === k),
              onclick: () => { S.panel = k; S.sheet = S.sheet === "left" && root.classList.contains("ed-narrow") && S.panel === k ? S.sheet : "left"; drawLeft(); sheet("left"); } }, ico(i), h("span", { text: t })))),
          h("div", { class: "ed-panel", id: "edPanel" })),
        h("section", { class: "ed-stage", "aria-label": "Preview" },
          h("div", { class: "ed-screenwrap" }, h("div", { class: "ed-screen", id: "edScreen" })),
          h("div", { class: "ed-transport" },
            h("button", { type: "button", class: "icon-btn", id: "edStart", "aria-label": "Go to start", title: "Go to start", onclick: () => seek(0) }, ico("back")),
            h("button", { type: "button", class: "ed-play", id: "edPlay", "aria-label": "Play", title: "Play / pause (Space)", onclick: () => (S.playing ? stop() : play()) }, ico("play")),
            h("span", { class: "ed-tc", id: "edTc" }),
            h("input", { type: "range", class: "ed-scrub", id: "edScrub", min: "0", step: "0.05", "aria-label": "Scrub", oninput: (e) => seek(Number(e.target.value)) }),
            h("span", { class: "ed-note muted", text: "Preview: the export joins, mixes and sets the loudness" }))),
        h("aside", { class: "ed-insp", id: "sbInsp", "aria-label": "Selected clip" })),
      h("section", { class: "ed-tl", "aria-label": "Timeline" },
        h("div", { class: "ed-tlbar" },
          h("button", { type: "button", class: "btn ghost sm", id: "edAdd", title: "Add a shot after the selected one", onclick: () => { let id = ""; if (edit(() => { id = model.insertAfter(S.sl, S.sel, lang0()); return !!id; })) { S.sel = id; drawAll(); } } }, ico("plus"), "Shot"),
          h("button", { type: "button", class: "btn ghost sm", id: "edDel", title: "Remove the selected shot (Delete)", onclick: () => removeSel() }, ico("trash"), h("span", { class: "ed-hide-s", text: "Remove" })),
          h("span", { class: "ed-gap" }),
          h("span", { class: "muted small ed-total", id: "edTotal" }),
          h("button", { type: "button", class: "icon-btn sm", id: "edSnap", "aria-pressed": String(S.snap), title: "Snap to the grid, the playhead and other clips", "aria-label": "Snapping", onclick: (e) => { S.snap = !S.snap; e.currentTarget.setAttribute("aria-pressed", String(S.snap)); } }, ico("target")),
          h("button", { type: "button", class: "icon-btn sm", id: "edZoomOut", "aria-label": "Zoom out", title: "Zoom out", onclick: () => zoom(1 / 1.4) }, h("span", { class: "ed-glyph", text: "−" })),
          h("button", { type: "button", class: "icon-btn sm", id: "edZoomIn", "aria-label": "Zoom in", title: "Zoom in", onclick: () => zoom(1.4) }, ico("zoom_in")),
          h("button", { type: "button", class: "btn ghost sm", id: "edFit", title: "Fit the whole video", onclick: () => fit() }, "Fit")),
        h("div", { class: "ed-tlbody" },
          h("div", { class: "ed-tlabels", "aria-hidden": "true" }, h("div", { class: "ed-tlab ruler" }),
            ...[["play", "Video"], ["mic", "Voice"], ["volume", "Music"], ["list", "Captions"]].map(([i, t]) => h("div", { class: "ed-tlab" }, ico(i), h("span", { text: t })))),
          h("div", { class: "ed-tlscroll", id: "edScroll" }, h("div", { class: "ed-tlin", id: "edTracks" })))),
      h("nav", { class: "ed-mobilebar", "aria-label": "Tools" }, ...tabs.map(([k, i, t]) =>
        h("button", { type: "button", class: "ed-mtab", dataset: { tab: k }, onclick: () => { S.panel = k; drawLeft(); sheet("left"); } }, ico(i), h("span", { text: t }))),
        h("button", { type: "button", class: "ed-mtab", onclick: () => openDrawer() }, ico("settings"), h("span", { text: "Settings" }))),
      h("div", { class: "ed-scrim", id: "edScrim", hidden: true, onclick: () => { closeDrawer(); closeExport(); sheet(""); } }),
      h("aside", { class: "ed-drawer", id: "edDrawer", hidden: true, "aria-label": "Settings", role: "dialog" }),
      h("aside", { class: "ed-exportp", id: "edExportP", hidden: true, "aria-label": "Export", role: "dialog" }));
    narrow();
    if (S.sel == null) S.sel = model.shots(S.sl)[0]?.shot.shot_id || null;
    if (!S.zoomSet) fit(true);
    drawAll();
    hydrateIcons(root);
    drawJob();
  }
  function narrow() { root.classList.toggle("ed-narrow", root.clientWidth > 0 && root.clientWidth < 900); }
  function sheet(which) {
    S.sheet = which;
    q("#edLeft")?.classList.toggle("open", which === "left");
    q("#sbInsp")?.classList.toggle("open", which === "insp");
    const sc = q("#edScrim"); if (sc) sc.hidden = !(which && root.classList.contains("ed-narrow")) && q("#edDrawer").hidden && q("#edExportP").hidden;
  }
  function drawAll() {
    if (!S.proj || !q("#edTracks")) return;
    const t = q("#edTitle"); if (t && document.activeElement !== t) t.value = S.sl.title || S.view.name;
    q("#edAspect")?.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.v === (S.sl.aspect || "16:9"))));
    drawSave(); drawUndo(); drawLeft(); drawTimeline(); drawInspector();
    { const dr = q("#edDrawer"); if (dr && !dr.hidden && !dr.contains(document.activeElement)) drawDrawer(); } seek(Math.min(S.t, model.total(S.sl)));
  }
  function drawSave() {
    const el = q("#edSave"); if (!el) return;
    const [cls, txt] = S.conflict ? ["bad", "Changed elsewhere"] : S.saving ? ["", "Saving…"] : S.saveErr && dirty() ? ["bad", "Not saved"] : dirty() ? ["", "Edited"] : ["ok", "Saved"];
    const ds = q("#edDSave"); if (ds) { ds.className = `ed-dsave ${cls}`; ds.replaceChildren(...(cls === "ok" ? [ico("check"), "Saved"] : [txt])); }
    el.className = `ed-save ${cls}`; el.replaceChildren(h("span", { class: "ed-dot", "aria-hidden": "true" }), txt);
    if (S.conflict || (S.saveErr && dirty())) el.append(h("button", { type: "button", class: "btn sm", id: "edReload", onclick: S.conflict ? () => { S.rev = S.saved; reload(); } : save }, S.conflict ? "Reload" : "Try again"));
  }
  function drawUndo() { const u = q("#edUndo"), r = q("#edRedo"); if (u) u.disabled = !S.undo.length; if (r) r.disabled = !S.redo.length; }
  function removeSel() {
    const id = S.sel; if (!id) return;
    ask(`Remove shot ${id}? Its files stay on disk, and Undo brings it back.`, "Remove", true).then((ok) => {
      if (!ok) return;
      const list = model.layout(S.sl); const i = list.findIndex((x) => x.id === id);
      if (edit(() => model.remove(S.sl, id))) { S.sel = (list[i + 1] || list[i - 1] || {}).id || null; drawAll(); }
      else say("Each scene keeps at least one shot.", "warn");
    });
  }

  // ---------- left panel: media, make, voices, text
  function drawLeft() {
    root.querySelectorAll(".ed-tab,.ed-mtab").forEach((b) => b.dataset.tab && b.setAttribute("aria-selected", String(b.dataset.tab === S.panel)));
    const p = q("#edPanel"); if (!p) return;
    if (p.contains(document.activeElement) && document.activeElement.matches("textarea,input[type=text]")) return; // don't yank a box you're typing in
    p.replaceChildren(h("div", { class: "ed-panelhead" }, h("b", { text: { media: "Media", make: "Make pictures and clips", voices: "Voices", text: "Script" }[S.panel] }),
      h("button", { type: "button", class: "icon-btn sm ed-sheetx", "aria-label": "Close", onclick: () => sheet("") }, ico("x"))));
    ({ media: panelMedia, make: panelMake, voices: panelVoices, text: panelText })[S.panel](p);
    hydrateIcons(p);
  }
  function thumbOf(id) { const a = assetsOf(id).assets || {}; return a.still ? media(a.still) : ""; }
  function panelMedia(p) {
    const list = h("div", { class: "ed-mgrid", role: "list", "aria-label": "Shots" });
    for (const e of model.layout(S.sl)) {
      const a = assetsOf(e.id).assets || {};
      const th = h("div", { class: "ed-mthumb" }); th.style.aspectRatio = (S.sl.aspect || "16:9").replace(":", " / ");
      if (a.still) th.append(h("img", { src: media(a.still), alt: "", loading: "lazy" })); else th.append(ico("image"));
      const tag = a.clip ? (a.clip_meta?.method === "kenburns" ? "Slow zoom" : "AI clip") : a.still ? "Picture" : "Empty";
      list.append(h("button", { type: "button", role: "listitem", class: `ed-mitem${S.sel === e.id ? " on" : ""}`, dataset: { shot: e.id }, onclick: () => select(e.id, true) },
        th, h("span", { class: "ed-mcap" }, h("b", { text: e.id }), h("small", { text: `${tag} · ${e.dur.toFixed(1)} s` }))));
    }
    const mus = h("div", { class: "ed-music", role: "radiogroup", "aria-label": "Music" },
      ...["", ...(S.view.music || [])].map((m) => h("label", { class: "ed-radio" },
        h("input", { type: "radio", name: "edMusic", value: m, checked: (S.settings.music || "") === m, onchange: () => edit(() => { S.settings.music = m; }) }),
        h("span", { text: m ? m.split("/").pop() : "No music" }))));
    p.append(h("h4", { text: "Shots" }), list,
      h("h4", { text: "Music" }), mus,
      h("p", { class: "muted small" }, "Add your own music by putting files in ", h("code", { "data-copy": "", text: `${S.proj.replace(/[\\/]+$/, "")}/audio/music` })));
    if (S.view.exports?.length) p.append(h("h4", { text: "Exports" }), h("ul", { class: "ed-exports" }, ...S.view.exports.map((f) => h("li", {}, h("a", { href: media(f, true), download: "", text: f.split("/").pop() })))));
  }
  function panelMake(p) {
    const st = S.status || {}; const t = st.tier || {};
    const stage = h("select", { class: "input", id: "sbStage", "aria-label": "What to make" },
      h("option", { value: "all", text: "Pictures, then clips" }), h("option", { value: "stills", text: "Pictures only" }), h("option", { value: "clips", text: "Clips only (from the pictures)" }));
    const method = h("select", { class: "input", id: "sbMethod", "aria-label": "How shots move" },
      h("option", { value: "auto", text: "Best for this computer" }), h("option", { value: "i2v", text: "AI motion (graphics card)" }), h("option", { value: "kenburns", text: "Slow zoom (any computer)" }));
    const which = h("select", { class: "input", id: "sbWhich", "aria-label": "Which shots" },
      h("option", { value: "all", text: "Every shot" }), h("option", { value: "sel", text: S.sel ? `Only ${S.sel}` : "Only the selected shot", disabled: !S.sel }));
    const draft = h("input", { type: "checkbox", id: "sbDraft", checked: true });
    p.append(h("div", { class: "ed-form" },
      h("label", { class: "ed-col" }, "Make", stage), h("label", { class: "ed-col" }, "For", which), h("label", { class: "ed-col" }, "Movement", method),
      h("label", { class: "ed-check" }, draft, " Quick draft (smaller, about 3× faster)"),
      h("button", { type: "button", class: "btn primary", id: "sbMake", disabled: st.job?.state === "running", onclick: makeVisuals }, ico("sparkle"), "Make")),
      h("div", { class: "ed-chips", id: "sbChips" }));
    drawMake();
  }
  function drawMake() {
    const box = q("#sbChips"); if (!box) return;
    const st = S.status; box.replaceChildren(); if (!st) return;
    const t = st.tier || {};
    box.append(h("span", { class: `sb-chip tier-${t.tier || "cpu"}`, title: `${t.why || ""}. ${t.plan || ""}` }, ico("cpu"), TIERS[t.tier] || TIERS.cpu));
    const need = Object.entries(st.models || {}).filter(([, v]) => !v.ready);
    if (need.length) box.append(h("button", { type: "button", class: "sb-chip warn", id: "sbSetup", onclick: showSetup }, ico("warn_circle"), "Set up pictures and clips"));
    if (!st.ffmpeg) box.append(h("button", { type: "button", class: "sb-chip bad", onclick: () => say("FFmpeg is needed to cut and export.\n\n**Windows**\n\n```bat\nwinget install Gyan.FFmpeg\n```\n\n**macOS**\n\n```bash\nbrew install ffmpeg\n```\n\n**Linux**\n\n```bash\nsudo apt install ffmpeg\n```", "warn") }, ico("alert"), "FFmpeg missing"));
    hydrateIcons(box);
  }
  async function showSetup() {
    try { const s = await call(`/setup${S.proj ? `?project=${encodeURIComponent(S.proj)}` : ""}`); say(`${s.visuals}\n\n---\n\n${s.voices}`, "warn"); } catch (e) { fail(e); }
  }
  async function makeVisuals() {
    if (!(await save())) return;
    try {
      const r = await call("/visuals", { project: S.proj, stage: q("#sbStage").value, method: q("#sbMethod").value, draft: q("#sbDraft").checked,
        shots: q("#sbWhich").value === "sel" && S.sel ? [S.sel] : [] });
      say(r.message); await loadStatus();
    } catch (e) { fail(e); }
  }
  async function regen(id, part) {
    if (!(await save())) return;
    try { const r = await call("/regenerate", { project: S.proj, shot: id, part, method: "auto" }); say(r.message); await loadStatus(); } catch (e) { fail(e); }
  }
  function langPick(cur, label) {
    const loc = model.voicesFor(S.voices, cur);
    const sel = h("select", { class: "input", "aria-label": label },
      ...Object.entries(S.voices?.locales || {}).map(([code, e]) => h("option", { value: code, text: `${e.name}${e.status === "local" ? "" : " (no local voice)"}`, selected: loc?.code === code })));
    if (!loc && cur) sel.prepend(h("option", { value: cur, text: cur, selected: true }));
    return sel;
  }
  function voicePick(sel, lang, cur, label, empty = "Default voice for this accent") {
    const L = model.voicesFor(S.voices, lang); sel.replaceChildren(h("option", { value: "", text: empty }));
    for (const v of L?.voices || []) sel.append(h("option", { value: v, text: v, selected: cur === v }));
    if (cur && ![...sel.options].some((o) => o.value === cur)) sel.append(h("option", { value: cur, text: cur, selected: true }));
    sel.disabled = !(L?.voices || []).length; sel.setAttribute("aria-label", label);
    return L;
  }
  function panelVoices(p) {
    const first = linesOf(model.shots(S.sl)[0]?.shot || {})[0] || {};
    const lang = langPick(first.lang || lang0(), "Language and accent for every line");
    const voice = h("select", { class: "input", id: "edAllVoice" });
    const hint = h("small", { class: "muted" });
    const fill = () => { const L = voicePick(voice, lang.value, first.voice, "Voice for every line"); hint.textContent = L ? (L.accents || (L.status === "local" ? "" : "No licensed local voice for this accent: Director gives copy-ready lines and free options instead of faking it.")) : ""; };
    lang.id = "edAllLang"; lang.addEventListener("change", fill); fill();
    p.append(h("p", { class: "muted small", text: "One voice for the whole video, or pick a voice per line in the panel on the right." }),
      h("div", { class: "ed-form" }, h("label", { class: "ed-col" }, "Language and accent", lang), h("label", { class: "ed-col" }, "Voice", voice), hint,
        h("button", { type: "button", class: "btn primary", id: "edAllApply", onclick: () => {
          let n = 0;
          edit(() => { for (const { shot } of model.shots(S.sl)) for (const ln of linesOf(shot)) { const o = model.line(shot, ln.key); o.lang = lang.value; if (voice.value) o.voice = voice.value; else delete o.voice; n += 1; } return n > 0; });
          toast?.(n ? `${n} line${n === 1 ? "" : "s"} now use this voice` : "No lines to change");
        } }, ico("check"), "Use for every line")),
      h("h4", { text: "Lines" }),
      h("ul", { class: "ed-vlist" }, ...model.shots(S.sl).flatMap(({ shot }) => linesOf(shot).map((ln) => {
        const st = assetsOf(shot.shot_id).voice_state;
        return h("li", {}, h("button", { type: "button", class: "ed-link", onclick: () => select(shot.shot_id, true) }, h("b", { text: shot.shot_id })),
          h("span", { text: ` ${model.voicesFor(S.voices, ln.lang)?.name || ln.lang}${ln.voice ? ` · ${ln.voice}` : ""}` }),
          st && st !== "none" ? h("span", { class: `pill ${st}`, text: { missing: "not recorded", changed: "changed", ready: "recorded" }[st] || st }) : null);
      }))),
      h("button", { type: "button", class: "btn ghost sm", onclick: () => openDrawer("words") }, ico("book"), "Words and names…"));
  }
  function panelText(p) {
    const cap = h("input", { type: "checkbox", id: "edCapToggle", checked: !!S.settings.captions, onchange: (e) => edit(() => { S.settings.captions = e.target.checked; }) });
    p.append(h("label", { class: "ed-check" }, cap, " Show captions in the video"),
      h("p", { class: "muted small", text: "The whole script in order. Edit a line here or on the right; the export records changed lines again." }));
    const list = h("ol", { class: "ed-script", id: "edScript" });
    for (const { shot } of model.shots(S.sl)) {
      const ls = linesOf(shot);
      const li = h("li", { class: S.sel === shot.shot_id ? "on" : "", dataset: { shot: shot.shot_id } },
        h("button", { type: "button", class: "ed-link ed-sid", onclick: () => select(shot.shot_id, true), text: shot.shot_id }));
      if (!ls.length) li.append(h("span", { class: "muted small", text: "No spoken line" }));
      for (const ln of ls) li.append(textBox(shot, ln.key, `${ln.who} line in ${shot.shot_id}`, 2));
      list.append(li);
    }
    p.append(list, h("button", { type: "button", class: "btn ghost sm", onclick: () => openDrawer("words") }, ico("book"), "Names and spellings…"));
  }
  /** A textarea bound to a line's text; one undo step per focus. */
  function textBox(shot, key, label, rows) {
    const obj = model.line(shot, key);
    const ta = h("textarea", { class: "input ed-line", rows: String(rows), dir: "auto", "aria-label": label, maxlength: "2000" }); ta.value = obj?.text || "";
    let marked = false;
    ta.addEventListener("focus", () => { marked = false; });
    ta.addEventListener("input", () => { if (!obj) return; if (!marked) { mark(); marked = true; } obj.text = ta.value; touch(); drawTimeline(); if (S.sel === shot.shot_id) caption(); });
    ta.addEventListener("blur", () => { if (marked) { drawLeftSoon(); } });
    return ta;
  }
  let leftT = 0;
  function drawLeftSoon() { clearTimeout(leftT); leftT = setTimeout(() => { if (!q("#edPanel")?.contains(document.activeElement)) drawLeft(); if (!q("#sbInsp")?.contains(document.activeElement)) drawInspector(); }, 120); }

  // ---------- timeline
  const inOf = (e) => (e.shot.source === "footage" ? Number(e.shot.footage?.in_s || 0) : Number(S.trims[e.id] || 0));
  const canIn = (e) => e.shot.source === "footage" || !!(assetsOf(e.id).assets || {}).clip;
  function words(t) { return String(t || "").trim().split(/\s+/).filter(Boolean).length; }
  function zoom(f) { S.zoomSet = true; S.zoom = Math.max(8, Math.min(400, S.zoom * f)); drawTimeline(); keepHead(); }
  function fit(quiet) {
    const sc = q("#edScroll"); const w = (sc?.clientWidth || 900) - 40;
    S.zoom = Math.max(8, Math.min(400, w / Math.max(4, model.total(S.sl) || 4)));
    if (!quiet) { S.zoomSet = true; drawTimeline(); }
  }
  function keepHead() { const sc = q("#edScroll"); if (!sc) return; const x = S.t * S.zoom; if (x < sc.scrollLeft || x > sc.scrollLeft + sc.clientWidth - 30) sc.scrollLeft = Math.max(0, x - sc.clientWidth / 3); }
  function drawTimeline() {
    const tr = q("#edTracks"), sc = q("#edScroll"); if (!tr || !S.sl) return;
    const L = model.layout(S.sl), total = model.total(S.sl), z = S.zoom;
    const W = Math.max(total * z + 160, (sc.clientWidth || 600));
    tr.style.width = `${W}px`;
    const tot = q("#edTotal"); if (tot) tot.textContent = `${L.length} shots · ${model.tc(total)}`;
    // ruler
    const step = [0.5, 1, 2, 5, 10, 15, 30, 60].find((s) => s * z >= 56) || 60;
    const ruler = h("div", { class: "ed-ruler", id: "edRuler" });
    for (let t = 0; t <= W / z; t += step) {
      const tk = h("span", { class: "ed-tick", text: t % 1 ? "" : `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}` }); tk.style.left = `${t * z}px`; ruler.append(tk);
    }
    // video
    const vt = h("div", { class: "ed-track video", role: "list", "aria-label": "Video track" });
    let prevScene = "";
    for (const e of L) {
      const a = assetsOf(e.id).assets || {};
      const tx = e.shot.transition_out?.type || "cut";
      const c = h("div", { class: `ed-clip${S.sel === e.id ? " on" : ""}${a.still ? "" : " empty"}`, role: "listitem", tabindex: "0", dataset: { shot: e.id },
        "aria-label": `Shot ${e.id}, ${e.dur.toFixed(1)} seconds. Alt+arrows move it, comma and full stop shorten or lengthen it.` },
        h("span", { class: "ed-h l", title: canIn(e) ? "Drag to trim the start" : "Drag to change the length" }),
        h("span", { class: "ed-clab" }, h("b", { text: e.id }), h("small", { class: "ed-cdur", text: `${e.dur.toFixed(1)}s` })),
        tx !== "cut" ? h("span", { class: "ed-tx", title: `${tx.replace("_", " ")} into the next shot`, text: "⧓" }) : null,
        h("span", { class: "ed-h r", title: "Drag to change the length" }));
      if (e.scene !== prevScene) { c.classList.add("scene"); c.dataset.scene = e.scene; prevScene = e.scene; }
      c.style.left = `${e.start * z}px`; c.style.width = `${Math.max(10, e.dur * z - 2)}px`;
      if (a.still) c.style.backgroundImage = `url("${media(a.still)}")`;
      clipEvents(c, e, L);
      vt.append(c);
    }
    // voice
    const vo = h("div", { class: "ed-track voice", "aria-label": "Voice track" });
    for (const e of L) {
      const ls = linesOf(e.shot); if (!ls.length) continue;
      const info = assetsOf(e.id); const st = info.voice_state || "missing";
      const txt = ls.map((l) => l.text || "").join(" ");
      const est = words(txt) / 2.6 + 0.3;
      const len = st === "ready" && info.assets?.voice_s ? info.assets.voice_s : est;
      const over = len > e.dur + 0.05;
      const b = h("button", { type: "button", class: `ed-blk voice ${st}${over ? " over" : ""}${S.sel === e.id ? " on" : ""}`, dataset: { shot: e.id },
        title: `${{ ready: "Recorded", changed: "Line changed: recorded again at export", missing: "Not recorded yet: recorded at export" }[st] || ""}${over ? ". The line is longer than the shot: lengthen the shot or shorten the line." : ""}`,
        onclick: () => select(e.id, true) }, h("span", { text: txt }));
      b.style.left = `${e.start * z}px`; b.style.width = `${Math.max(8, Math.min(len, e.dur) * z - 2)}px`;
      vo.append(b);
    }
    // music
    const mu = h("div", { class: "ed-track music", "aria-label": "Music track" });
    if (S.settings.music) {
      const b = h("button", { type: "button", class: "ed-blk music", title: `Music dips ${S.settings.duck_db} dB under speech`, onclick: () => openDrawer("sound") },
        h("span", { text: `${S.settings.music.split("/").pop()} · dips under speech` }));
      b.style.left = "0px"; b.style.width = `${Math.max(20, total * z - 2)}px`; mu.append(b);
    } else mu.append(h("button", { type: "button", class: "ed-add", id: "edAddMusic", onclick: () => { S.panel = "media"; drawLeft(); sheet("left"); } }, ico("plus"), "Add music"));
    // captions
    const cp = h("div", { class: "ed-track captions", "aria-label": "Captions track" });
    if (S.settings.captions) {
      for (const e of L) {
        const txt = linesOf(e.shot).map((l) => l.text || "").join(" "); if (!txt) continue;
        const b = h("button", { type: "button", class: `ed-blk cap${S.sel === e.id ? " on" : ""}`, onclick: () => select(e.id, true) }, h("span", { text: txt }));
        b.style.left = `${e.start * z}px`; b.style.width = `${Math.max(8, e.dur * z - 2)}px`; cp.append(b);
      }
    } else cp.append(h("button", { type: "button", class: "ed-add", onclick: () => edit(() => { S.settings.captions = true; }) }, ico("plus"), "Captions are off: turn on"));
    const head = h("div", { class: "ed-head", id: "edHead", "aria-hidden": "true" }, h("span", { class: "ed-headknob" }));
    tr.replaceChildren(ruler, vt, vo, mu, cp, head);
    hydrateIcons(tr);
    placeHead();
    // seek by clicking or dragging on the ruler / empty track space
    tr.onpointerdown = (ev) => {
      if (ev.button !== 0 || ev.target.closest(".ed-clip,.ed-blk,.ed-add")) return;
      const at = (x) => (x - tr.getBoundingClientRect().left) / S.zoom;
      const was = S.playing; if (was) stop();
      seek(at(ev.clientX)); tr.setPointerCapture?.(ev.pointerId);
      tr.onpointermove = (m) => seek(at(m.clientX));
      tr.onpointerup = () => { tr.onpointermove = null; tr.onpointerup = null; };
    };
  }
  function clipEvents(c, e, L) {
    c.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); select(e.id, true); }
      else if (ev.altKey && (ev.key === "ArrowLeft" || ev.key === "ArrowRight")) { ev.preventDefault(); if (edit(() => model.move(S.sl, e.id, ev.key === "ArrowLeft" ? -1 : 1))) q(`.ed-clip[data-shot="${e.id}"]`)?.focus(); }
      else if (ev.key === "," || ev.key === ".") { ev.preventDefault(); edit(() => { model.trim(e.shot, 0, Number(e.shot.duration_s) + (ev.key === "," ? -0.1 : 0.1)); }); q(`.ed-clip[data-shot="${e.id}"]`)?.focus(); }
    });
    c.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      ev.preventDefault(); ev.stopPropagation();
      const mode = ev.target.closest(".ed-h.l") ? "l" : ev.target.closest(".ed-h.r") ? "r" : "move";
      c.setPointerCapture?.(ev.pointerId);
      const x0 = ev.clientX, d0 = e.dur, in0 = inOf(e), ci = canIn(e), z = S.zoom;
      const len = Number((assetsOf(e.id).assets || {}).clip_meta?.length_s || 0);
      const pts = [...new Set(L.flatMap((x) => (x.id === e.id ? [] : [x.start, x.start + x.dur])).concat([S.t]))];
      let moved = false, before = "", target = null, after = false;
      const label = c.querySelector(".ed-cdur");
      const onMove = (m) => {
        const dx = m.clientX - x0;
        if (!moved && Math.abs(dx) < 4) return;
        if (!moved) { moved = true; before = snap(); c.classList.add("drag"); if (S.playing) stop(); }
        if (mode === "r") {
          let end = model.snap(e.start + d0 + dx / z, S.snap, pts);
          let d = Math.max(0.51, Math.min(30, end - e.start));
          if (ci && len && e.shot.source !== "footage") d = Math.min(d, Math.max(0.51, len - in0));
          e.shot.duration_s = r3(d);
        } else if (mode === "l") {
          const delta = model.snap(dx / z, S.snap, [], 0.1, 0);
          if (ci) { const ni = Math.max(0, Math.min(in0 + d0 - 0.51, in0 + delta)); e.shot.duration_s = r3(d0 - (ni - in0)); setIn(e, ni); }
          else e.shot.duration_s = r3(Math.max(0.51, Math.min(30, d0 - delta)));
        } else {
          c.style.transform = `translateX(${dx}px)`;
          target = null;
          for (const o of c.parentNode.querySelectorAll(".ed-clip")) {
            o.classList.remove("drop-before", "drop-after");
            if (o === c) continue;
            const r = o.getBoundingClientRect();
            if (m.clientX >= r.left && m.clientX <= r.right) { target = o.dataset.shot; after = m.clientX > r.left + r.width / 2; o.classList.add(after ? "drop-after" : "drop-before"); }
          }
          return;
        }
        c.style.width = `${Math.max(10, Number(e.shot.duration_s) * z - 2)}px`;
        if (label) label.textContent = `${Number(e.shot.duration_s).toFixed(1)}s`;
        tip(c, mode === "l" && ci ? `In ${inOf(e).toFixed(2)} s · ${Number(e.shot.duration_s).toFixed(2)} s` : `${Number(e.shot.duration_s).toFixed(2)} s`);
      };
      const onUp = () => {
        c.removeEventListener("pointermove", onMove); c.removeEventListener("pointerup", onUp); c.removeEventListener("pointercancel", onUp);
        c.classList.remove("drag"); tip(null);
        if (!moved) { select(e.id, true); return; }
        if (mode === "move") {
          c.style.transform = "";
          if (target && model.drop(S.sl, e.id, target, after)) { S.undo.push(before); S.redo = []; touch(); S.sel = e.id; drawAll(); return; }
          if (target) say("Shots move inside their own scene (a shot's id starts with its scene).", "warn");
          drawTimeline(); return;
        }
        S.undo.push(before); S.redo = []; S.sel = e.id; touch(); drawAll();
      };
      c.addEventListener("pointermove", onMove); c.addEventListener("pointerup", onUp); c.addEventListener("pointercancel", onUp);
    });
  }
  function setIn(e, v) {
    v = r3(v);
    if (e.shot.source === "footage") { e.shot.footage = { ...(e.shot.footage || {}), in_s: v }; return; }
    if (v > 0) S.trims[e.id] = v; else delete S.trims[e.id];
  }
  function tip(c, text) {
    let t = q("#edTip");
    if (!c) { t?.remove(); return; }
    if (!t) { t = h("div", { class: "ed-tip", id: "edTip", role: "status" }); q("#edTracks").append(t); }
    t.textContent = text; t.style.left = `${c.offsetLeft + c.offsetWidth}px`;
  }
  function placeHead() {
    const hd = q("#edHead"); if (hd) hd.style.transform = `translateX(${S.t * S.zoom}px)`;
    const tc = q("#edTc"); if (tc) tc.textContent = `${model.tc(S.t)} / ${model.tc(model.total(S.sl))}`;
    const sc = q("#edScrub"); if (sc) { sc.max = String(model.total(S.sl) || 0); if (document.activeElement !== sc) sc.value = String(S.t); }
  }
  function select(id, showSheet) {
    S.sel = id;
    root.querySelectorAll("[data-shot]").forEach((el) => el.classList.toggle("on", el.dataset.shot === id));
    const e = model.layout(S.sl).find((x) => x.id === id);
    if (e && !(S.t >= e.start && S.t < e.start + e.dur)) { if (S.playing) stop(); seek(e.start); }
    drawInspector();
    if (S.panel === "make") drawLeft();
    if (showSheet && root.classList.contains("ed-narrow")) sheet("insp");
  }

  // ---------- preview player (an approximate preview; Export makes the real video)
  const P = { cur: null, voice: null, voiceFor: null, music: null, raf: 0, t0: 0 };
  function frameAt(t) {
    const L = model.layout(S.sl); if (!L.length) return null;
    const e = L.find((x) => t < x.start + x.dur) || L[L.length - 1];
    return { e, off: Math.max(0, Math.min(e.dur, t - e.start)) };
  }
  function screen(e, off) {
    const scr = q("#edScreen"); if (!scr) return;
    const [aw, ah] = String(S.sl.aspect || "16:9").split(":").map(Number);
    scr.style.setProperty("--ar", String((aw || 16) / (ah || 9)));
    scr.classList.toggle("tall", (aw || 16) < (ah || 9));
    if (!e) { P.cur = null; scr.replaceChildren(h("div", { class: "ed-empty" }, ico("image"), h("span", { text: "No shots" }))); hydrateIcons(scr); return; }
    const a = assetsOf(e.id).assets || {};
    const key = `${e.id}|${a.clip}|${a.still}`;
    if (P.cur !== key) {
      P.cur = key;
      let vis;
      if (a.clip) vis = h("video", { src: media(a.clip), poster: a.still ? media(a.still) : undefined, muted: true, playsinline: true, preload: "auto", "aria-label": `Clip for ${e.id}` });
      else if (a.still) vis = h("img", { src: media(a.still), alt: `Picture for ${e.id}` });
      else vis = h("div", { class: "ed-empty" }, ico("image"), h("span", { text: e.shot.action || "No picture yet: use Make" }));
      if (vis.tagName === "IMG" && S.playing) { vis.classList.add("kb"); vis.style.animationDuration = `${e.dur}s`; }
      scr.replaceChildren(vis, h("div", { class: "ed-cap", id: "edCap", dir: "auto" }), h("span", { class: "ed-badge", text: e.id }));
      hydrateIcons(scr);
    }
    const v = scr.querySelector("video");
    if (v) { const want = inOf(e) + off; if (!S.playing || Math.abs(v.currentTime - want) > 0.35) { try { v.currentTime = want; } catch { /* not loaded yet */ } } if (S.playing && v.paused) v.play().catch(() => {}); }
    caption(e);
  }
  function caption(e) {
    const el = q("#edCap"); if (!el) return;
    e = e || frameAt(S.t)?.e;
    const txt = S.settings?.captions && e ? linesOf(e.shot).map((l) => l.text || "").join(" ").trim() : "";
    el.textContent = txt; el.hidden = !txt;
  }
  function seek(t) {
    if (!S.sl) return;
    S.t = Math.max(0, Math.min(model.total(S.sl), Number(t) || 0));
    const f = frameAt(S.t); screen(f?.e, f?.off || 0); placeHead();
    if (S.playing) { P.t0 = performance.now() - S.t * 1000; P.voiceFor = null; if (P.music) { try { P.music.currentTime = S.t; } catch { /* */ } } }
  }
  function playBtn() { const b = q("#edPlay"); if (!b) return; b.replaceChildren(ico(S.playing ? "pause" : "play")); b.setAttribute("aria-label", S.playing ? "Pause" : "Play"); hydrateIcons(b); }
  function play() {
    if (!S.sl || !model.total(S.sl)) return;
    if (S.t >= model.total(S.sl) - 0.05) S.t = 0;
    S.playing = true; P.t0 = performance.now() - S.t * 1000; P.voiceFor = null; P.cur = null; playBtn();
    if (S.settings.music) { P.music = new Audio(media(S.settings.music)); P.music.volume = 0.3; try { P.music.currentTime = S.t; } catch { /* */ } P.music.play().catch(() => {}); }
    cancelAnimationFrame(P.raf); P.raf = requestAnimationFrame(tick);
  }
  function tick() {
    if (!S.playing || !root.isConnected) { stop(); return; }
    const total = model.total(S.sl); const t = (performance.now() - P.t0) / 1000;
    if (t >= total) { stop(); S.t = total; placeHead(); return; }
    S.t = t; const f = frameAt(t);
    if (!P.cur?.startsWith(`${f.e.id}|`)) P.cur = null;
    screen(f.e, f.off); placeHead(); keepHead();
    if (P.voiceFor !== f.e.id) {
      P.voice?.pause(); P.voice = null; P.voiceFor = f.e.id;
      const info = assetsOf(f.e.id);
      if (info.assets?.voice && info.voice_state !== "missing" && f.off < (info.assets.voice_s || 99)) {
        P.voice = new Audio(media(info.assets.voice)); try { P.voice.currentTime = f.off; } catch { /* */ } P.voice.play().catch(() => {});
        if (P.music) P.music.volume = 0.12;
      } else if (P.music) P.music.volume = 0.3;
    }
    P.raf = requestAnimationFrame(tick);
  }
  function stop() {
    const was = S.playing; S.playing = false; cancelAnimationFrame(P.raf);
    P.voice?.pause(); P.voice = null; P.voiceFor = null; P.music?.pause(); P.music = null;
    const v = q("#edScreen video"); v?.pause();
    q("#edScreen img.kb")?.classList.remove("kb");
    if (was) playBtn();
  }

  // ---------- inspector (right): the selected clip
  function drawInspector() {
    const box = q("#sbInsp"); if (!box || !S.sl) return;
    const f = S.sel && model.find(S.sl, S.sel);
    const close = h("button", { type: "button", class: "icon-btn sm ed-sheetx", "aria-label": "Close", onclick: () => sheet("") }, ico("x"));
    if (!f) {
      const L = model.layout(S.sl);
      box.replaceChildren(h("div", { class: "ed-inshead" }, h("b", { text: "Video" }), h("span", { class: "ed-gap" }), close),
        h("p", { class: "muted", text: "Select a clip in the timeline to change its line, voice, timing and picture." }),
        h("dl", { class: "ed-facts" }, h("dt", { text: "Shots" }), h("dd", { text: String(L.length) }), h("dt", { text: "Length" }), h("dd", { text: model.tc(model.total(S.sl)) }),
          h("dt", { text: "Shape" }), h("dd", { text: S.sl.aspect || "16:9" }), h("dt", { text: "Frame rate" }), h("dd", { text: `${S.sl.fps || 24} fps` })));
      hydrateIcons(box); return;
    }
    const shot = f.sc.shots[f.i]; const id = shot.shot_id; const info = assetsOf(id); const a = info.assets || {};
    const e = model.layout(S.sl).find((x) => x.id === id);
    box.replaceChildren(h("div", { class: "ed-inshead" }, h("b", { text: `Shot ${id}` }), h("small", { class: "muted", text: `${Number(shot.duration_s).toFixed(2)} s` }), h("span", { class: "ed-gap" }),
      h("button", { type: "button", class: "icon-btn sm", "aria-label": `Remove ${id}`, title: "Remove shot", onclick: removeSel }, ico("trash")), close));
    // voice
    const sv = h("section", { class: "ed-sec" }, h("h4", {}, ico("mic"), "Voice"));
    const ls = linesOf(shot);
    for (const ln of ls) sv.append(lineBox(shot, ln, info));
    if (!ls.length) sv.append(h("p", { class: "muted small", text: "No spoken line in this shot." }),
      h("button", { type: "button", class: "btn sm", onclick: () => edit(() => { shot.vo = { lang: lang0(), text: "New line." }; }) }, ico("plus"), "Add a spoken line"));
    // timing
    const inS = inOf(e); const ci = canIn(e); const len = a.clip_meta?.length_s;
    const inI = h("input", { type: "number", class: "input", id: "edIn", min: "0", step: "0.1", value: String(inS), disabled: !ci, "aria-label": `In point for ${id} (seconds)`, title: ci ? "Start this many seconds into the clip" : "Pictures have no in point" });
    const outI = h("input", { type: "number", class: "input", id: "edOut", min: "0.6", step: "0.1", value: String(r3(inS + Number(shot.duration_s))), "aria-label": `Out point for ${id} (seconds)` });
    const onTrim = () => edit(() => { const r = model.trim(shot, inI.value, outI.value); if (ci) setIn(e, r.in_s); });
    inI.addEventListener("change", onTrim); outI.addEventListener("change", onTrim);
    const last = model.shots(S.sl).slice(-1)[0]?.shot === shot;
    const tx = h("select", { class: "input", id: "edTx", "aria-label": `Transition after ${id}`, disabled: last, title: last ? "The last shot ends with a cut" : "" },
      ...TRANSITIONS.map((t) => h("option", { value: t, text: t.replace("_", " "), selected: (shot.transition_out?.type || "cut") === t })));
    tx.addEventListener("change", () => edit(() => { const t = tx.value; shot.transition_out = t === "cut" ? { type: "cut", duration_s: 0 } : { type: t, duration_s: Number(S.settings?.crossfade_s || 0.3) || 0.3 }; }));
    const st = h("section", { class: "ed-sec" }, h("h4", {}, ico("clock"), "Timing"),
      h("div", { class: "ed-grid2" }, h("label", { class: "ed-col" }, "In (s)", inI), h("label", { class: "ed-col" }, "Out (s)", outI)),
      len ? h("small", { class: "muted", text: `The clip is ${len} s long.` }) : null,
      h("label", { class: "ed-col" }, "Into the next shot", tx));
    // picture
    const takes = a.takes || [];
    const sp = h("section", { class: "ed-sec" }, h("h4", {}, ico("image"), "Picture and clip"),
      h("div", { class: "ed-row" },
        h("button", { type: "button", class: "btn sm", id: "edNewClip", disabled: shot.source !== "generate", title: "Make a new take of this clip (the current one is kept)", onclick: () => regen(id, "clip") }, ico("refresh"), "New clip"),
        h("button", { type: "button", class: "btn ghost sm", id: "edNewPic", disabled: shot.source !== "generate", onclick: () => regen(id, "still") }, ico("image"), "New picture")));
    if (takes.length) {
      const s = h("select", { class: "input", id: "edTakes", "aria-label": `Switch take for ${id}` }, h("option", { value: "", text: `Current take (${takes.length} older)` }),
        ...takes.map((t) => h("option", { value: String(t.n), text: `Use take ${t.n}` })));
      s.addEventListener("change", async () => {
        if (!s.value) return;
        if (!(await save())) return;
        try { const r = await call("/regenerate", { project: S.proj, shot: id, use_version: Number(s.value) }); say(r.message); if (r.project) { adopt(r.project, true); P.cur = null; drawAll(); } else reload(); } catch (e2) { fail(e2); }
      });
      sp.append(h("label", { class: "ed-col" }, "Takes", s));
    }
    const det = h("details", { class: "ed-det" }, h("summary", { text: "Describe the picture and motion" }));
    const ip = h("textarea", { class: "input", rows: "3", id: "edPrompt", "aria-label": `Picture description for ${id}` }); ip.value = shot.image_prompt || "";
    let pm = false; ip.addEventListener("focus", () => { pm = false; });
    ip.addEventListener("input", () => { if (!pm) { mark(); pm = true; } shot.image_prompt = ip.value; shot.action = shot.action && shot.action.length >= 3 ? shot.action : ip.value; touch(); });
    const vp = h("textarea", { class: "input", rows: "2", "aria-label": `Motion description for ${id}`, placeholder: "Motion only, e.g. slow push-in, mist drifts" }); vp.value = shot.video_prompt || "";
    let vm = false; vp.addEventListener("focus", () => { vm = false; });
    vp.addEventListener("input", () => { if (!vm) { mark(); vm = true; } if (vp.value.trim()) shot.video_prompt = vp.value; else delete shot.video_prompt; touch(); });
    const mo = h("select", { class: "input", "aria-label": `Movement for ${id}` }, ...[["auto", "Best for this computer"], ["i2v", "AI motion"], ["kenburns", "Slow zoom"], ["still", "Still"]].map(([m, t]) => h("option", { value: m, text: t, selected: (shot.motion || "auto") === m })));
    mo.addEventListener("change", () => edit(() => { shot.motion = mo.value; }, false));
    const seed = h("input", { type: "number", class: "input", min: "0", value: String(shot.seed ?? 0), "aria-label": `Seed for ${id}` });
    seed.addEventListener("change", () => edit(() => { shot.seed = Math.max(0, parseInt(seed.value, 10) || 0); }, false));
    det.append(h("label", { class: "ed-col" }, "Picture", ip), h("label", { class: "ed-col" }, "Motion", vp), h("div", { class: "ed-grid2" }, h("label", { class: "ed-col" }, "Movement", mo), h("label", { class: "ed-col" }, "Seed", seed)));
    sp.append(det);
    box.replaceChildren(box.firstChild, sv, st, sp);
    hydrateIcons(box);
  }
  function lineBox(shot, ln, info) {
    const obj = model.line(shot, ln.key);
    const box = h("div", { class: "ed-linebox" });
    const ta = textBox(shot, ln.key, `${ln.who} line in ${shot.shot_id}`, 3);
    const langSel = langPick(obj?.lang, `Language and accent for ${shot.shot_id}`); langSel.classList.add("sb-lang");
    const voiceSel = h("select", { class: "input sb-voice" });
    const hint = h("small", { class: "muted ed-hint" });
    const fill = () => { const L = voicePick(voiceSel, langSel.value, obj?.voice, `Voice for ${shot.shot_id}`); hint.textContent = L ? (L.accents || (L.status === "local" ? "" : "No licensed local voice for this accent: Director gives copy-ready lines and free options instead of faking it.")) : ""; };
    langSel.addEventListener("change", () => { if (obj) edit(() => { obj.lang = langSel.value; delete obj.voice; }, false); fill(); drawTimeline(); });
    voiceSel.addEventListener("change", () => { if (obj) edit(() => { if (voiceSel.value) obj.voice = voiceSel.value; else delete obj.voice; }, false); });
    fill();
    const audio = h("audio", { controls: true, preload: "none", class: "ed-audio", hidden: !(info.assets?.voice && ln.key === "vo") });
    if (info.assets?.voice && ln.key === "vo") audio.src = media(info.assets.voice);
    const prev = h("button", { type: "button", class: "btn sm", onclick: async () => {
      prev.disabled = true; prev.lastChild.textContent = "Speaking…";
      try {
        const r = await call("/preview", { project: S.proj, shot: shot.shot_id, key: ln.key, text: obj.text, lang: obj.lang, voice: obj.voice || "" });
        if (r.file) { audio.src = media(r.file) + `&t=${Date.now()}`; audio.hidden = false; audio.play().catch(() => {}); }
        if (!r.ok) say(r.message, "warn");
      } catch (e) { fail(e); } finally { prev.disabled = false; prev.lastChild.textContent = "Preview"; }
    } }, ico("volume"), "Preview");
    const state = { missing: "not recorded yet", changed: "changed: recorded again at export", ready: "recorded" }[info.voice_state] || "";
    box.append(h("div", { class: "ed-who" }, h("b", { text: ln.who }), state ? h("span", { class: `pill ${info.voice_state}`, text: state }) : null),
      ta, h("div", { class: "ed-grid2" }, langSel, voiceSel), hint, h("div", { class: "ed-row" }, prev, audio));
    return box;
  }

  // ---------- settings drawer: four plain sections, exact numbers under "More options"
  const DUCK = [["Soft", 6], ["Medium", 12], ["Strong", 18]];
  const XFADE = [["None", 0], ["Quick", 0.3], ["Smooth", 0.8]];
  const CAP_STYLES = [["classic", "Classic"], ["box", "On a box"]];
  const CAP_SIZES = [["small", "Small"], ["medium", "Medium"], ["large", "Large"]];
  const PLATFORM_NAMES = { "": "Standard: YouTube and social media", broadcast_eu: "TV (Europe)", broadcast_jp: "TV (Japan)", broadcast_us: "TV (USA)", whatsapp_status: "WhatsApp Status", x: "X", vk: "VK", youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram", facebook: "Facebook", linkedin: "LinkedIn", bilibili: "Bilibili", douyin: "Douyin", kuaishou: "Kuaishou" };
  const nearest = (list, v, tol) => { let best = null; for (const [, n] of list) if (Math.abs(n - Number(v)) <= tol && (best === null || Math.abs(n - v) < Math.abs(best - v))) best = n; return best; };
  const ENV_DEFAULTS = { duck_db: 12, crossfade_s: 0.3, captions: true, caption_style: "classic", caption_size: "medium", platform: "", ai_label: "start" };
  function openDrawer(section) {
    closeExport();
    const d = q("#edDrawer"); if (!d) return;
    drawDrawer(); d.hidden = false; q("#edScrim").hidden = false;
    if (section) d.querySelector(`[data-sec="${section}"]`)?.scrollIntoView({ block: "start" });
    d.querySelector("#edDrawerX")?.focus();
  }
  function closeDrawer() { const d = q("#edDrawer"); if (d && !d.hidden) { d.hidden = true; } if (q("#edScrim")) q("#edScrim").hidden = !S.sheet || !root.classList.contains("ed-narrow"); }
  /** A row of choice buttons that keeps its own highlight. `cur` is a value or null (nothing chosen). */
  function choice(name, opts, cur, pick, extra = "") {
    const box = h("div", { class: `ed-seg ed-choice ${extra}`, role: "radiogroup", "aria-label": name });
    for (const [v, t] of opts) box.append(h("button", { type: "button", role: "radio", class: "ed-segb", dataset: { v: String(v) }, "aria-checked": String(cur !== null && String(v) === String(cur)),
      onclick: (e) => { box.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b === e.currentTarget))); pick(v); } }, t));
    return box;
  }
  function toggle(id, label, hint, checked, onChange) {
    const input = h("input", { type: "checkbox", role: "switch", id, checked: !!checked });
    input.addEventListener("change", () => onChange(input.checked));
    return h("label", { class: "ed-switchrow", for: id }, h("span", { class: "ed-switchtxt" }, h("b", { text: label }), h("small", { text: hint })),
      h("span", { class: "ed-switch" }, input, h("span", { class: "ed-knob", "aria-hidden": "true" })));
  }
  const card = (sec, ic, title, hint, ...kids) => h("section", { class: "ed-card", dataset: { sec } },
    h("div", { class: "ed-cardhead" }, h("span", { class: "ed-cardico" }, ico(ic)), h("div", {}, h("h4", { text: title }), h("p", { text: hint }))), ...kids);
  const field = (label, hint, ...kids) => h("div", { class: "ed-field" }, h("span", { class: "ed-fl", text: label }), hint ? h("small", { text: hint }) : null, ...kids);

  function drawDrawer() {
    const d = q("#edDrawer"); const s = S.settings;
    const set = (k, v) => edit(() => { s[k] = v; }, false);
    const setMany = (o) => edit(() => { Object.assign(s, o); }, false);
    // Sound
    const duckIdx = (() => { const n = nearest(DUCK, s.duck_db, 3); return n === null ? -1 : DUCK.findIndex(([, x]) => x === n); })();
    const duckOut = h("output", { class: "ed-live", id: "sbDuckLive", text: duckIdx < 0 ? `Custom (${s.duck_db} dB)` : DUCK[duckIdx][0] });
    const duck = h("input", { type: "range", class: "ed-range", id: "sbDuckEasy", min: "0", max: "2", step: "1", value: String(Math.max(0, duckIdx)), "aria-label": "Music volume under voice", "aria-valuetext": duckOut.textContent });
    duck.addEventListener("input", () => { duckOut.textContent = DUCK[duck.value][0]; duck.setAttribute("aria-valuetext", duckOut.textContent); });
    duck.addEventListener("change", () => { const db = DUCK[duck.value][1]; set("duck_db", db); const ex = q("#sbDuck"); if (ex) { ex.value = String(db); q("#sbDuckVal").textContent = `${db} dB`; } });
    const mu = h("select", { class: "input", id: "sbMusic", "aria-label": "Background music" }, h("option", { value: "", text: "No music" }), ...(S.view.music || []).map((m) => h("option", { value: m, text: m.split("/").pop(), selected: s.music === m })));
    mu.addEventListener("change", () => { set("music", mu.value); drawTimeline(); drawLeft(); });
    const pl = h("select", { class: "input", id: "sbPlatform", "aria-label": "Where will you post it?" },
      ...["", ...((S.status?.platforms) || [])].map((p) => h("option", { value: p, text: PLATFORM_NAMES[p] || p.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()), selected: (s.platform || "") === p })));
    pl.addEventListener("change", () => set("platform", pl.value));
    // Captions
    const capBody = h("div", { class: "ed-sub" },
      field("Style", "", choice("Caption style", CAP_STYLES, s.caption_style, (v) => set("caption_style", v))),
      field("Size", "", choice("Caption size", CAP_SIZES, s.caption_size, (v) => set("caption_size", v))));
    capBody.classList.toggle("off", !s.captions);
    const capT = toggle("sbCaptions", "Show captions", "Words appear on the video as people speak. A .srt file is saved too.", s.captions, (on) => { set("captions", on); capBody.classList.toggle("off", !on); capBody.querySelectorAll("button").forEach((b) => { b.disabled = !on; }); drawTimeline(); caption(); });
    capBody.querySelectorAll("button").forEach((b) => { b.disabled = !s.captions; });
    // Transitions
    const xIdx = nearest(XFADE, s.crossfade_s, 0.05);
    const trans = choice("Transitions", XFADE.map(([t, v]) => [v, t]), xIdx, (v) => {
      edit(() => { s.crossfade_s = v; model.crossfade(S.sl, v); return true; }, false);
      const ex = q("#sbCrossfade"); if (ex) ex.value = String(v);
      drawTimeline();
    }, "ed-choice-3");
    // AI label
    const aiOn = s.ai_label !== "none"; if (aiOn) S.aiPrev = s.ai_label;
    const aiT = toggle("sbAiToggle", "Show a “Made with AI” label", "A small label on the video. The file always records that it was made with AI.", aiOn, (on) => {
      set("ai_label", on ? (S.aiPrev || "start") : "none"); const sel = q("#sbAiLabel"); if (sel) { sel.value = s.ai_label; sel.disabled = !on; }
    });
    // More options (exact numbers and technical choices)
    const dk = h("input", { type: "range", min: "0", max: "30", step: "1", value: String(s.duck_db), id: "sbDuck", "aria-label": "Music dip under speech in decibels" });
    const dkv = h("output", { id: "sbDuckVal", text: `${s.duck_db} dB` });
    dk.addEventListener("input", () => { dkv.textContent = `${dk.value} dB`; });
    dk.addEventListener("change", () => { set("duck_db", Number(dk.value)); const n = nearest(DUCK, dk.value, 3); const i = n === null ? -1 : DUCK.findIndex(([, x]) => x === n); duck.value = String(Math.max(0, i)); duckOut.textContent = i < 0 ? `Custom (${dk.value} dB)` : DUCK[i][0]; });
    const cf = h("input", { type: "number", class: "input", min: "0", max: "3", step: "0.05", value: String(s.crossfade_s), id: "sbCrossfade", "aria-label": "Transition length in seconds" });
    cf.addEventListener("change", () => {
      const v = Math.max(0, Math.min(3, Number(cf.value) || 0)); cf.value = String(v);
      edit(() => { s.crossfade_s = v; model.crossfade(S.sl, v); return true; }, false); drawTimeline();
      const n = nearest(XFADE, v, 0.05); trans.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(n !== null && Number(b.dataset.v) === n)));
    });
    const gl = h("textarea", { class: "input", rows: "4", id: "sbGlossary", placeholder: "One per line, e.g.\nMewlith\nMulith => Mewlith", "aria-label": "Caption spellings, one per line" }); gl.value = s.glossary || "";
    let gm = false; gl.addEventListener("focus", () => { gm = false; });
    gl.addEventListener("input", () => { if (!gm) { mark(); gm = true; } s.glossary = gl.value; touch(); renderWordList(); });
    const ai = h("select", { class: "input", id: "sbAiLabel", "aria-label": "When the AI label shows", disabled: !aiOn },
      ...[["start", "For the first seconds"], ["always", "All the time"], ["none", "Not on screen (file only)"]].map(([v, t]) => h("option", { value: v, text: t, selected: s.ai_label === v })));
    ai.addEventListener("change", () => { set("ai_label", ai.value); const on = ai.value !== "none"; const t = q("#sbAiToggle"); if (t) t.checked = on; if (on) S.aiPrev = ai.value; });
    const more = h("details", { class: "ed-more", id: "edMore" }, h("summary", {}, h("span", { text: "More options" }), ico("chev_down")),
      h("div", { class: "ed-moreb" },
        field("Music dip under voice", "Exact amount, 0 to 30 dB (Soft 6, Medium 12, Strong 18).", h("div", { class: "ed-row ed-nowrap" }, dk, dkv)),
        field("Transition length", "Seconds, 0 to 3. Applies to every join.", h("div", { class: "ed-row ed-nowrap" }, cf, h("button", { type: "button", class: "btn sm", id: "sbApplyXfade", onclick: () => { edit(() => model.crossfade(S.sl, s.crossfade_s) ?? true, false); drawTimeline(); toast?.(s.crossfade_s ? `Every join is now a ${s.crossfade_s} s dissolve` : "Every join is now a cut"); } }, "Apply to all"))),
        field("Loudness", "The standard setting is −14 LUFS, the level YouTube, TikTok and Instagram use."),
        field("AI label on screen", "", ai),
        field("Caption spellings", "One per line. “Mulith => Mewlith” fixes a word the captions get wrong. Also editable in Words and names.", gl),
        field("Keep new words in", "", h("select", { class: "input", id: "sbScope", "aria-label": "Keep new words in" }, h("option", { value: "user", text: "My list (all my videos)" }), h("option", { value: "project", text: "This video only" }))),
        field("Test voice", "The voice used by the play buttons.", h("select", { class: "input", id: "sbTestVoice", "aria-label": "Test voice" })),
        h("div", { id: "sbWordFiles" })));
    const tv = more.querySelector("#sbTestVoice");
    for (const [code, e] of Object.entries(S.voices?.locales || {})) for (const v of e.voices || []) tv.append(h("option", { value: `${code}|${v}`, text: `${e.name} · ${v}` }));
    tv.value = [...tv.options].find((o) => o.value.startsWith(`${lang0()}|`))?.value || [...tv.options].find((o) => o.value.startsWith("en-GB|"))?.value || tv.value;
    d.replaceChildren(
      h("div", { class: "ed-dhead" }, h("b", { text: "Settings" }), h("span", { class: "ed-dsave", id: "edDSave", role: "status", "aria-live": "polite" }), h("span", { class: "ed-gap" }),
        h("button", { type: "button", class: "icon-btn sm", id: "edDrawerX", "aria-label": "Close settings", onclick: closeDrawer }, ico("x"))),
      h("div", { class: "ed-dbody" },
        card("sound", "volume", "Sound", "Music and volume.",
          field("Background music", "", mu),
          field("Music volume under voice", "How quiet the music gets while someone speaks.", h("div", { class: "ed-sliderrow" }, duck, duckOut),
            h("div", { class: "ed-ticks", "aria-hidden": "true" }, h("span", { text: "Soft" }), h("span", { text: "Medium" }), h("span", { text: "Strong" }))),
          field("Where will you post it?", "Sets the volume to match other videos there.", pl)),
        card("captions", "list", "Captions", "Words on screen.", capT, capBody),
        card("transitions", "link", "Transitions", "How one shot flows into the next.", trans, h("small", { class: "ed-fine", text: "Applies to every join. Change a single join in the clip panel." })),
        card("words", "book", "Words and names", "Teach the voice a name, or fix a caption spelling.", h("div", { id: "sbWordsBox" })),
        card("label", "badge", "AI label", "Be open that AI helped.", aiT),
        more,
        h("div", { class: "ed-resetrow" }, h("button", { type: "button", class: "btn ghost", id: "sbReset", onclick: resetSettings }, ico("refresh"), "Reset to defaults"),
          h("small", { text: "Puts sound, captions, transitions and the label back. Your words and music stay." }))));
    drawWords();
    drawSave();
    hydrateIcons(d);
  }
  async function resetSettings() {
    if (!(await ask("Put sound, captions, transitions and the AI label back to their defaults? Your words and music choice stay.", "Reset", false))) return;
    edit(() => { Object.assign(S.settings, ENV_DEFAULTS); model.crossfade(S.sl, ENV_DEFAULTS.crossfade_s); return true; }, true);
    drawDrawer(); toast?.("Settings are back to their defaults");
  }
  // ---- words and names: pronunciations (how it sounds) and caption spellings (how it is written), one list
  const parseGlossary = (t) => String(t || "").split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#")).map((l) => {
    const p = l.split("=>"); return p.length > 1 ? { line: l, heard: p[0].trim(), right: p.slice(1).join("=>").trim() } : { line: l, heard: "", right: l };
  });
  function drawWords() {
    const box = q("#sbWordsBox"); if (!box) return;
    S.wordKind = S.wordKind || "voice";
    const word = h("input", { class: "input", id: "sbWord", autocomplete: "off", maxlength: "60" });
    const sayI = h("input", { class: "input", id: "sbSay", autocomplete: "off", maxlength: "100" });
    const audio = h("audio", { controls: true, preload: "none", class: "ed-audio", hidden: true });
    const play = h("button", { type: "button", class: "btn", id: "sbWordPlay", onclick: () => (word.value.trim() ? act("test", word.value.trim(), sayI.value.trim()) : say("Type a word to hear it.", "warn")) }, ico("volume"), "Play");
    const add = h("button", { type: "button", class: "btn primary", id: "sbWordAdd", onclick: () => addWord(word, sayI) }, ico("plus"), "Add");
    const kind = choice("What is it for?", [["voice", "How it sounds"], ["caption", "How it’s spelled"]], S.wordKind, (v) => { S.wordKind = v; labels(); }, "ed-choice-2");
    const labels = () => {
      const v = S.wordKind === "voice";
      word.placeholder = v ? "Word or name, e.g. Siobhan" : "What the captions get wrong (optional), e.g. Mulith"; word.setAttribute("aria-label", v ? "Word or name" : "What the captions get wrong");
      sayI.placeholder = v ? "Says like, e.g. shi-VAWN" : "Write it as, e.g. Mewlith"; sayI.setAttribute("aria-label", v ? "Says like" : "Write it as");
      play.hidden = !v;
    };
    S.wordAct = act;
    async function act(action, w, sv) {
      const [lang, voice] = ((q("#sbTestVoice")?.value) || "en-GB|").split("|");
      try {
        const r = await call("/pronunciations", { action, word: w, say: sv || "", scope: q("#sbScope")?.value || "user", project: S.proj, voice, lang });
        if (r.file) { audio.src = media(r.file) + `&t=${Date.now()}`; audio.hidden = false; audio.play().catch(() => {}); }
        const msg = String(r.message || "").replace(/\s*Test it with action=test\.?/, "");
        if (action === "test") { if (msg && !r.file) say(msg, "warn"); } else { toast?.(msg || "Saved"); word.value = ""; sayI.value = ""; loadWords(); }
      } catch (e) { fail(e); }
    }
    box.replaceChildren(h("div", { class: "ed-form" }, kind, h("div", { class: "ed-grid2 ed-stack" }, word, sayI), h("div", { class: "ed-row" }, add, play, audio)),
      h("div", { class: "ed-words", id: "sbWords", role: "list", "aria-label": "Words and names" }, h("p", { class: "muted", text: "Loading…" })), h("div", { id: "sbSuggest" }));
    labels();
    loadWords();
  }
  async function addWord(word, sayI) {
    const w = word.value.trim(), sv = sayI.value.trim();
    if (S.wordKind === "voice") { if (!w || !sv) { say("Type the word and how it sounds.", "warn"); return; } S.wordAct("add", w, sv); return; }
    if (!sv) { say("Type how the captions should write it.", "warn"); return; }
    if (/[\n\r]|=>/.test(w + sv) || sv.length > 100 || w.length > 100) { say("Keep it short, on one line, without “=>”.", "warn"); return; }
    const line = w ? `${w} => ${sv}` : sv;
    if (parseGlossary(S.settings.glossary).some((x) => x.line === line)) { toast?.("That spelling is already in the list"); return; }
    edit(() => { S.settings.glossary = `${(S.settings.glossary || "").replace(/\s+$/, "")}${S.settings.glossary ? "\n" : ""}${line}`; return true; }, false);
    word.value = ""; sayI.value = ""; syncGloss(); renderWordList();
  }
  function removeSpelling(line) {
    edit(() => { const L = String(S.settings.glossary || "").split("\n"); const i = L.findIndex((x) => x.trim() === line); if (i < 0) return false; L.splice(i, 1); S.settings.glossary = L.join("\n"); return true; }, false);
    syncGloss(); renderWordList();
  }
  const syncGloss = () => { const g = q("#sbGlossary"); if (g && g.value !== S.settings.glossary) g.value = S.settings.glossary || ""; };
  async function loadWords() {
    const list = q("#sbWords"); if (!list) return;
    try { S.words = await call(`/pronunciations?project=${encodeURIComponent(S.proj)}`); } catch (e) { list.replaceChildren(); fail(e); return; }
    renderWordList();
    const wf = q("#sbWordFiles"); if (wf) wf.replaceChildren(h("small", { class: "muted", text: "Your word list is saved here:" }), h("code", { "data-copy": "", text: S.words.user_file }));
    const sg = q("#sbSuggest"); if (!sg) return; sg.replaceChildren();
    if (S.words.suggestions?.length) {
      sg.append(h("small", { class: "ed-fl", text: "Names in this script a voice may get wrong" }),
        h("div", { class: "sb-sugg" }, ...S.words.suggestions.slice(0, 12).map((x) => h("button", { type: "button", class: "sb-chip", title: `${x.why}, ${x.count}×`,
          onclick: () => { S.wordKind = "voice"; drawWords(); q("#sbWord").value = x.word; q("#sbSay").focus(); } }, ico("plus"), x.word))));
    }
    hydrateIcons(q("#sbWordsBox"));
  }
  function renderWordList() {
    const list = q("#sbWords"); if (!list || !S.words) return;
    const row = (left, right, pill, acts) => h("div", { class: "ed-word", role: "listitem" },
      h("div", { class: "ed-wordtxt" }, h("span", { class: "ed-wl", "data-copy": left.copy, text: left.text }), h("span", { class: "ed-wr", "data-copy": right.copy, text: right.text })),
      h("div", { class: "ed-wordacts" }, h("span", { class: "pill", text: pill }), ...acts));
    const rows = S.words.entries.map((e) => row({ copy: e.word, text: e.word }, { copy: e.say, text: e.say }, e.scope === "built-in" ? "built in" : e.scope === "project" ? "this video" : "mine", [
      h("button", { type: "button", class: "icon-btn sm", "aria-label": `Play ${e.word}`, title: "Play", onclick: () => S.wordAct("test", e.word, "") }, ico("volume")),
      e.scope === "built-in" ? null : h("button", { type: "button", class: "icon-btn sm", "aria-label": `Remove ${e.word}`, title: "Remove", onclick: () => S.wordAct("remove", e.word, "") }, ico("trash"))]));
    for (const g of parseGlossary(S.settings.glossary)) rows.push(row({ copy: g.heard || g.right, text: g.heard || g.right }, { copy: g.right, text: g.heard ? `written “${g.right}”` : "always written this way" }, "captions", [
      h("button", { type: "button", class: "icon-btn sm", "aria-label": `Remove spelling ${g.right}`, title: "Remove", onclick: () => removeSpelling(g.line) }, ico("trash"))]));
    list.replaceChildren(...(rows.length ? rows : [h("p", { class: "muted", text: "No words yet." })]));
    hydrateIcons(list);
  }

  // ---------- export: one button, one progress line
  function openExport() {
    closeDrawer(); stop();
    const p = q("#edExportP"); if (!p) return;
    drawExport(); p.hidden = false; q("#edScrim").hidden = false;
    p.querySelector("#sbRender:not([disabled]),button")?.focus();
  }
  function closeExport() { const p = q("#edExportP"); if (p) p.hidden = true; if (q("#edScrim")) q("#edScrim").hidden = !(S.sheet && root.classList.contains("ed-narrow")) && (q("#edDrawer")?.hidden ?? true); }
  function drawExport() {
    const p = q("#edExportP"); if (!p) return;
    const r = S.status?.render || {}; const running = r.state === "running" && r.project === S.proj;
    const bits = [model.tc(model.total(S.sl)), S.sl.aspect || "16:9", `${S.sl.fps || 24} fps`, S.settings.captions ? "captions on" : "captions off"];
    p.replaceChildren(
      h("div", { class: "ed-dhead" }, h("b", { text: "Export video" }), h("span", { class: "ed-gap" }), h("button", { type: "button", class: "icon-btn sm", "aria-label": "Close export", onclick: closeExport }, ico("x"))),
      h("div", { class: "ed-dbody" },
        h("div", { class: "ed-sumcard" }, h("b", { text: S.sl.title || S.view.name }), h("span", { class: "muted", id: "edExpSum", text: bits.join(" · ") }),
          h("code", { class: "ed-fine", text: `exports/${S.view.name}_Storyboard_Final.mp4` })),
        h("div", { class: "ed-row ed-nowrap" },
          h("button", { type: "button", class: "btn primary ed-bigbtn", id: "sbRender", disabled: running, onclick: startExport }, ico("download"), running ? "Exporting…" : "Export"),
          h("button", { type: "button", class: "btn", id: "sbStop", hidden: !running, onclick: async () => { try { say((await call("/render/cancel", {})).message); } catch (e) { fail(e); } poll(); } }, ico("stop"), "Stop")),
        h("div", { class: "ed-prog", id: "edProg", hidden: !running }, h("span", { id: "edProgTxt" }), h("progress", { id: "edExpBar", max: String(r.n || 8), value: String(r.i || 0), "aria-label": "Export progress" })),
        h("details", { class: "ed-more ed-steps", id: "edStepsBox", open: running }, h("summary", {}, h("span", { text: "What happens" }), ico("chev_down")), h("ol", { class: "sb-steps", id: "sbSteps" })),
        h("div", { id: "sbOut" }),
        h("button", { type: "button", class: "ed-link ed-tosettings", onclick: () => openDrawer("sound") }, ico("settings"), "Change loudness, captions and more"),
        S.view.exports?.length ? h("details", { class: "ed-more" }, h("summary", {}, h("span", { text: `Earlier exports (${S.view.exports.length})` }), ico("chev_down")),
          h("ul", { class: "ed-exports" }, ...S.view.exports.map((f) => h("li", {}, h("a", { href: media(f, true), download: "", text: f }))))) : null));
    drawSteps();
    hydrateIcons(p);
  }
  async function startExport() {
    if (!(await save())) return;
    try { const st = await call("/render", { project: S.proj }); S.status = { ...(S.status || {}), render: st }; drawJob(); drawExport(); } catch (e) { fail(e); }
  }
  function drawSteps() {
    const ul = q("#sbSteps"); if (!ul) return;
    const r = S.status?.render || {}; const mine = r.project === S.proj;
    ul.replaceChildren(...Object.entries(STEP_LABEL).map(([k, t], i) => {
      const n = i + 1; const st = !mine ? "" : r.state === "done" ? "done" : (r.i || 0) > n ? "done" : r.step === k ? (r.state === "running" ? "now" : r.state) : "";
      return h("li", { class: `sb-step ${st}` }, h("span", { class: "sb-dot", "aria-hidden": "true" }), t, st === "now" ? h("small", { text: " — working…" }) : null);
    }));
    const run = mine && r.state === "running";
    const bar = q("#edExpBar"); if (bar) { bar.max = r.n || 8; bar.value = r.i || 0; }
    const pr = q("#edProg"); if (pr) { pr.hidden = !run; q("#edProgTxt").textContent = run ? `Step ${r.i || 0} of ${r.n || 8}: ${STEP_LABEL[r.step] || r.step}` : ""; }
    const stop_ = q("#sbStop"); if (stop_) stop_.hidden = !run;
    const sb = q("#edStepsBox"); if (sb && run) sb.open = true;
    const out = q("#sbOut"); if (!out) return;
    out.replaceChildren();
    if (!mine) return;
    for (const n of r.notes || []) out.append(h("div", { class: "sb-note warn" }, md(n)));
    if (r.state === "error") out.append(h("div", { class: "sb-note bad", role: "alert" }, md(r.error)));
    if (r.state === "cancelled") out.append(h("p", { class: "muted", text: "Stopped. Files already made are kept." }));
    if (r.state === "done" && r.output) {
      const abs = `${S.proj.replace(/[\\/]+$/, "")}/${r.output}`;
      if (sb) sb.open = false;
      out.append(h("div", { class: "ed-result" },
        h("video", { src: media(r.output) + `&t=${Math.round(r.finished || 0)}`, controls: true, preload: "metadata", class: "ed-player", "aria-label": "Finished video" }),
        h("div", { class: "ed-row" },
          h("a", { class: "btn primary", id: "edDownload", href: media(r.output, true), download: "" }, ico("download"), "Download"),
          h("button", { type: "button", class: "btn", onclick: () => { const v = out.querySelector("video"); v.requestFullscreen?.().catch(() => {}); v.play().catch(() => {}); } }, ico("play"), "Watch")),
        h("p", { class: "small" }, "Saved in the project: ", h("code", { "data-copy": "", text: abs }))));
    }
    hydrateIcons(out);
  }

  // ---------- job bar (pictures/clips and export progress) + polling
  function drawJob() {
    const st = S.status || {}; const j = st.job || {}; const r = st.render || {};
    const box = q("#sbJob");
    const live = j.state === "running", rl = r.state === "running";
    if (box) {
      box.replaceChildren(); box.hidden = !(live || rl);
      if (live) {
        const pct = j.n ? Math.round((100 * j.i) / j.n) : 0;
        box.append(h("div", { class: "ed-jobrow" }, ico("sparkle"),
          h("span", { class: "ed-jobtxt", text: `${j.what || "Making pictures and clips"}${j.shot ? ` — ${j.shot} ${j.stage} ${j.i}/${j.n}` : " — starting"}` }),
          h("progress", { max: "100", value: String(pct), "aria-label": "Picture and clip progress" }),
          h("button", { type: "button", class: "btn sm", id: "sbCancelJob", onclick: async () => { try { say((await call("/cancel", {})).message); } catch (e) { fail(e); } poll(); } }, ico("stop"), "Cancel")));
      }
      if (rl) {
        box.append(h("div", { class: "ed-jobrow" }, ico("download"),
          h("span", { class: "ed-jobtxt", text: `Exporting — ${STEP_LABEL[r.step] || r.step} (${r.i}/${r.n})` }),
          h("progress", { max: String(r.n || 8), value: String(r.i || 0), "aria-label": "Export progress" }),
          h("button", { type: "button", class: "btn sm", onclick: openExport }, "Details")));
      }
      hydrateIcons(box);
    }
    const mk = q("#sbMake"); if (mk) mk.disabled = live;
    const ex = q("#edExport"); if (ex) { ex.classList.toggle("busy", rl); ex.lastChild.textContent = rl ? `Exporting ${r.i || 0}/${r.n || 8}` : "Export"; }
    if (S.last.job === "running" && j.state && j.state !== "running") { quietReload(); say(j.state === "done" ? "Pictures and clips are ready." : j.state === "cancelled" ? "Stopped. Finished takes are kept." : `The picture/clip job stopped (exit ${j.code}). The log is at \`${j.log || "gen/visuals.log"}\`.`, j.state === "done" ? "ok" : "warn"); }
    if (S.last.render === "running" && r.state && r.state !== "running") { quietReload(); if (r.state === "done") toast?.("Export finished"); }
    S.last = { job: j.state, render: r.state };
    if ((live || rl) && !S.timer) S.timer = setInterval(poll, 2000);
    if (!(live || rl) && S.timer) { clearInterval(S.timer); S.timer = 0; }
  }
  /** After a job: pick up new files without dropping edits made meanwhile. */
  async function quietReload() {
    if (!S.proj) return;
    await save();
    try { const v = await call(`/project?project=${encodeURIComponent(S.proj)}`); if (!dirty()) { adopt(v, true); } else S.view = v; P.cur = null; drawAll(); if (!q("#edExportP")?.hidden) drawExport(); } catch { /* next time */ }
  }
  async function poll() {
    if (!root.isConnected) { clearInterval(S.timer); S.timer = 0; return; }
    try { const r = await call("/job"); S.status = { ...(S.status || {}), ...r }; drawJob(); drawSteps(); if (q("#sbRender")) { const run = S.status.render?.state === "running" && S.status.render?.project === S.proj; q("#sbRender").disabled = run; q("#sbRender").lastChild.textContent = run ? "Exporting…" : "Export"; } } catch { /* next tick */ }
  }

  // ---------- keys, resize, leaving
  const onKey = (ev) => {
    if (!root.isConnected) { document.removeEventListener("keydown", onKey); return; }
    if (!S.proj || !q("#edTracks")) return;
    const typing = ev.target.closest?.("input,textarea,select,[contenteditable]");
    const mod = ev.ctrlKey || ev.metaKey;
    if (ev.key === "Escape") { closeDrawer(); closeExport(); sheet(""); return; }
    if (mod && ev.key.toLowerCase() === "s") { ev.preventDefault(); save().then((ok) => ok && toast?.("Saved")); return; }
    if (typing) return;
    if (mod && ev.key.toLowerCase() === "z") { ev.preventDefault(); ev.shiftKey ? redo() : undo(); return; }
    if (mod && ev.key.toLowerCase() === "y") { ev.preventDefault(); redo(); return; }
    if (ev.target.closest?.("button,a,.ed-clip")) return;
    if (ev.key === " ") { ev.preventDefault(); S.playing ? stop() : play(); }
    else if (ev.key === "Delete" || ev.key === "Backspace") { if (S.sel) { ev.preventDefault(); removeSel(); } }
    else if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") { ev.preventDefault(); seek(S.t + (ev.key === "ArrowLeft" ? -1 : 1) * (ev.shiftKey ? 1 : 0.1)); }
  };
  document.addEventListener("keydown", onKey);
  const onResize = () => { if (!root.isConnected) { window.removeEventListener("resize", onResize); return; } if (S.proj) { const was = root.classList.contains("ed-narrow"); narrow(); if (was !== root.classList.contains("ed-narrow")) sheet(""); drawTimeline(); } };
  window.addEventListener("resize", onResize);
  const onLeave = () => { stop(); if (dirty()) save(); };
  window.addEventListener("hashchange", onLeave, { once: true });
  window.addEventListener("beforeunload", (ev) => { if (root.isConnected && dirty()) { save(); ev.preventDefault(); } });

  // ---------- boot
  (async () => {
    root.replaceChildren(h("p", { class: "muted ed-loading", text: "Loading…" }));
    await Promise.all([loadStatus(), loadProjects(), call("/voices").then((v) => { S.voices = v; }).catch(fail)]);
    const want = startNew ? "" : sessionStorage.getItem(PROJECT_KEY);
    if (want) await openProject(want); else home();
  })();
  return host;
}

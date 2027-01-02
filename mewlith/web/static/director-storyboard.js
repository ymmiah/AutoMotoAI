/* Director video editor ("Make a video", #/storyboard).
   Laid out like a familiar video editor: a preview player in the middle, a multi-track timeline (video,
   voice, music, captions) along the bottom, media and tools on the left and the selected clip's settings
   on the right; Export in the top bar. A quick start turns an idea into a drafted video.
   Every action calls /api/director/storyboard/*, a thin layer over the same director_* functions the
   assistant uses (no logic is duplicated here). Text from projects, scripts and tool output is put on the
   page with textContent, or through the app's renderMarkdown (DOMPurify) for messages that carry
   copy-ready setup steps. Nothing typed here is ever run as a command. */
import { icon, hydrateIcons } from "./icons.js";
import { createLangPicker, coverageText, detectedText, recommendationCard } from "./lang-picker.js";

import { mwConfirm, mwPrompt } from "./ui-kit.js";
const API = "/api/director/storyboard";
const STEP_LABEL = { clips: "Clips: trims, speed, fit and filters", voices: "Record changed lines", cut: "Cut with transitions",
  mix: "Mix voices, music and clip sound", picture: "Sound and text on the picture", loudness: "Set the loudness",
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
const ico = (name) => { const s = h("span", { class: "sb-ico", "aria-hidden": "true" }); (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(s, icon(name)) : (s.textContent = '')); return s; };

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
  /** Transition length out of a shot (0 for a cut). */
  trS(shot) { const t = shot?.transition_out || {}; return (t.type || "cut") === "cut" ? 0 : Number(t.duration_s) || 0; },
  /** Where a voice line sits in its shot, with the same rule as the export (mix_audio.vo_lead and the storyboard's fit):
   * it starts after the shot starts and after the transition into it, and needs lead + speech + tail + the transition
   * out. speech = [first, last] spoken second inside the voice file (or null: an estimate from the words). */
  voiceFit(L, i, speech, rules = {}, estimate = 0) {
    const e = L[i]; const inc = i ? model.trS(L[i - 1].shot) : 0; const out = i + 1 < L.length ? model.trS(e.shot) : 0;
    const vl = Number(rules.vo_lead ?? 0.15), tail = Number(rules.vo_tail ?? 0.15);
    const lead = Math.round(Math.max(vl, inc > 0 ? inc + 0.05 : 0) * 1000) / 1000;
    const a = speech ? Number(speech[0]) || 0 : 0; const b = speech ? Number(speech[1]) || 0 : Number(estimate) || 0;
    const need = Math.ceil((lead + b + tail + out) * 20 - 1e-6) / 20;
    const cleanEnd = e.start + e.dur - out;
    return { lead, at: e.start + lead + a, end: e.start + lead + b, need: Math.round(need * 100) / 100, cleanEnd, fits: need <= e.dur + 1e-6, measured: !!speech };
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
  /** Keep every transition shorter than both shots it joins (the shot list check asks for it). */
  fixTx(sl) {
    const all = model.shots(sl);
    all.forEach(({ shot }, i) => {
      const tr = shot.transition_out; if (!tr || tr.type === "cut") return;
      const next = all[i + 1]?.shot; if (!next) { shot.transition_out = { type: "cut", duration_s: 0 }; return; }
      const lim = Math.min(Number(shot.duration_s), Number(next.duration_s)) - 0.05;
      if (tr.duration_s >= lim) tr.duration_s = Math.max(0.05, r3(Math.min(tr.duration_s, lim)));
    });
  },
  /** Split shot `id` at `off` seconds into it. The second part plays the same media from a later point
   * (`file` from `in0`, `rate` source seconds per timeline second). Returns the new shot id, or "". */
  split(sl, id, off, file, in0 = 0, rate = 1) {
    const f = model.find(sl, id); if (!f || !file) return "";
    const sh = f.sc.shots[f.i]; const d = Number(sh.duration_s);
    off = r3(off); if (!(off > 0.5 && d - off > 0.5)) return "";
    const nid = model.nextId(sl, f.sc.scene_id); if (!nid) return "";
    const b = clone(sh); b.shot_id = nid; delete b.vo; delete b.dialogue; delete b.sfx;
    b.source = "footage"; b.footage = { file, in_s: r3(Number(in0) + off * rate) }; b.duration_s = r3(d - off);
    b.transition_out = sh.transition_out; sh.transition_out = { type: "cut", duration_s: 0 }; sh.duration_s = off;
    f.sc.shots.splice(f.i + 1, 0, b); model.endCut(sl); model.fixTx(sl); return nid;
  },
  /** A copy of shot `id` right after it; with `file` it plays the same media (otherwise it is made again). */
  duplicate(sl, id, file, in0 = 0) {
    const f = model.find(sl, id); if (!f) return "";
    const nid = model.nextId(sl, f.sc.scene_id); if (!nid) return "";
    const b = clone(f.sc.shots[f.i]); b.shot_id = nid;
    if (file) { b.source = "footage"; b.footage = { file, in_s: r3(in0) }; }
    f.sc.shots.splice(f.i + 1, 0, b); model.endCut(sl); model.fixTx(sl); return nid;
  },
  /** Move shot `id` next to `target` in another scene: it gets a new id there and keeps its media through `file`. */
  moveAcross(sl, id, target, after, file, in0 = 0) {
    const a = model.find(sl, id), b = model.find(sl, target);
    if (!a || !b || a.sc === b.sc || a.sc.shots.length < 2) return "";
    const nid = model.nextId(sl, b.sc.scene_id); if (!nid) return "";
    const [s] = a.sc.shots.splice(a.i, 1); s.shot_id = nid;
    if (file) { s.source = "footage"; s.footage = { file, in_s: r3(in0) }; }
    const k = b.sc.shots.findIndex((x) => x.shot_id === target);
    b.sc.shots.splice(k + (after ? 1 : 0), 0, s); model.endCut(sl); model.fixTx(sl); return nid;
  },
  /** Put text items in rows so none overlap in time; returns [{o, lane}] and the row count. */
  lanes(items) {
    const ends = []; const out = [];
    for (const o of [...items].sort((x, y) => x.start - y.start)) {
      let lane = ends.findIndex((e) => e <= o.start + 1e-6); if (lane < 0) { lane = ends.length; ends.push(0); }
      ends[lane] = o.start + o.dur; out.push({ o, lane });
    }
    return { items: out, rows: Math.max(1, ends.length) };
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

const LIVE = { key: null, resize: null }; // the handlers of the editor that is showing now

export function mountStoryboard({ api, page, toast, renderMarkdown, confirmDialog, promptDialog, startNew = false }) {
  const ask = (t, ok = "OK", danger = false) => mwConfirm(t, { ok, danger });
  const askText = (t, v, ok) => mwPrompt(t, v, { ok });
  const host = page("Make a video", "Type an idea, or open one of your videos, then edit it like any video editor. It runs on this computer.",
    `<div id="sbRoot" class="ed"></div>`);
  const root = host.querySelector("#sbRoot");
  const S = { proj: null, sl: null, sha: "", settings: null, trims: {}, fx: {}, overlays: [], locks: [], selText: null, pane: "insp", inspTab: "clip", view: null, voices: null, status: null, words: null,
    sel: null, t: 0, playing: false, zoom: 48, snap: true, panel: "media", sheet: "", rev: 0, saved: 0, saving: false,
    saveErr: "", conflict: false, undo: [], redo: [], timer: 0, saveT: 0, last: {}, projects: [], qs: { aspect: "16:9", seconds: 30, lang: "en-GB", langs: [], voice: "", ai: "" }, ai: null, langs: null, langNames: {} };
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
  // ---------- which AI writes the edit plan (Settings > AI models); keys pasted in this tab only travel with a request
  const tabKeys = () => {
    try {
      const k = JSON.parse(sessionStorage.getItem("mewlith_keys") || "{}") || {};
      return Object.fromEntries(Object.entries(k).filter(([p, v]) => /^[a-z0-9_-]{1,40}$/.test(p) && typeof v === "string" && v).slice(0, 20));
    } catch { return {}; }
  };
  /** The language list (native names, honest voice status) and the languages saved in Settings > Video & media. */
  async function loadLangs() {
    try {
      const j = await call("/languages");
      S.langs = j.languages || []; S.langNames = Object.fromEntries(S.langs.map((l) => [l.code, l.name]));
      const st = await api("/api/settings").catch(() => null);
      const saved = (st?.media_langs || []).filter((c) => S.langs.some((l) => l.code === c));
      if (saved.length) { S.qs.langs = saved; S.qs.lang = saved[0]; }
    } catch { S.langs = null; }
  }
  async function loadAI() {
    try { S.ai = await api("/api/ai/catalog", { keys: tabKeys() }); } catch { S.ai = null; }
    fillAI();
  }
  const aiName = (id) => (id === "auto" ? "Automatic" : (S.ai?.providers || []).find((p) => p.id === id)?.label || id);
  function scriptPick() {
    const t = S.ai?.tasks?.video_script || {};
    const prov = S.qs.ai || t.provider || "auto";
    const p = (S.ai?.providers || []).find((x) => x.id === prov);
    return { prov, model: !S.qs.ai || S.qs.ai === t.provider ? t.model || "" : "", ready: prov === "auto" || !!p?.ready, p };
  }
  function aiOptions(sel, cur) {
    const P = S.ai?.providers || [];
    const groups = [["On this computer (private, no key)", (p) => p.tier === 0], ["Free cloud tier", (p) => p.tier === 1], ["Paid", (p) => p.tier === 2]];
    sel.replaceChildren(h("option", { value: "", text: `As in Settings: ${aiName(S.ai?.tasks?.video_script?.provider || "auto")}`, selected: !cur }),
      h("option", { value: "auto", text: "Automatic: built-in first, then whatever answers", selected: cur === "auto" }),
      ...groups.map(([g, f]) => { const ps = P.filter(f); return ps.length ? h("optgroup", { label: g }, ...ps.map((p) => h("option", { value: p.id, text: p.ready ? p.label : `${p.label} (not set up)`, selected: p.id === cur }))) : null; }).filter(Boolean));
  }
  function fillAI() {
    const sel = q("#qsAI");
    if (sel) aiOptions(sel, S.qs.ai);
    const note = q("#qsAINote");
    if (note) {
      const { prov, model, ready } = scriptPick(); const pl = S.ai?.planner;
      note.replaceChildren();
      if (!S.ai) note.append("The AI list could not load; the draft uses your own words.");
      else if (prov === "local" && pl && !pl.ready) {
        note.append(`The built-in planner (${pl.label}, ${pl.size_gb} GB, ${pl.licence}) runs on this computer with no key. `,
          h("button", { type: "button", class: "btn sm", id: "qsPlanner", onclick: getPlanner }, ico("download"), "Download it"),
          " Until then, the next AI that answers writes the plan.");
      } else note.append(ready ? `Plans shots, timing and transitions with ${aiName(prov)}${model ? `, ${model}` : ""}.` : `${aiName(prov)} is not set up yet; the next AI that answers is used.`);
      hydrateIcons(note);
    }
    const who = q("#sbAIWho");
    if (who) {
      const { prov, model } = scriptPick();
      const clip = { auto: "best for this computer", i2v: "AI motion", kenburns: "slow zoom" }[S.ai?.clip_method || "auto"];
      who.replaceChildren(h("span", { text: `Script: ${aiName(prov)}${model ? `, ${model}` : ""} · Movement: ${clip} · Voices: on this computer` }),
        h("button", { type: "button", class: "btn sm ghost", onclick: openAISettings }, "Change in Settings"));
    }
  }
  async function getPlanner() {
    const b = q("#qsPlanner"); if (b) b.disabled = true;
    try {
      const r = await call("/planner/install", {}); say(r.message);
      for (let i = 0; i < 900; i++) {
        await new Promise((ok) => setTimeout(ok, 2000));
        const st = await call("/planner"); const j = st.job || {};
        const n = q("#qsPlanner"); if (n) n.lastChild.textContent = j.state === "downloading" ? `Downloading ${j.percent || 0}%` : "Download it";
        if (j.state === "error") throw new Error(j.error || "The download failed.");
        if (st.installed) { say("The built-in planner is ready. Video scripts are now planned on this computer."); break; }
      }
    } catch (e) { fail(e); }
    await loadAI();
  }
  // ---------- Models for this video: each pipeline stage uses the Settings default unless this video overrides it
  const MSTAGES = ["image", "video", "voice", "music", "sfx", "captions", "clone"];
  async function loadMedia() {
    try { S.media = await api("/api/media/catalog", { project: S.proj }); S.mediaFor = S.proj; } catch { S.media = null; }
    fillModels();
  }
  const optName = (st, id) => (st?.options || []).find((o) => o.id === id)?.name || id || "";
  const chosenFor = (id) => S.settings?.engines?.[id] || S.media?.stages.find((x) => x.id === id)?.global;
  function fillModels() {
    const box = q("#sbModels"); if (!box) return;
    const M = S.media;
    box.replaceChildren(h("div", { class: "ed-modelsh" }, h("b", { text: "Models for this video" }),
      h("button", { type: "button", class: "btn sm ghost", id: "sbMediaSet", onclick: openMediaSettings }, ico("settings"), "Settings")));
    if (!M) { box.append(h("small", { class: "muted", text: "The model list could not load." })); return; }
    const eng = S.settings?.engines || {};
    box.append(h("div", { class: "ed-mrow" }, h("span", { class: "ed-ml", text: "Script and plan" }),
      h("small", { class: "muted", text: `${aiName(S.ai?.tasks?.video_script?.provider || "local")}, chosen when you start a video` })));
    for (const id of MSTAGES) {
      const st = M.stages.find((x) => x.id === id); if (!st) continue;
      const sel = h("select", { class: "input", id: `sbEng-${id}`, "aria-label": `${st.label} for this video`, dataset: { stage: id } },
        h("option", { value: "", text: `Default: ${optName(st, st.global)}` }),
        ...st.options.map((o) => h("option", { value: o.id, text: o.choosable ? o.name : `${o.name} (not available)`, disabled: !o.choosable, title: o.why || o.note || "", selected: eng[id] === o.id })));
      const tip = () => { sel.title = `${st.label}: ${sel.selectedOptions[0]?.text || ""}${sel.value ? " (this video only)" : " (Settings default)"}`; }; tip();
      sel.addEventListener("change", () => {
        tip();
        edit(() => { const e = { ...(S.settings.engines || {}) }; if (sel.value) e[id] = sel.value; else delete e[id]; S.settings.engines = Object.keys(e).length ? e : null; }, false);
        fillPack();
      });
      box.append(h("label", { class: "ed-mrow" }, h("span", { class: "ed-ml", text: st.label }), sel));
    }
    box.append(h("div", { class: "ed-pack", id: "sbPack" }));
    fillPack(); hydrateIcons(box);
  }
  function fillPack() {
    const box = q("#sbPack"); if (!box || !S.media) return;
    box.replaceChildren();
    for (const id of ["image", "video", "voice", "music", "sfx"]) {
      const st = S.media.stages.find((x) => x.id === id); const o = st?.options.find((x) => x.id === chosenFor(id));
      if (o?.type === "service") box.append(h("button", { type: "button", class: "btn sm", onclick: () => promptPack(id, o.name) }, ico("copy"), `Prompt pack: ${st.label.toLowerCase()} on ${o.name}`));
    }
    hydrateIcons(box);
  }
  async function promptPack(kind, where) {
    if (!S.sel) { say("Select a shot first, then get its prompt pack.", "warn"); return; }
    if (!(await save())) return;
    try {
      const r = await call("/promptpack", { project: S.proj, shot: S.sel, kind });
      say(`**${where}**: copy this for shot ${S.sel}, make it there, then bring it in with **Media > Import**.

${r.markdown}`);
    } catch (e) { fail(e); }
  }
  function openMediaSettings() {
    try { sessionStorage.setItem("mewlith_settings_panel", "providers"); sessionStorage.setItem("mewlith_settings_focus", "media"); } catch { /* opens on the first section */ }
    location.hash = "#/settings";
  }
  function openAISettings() {
    try { sessionStorage.setItem("mewlith_settings_panel", "models"); } catch { /* the Settings page opens on its first section */ }
    location.hash = "#/settings";
  }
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
    S.fx = clone(v.fx || {}); S.overlays = clone(v.overlays || []); S.locks = [...(v.locks || [])];
    if (S.selText && !S.overlays.some((o) => o.id === S.selText)) S.selText = null;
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
      const v = await call("/project", { project: S.proj, shotlist: S.sl, sha: S.sha, settings: S.settings, trims: S.trims, fx: S.fx, overlays: S.overlays, locks: S.locks }, "PUT");
      S.sha = v.sha; S.view = v; S.saved = rev; S.saveErr = "";
      if (rev === S.rev) { S.sl = clone(v.shotlist); S.settings = clone(v.settings); S.fx = clone(v.fx || {}); S.overlays = clone(v.overlays || []); S.locks = [...(v.locks || [])]; }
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
  const snap = () => JSON.stringify({ sl: S.sl, trims: S.trims, settings: S.settings, fx: S.fx, overlays: S.overlays, locks: S.locks });
  function mark() { S.undo.push(snap()); if (S.undo.length > 60) S.undo.shift(); S.redo = []; drawUndo(); }
  function restore(from, to) {
    if (!from.length) return;
    to.push(snap()); const s = JSON.parse(from.pop());
    S.sl = s.sl; S.trims = s.trims; S.settings = s.settings; S.fx = s.fx || {}; S.overlays = s.overlays || []; S.locks = s.locks || [];
    if (!model.find(S.sl, S.sel)) S.sel = null;
    if (S.selText && !S.overlays.some((o) => o.id === S.selText)) S.selText = null;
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
      ...opts.map(([v, t]) => h("button", { type: "button", role: "radio", class: "ed-segb", title: t, "aria-checked": String(String(v) === String(cur)), dataset: { v: String(v) },
        onclick: (e) => { set(v); e.currentTarget.parentNode.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b === e.currentTarget))); } }, t)));
    const voiceSel = h("select", { class: "input", id: "qsVoice", "aria-label": "Voice for the first language" });
    const voiceNote = h("small", { class: "muted", id: "qsVoiceNote" });
    const detectChip = h("div", { class: "lp-detect", id: "qsDetect", "aria-live": "polite" });
    const langs0 = (qs.langs && qs.langs.length ? qs.langs : [qs.lang]);
    const picker = S.langs ? createLangPicker({ languages: S.langs, selected: langs0, id: "qsLangs", label: "Spoken languages",
      onChange: (codes) => { qs.langs = codes; qs.lang = codes[0] || qs.lang; qs.voice = ""; fillVoice(); drawDetect(); } }) : null;
    // Without the list (an old server) fall back to the single accent menu.
    const langSel = picker ? null : h("select", { class: "input", id: "qsLang", "aria-label": "Language and accent" });
    const fillLang = () => {
      if (!langSel) { fillVoice(); return; }
      langSel.replaceChildren(...Object.entries(S.voices?.locales || { "en-GB": { name: "English (UK)", status: "local" } }).map(([code, e]) =>
        h("option", { value: code, text: `${e.name}${e.status === "local" ? "" : " (no local voice)"}`, selected: code === qs.lang })));
      fillVoice();
    };
    const fillVoice = () => {
      const first = picker ? (picker.get()[0] || qs.lang) : (langSel.value || qs.lang);
      const L = model.voicesFor(S.voices, first);
      voiceSel.replaceChildren(h("option", { value: "", text: "Default voice" }), ...(L?.voices || []).map((v) => h("option", { value: v, text: v, selected: v === qs.voice })));
      const many = picker && picker.get().length > 1;
      voiceNote.textContent = many ? `This voice is for ${picker.nameOf(first)}. Each other language uses its own default voice (a voice only speaks its own language).` : "";
    };
    langSel?.addEventListener("change", () => { qs.lang = langSel.value; qs.langs = [langSel.value]; qs.voice = ""; fillVoice(); });
    voiceSel.addEventListener("change", () => { qs.voice = voiceSel.value; });
    // Detect the languages from the prompt (and from the script's own writing) and pre-select them until the person picks themselves.
    let touched = false, detT = 0, lastDet = null, detSeq = 0;
    if (picker) picker.onUser = () => { touched = true; };
    const sameSet = (a, b) => a.length === b.length && a.every((c, i) => c === b[i]);
    function drawDetect() {
      detectChip.replaceChildren();
      const d = lastDet; if (!d || !d.languages.length || !picker) return;
      const mine = picker.get();
      detectChip.append(h("span", { class: "pill info", text: detectedText(d, d.names) }),
        h("button", { type: "button", class: "btn sm ghost", id: "qsDetChange", onclick: () => picker.focus() }, "Change"),
        sameSet(d.languages.slice(0, 8), mine) ? null : h("button", { type: "button", class: "btn sm", id: "qsDetUse", onclick: () => { picker.set(d.languages.slice(0, 8)); qs.langs = picker.get(); qs.lang = qs.langs[0]; qs.voice = ""; touched = false; fillVoice(); drawDetect(); } }, "Use these"));
      if (d.romanised) detectChip.append(h("small", { class: "muted", text: "Some of your text is Bangla in English letters. Voices need Bangla script: let the AI write the lines, or retype them in Bangla." }));
      if (d.subtitles?.length) detectChip.append(h("small", { class: "muted", text: `Subtitles in ${d.subtitles.map((c) => d.names?.[c] || S.langNames[c] || c).join(", ")} were mentioned. Translated subtitles are not made yet: captions follow each line's own language.` }));
    }
    async function detect(text) {
      const my = ++detSeq;
      try {
        const d = await call("/detect-languages", { text, selected: touched && picker ? picker.get() : [], default: qs.lang });
        if (my !== detSeq || !picker) return;
        d.names = { ...S.langNames, ...(d.names || {}) }; lastDet = d;
        if (d.languages.length && !touched) { picker.set(d.languages.slice(0, 8)); qs.langs = picker.get(); qs.lang = qs.langs[0]; qs.voice = ""; fillVoice(); }
        drawDetect();
      } catch { /* detection is a help, never a blocker */ }
    }
    const onIdea = () => { clearTimeout(detT); const t = idea.value.trim(); if (t.length < 6) { lastDet = null; drawDetect(); return; } detT = setTimeout(() => detect(t), 350); };
    idea.addEventListener("input", onIdea);
    const aiSel = h("select", { class: "input", id: "qsAI", "aria-label": "Which AI plans the video" });
    aiSel.addEventListener("change", () => { qs.ai = aiSel.value; fillAI(); });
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
          h("div", { class: "ed-opt ed-opt-voice" }, h("span", { class: "ed-optl", text: picker ? "Spoken languages" : "Voice" }),
            picker ? [picker.root, detectChip, h("div", { class: "ed-row" }, voiceSel), voiceNote] : h("div", { class: "ed-row" }, langSel, voiceSel)),
          h("div", { class: "ed-opt ed-opt-ai" }, h("span", { class: "ed-optl", text: "Plan written by" }),
            h("div", { class: "ed-row" }, aiSel, h("button", { type: "button", class: "btn sm ghost", id: "qsAISet", onclick: openAISettings }, ico("settings"), "AI models")),
            h("small", { class: "muted ed-ainote", id: "qsAINote", "aria-live": "polite" }))),
        h("div", { class: "ed-quick-go" }, go,
          h("button", { type: "button", class: "btn ghost", id: "qsBlank", onclick: blank }, ico("plus"), "Start with a blank video"),
          h("small", { class: "muted", id: "qsHint", text: "The plan is checked before it is used; with no AI, each sentence you type becomes a line." }))),
      h("section", { class: "ed-yours" }, h("div", { class: "ed-yours-head" }, h("h3", { text: "Your videos" })), grid));
    fillLang();
    fillAI();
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
      const v = await call("/quickstart", { idea, aspect: S.qs.aspect, lang: S.qs.lang, langs: (S.qs.langs && S.qs.langs.length ? S.qs.langs : [S.qs.lang]), voice: S.qs.voice, seconds: Number(S.qs.seconds),
        prefer: S.qs.ai || null, keys: tabKeys() });
      adopt(v); S.undo = []; S.redo = []; S.t = 0; S.sel = model.shots(S.sl)[0]?.shot.shot_id || null;
      editor();
      const by = v.drafted_with?.provider ? `${aiName(v.drafted_with.provider)}${v.drafted_with.model ? `, ${v.drafted_with.model}` : ""}` : "your AI";
      const extra = [v.language_note, v.fallback_note].filter(Boolean).join("\n\n");
      const sayX = (m) => say(m + (extra ? "\n\n" + extra : ""));
      if (v.drafted_by === "ai") sayX(`Planned with **${by}**. Read the lines, change anything, then use **Make** to create the pictures and clips, and **Export**.`);
      else sayX(`Drafted from your words. Each sentence is a line; change anything, then **Make** pictures and clips, and **Export**.${v.draft_note ? `\n\n${v.draft_note}` : "\n\nNo AI is set up, or none answered. Open **AI models** in Settings to pick one; the built-in one needs no key."}`, "warn");
    } catch (e) { fail(e); } finally { if (go.isConnected) { go.disabled = false; go.lastChild.textContent = "Make my video"; } }
  }
  async function blank() {
    const name = await askText("Name for the new video (letters, digits, _ and -)", "My_Video", "Create");
    if (!name) return;
    try { const v = await call("/projects", { name: name.trim(), aspect: S.qs.aspect, lang: S.qs.lang }); adopt(v); S.undo = []; S.redo = []; editor(); say(`Made **${v.name}** with three starter shots.`); }
    catch (e) { fail(e); }
  }

  // ---------- editor layout: a focused full-window editor (the app's sidebar and rail fold away)
  const TABS = [["media", "folder", "Media"], ["titles", "edit", "Text"], ["trans", "link", "Transitions"], ["looks", "sun", "Filters"],
    ["make", "sparkle", "Make"], ["voices", "mic", "Voices"], ["text", "list", "Script"]];
  const LAYOUT_KEY = "mewlith_editor_layout";
  // [default, min, max] in px. The inspector now runs the full height (beside the timeline), so it gets more room.
  const LAYOUT = { lw: [300, 220, 440], rw: [340, 280, 520], th: [0, 150, 0] };
  /** The default width for a side panel: smaller panels on 1280-1400 px screens leave the preview room. */
  const defaultW = (k) => { const w = window.innerWidth || 1440; return w < 1400 ? { lw: 280, rw: 320 }[k] : LAYOUT[k][0]; };
  function loadLayout() { try { return JSON.parse(localStorage.getItem(LAYOUT_KEY) || "{}") || {}; } catch { return {}; } }
  function applyLayout() {
    const L = loadLayout(); const H = root.clientHeight || window.innerHeight;
    const clampTo = (k, v) => { const [, lo, hi0] = LAYOUT[k]; const hi = k === "th" ? Math.max(lo, Math.round(H * 0.6)) : hi0; return Math.max(lo, Math.min(hi, v)); };
    root.style.setProperty("--ed-lw", `${clampTo("lw", L.lw || defaultW("lw"))}px`);
    root.style.setProperty("--ed-rw", `${clampTo("rw", L.rw || defaultW("rw"))}px`);
    if (L.th) root.style.setProperty("--ed-th", `${clampTo("th", L.th)}px`); else root.style.removeProperty("--ed-th");
  }
  function splitter(id, key, label, horiz) {
    const el = h("div", { class: `ed-split ${horiz ? "h" : "v"}`, id, role: "separator", tabindex: "0", "aria-label": label, title: `${label} (drag; double-click resets)`,
      "aria-orientation": horiz ? "horizontal" : "vertical" });
    const cur = () => { const r = q(key === "lw" ? "#edLeft" : key === "rw" ? "#edRight" : ".ed-tl")?.getBoundingClientRect(); return Math.round(key === "th" ? r?.height || 260 : r?.width || 300); };
    const set = (v) => { const L = loadLayout(); L[key] = Math.round(v); localStorage.setItem(LAYOUT_KEY, JSON.stringify(L)); applyLayout(); drawTimeline(); };
    el.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return; ev.preventDefault(); el.setPointerCapture?.(ev.pointerId); el.classList.add("on");
      const x0 = ev.clientX, y0 = ev.clientY, v0 = cur();
      const mv = (m) => set(key === "lw" ? v0 + (m.clientX - x0) : key === "rw" ? v0 - (m.clientX - x0) : v0 - (m.clientY - y0));
      const up = () => { el.classList.remove("on"); el.removeEventListener("pointermove", mv); el.removeEventListener("pointerup", up); el.removeEventListener("pointercancel", up); };
      el.addEventListener("pointermove", mv); el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
    });
    el.addEventListener("dblclick", () => { const L = loadLayout(); delete L[key]; localStorage.setItem(LAYOUT_KEY, JSON.stringify(L)); applyLayout(); drawTimeline(); });
    el.addEventListener("keydown", (ev) => {
      const k = ev.key; const grow = key === "rw" ? "ArrowLeft" : key === "th" ? "ArrowUp" : "ArrowRight"; const shrink = key === "rw" ? "ArrowRight" : key === "th" ? "ArrowDown" : "ArrowLeft";
      if (k === grow || k === shrink) { ev.preventDefault(); set(cur() + (k === grow ? 16 : -16)); }
    });
    return el;
  }
  function editor() {
    root.className = "ed ed-editing";
    const sl = S.sl;
    const title = h("input", { class: "ed-title", id: "edTitle", "aria-label": "Video name", maxlength: "120", spellcheck: "false" });
    title.value = sl.title || S.view.name; title.title = title.value;
    let tMark = false;
    title.addEventListener("focus", () => { tMark = false; });
    title.addEventListener("input", () => { if (!tMark) { mark(); tMark = true; } S.sl.title = title.value; title.title = title.value; touch(); });
    const aspect = h("div", { class: "ed-seg sm", role: "radiogroup", "aria-label": "Shape", id: "edAspect" },
      ...ASPECTS.map(([a, t]) => h("button", { type: "button", role: "radio", class: "ed-segb", title: t, dataset: { v: a }, "aria-checked": String((sl.aspect || "16:9") === a),
        onclick: () => { if ((S.sl.aspect || "16:9") === a) return; edit(() => { S.sl.aspect = a; }); say(`Shape set to ${t} ${a}. Make the pictures again so they fit the new shape, or choose Fit, Fill or Blur per clip.`, "warn"); } }, a)));
    const tool = (id, ic, label, tip, fn, extra = {}) => h("button", { type: "button", class: "btn ghost sm ed-tool", id, title: tip, "aria-label": label, onclick: fn, ...extra }, ic ? ico(ic) : h("span", { class: "ed-glyph", "aria-hidden": "true", text: "✂" }), h("span", { class: "ed-toolt", text: label }));
    root.replaceChildren(
      h("header", { class: "ed-top" },
        h("button", { type: "button", class: "btn ghost sm ed-back", id: "edHome", title: "Leave the editor: back to all your videos", "aria-label": "Back to your videos", onclick: async () => { await save(); await loadProjects(); home(); } }, ico("back"), h("span", { class: "ed-hide-s", text: "Videos" })),
        title,
        h("span", { class: "ed-save", id: "edSave", role: "status", "aria-live": "polite" }),
        h("span", { class: "ed-gap" }),
        h("div", { class: "ed-topgrp" },
          h("button", { type: "button", class: "icon-btn", id: "edUndo", "aria-label": "Undo", title: "Undo (Ctrl+Z)", onclick: undo }, ico("back")),
          h("button", { type: "button", class: "icon-btn", id: "edRedo", "aria-label": "Redo", title: "Redo (Ctrl+Y)", onclick: redo }, ico("forward")),
          aspect,
          h("button", { type: "button", class: "icon-btn", id: "edHelpBtn", "aria-label": "Keyboard shortcuts", title: "Keyboard shortcuts (?)", onclick: () => help(true) }, ico("keyboard")),
          h("button", { type: "button", class: "icon-btn", id: "edGear", "aria-label": "Settings", title: "Sound, captions, transitions, words", "aria-pressed": "false", onclick: () => (S.pane === "settings" ? closeDrawer() : openDrawer()) }, ico("settings"))),
        h("button", { type: "button", class: "btn primary ed-export", id: "edExport", onclick: () => openExport() }, ico("download"), h("span", { text: "Export" })),
        h("a", { class: "icon-btn ed-exit", id: "edExit", href: "#/", title: "Close the editor and go back to Mewlith", "aria-label": "Close the editor" }, ico("x"))),
      h("div", { id: "sbJob", class: "ed-job", hidden: true }),
      h("div", { id: "sbMsg", class: "sb-msgs", "aria-live": "polite" }),
      h("aside", { class: "ed-left", id: "edLeft", "aria-label": "Media and tools" },
        h("div", { class: "ed-tabs", role: "tablist", "aria-label": "Tools" }, ...TABS.map(([k, i, t]) =>
          h("button", { type: "button", role: "tab", class: "ed-tab", id: `edTab-${k}`, title: t, dataset: { tab: k }, "aria-selected": String(S.panel === k),
            onclick: () => { S.panel = k; drawLeft(); sheet("left"); } }, ico(i), h("span", { text: t })))),
        h("div", { class: "ed-panel", id: "edPanel" })),
      splitter("edSplitL", "lw", "Resize the media panel"),
      h("section", { class: "ed-stage", "aria-label": "Preview" },
        h("div", { class: "ed-screenwrap", id: "edScreenWrap" }, h("div", { class: "ed-screen", id: "edScreen" })),
        h("div", { class: "ed-transport" },
          h("button", { type: "button", class: "icon-btn sm", id: "edStart", "aria-label": "Go to start", title: "Go to start (Home)", onclick: () => seek(0) }, ico("back")),
          h("button", { type: "button", class: "ed-play", id: "edPlay", "aria-label": "Play", title: "Play / pause (Space)", onclick: () => (S.playing ? stop() : play()) }, ico("play")),
          h("span", { class: "ed-tc", id: "edTc" }),
          h("input", { type: "range", class: "ed-scrub", id: "edScrub", min: "0", step: "0.05", "aria-label": "Scrub", oninput: (e) => seek(Number(e.target.value)) }),
          h("span", { class: "ed-info", tabindex: "0", role: "note", title: "This is a quick preview. Export renders transitions, filters, speed, text, captions and the final mix exactly.", "aria-label": "About the preview" }, ico("info")))),
      splitter("edSplitR", "rw", "Resize the clip panel"),
      h("div", { class: "ed-right", id: "edRight" },
        h("aside", { class: "ed-insp", id: "sbInsp", "aria-label": "Selected clip" }),
        h("aside", { class: "ed-drawer", id: "edDrawer", hidden: true, "aria-label": "Settings", role: "region" }),
        h("aside", { class: "ed-exportp", id: "edExportP", hidden: true, "aria-label": "Export", role: "region" })),
      splitter("edSplitT", "th", "Resize the timeline", true),
      h("section", { class: "ed-tl", "aria-label": "Timeline" },
        h("div", { class: "ed-tlbar" },
          tool("edAdd", "plus", "Shot", "Add a shot after the selected one", () => { let id = ""; if (edit(() => { id = model.insertAfter(S.sl, S.sel, lang0()); return !!id; })) { S.sel = id; S.selText = null; drawAll(); } }),
          tool("edSplit", "", "Split", "Split the clip at the playhead (S)", () => splitAt()),
          tool("edDup", "copy", "Duplicate", "Duplicate the selected clip (Ctrl+D)", () => duplicateSel()),
          tool("edDel", "trash", "Delete", "Delete the selected clip or text (Delete)", () => removeSel()),
          tool("edAddText", "edit", "Text", "Add text at the playhead (T)", () => addText()),
          tool("edFitVo", "mic", "Fit to voices", "Lengthen every shot whose voice line does not fit inside it (locked lengths stay)", () => fitVoices()),
          h("span", { class: "ed-gap" }),
          h("span", { class: "muted small ed-total ed-hide-s", id: "edTotal" }),
          h("button", { type: "button", class: "icon-btn sm", id: "edSnap", "aria-pressed": String(S.snap), title: "Snap to the grid, the playhead and other clips", "aria-label": "Snapping", onclick: (e) => { S.snap = !S.snap; e.currentTarget.setAttribute("aria-pressed", String(S.snap)); } }, ico("target")),
          h("button", { type: "button", class: "icon-btn sm", id: "edZoomOut", "aria-label": "Zoom out", title: "Zoom out (−)", onclick: () => zoom(1 / 1.4) }, h("span", { class: "ed-glyph", text: "−" })),
          h("input", { type: "range", class: "ed-zoomr ed-hide-s", id: "edZoom", min: "0", max: "100", step: "1", "aria-label": "Timeline zoom", oninput: (e) => { S.zoomSet = true; S.zoom = 8 * Math.pow(50, Number(e.target.value) / 100); drawTimeline(); keepHead(); } }),
          h("button", { type: "button", class: "icon-btn sm", id: "edZoomIn", "aria-label": "Zoom in", title: "Zoom in (+)", onclick: () => zoom(1.4) }, ico("zoom_in")),
          h("button", { type: "button", class: "btn ghost sm", id: "edFit", title: "Fit the whole video", onclick: () => fit() }, "Fit")),
        h("div", { class: "ed-tlbody", id: "edTlBody" },
          h("div", { class: "ed-tlabels", "aria-hidden": "true" }, h("div", { class: "ed-tlab ruler" }),
            ...[["play", "Video", "video"], ["edit", "Text", "text"], ["mic", "Voice", "voice"], ["volume", "Music", "music"], ["list", "Captions", "captions"]].map(([i, t, k]) => h("div", { class: `ed-tlab ${k}`, title: t }, ico(i), h("span", { text: t })))),
          h("div", { class: "ed-tlscroll", id: "edScroll" }, h("div", { class: "ed-tlin", id: "edTracks" })))),
      h("nav", { class: "ed-mobilebar", "aria-label": "Tools" }, ...TABS.filter(([k]) => ["media", "titles", "trans", "looks", "make", "voices"].includes(k)).map(([k, i, t]) =>
        h("button", { type: "button", class: "ed-mtab", dataset: { tab: k }, onclick: () => { S.panel = k; drawLeft(); sheet("left"); } }, ico(i), h("span", { text: t }))),
        h("button", { type: "button", class: "ed-mtab", onclick: () => openDrawer() }, ico("settings"), h("span", { text: "Settings" }))),
      h("div", { class: "ed-scrim", id: "edScrim", hidden: true, onclick: () => { closeDrawer(); closeExport(); sheet(""); } }),
      h("div", { class: "ed-help", id: "edHelp", hidden: true, role: "dialog", "aria-modal": "true", "aria-labelledby": "edHelpT", onclick: (e) => { if (e.target.id === "edHelp") help(false); } }));
    applyLayout();
    narrow();
    if (S.sel == null && !S.selText) S.sel = model.shots(S.sl)[0]?.shot.shot_id || null;
    if (!S.zoomSet) fit(true);
    drawAll();
    hydrateIcons(root);
    drawJob();
    wireDrop();
  }
  const SHORTCUTS = [["Space", "Play or pause"], ["S", "Split the clip at the playhead"], ["Delete", "Delete the selected clip or text"],
    ["Ctrl+D", "Duplicate the selected clip"], ["Ctrl+Z", "Undo"], ["Ctrl+Y or Ctrl+Shift+Z", "Redo"], ["T", "Add text at the playhead"],
    ["+ and −", "Zoom the timeline in and out"], ["← and →", "Move the playhead (Shift: 1 second)"], ["Alt+← and Alt+→", "Move the selected clip"],
    [", and .", "Shorten or lengthen the selected clip"], ["Home", "Go to the start"], ["Ctrl+S", "Save now"], ["?", "Show this list"], ["Esc", "Close panels"]];
  function help(open) {
    const d = q("#edHelp"); if (!d) return;
    if (!open) { d.hidden = true; q("#edHelpBtn")?.focus(); return; }
    d.replaceChildren(h("div", { class: "ed-helpbox" },
      h("div", { class: "ed-dhead" }, h("b", { id: "edHelpT", text: "Keyboard shortcuts" }), h("span", { class: "ed-gap" }),
        h("button", { type: "button", class: "icon-btn sm", id: "edHelpX", "aria-label": "Close shortcuts", onclick: () => help(false) }, ico("x"))),
      h("dl", { class: "ed-keys" }, ...SHORTCUTS.flatMap(([k, t]) => [h("dt", {}, ...k.split(" ").map((w) => (/^(or|and)$/.test(w) ? ` ${w} ` : h("kbd", { text: w })))), h("dd", { text: t })]))));
    hydrateIcons(d); d.hidden = false; q("#edHelpX")?.focus();
  }
  function narrow() { root.classList.toggle("ed-narrow", root.clientWidth > 0 && root.clientWidth < 900); }
  function sheet(which) {
    S.sheet = which;
    q("#edLeft")?.classList.toggle("open", which === "left");
    q("#sbInsp")?.classList.toggle("open", which === "insp");
    const sc = q("#edScrim"); if (sc) sc.hidden = !root.classList.contains("ed-narrow") || (!which && S.pane === "insp");
  }
  /** The right column shows one of: the clip panel, Settings, or Export (never on top of the preview). */
  function showPane(p) {
    S.pane = p;
    const ins = q("#sbInsp"), dr = q("#edDrawer"), ex = q("#edExportP"); if (!ins) return;
    ins.hidden = p !== "insp"; dr.hidden = p !== "settings"; ex.hidden = p !== "export";
    q("#edGear")?.setAttribute("aria-pressed", String(p === "settings"));
    q("#edExport")?.classList.toggle("on", p === "export");
    if (p !== "insp") ins.classList.remove("open");
    sheet(root.classList.contains("ed-narrow") && p === "insp" ? S.sheet : "");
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
    if (S.selText) {
      const id = S.selText;
      if (edit(() => { const i = S.overlays.findIndex((o) => o.id === id); if (i < 0) return false; S.overlays.splice(i, 1); return true; })) { S.selText = null; drawAll(); toast?.("Text deleted. Undo (Ctrl+Z) brings it back."); }
      return;
    }
    const id = S.sel; if (!id) return;
    const list = model.layout(S.sl); const i = list.findIndex((x) => x.id === id);
    if (edit(() => { if (!model.remove(S.sl, id)) return false; delete S.fx[id]; delete S.trims[id]; return true; })) {
      S.sel = (list[i + 1] || list[i - 1] || {}).id || null; drawAll(); toast?.(`Deleted ${id}. Undo (Ctrl+Z) brings it back.`);
    } else say("Each scene keeps at least one shot.", "warn");
  }
  /** The media a shot plays (its own file, its current clip, or its picture), to reuse after a split or copy. */
  function mediaOf(id) {
    const f = model.find(S.sl, id); if (!f) return null;
    const sh = f.sc.shots[f.i]; const a = assetsOf(id).assets || {};
    if (sh.source === "footage" && sh.footage?.file) return { file: sh.footage.file, in0: Number(sh.footage.in_s || 0) };
    if (a.clip) return { file: a.clip, in0: Number(S.trims[id] || 0) };
    if (a.still) return { file: a.still, in0: 0 };
    return null;
  }
  const isImage = (f) => /\.(png|jpe?g|webp)$/i.test(String(f || ""));
  function splitAt() {
    const f = frameAt(S.t); if (!f) return;
    const e = f.e; const m = mediaOf(e.id);
    if (!m) { say("Make this shot's picture or clip first (Make), then split it.", "warn"); return; }
    const img = isImage(m.file); let nid = "";
    if (edit(() => { nid = model.split(S.sl, e.id, f.off, m.file, img ? 0 : m.in0, img ? 0 : fxOf(e.id).speed); if (!nid) return false; if (S.fx[e.id]) S.fx[nid] = clone(S.fx[e.id]); return true; })) {
      if (S.playing) stop(); S.sel = nid; S.selText = null; drawAll(); toast?.(`Split ${e.id} at ${model.tc(S.t)}`);
    } else say("Put the playhead at least half a second inside a clip to split it there.", "warn");
  }
  function duplicateSel() {
    const id = S.sel; if (!id) { say("Select a clip to duplicate.", "warn"); return; }
    const m = mediaOf(id); let nid = "";
    if (edit(() => { nid = model.duplicate(S.sl, id, m?.file || "", m?.in0 || 0); if (!nid) return false; if (S.fx[id]) S.fx[nid] = clone(S.fx[id]); return true; })) {
      S.sel = nid; S.selText = null; drawAll(); toast?.(`Duplicated ${id} as ${nid}`);
    }
  }
  // ---------- per-clip edits (speed, volume, fit, look): kept beside the shot list, applied by ffmpeg in the export
  const FX_DEFAULT = { speed: 1, volume: 1, mute: false, fit: "fit", look: "none", brightness: 0, contrast: 1, saturation: 1 };
  const LOOKS = [["none", "Original"], ["warm", "Warm"], ["cool", "Cool"], ["vivid", "Vivid"], ["fade", "Faded"], ["mono", "Mono"], ["noir", "Noir"]];
  const LOOK_CSS = { none: "", warm: "sepia(.18) saturate(1.12)", cool: "hue-rotate(-12deg) saturate(.95) brightness(1.02)", vivid: "saturate(1.35) contrast(1.08)",
    fade: "contrast(.85) brightness(1.04) saturate(.8)", mono: "grayscale(1)", noir: "grayscale(1) contrast(1.35) brightness(.97)" };
  const fxOf = (id) => ({ ...FX_DEFAULT, ...(S.fx[id] || {}) });
  const cssFilter = (fx) => `${LOOK_CSS[fx.look] || ""} brightness(${1 + Number(fx.brightness)}) contrast(${fx.contrast}) saturate(${fx.saturation})`.trim();
  function setFx(id, patch, redraw = false) {
    return edit(() => {
      const c = { ...fxOf(id), ...patch };
      for (const k of Object.keys(c)) if (c[k] === FX_DEFAULT[k]) delete c[k];
      if (Object.keys(c).length) S.fx[id] = c; else delete S.fx[id];
      return true;
    }, redraw);
  }
  // ---------- text and titles
  const TEXT_STYLES = [["title", "Title"], ["subtitle", "Subtitle"], ["lower", "Lower third"], ["plain", "Plain"]];
  const TEXT_PRESETS = [
    { name: "Big title", text: "Big title", style: "title", pos: "mc", size: 12, color: "#ffffff" },
    { name: "Subtitle", text: "A short subtitle", style: "subtitle", pos: "bc", size: 6, color: "#ffffff" },
    { name: "Lower third", text: "Name · Role", style: "lower", pos: "bl", size: 5.5, color: "#ffffff" },
    { name: "Caption", text: "Small caption", style: "plain", pos: "tc", size: 5, color: "#ffe066" }];
  const POS = ["tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br"];
  const POS_NAME = { tl: "Top left", tc: "Top", tr: "Top right", ml: "Left", mc: "Centre", mr: "Right", bl: "Bottom left", bc: "Bottom", br: "Bottom right" };
  const COLOURS = ["#ffffff", "#ffe066", "#ff6b6b", "#4dabf7", "#69db7c", "#000000"];
  const textOf = (id) => S.overlays.find((o) => o.id === id);
  function addText(preset = TEXT_PRESETS[0]) {
    const total = model.total(S.sl); if (!total) return;
    let n = 1; while (S.overlays.some((o) => o.id === `t${n}`)) n += 1;
    const start = r3(Math.min(S.t, Math.max(0, total - 1))); const dur = r3(Math.max(0.5, Math.min(3, total - start)));
    const o = { id: `t${n}`, text: preset.text, start, dur, pos: preset.pos, size: preset.size, color: preset.color, style: preset.style };
    if (S.overlays.length >= 60) { say("Up to 60 text items per video.", "warn"); return; }
    if (edit(() => { S.overlays.push(o); return true; })) { selectText(o.id, true); setTimeout(() => { const t = q("#edTextBody"); t?.focus(); t?.select(); }, 30); }
  }
  function selectText(id, showSheet) {
    S.selText = id; S.sel = null;
    root.querySelectorAll("[data-shot]").forEach((el) => el.classList.remove("on"));
    root.querySelectorAll("[data-text]").forEach((el) => el.classList.toggle("on", el.dataset.text === id));
    const o = textOf(id); if (o && !(S.t >= o.start && S.t < o.start + o.dur)) { if (S.playing) stop(); seek(o.start + 0.01); }
    if (S.pane !== "insp") showPane("insp");
    drawInspector(); overlaysAt(S.t);
    if (showSheet && root.classList.contains("ed-narrow")) sheet("insp");
  }

  // ---------- left panel: media, make, voices, text
  function drawLeft() {
    root.querySelectorAll(".ed-tab,.ed-mtab").forEach((b) => b.dataset.tab && b.setAttribute("aria-selected", String(b.dataset.tab === S.panel)));
    const p = q("#edPanel"); if (!p) return;
    if (p.contains(document.activeElement) && document.activeElement.matches("textarea,input[type=text]")) return; // don't yank a box you're typing in
    p.replaceChildren(h("div", { class: "ed-panelhead" }, h("b", { text: { media: "Media", titles: "Text and titles", trans: "Transitions", looks: "Filters and adjust", make: "Make pictures and clips", voices: "Voices", text: "Script" }[S.panel] }),
      h("button", { type: "button", class: "icon-btn sm ed-sheetx", "aria-label": "Close", onclick: () => sheet("") }, ico("x"))));
    ({ media: panelMedia, titles: panelTitles, trans: panelTrans, looks: panelLooks, make: panelMake, voices: panelVoices, text: panelText })[S.panel](p);
    hydrateIcons(p);
  }
  function thumbOf(id) { const a = assetsOf(id).assets || {}; return a.still ? media(a.still) : ""; }
  function panelMedia(p) {
    const pick = h("input", { type: "file", id: "edPick", hidden: true, multiple: true, accept: "video/mp4,video/quicktime,video/webm,video/x-matroska,.mp4,.mov,.m4v,.webm,.mkv,image/png,image/jpeg,image/webp,audio/wav,audio/mpeg,audio/mp4,audio/flac,.wav,.mp3,.m4a,.flac",
      onchange: (e) => { importFiles([...e.target.files]); e.target.value = ""; } });
    const drop = h("div", { class: "ed-drop", id: "edDrop" },
      h("button", { type: "button", class: "btn primary ed-import", id: "edImport", onclick: () => pick.click() }, ico("upload"), "Import media"),
      h("small", { class: "muted", text: "Or drop videos, pictures or music here. Video up to 2 GB, pictures 40 MB, sound 500 MB." }), pick,
      h("div", { class: "ed-ups", id: "edUps", "aria-live": "polite" }));
    p.append(drop);
    const imp = S.view.imported || [];
    if (imp.length) {
      const files = imp.map((m) => m.file); S.binSel = S.binSel || new Set();
      for (const f of [...S.binSel]) if (!files.includes(f)) S.binSel.delete(f);
      p.append(h("div", { class: "ed-binhead" }, h("h4", { text: "Your media" }),
        h("button", { type: "button", class: "btn sm", id: "edAddSel", hidden: !S.binSel.size, onclick: () => addSelected([]) }, ico("plus"), h("span", { text: `Add ${S.binSel.size} to the timeline` }))),
      h("p", { class: "muted small ed-binhelp", text: "Drag onto a track (Alt or Shift: overwrite), or select and press Enter. Ctrl or Shift selects more than one." }),
      h("div", { class: "ed-mgrid", role: "listbox", "aria-multiselectable": "true", "aria-label": "Your media" }, ...imp.map((m) => {
        const th = h("div", { class: "ed-mthumb" }); th.style.aspectRatio = "16 / 9";
        if (m.thumb) th.append(h("img", { src: media(m.thumb), alt: "", loading: "lazy", draggable: "false" })); else th.append(ico(m.kind === "video" ? "play" : m.kind === "audio" ? "volume" : "image"));
        const on = S.binSel.has(m.file);
        return h("div", { class: `ed-mitem imp${on ? " on" : ""}`, role: "option", tabindex: "0", "aria-selected": String(on), title: `${m.name}: drag onto a track, or select and press Enter`, dataset: { file: m.file, kind: m.kind },
          onclick: (e) => { if (e.target.closest(".ed-addm") || S.dragging) return; binSelect(e, m.file, files); },
          onkeydown: (e) => { if (e.target.closest(".ed-addm")) return; if (e.key === "Enter") { e.preventDefault(); addSelected(S.binSel.has(m.file) ? files.filter((f) => S.binSel.has(f)) : [m.file]); } else if (e.key === " ") { e.preventDefault(); binSelect({ ctrlKey: true }, m.file, files); } },
          onpointerdown: (e) => { if (e.target.closest(".ed-addm")) return; const fs = S.binSel.has(m.file) && S.binSel.size > 1 ? files.filter((f) => S.binSel.has(f)) : [m.file];
            startDrag(e, { kind: "media", files: fs, count: fs.length, label: fs.length > 1 ? `${fs.length} items` : m.name, thumb: m.thumb ? media(m.thumb) : "" }); } },
          th, h("span", { class: "ed-mcap" }, h("b", { text: m.name }), h("small", { text: `${m.kind === "video" ? "Video" : m.kind === "audio" ? "Sound" : "Picture"}${m.seconds ? ` · ${Number(m.seconds).toFixed(1)} s` : ""}` })),
          h("button", { type: "button", class: "btn sm ed-addm", "aria-label": `Add ${m.name} to the timeline`, onclick: () => addSelected([m.file]) }, ico("plus"), "Add"));
      })));
    }
    const list = h("div", { class: "ed-mgrid", role: "list", "aria-label": "Shots" });
    for (const e of model.layout(S.sl)) {
      const a = assetsOf(e.id).assets || {};
      const th = h("div", { class: "ed-mthumb" }); th.style.aspectRatio = (S.sl.aspect || "16:9").replace(":", " / ");
      if (a.still) th.append(h("img", { src: media(a.still), alt: "", loading: "lazy" })); else th.append(ico("image"));
      const tag = e.shot.source === "footage" ? "Your media" : a.clip ? (a.clip_meta?.method === "kenburns" ? "Slow zoom" : "AI clip") : a.still ? "Picture" : "Empty";
      list.append(h("button", { type: "button", role: "listitem", class: `ed-mitem${S.sel === e.id ? " on" : ""}`, title: `${e.id} · ${tag} · ${e.dur.toFixed(1)} s`, dataset: { shot: e.id }, onclick: () => select(e.id, true) },
        th, h("span", { class: "ed-mcap" }, h("b", { text: e.id }), h("small", { text: `${tag} · ${e.dur.toFixed(1)} s` }))));
    }
    const mus = h("div", { class: "ed-music", role: "radiogroup", "aria-label": "Music" },
      ...["", ...(S.view.music || [])].map((m) => h("label", { class: "ed-radio", title: m ? m.split("/").pop() : "No music" },
        h("input", { type: "radio", name: "edMusic", value: m, checked: (S.settings.music || "") === m, onchange: () => { edit(() => { S.settings.music = m; }); } }),
        h("span", { class: "ed-ell", text: m ? m.split("/").pop() : "No music" }))));
    p.append(h("h4", { text: "Shots in this video" }), list,
      h("h4", { text: "Music" }), mus,
      h("button", { type: "button", class: "btn sm", id: "edImportMusic", onclick: () => { pick.accept = "audio/wav,audio/mpeg,audio/mp4,audio/flac,.wav,.mp3,.m4a,.flac"; pick.click(); setTimeout(() => { pick.accept = ""; }, 0); } }, ico("upload"), "Import music"));
    if (S.view.exports?.length) p.append(h("h4", { text: "Exports" }), h("ul", { class: "ed-exports" }, ...S.view.exports.map((f) => h("li", {}, h("a", { href: media(f, true), download: "", title: f.split("/").pop(), text: f.split("/").pop() })))));
  }
  // ---- importing your own files: chunked upload, checked on the server (type by content, size, ffprobe)
  const IMPORT_EXT = /\.(mp4|mov|m4v|webm|mkv|png|jpe?g|webp|wav|mp3|m4a|flac)$/i;
  async function importFiles(files, place = false) {
    const added = [];
    for (const file of files) {
      const big = /\.(png|jpe?g|webp)$/i.test(file.name) ? 40 : /\.(wav|mp3|m4a|flac)$/i.test(file.name) ? 500 : 2048;
      if (IMPORT_EXT.test(file.name) && file.size > big * 1024 * 1024) { say(`**${file.name}** is too big (the limit is ${big >= 1024 ? "2 GB" : big + " MB"}).`, "warn"); continue; }
      if (!IMPORT_EXT.test(file.name)) { say(`**${file.name}** is not a video, picture or sound this editor can use (.mp4 .mov .webm .png .jpg .webp .wav .mp3 .m4a .flac).`, "warn"); continue; }
      const row = h("div", { class: "ed-up" }, h("span", { class: "ed-ell", title: file.name, text: file.name }), h("progress", { max: "100", value: "0", "aria-label": `Importing ${file.name}` }));
      q("#edUps")?.append(row);
      try {
        const st = await call("/import/start", { project: S.proj, name: file.name, size: file.size });
        for (let off = 0; off < file.size; off += st.chunk) {
          const r = await fetchChunk(st.upload, off, file.slice(off, off + st.chunk));
          row.querySelector("progress").value = String(Math.round((100 * r.received) / r.size));
        }
        const done = await call("/import/finish", { upload: st.upload });
        S.view = { ...S.view, imported: done.project.imported, music: done.project.music };
        toast?.(`Imported ${done.name}`);
        if (place && typeof place === "object") added.push(done.file);
        else if (done.kind === "audio") { if (!S.settings.music) edit(() => { S.settings.music = done.file; }); }
        else if (place) placeMedia(done.file, done.seconds);
      } catch (e) { fail(e); } finally { row.remove(); }
    }
    if (added.length) { // dropped from the computer onto a track: land where it was dropped
      drawTimeline();
      const tg = dropTarget(place.x, place.y, { kind: "media", files: added }, place.over);
      if (tg?.ok) applyDrop(tg, { kind: "media", files: added });
      else { if (tg?.hint) say(tg.hint, "warn"); addSelected(added); }
    }
    drawLeft(); drawTimeline();
  }
  const fetchChunk = (upload, offset, blob) => api(`${API}/import/chunk?upload=${upload}&offset=${offset}`, blob, "PUT");
  /** Put an imported video or picture on the timeline as a new shot after the selected one. */
  function placeMedia(file, seconds) {
    const m = (S.view.imported || []).find((x) => x.file === file) || {}; const secs = Number(seconds || m.seconds || 0);
    let id = "";
    if (edit(() => {
      id = model.insertAfter(S.sl, S.sel || model.shots(S.sl).slice(-1)[0]?.shot.shot_id, lang0()); if (!id) return false;
      const f = model.find(S.sl, id); const sh = f.sc.shots[f.i];
      const name = file.split("/").pop();
      Object.assign(sh, { source: "footage", footage: { file, in_s: 0 }, duration_s: r3(Math.max(0.6, Math.min(30, secs || 4))), action: `Your media: ${name}`, image_prompt: `Your media: ${name}` });
      delete sh.vo; return true;
    })) { S.sel = id; S.selText = null; drawAll(); toast?.(`Added ${file.split("/").pop()} as ${id}`); }
  }
  function wireDrop() {
    const types = (e) => [...(e.dataTransfer?.types || [])];
    const kindsOf = (e) => { const k = [...(e.dataTransfer?.items || [])].filter((i) => i.kind === "file").map((i) => (i.type.startsWith("audio") ? "x.mp3" : i.type.startsWith("image") ? "x.png" : "x.mp4")); return k.length ? k : ["x.mp4"]; };
    for (const z of [q(".ed-stage"), q("#edLeft"), q(".ed-tl")].filter(Boolean)) {
      const left = z.id === "edLeft";
      z.addEventListener("dragover", (e) => {
        if (!types(e).includes("Files")) return;
        e.preventDefault(); e.dataTransfer.dropEffect = "copy"; z.classList.add("ed-dropping");
        if (!left) showDrop(dropTarget(e.clientX, e.clientY, { kind: "media", files: kindsOf(e) }, e.altKey || e.shiftKey));
      });
      z.addEventListener("dragleave", (e) => { if (!z.contains(e.relatedTarget)) { z.classList.remove("ed-dropping"); showDrop(null); } });
      z.addEventListener("drop", (e) => {
        z.classList.remove("ed-dropping"); showDrop(null);
        if (!e.dataTransfer?.files?.length) return;
        e.preventDefault();
        importFiles([...e.dataTransfer.files], left ? false : { x: e.clientX, y: e.clientY, over: e.altKey || e.shiftKey });
      });
    }
    if (!window.__edNoNav) { // a file dropped beside the drop areas must never make the window open it
      window.__edNoNav = true;
      window.addEventListener("dragover", (e) => { if (types(e).includes("Files")) e.preventDefault(); });
      window.addEventListener("drop", (e) => { if (types(e).includes("Files")) e.preventDefault(); });
    }
  }

  // ---------- drag and drop (pointer events: works in WebView2, WKWebView, browsers, touch and pen)
  // From Your media to a track (insert at the snapped point; Alt or Shift overwrites the clip under the pointer),
  // titles to the Text track, transitions onto a cut, files from the computer onto Your media or a track.
  const isAudioFile = (f) => /\.(wav|mp3|m4a|flac)$/i.test(f);
  const kindOfFile = (f) => (S.view.imported || []).find((x) => x.file === f)?.kind || (isAudioFile(f) ? "audio" : /\.(png|jpe?g|webp)$/i.test(f) ? "image" : "video");
  const TRACK_HINT = {
    sound: "Sound goes on the Music track.", visual: "Pictures and videos go on the Video track.",
    text: "The Text track takes titles: drag a style from Text and titles.", script: "Voice and captions come from the script. Drop pictures and videos on the Video track and sound on the Music track.",
    title: "Text goes on the Text track.", tx: "Drop a transition on the cut between two clips.",
  };
  /** Where a drag would land. payload.kind: media (files) | title (preset) | tx (transition type). */
  function dropTarget(x, y, payload, overwrite) {
    const el = document.elementFromPoint(x, y);
    const trEl = q("#edTracks"); const z = S.zoom;
    const stage = el?.closest?.(".ed-stage"); const track = el?.closest?.(".ed-track");
    if (!stage && !track) return null;
    const kinds = payload.kind === "media" ? payload.files.map(kindOfFile) : [];
    const sound = kinds.length && kinds.every((k) => k === "audio"); const visual = kinds.length && kinds.every((k) => k !== "audio");
    const L = model.layout(S.sl); const total = model.total(S.sl);
    const raw = trEl ? Math.max(0, (x - trEl.getBoundingClientRect().left) / z) : S.t;
    const name = stage ? "video" : ["video", "text", "voice", "music", "captions"].find((k) => track.classList.contains(k));
    const bad = (hint) => ({ ok: false, track: name, el: stage || track, hint });
    if (payload.kind === "title") {
      if (name !== "text") return bad(TRACK_HINT.title);
      const t = r3(Math.min(Math.max(0, total - 0.5), model.snap(raw, S.snap, L.flatMap((e) => [e.start, e.start + e.dur]).concat([S.t]), 0.25, 12 / z)));
      return { ok: true, track: "text", el: track, mode: "title", t, label: "Add text at " + model.tc(t) };
    }
    if (payload.kind === "tx") {
      if (name !== "video" || stage) return bad(TRACK_HINT.tx);
      let best = null;
      for (let i = 0; i < L.length - 1; i++) { const p = L[i].start + L[i].dur; if (!best || Math.abs(p - raw) < Math.abs(best.t - raw)) best = { t: p, clip: L[i].id, next: L[i + 1].id }; }
      if (!best || Math.abs(best.t - raw) * z > 60) return bad(TRACK_HINT.tx);
      return { ok: true, track: "video", el: track, mode: "tx", t: best.t, clip: best.clip, label: (TX_NAMES[payload.type] || payload.type) + " between " + best.clip + " and " + best.next };
    }
    if (name === "music") return sound ? { ok: true, track: "music", el: track, mode: "music", t: 0, label: S.settings.music ? "Replace the music" : "Add as music" } : bad(TRACK_HINT.visual);
    if (name === "text") return bad(TRACK_HINT.text);
    if (name === "voice" || name === "captions") return bad(TRACK_HINT.script);
    if (!visual) return bad(sound ? TRACK_HINT.sound : TRACK_HINT.visual);
    if (stage) return { ok: true, track: "video", el: stage, ...insertPoint(S.t, L, total, z, false) };
    return { ok: true, track: "video", el: track, ...insertPoint(raw, L, total, z, overwrite) };
  }
  /** Insert point on the video track: snapped to clip edges, the playhead and the grid. Inside a clip it splits that clip. */
  function insertPoint(raw, L, total, z, overwrite) {
    if (!L.length) return { mode: "insert", t: 0, label: "Add as the first clip" };
    if (overwrite) {
      const e = L.find((x) => raw >= x.start && raw < x.start + x.dur) || L[L.length - 1];
      return { mode: "overwrite", clip: e.id, t: e.start, end: e.start + e.dur, label: "Overwrite " + e.id };
    }
    const edges = [...new Set(L.flatMap((e) => [r3(e.start), r3(e.start + e.dur)]))];
    let t = Math.min(total, model.snap(raw, S.snap, edges.concat([S.t]), 0.25, 12 / z));
    const near = edges.reduce((a, p) => (Math.abs(p - t) < Math.abs(a - t) ? p : a), edges[0]);
    if (Math.abs(near - t) > 0.05) {
      const e = L.find((x) => t > x.start && t < x.start + x.dur); const off = e ? t - e.start : 0;
      if (e && mediaOf(e.id) && off > 0.5 && e.dur - off > 0.5) return { mode: "split", clip: e.id, off: r3(off), t, label: "Insert at " + model.tc(t) + " (splits " + e.id + ")" };
      t = near;
    } else t = near;
    return { mode: "insert", t, label: "Insert at " + model.tc(t) };
  }
  function fillShot(id, file, secs, keepLength) {
    const f = model.find(S.sl, id); if (!f) return;
    const sh = f.sc.shots[f.i]; const name = file.split("/").pop();
    const m = (S.view.imported || []).find((x) => x.file === file) || {}; const s = Number(secs || m.seconds || 0);
    Object.assign(sh, { source: "footage", footage: { file, in_s: 0 }, action: "Your media: " + name, image_prompt: "Your media: " + name });
    if (!keepLength) sh.duration_s = r3(Math.max(0.6, Math.min(30, s || 4)));
    delete S.trims[id];
    if (!keepLength) delete sh.vo;
  }
  /** Apply a drop as one undoable edit. Returns the ids it added or changed. */
  function applyDrop(tg, payload) {
    let ids = [];
    const ok = edit(() => {
      if (tg.mode === "title") { addTextAt(payload.preset, tg.t); return true; }
      if (tg.mode === "tx") { const f = model.find(S.sl, tg.clip); if (!f) return false; const sh = f.sc.shots[f.i]; sh.transition_out = { type: payload.type, duration_s: payload.type === "cut" ? 0 : Number(sh.transition_out?.duration_s) || 0.5 }; model.fixTx?.(S.sl); ids = [tg.clip]; return true; }
      const files = payload.files.filter((f) => (tg.mode === "music" ? kindOfFile(f) === "audio" : kindOfFile(f) !== "audio"));
      if (!files.length) return false;
      if (tg.mode === "music") { S.settings.music = files[0]; return true; }
      let after = null, before = null; const L = model.layout(S.sl);
      if (tg.mode === "overwrite") { fillShot(tg.clip, files[0], 0, true); ids.push(tg.clip); after = tg.clip; files.shift(); }
      else if (tg.mode === "split") {
        const e = L.find((x) => x.id === tg.clip); const m = mediaOf(e.id); const img = isImage(m.file);
        const nid = model.split(S.sl, e.id, tg.off, m.file, img ? 0 : m.in0, img ? 0 : fxOf(e.id).speed); if (!nid) return false;
        if (S.fx[e.id]) S.fx[nid] = clone(S.fx[e.id]); after = e.id;
      } else { const b = L.find((x) => Math.abs(x.start - tg.t) < 0.05); if (b) before = b.id; else after = L[L.length - 1]?.id || null; }
      for (const file of files) {
        const id = model.insertAfter(S.sl, before && !ids.length ? before : after, lang0()); if (!id) return ids.length > 0;
        if (before && !ids.length) model.drop(S.sl, id, before, false);
        fillShot(id, file); ids.push(id); after = id; before = null;
      }
      model.endCut(S.sl);
      return ids.length > 0;
    }, false);
    if (!ok) return [];
    if (tg.mode === "music") toast?.("Music: " + payload.files.find(isAudioFile).split("/").pop());
    else if (tg.mode === "tx") toast?.("Transition added after " + tg.clip);
    else if (tg.mode !== "title") { S.sel = ids[ids.length - 1] || S.sel; S.selText = null; toast?.(tg.mode === "overwrite" ? "Overwrote " + tg.clip : "Added " + ids.length + " clip" + (ids.length === 1 ? "" : "s") + " at " + model.tc(tg.t)); }
    S.binSel?.clear?.();
    drawAll();
    return ids;
  }
  function addTextAt(preset, t) {
    const total = model.total(S.sl); if (!total || S.overlays.length >= 60) return;
    let n = 1; while (S.overlays.some((o) => o.id === "t" + n)) n += 1;
    const start = r3(Math.min(t, Math.max(0, total - 0.5))); const dur = r3(Math.max(0.5, Math.min(3, total - start)));
    S.overlays.push({ id: "t" + n, text: preset.text, start, dur, pos: preset.pos, size: preset.size, color: preset.color, style: preset.style });
    S.selText = "t" + n; S.sel = null;
  }
  // the drop marker on the tracks and the highlighted drop area
  function showDrop(tg, ghost) {
    const tr = q("#edTracks"); let mk = q("#edDropMark");
    root.querySelectorAll(".ed-droptarget,.ed-dropbad").forEach((x) => x.classList.remove("ed-droptarget", "ed-dropbad"));
    if (ghost) { ghost.classList.toggle("bad", !!tg && !tg.ok); const hint = ghost.querySelector(".ed-ghint"); if (hint) hint.textContent = !tg ? "" : tg.ok ? tg.label : tg.hint; }
    if (!tg) { mk?.remove(); return; }
    tg.el?.classList.add(tg.ok ? "ed-droptarget" : "ed-dropbad");
    if (!tg.ok || !tr || tg.el?.classList.contains("ed-stage") || tg.mode === "music") { mk?.remove(); return; }
    if (!mk) { mk = h("div", { class: "ed-dropmark", id: "edDropMark", "aria-hidden": "true" }, h("span", { class: "ed-dropmlab" })); tr.append(mk); }
    const z = S.zoom; mk.classList.toggle("ow", tg.mode === "overwrite");
    mk.style.left = (tg.t * z) + "px"; mk.style.width = tg.mode === "overwrite" ? Math.max(4, (tg.end - tg.t) * z) + "px" : "";
    mk.style.top = tg.el.offsetTop + "px"; mk.style.height = tg.el.offsetHeight + "px";
    mk.querySelector(".ed-dropmlab").textContent = tg.label;
  }
  function autoScroll(x) {
    const sc = q("#edScroll"); if (!sc) return; const r = sc.getBoundingClientRect();
    if (x > r.left && x < r.left + 40) sc.scrollLeft -= 14; else if (x < r.right && x > r.right - 40) sc.scrollLeft += 14;
  }
  /** Start a pointer drag (after a 5 px move; touch waits for a short hold so lists still scroll). */
  function startDrag(ev, payload) {
    if (ev.button !== 0) return;
    const x0 = ev.clientX, y0 = ev.clientY, touchy = ev.pointerType === "touch";
    let on = false, ghost = null, last = null, armed = !touchy, held = 0;
    if (touchy) held = setTimeout(() => { armed = true; }, 280);
    const begin = () => {
      on = true; S.dragging = true;
      ghost = h("div", { class: "ed-ghost", "aria-hidden": "true" },
        payload.thumb ? h("img", { src: payload.thumb, alt: "" }) : null,
        h("b", { class: "ed-ell", text: payload.label }), payload.count > 1 ? h("span", { class: "ed-gcount", text: String(payload.count) }) : null,
        h("small", { class: "ed-ghint" }));
      document.body.append(ghost); root.classList.add("ed-dragging");
      if (root.classList.contains("ed-narrow")) sheet("");
      if (S.playing) stop();
    };
    const mv = (m) => {
      if (!on) { if (Math.hypot(m.clientX - x0, m.clientY - y0) < 5) return; if (!armed) { cleanup(); return; } begin(); }
      m.preventDefault();
      const gw = ghost.offsetWidth || 200, gh = ghost.offsetHeight || 60; // keep the ghost and its hint on screen
      const gx = m.clientX + 14 + gw > innerWidth ? m.clientX - gw - 10 : m.clientX + 14;
      const gy = m.clientY + 14 + gh > innerHeight ? m.clientY - gh - 10 : m.clientY + 14;
      ghost.style.transform = "translate(" + gx + "px," + gy + "px)";
      autoScroll(m.clientX);
      last = dropTarget(m.clientX, m.clientY, payload, m.altKey || m.shiftKey);
      showDrop(last, ghost);
    };
    const up = () => { const was = on, tg = last; cleanup(); if (!was) return; if (tg?.ok) applyDrop(tg, payload); else if (tg?.hint) say(tg.hint, "warn"); };
    const cancel = () => { last = null; cleanup(); };
    const key = (k) => { if (k.key === "Escape" && on) { k.preventDefault(); k.stopPropagation(); cancel(); } };
    function cleanup() {
      clearTimeout(held);
      window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", cancel);
      document.removeEventListener("keydown", key, true);
      ghost?.remove(); showDrop(null); root.classList.remove("ed-dragging");
      if (on) setTimeout(() => { S.dragging = false; }, 0);
      on = false;
    }
    window.addEventListener("pointermove", mv, { passive: false }); window.addEventListener("pointerup", up); window.addEventListener("pointercancel", cancel);
    document.addEventListener("keydown", key, true);
  }
  // Your media: click selects (Ctrl/Cmd adds, Shift picks a range), Enter or Add puts the selection on the timeline
  function binSelect(ev, file, list) {
    S.binSel = S.binSel || new Set();
    if (ev.shiftKey && S.binLast) { const a = list.indexOf(S.binLast), b = list.indexOf(file); for (const f of list.slice(Math.min(a, b), Math.max(a, b) + 1)) S.binSel.add(f); }
    else if (ev.ctrlKey || ev.metaKey) { if (S.binSel.has(file)) S.binSel.delete(file); else S.binSel.add(file); }
    else { S.binSel.clear(); S.binSel.add(file); }
    S.binLast = file;
    root.querySelectorAll(".ed-mitem.imp").forEach((x) => { const on = S.binSel.has(x.dataset.file); x.classList.toggle("on", on); x.setAttribute("aria-selected", String(on)); });
    const n = S.binSel.size; const b = q("#edAddSel"); if (b) { b.hidden = !n; b.lastChild.textContent = "Add " + n + " to the timeline"; }
  }
  function addSelected(files) {
    files = files.length ? files : [...(S.binSel || [])];
    if (!files.length) { say("Select something in Your media first.", "warn"); return; }
    const L = model.layout(S.sl); const sel = L.find((e) => e.id === S.sel) || L[L.length - 1];
    const vis = files.filter((f) => !isAudioFile(f)), snd = files.filter(isAudioFile);
    if (vis.length) applyDrop(sel ? { ok: true, mode: "insert", t: sel.start + sel.dur } : { ok: true, mode: "insert", t: 0 }, { kind: "media", files: vis });
    if (snd.length) applyDrop({ ok: true, mode: "music", t: 0 }, { kind: "media", files: snd });
  }
  function panelTitles(p) {
    p.append(h("p", { class: "muted small", text: "Pick a style to add it at the playhead, then type your words in the panel on the right." }),
      h("div", { class: "ed-presets" }, ...TEXT_PRESETS.map((t) => {
        const b = h("button", { type: "button", class: `ed-preset tx-${t.style}`, dataset: { preset: t.style }, title: `Add ${t.name.toLowerCase()} at the playhead, or drag it onto the Text track`, onclick: () => { if (!S.dragging) addText(t); },
          onpointerdown: (e) => startDrag(e, { kind: "title", preset: t, label: t.name }) }, h("span", { class: "ed-ell", text: t.name }));
        b.style.color = t.color; return b;
      })));
    if (S.overlays.length) {
      p.append(h("h4", { text: "Text in this video" }), h("ul", { class: "ed-tlist" }, ...[...S.overlays].sort((a, b) => a.start - b.start).map((o) =>
        h("li", {}, h("button", { type: "button", class: `ed-titem${S.selText === o.id ? " on" : ""}`, dataset: { text: o.id }, title: o.text, onclick: () => selectText(o.id, true) },
          h("span", { class: "ed-ell", text: o.text }), h("small", { text: `${model.tc(o.start)} · ${o.dur.toFixed(1)} s` }))))));
    }
  }
  const TX_NAMES = { cut: "None (cut)", dissolve: "Dissolve", fade_black: "Fade to black", fade_white: "Fade to white", wipe_left: "Wipe left", wipe_right: "Wipe right", slide_left: "Slide left", slide_right: "Slide right" };
  function setTransition(id, type, secs) {
    const f = model.find(S.sl, id); if (!f) return;
    const all = model.shots(S.sl); if (all[all.length - 1]?.shot.shot_id === id) { say("The last clip ends the video, so it has no transition after it.", "warn"); return; }
    edit(() => { const sh = f.sc.shots[f.i]; sh.transition_out = type === "cut" ? { type: "cut", duration_s: 0 } : { type, duration_s: r3(secs || sh.transition_out?.duration_s || Number(S.settings?.crossfade_s) || 0.5) }; model.fixTx(S.sl); return true; });
  }
  function panelTrans(p) {
    const id = S.sel; const all = model.shots(S.sl); const last = all[all.length - 1]?.shot.shot_id === id;
    p.append(h("p", { class: "muted small", text: id ? (last ? "The last clip ends the video. Pick another clip to set the join after it." : `Join after ${id}. Click a transition to use it; the export renders it with ffmpeg xfade.`) : "Select a clip, then pick how it flows into the next one." }));
    const cur = id ? model.find(S.sl, id)?.sc.shots[model.find(S.sl, id).i].transition_out?.type || "cut" : null;
    p.append(h("div", { class: "ed-txgrid", role: "radiogroup", "aria-label": "Transition after the selected clip" }, ...TRANSITIONS.map((t) =>
      h("button", { type: "button", role: "radio", class: `ed-txb tx-${t}`, "aria-checked": String(cur === t), "aria-disabled": String(!id || last), title: `${TX_NAMES[t]}: click to use it after the selected clip, or drag it onto a cut`, dataset: { tx: t },
        onclick: () => { if (S.dragging) return; if (!id || last) { say("Select a clip that has another clip after it, or drag the transition onto a cut.", "warn"); return; } setTransition(id, t); },
        onpointerdown: (e) => startDrag(e, { kind: "tx", type: t, label: TX_NAMES[t] }) },
        h("span", { class: "ed-txicon", "aria-hidden": "true" }), h("span", { class: "ed-ell", text: TX_NAMES[t] })))),
      h("button", { type: "button", class: "btn ghost sm", onclick: () => openDrawer("transitions") }, ico("settings"), "All joins at once…"));
  }
  function panelLooks(p) {
    const id = S.sel;
    if (!id) { p.append(h("p", { class: "muted small", text: "Select a clip to give it a look. Fine-tune brightness, contrast and colour in the clip panel." })); return; }
    const fx = fxOf(id); const a = assetsOf(id).assets || {};
    p.append(h("p", { class: "muted small", text: `Look for ${id}. The export applies it with ffmpeg.` }),
      h("div", { class: "ed-looks", role: "radiogroup", "aria-label": `Look for ${id}` }, ...LOOKS.map(([k, t]) => {
        const th = h("span", { class: "ed-lookth" }); if (a.still) { const im = h("img", { src: media(a.still), alt: "" }); im.style.filter = LOOK_CSS[k] || "none"; th.append(im); }
        return h("button", { type: "button", role: "radio", class: "ed-look", "aria-checked": String(fx.look === k), dataset: { look: k }, title: t, onclick: () => { setFx(id, { look: k }, true); } }, th, h("span", { class: "ed-ell", text: t }));
      })));
  }
  function panelMake(p) {
    const st = S.status || {}; const t = st.tier || {};
    const stage = h("select", { class: "input", id: "sbStage", "aria-label": "What to make" },
      h("option", { value: "all", text: "Pictures, then clips" }), h("option", { value: "stills", text: "Pictures only" }), h("option", { value: "clips", text: "Clips only (from the pictures)" }));
    const method = h("select", { class: "input", id: "sbMethod", "aria-label": "How shots move" },
      h("option", { value: "default", text: "As in Settings" }), h("option", { value: "auto", text: "Best for this computer" }), h("option", { value: "i2v", text: "AI motion (graphics card)" }), h("option", { value: "kenburns", text: "Slow zoom (any computer)" }));
    const which = h("select", { class: "input", id: "sbWhich", "aria-label": "Which shots" },
      h("option", { value: "all", text: "Every shot" }), h("option", { value: "sel", text: S.sel ? `Only ${S.sel}` : "Only the selected shot", disabled: !S.sel }));
    const draft = h("input", { type: "checkbox", id: "sbDraft", checked: true });
    p.append(h("div", { class: "ed-form" },
      h("label", { class: "ed-col" }, "Make", stage), h("label", { class: "ed-col" }, "For", which), h("label", { class: "ed-col" }, "Movement", method),
      h("label", { class: "ed-check" }, draft, " Quick draft (smaller, about 3× faster)"),
      h("button", { type: "button", class: "btn primary", id: "sbMake", disabled: st.job?.state === "running", onclick: makeVisuals }, ico("sparkle"), "Make")),
      h("div", { class: "ed-chips", id: "sbChips" }), h("div", { class: "ed-models", id: "sbModels" }), h("div", { class: "ed-aiwho muted", id: "sbAIWho" }));
    drawMake(); fillAI();
    if (S.media && S.mediaFor === S.proj) fillModels(); else loadMedia();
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
    const list = S.langs && S.langs.length ? S.langs : null;
    const tag = (l) => (l.status === "local" ? "" : l.fallback ? " (Bangla fallback)" : " (no local voice)");
    const want = (loc?.code || cur || "");
    const sel = h("select", { class: "input", "aria-label": label },
      ...(list ? list.map((l) => h("option", { value: l.code, text: `${l.script === "latin" ? "" : l.native.split(" / ")[0] + " · "}${l.name}${tag(l)}`, selected: l.code.toLowerCase() === String(want).toLowerCase() }))
        : Object.entries(S.voices?.locales || {}).map(([code, e]) => h("option", { value: code, text: `${e.name}${e.status === "local" ? "" : " (no local voice)"}`, selected: loc?.code === code }))));
    if (cur && ![...sel.options].some((o) => o.selected)) sel.prepend(h("option", { value: cur, text: cur, selected: true }));
    return sel;
  }
  /** What to tell the person about a language's voice (catalogue-backed; the Sylheti fallback is spelled out). */
  function langHint(code, L) {
    const info = (S.langs || []).find((l) => l.code.toLowerCase() === String(code || "").toLowerCase());
    if (info && (info.fallback || info.status === "none")) return coverageText(info);
    return L ? (L.accents || (L.status === "local" ? "" : "No licensed local voice for this accent: Director gives copy-ready lines and free options instead of faking it.")) : "";
  }
  function voicePick(sel, lang, cur, label, empty = "Default voice for this accent") {
    const L = model.voicesFor(S.voices, lang); sel.replaceChildren(h("option", { value: "", text: empty }));
    for (const v of L?.voices || []) sel.append(h("option", { value: v, text: v, selected: cur === v }));
    if (cur && ![...sel.options].some((o) => o.value === cur)) sel.append(h("option", { value: cur, text: cur, selected: true }));
    sel.disabled = !(L?.voices || []).length; sel.setAttribute("aria-label", label);
    return L;
  }
  async function detectLineLangs() {
    const rows = [];
    for (const { shot } of model.shots(S.sl)) for (const ln of linesOf(shot)) rows.push({ shot, key: ln.key });
    if (!rows.length) { toast?.("No lines to read"); return; }
    try {
      const used = [...new Set(rows.map((r) => model.line(r.shot, r.key)?.lang).filter(Boolean))];
      const r = await call("/tag-lines", { text: rows.map((x) => String(model.line(x.shot, x.key)?.text || "").replace(/\s+/g, " ")).join("\n"), selected: used, default: lang0() });
      let n = 0;
      edit(() => { rows.forEach((x, i) => { const t = r.lines[i]; const o = model.line(x.shot, x.key); if (!t || !o || t.confidence === "low" || o.lang === t.lang) return; o.lang = t.lang; delete o.voice; n += 1; }); return n > 0; });
      toast?.(n ? `${n} line${n === 1 ? "" : "s"} tagged with the language they are written in` : "Every line already has the right language");
    } catch (e) { fail(e); }
  }
  function panelVoices(p) {
    const first = linesOf(model.shots(S.sl)[0]?.shot || {})[0] || {};
    const lang = langPick(first.lang || lang0(), "Language and accent for every line");
    const voice = h("select", { class: "input", id: "edAllVoice" });
    const hint = h("small", { class: "muted" });
    const fill = () => { const L = voicePick(voice, lang.value, first.voice, "Voice for every line"); hint.textContent = langHint(lang.value, L); };
    lang.id = "edAllLang"; lang.addEventListener("change", fill); fill();
    // One recommendation card per distinct line language (same cards as the language picker).
    // A line language the server did not list, or one without recommendation data, is skipped.
    const seen = new Set(); const recCards = [];
    for (const { shot } of model.shots(S.sl)) for (const ln of linesOf(shot)) {
      const code = String(ln.lang || lang0() || "").toLowerCase();
      if (!code || seen.has(code)) continue;
      seen.add(code);
      const row = (S.langs || []).find((l) => l.code.toLowerCase() === code);
      const card = row && recommendationCard(row);
      if (card) recCards.push(card);
    }
    p.append(h("p", { class: "muted small", text: "One voice for the whole video, or pick a voice per line in the panel on the right." }),
      h("div", { class: "ed-form" }, h("label", { class: "ed-col" }, "Language and accent", lang), h("label", { class: "ed-col" }, "Voice", voice), hint,
        h("button", { type: "button", class: "btn primary", id: "edAllApply", onclick: () => {
          let n = 0;
          edit(() => { for (const { shot } of model.shots(S.sl)) for (const ln of linesOf(shot)) { const o = model.line(shot, ln.key); o.lang = lang.value; if (voice.value) o.voice = voice.value; else delete o.voice; n += 1; } return n > 0; });
          toast?.(n ? `${n} line${n === 1 ? "" : "s"} now use this voice` : "No lines to change");
        } }, ico("check"), "Use for every line")),
      h("div", { class: "ed-form" }, h("button", { type: "button", class: "btn", id: "edDetectLangs", onclick: detectLineLangs }, ico("search"), "Detect the language of every line"),
        h("small", { class: "muted", text: "Reads each line's writing and words (on this computer, no internet) and tags it, so a Bangla line and an English line each get their own voice and caption font. You can change any line." })),
      h("h4", { text: "Lines" }),
      h("ul", { class: "ed-vlist" }, ...model.shots(S.sl).flatMap(({ shot }) => linesOf(shot).map((ln) => {
        const st = assetsOf(shot.shot_id).voice_state;
        return h("li", {}, h("button", { type: "button", class: "ed-link", onclick: () => select(shot.shot_id, true) }, h("b", { text: shot.shot_id })),
          h("span", { text: ` ${model.voicesFor(S.voices, ln.lang)?.name || ln.lang}${ln.voice ? ` · ${ln.voice}` : ""}` }),
          st && st !== "none" ? h("span", { class: `pill ${st}`, text: { missing: "not recorded", changed: "changed", ready: "recorded" }[st] || st }) : null);
      }))),
      ...(recCards.length ? [h("h4", { text: "Why each line got its voice" }), h("div", { class: "rec-cards" }, recCards)] : []),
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
  // ---- waveforms: peaks from the server (ffmpeg decode), drawn as SVG bars inside the voice and music blocks
  const WAVES = new Map();
  function wave(file) {
    if (!file) return null;
    if (WAVES.has(file)) return WAVES.get(file);
    WAVES.set(file, null);
    call(`/waveform?project=${encodeURIComponent(S.proj)}&file=${encodeURIComponent(file)}&n=600`).then((w) => { WAVES.set(file, w); drawTimeline(); }).catch(() => { WAVES.set(file, { peaks: [], seconds: 0 }); });
    return null;
  }
  const SVGNS = "http://www.w3.org/2000/svg";
  /** Bars for seconds [from, to) of a sound, stretched over the block. */
  function waveSvg(w, from, to) {
    if (!w?.peaks?.length || !w.seconds) return null;
    const n = w.peaks.length; const a = Math.max(0, Math.floor((from / w.seconds) * n)); const b = Math.min(n, Math.ceil((to / w.seconds) * n));
    if (b - a < 2) return null;
    const svg = document.createElementNS(SVGNS, "svg"); svg.setAttribute("class", "ed-wave"); svg.setAttribute("viewBox", `0 0 ${b - a} 100`); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("aria-hidden", "true");
    let d = ""; for (let i = a; i < b; i++) { const v = Math.max(2, w.peaks[i] * 46); d += `M${i - a + 0.5} ${50 - v}V${50 + v}`; }
    const path = document.createElementNS(SVGNS, "path"); path.setAttribute("d", d); svg.append(path); return svg;
  }
  function fit(quiet) {
    const sc = q("#edScroll"); const w = (sc?.clientWidth || 900) - 40;
    // On a phone, the first view keeps clips wide enough to read and grab (scroll for the rest); Fit shows it all.
    const floor = quiet && root.classList.contains("ed-narrow") ? 28 : 8;
    S.zoom = Math.max(floor, Math.min(400, w / Math.max(4, model.total(S.sl) || 4)));
    if (!quiet) { S.zoomSet = true; drawTimeline(); }
  }
  function keepHead() { const sc = q("#edScroll"); if (!sc) return; const x = S.t * S.zoom; if (x < sc.scrollLeft || x > sc.scrollLeft + sc.clientWidth - 30) sc.scrollLeft = Math.max(0, x - sc.clientWidth / 3); }
  function drawTimeline() {
    const tr = q("#edTracks"), sc = q("#edScroll"); if (!tr || !S.sl) return;
    const L = model.layout(S.sl), total = model.total(S.sl), z = S.zoom;
    const W = Math.max(total * z + 160, (sc.clientWidth || 600));
    tr.style.width = `${W}px`;
    const zr = q("#edZoom"); if (zr && document.activeElement !== zr) zr.value = String(Math.round(100 * Math.log(S.zoom / 8) / Math.log(50)));
    const tot = q("#edTotal"); if (tot) tot.textContent = `${L.length} clips · ${model.tc(total)}`;
    // ruler: labelled major ticks plus minor ticks (a fifth of a step) so positions read precisely
    const step = [0.5, 1, 2, 5, 10, 15, 30, 60].find((s) => s * z >= 70) || 60;
    const ruler = h("div", { class: "ed-ruler", id: "edRuler" });
    ruler.style.backgroundSize = `${(step * z) / 5}px 5px, ${(step * z) / 5}px 100%`;
    for (let t = 0; t <= W / z + 1e-6; t += step) {
      const lab = step < 1 ? `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, "0")}` : `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
      const tk = h("span", { class: "ed-tick", text: lab }); tk.style.left = `${t * z}px`; ruler.append(tk);
    }
    // video
    const vt = h("div", { class: "ed-track video", role: "list", "aria-label": "Video track" });
    let prevScene = "";
    for (const e of L) {
      const a = assetsOf(e.id).assets || {}; const fx = fxOf(e.id);
      const tx = e.shot.transition_out?.type || "cut";
      const px = e.dur * z;
      const badges = [fx.speed !== 1 ? `${fx.speed}×` : "", fx.mute ? "muted" : "", fx.look !== "none" ? fx.look[0].toUpperCase() + fx.look.slice(1) : ""].filter(Boolean).join(" · ");
      const ms = a.clip_meta?.motion_score; const low = !!a.clip_meta?.low_motion;
      const mot = typeof ms === "number" ? h("span", { class: `ed-mot${low ? " low" : ""}`, title: low ? `Low motion (score ${ms}): the subject hardly moves. Make the clip again with a stronger action.` : `Motion score ${ms}: the subject moves`, "aria-label": `Motion score ${ms}${low ? ", low motion" : ""}`, text: low ? `Low motion ${ms}` : `Motion ${ms}` }) : null;
      const c = h("div", { class: `ed-clip${S.sel === e.id ? " on" : ""}${a.still ? "" : " empty"}${px < 64 ? " tiny" : ""}${px < 120 ? " short" : ""}${px < 30 ? " micro" : ""}`, role: "listitem", tabindex: "0", dataset: { shot: e.id },
        title: `${e.id} · ${e.dur.toFixed(2)} s${badges ? ` · ${badges}` : ""}${tx !== "cut" ? ` · ${TX_NAMES[tx]} into the next clip` : ""}`,
        "aria-label": `Shot ${e.id}, ${e.dur.toFixed(1)} seconds. Alt+arrows move it, comma and full stop shorten or lengthen it.` },
        h("span", { class: "ed-h l", title: canIn(e) ? "Drag to trim the start" : "Drag to change the length" }),
        h("span", { class: "ed-clab" }, h("b", { text: e.id }), h("small", { class: "ed-cdur", text: `${e.dur.toFixed(1)}s` })),
        badges ? h("span", { class: "ed-cfx", text: badges }) : null, mot,
        S.locks.includes(e.id) ? h("span", { class: "ed-lockb", title: "Length locked: Fit to voices leaves it", "aria-label": "Length locked", text: "🔒" }) : null,
        h("span", { class: "ed-h r", title: "Drag to change the length" }));
      if (e.scene !== prevScene) { c.classList.add("scene"); c.dataset.scene = e.scene; prevScene = e.scene; }
      c.style.left = `${e.start * z}px`; c.style.width = `${Math.max(10, px - 2)}px`;
      if (a.still) c.style.backgroundImage = `url("${media(a.still)}")`;
      clipEvents(c, e, L);
      vt.append(c);
      if (tx !== "cut") {
        const j = h("button", { type: "button", class: "ed-join", title: `${TX_NAMES[tx]} (${e.shot.transition_out.duration_s} s): click to change`, "aria-label": `Transition after ${e.id}: ${TX_NAMES[tx]}`,
          onclick: (ev) => { ev.stopPropagation(); select(e.id); S.panel = "trans"; drawLeft(); sheet("left"); } });
        j.style.left = `${(e.start + e.dur) * z}px`; vt.append(j);
      }
    }
    // text and titles: rows so nothing overlaps
    const lanes = model.lanes(S.overlays);
    const tt = h("div", { class: "ed-track text", role: "list", "aria-label": "Text track" });
    q("#edTlBody")?.style.setProperty("--ed-textrows", String(lanes.rows));
    for (const { o, lane } of lanes.items) {
      const b = h("div", { class: `ed-blk text${S.selText === o.id ? " on" : ""}`, role: "listitem", tabindex: "0", dataset: { text: o.id }, title: `${o.text} · ${model.tc(o.start)} for ${o.dur.toFixed(1)} s`,
        "aria-label": `Text: ${o.text}` },
        h("span", { class: "ed-h l" }), h("span", { class: "ed-blkt", text: o.text }), h("span", { class: "ed-h r" }));
      b.style.left = `${o.start * z}px`; b.style.width = `${Math.max(12, o.dur * z - 2)}px`; b.style.top = `${4 + lane * 26}px`;
      textEvents(b, o); tt.append(b);
    }
    if (!S.overlays.length) tt.append(h("button", { type: "button", class: "ed-add", id: "edAddTextT", onclick: () => addText() }, ico("plus"), "Add text"));
    // voice, with the recorded waveform
    const vo = h("div", { class: "ed-track voice", "aria-label": "Voice track" });
    L.forEach((e, i) => {
      const ls = linesOf(e.shot); if (!ls.length) return;
      const info = assetsOf(e.id); const st = info.voice_state || "missing";
      const txt = ls.map((l) => l.text || "").join(" ");
      const est = words(txt) / 2.6 + 0.3;
      const sp = st !== "missing" && info.assets?.speech ? info.assets.speech : null;
      const v = model.voiceFit(L, i, sp, S.view?.rules, est);
      const over = !v.fits;
      // drawn where it plays (after the shot starts and after the transition in), never past its own shot: lines never overlap
      const at = Math.min(v.at, e.start + e.dur - 0.1); const shown = Math.max(0.1, Math.min(v.end, v.cleanEnd) - at);
      const b = h("button", { type: "button", class: `ed-blk voice ${st}${over ? " over" : ""}${S.sel === e.id ? " on" : ""}`, dataset: { shot: e.id, fits: String(v.fits) },
        title: `${txt}\n${{ ready: "Recorded", changed: "Line changed: recorded again at export", missing: "Not recorded yet: recorded at export" }[st] || ""}`
          + `${v.measured ? "" : " (length estimated)"}${over ? `\nDoes not fit: the line needs ${v.need.toFixed(2)} s, the shot is ${e.dur.toFixed(2)} s. Use Fit to voices${S.locks.includes(e.id) ? " (unlock the length first)" : ""} or shorten the line.` : ""}`,
        "aria-label": `Voice for ${e.id}${over ? `: does not fit, needs ${v.need.toFixed(1)} seconds` : ""}`, onclick: () => select(e.id, true) });
      if (st !== "missing" && info.assets?.voice) { const w = wave(info.assets.voice); const sv = waveSvg(w, sp ? sp[0] : 0, sp ? sp[0] + shown : shown); if (sv) b.append(sv); }
      if (over) b.append(h("span", { class: "ed-vwarn", "aria-hidden": "true", text: "!" }));
      b.append(h("span", { class: "ed-blkt", text: txt }));
      b.style.left = `${at * z}px`; b.style.width = `${Math.max(8, shown * z - 2)}px`;
      vo.append(b);
    });
    // music, with its waveform
    const mu = h("div", { class: "ed-track music", "aria-label": "Music track" });
    if (S.settings.music) {
      const b = h("button", { type: "button", class: "ed-blk music", title: `${S.settings.music.split("/").pop()}: dips ${S.settings.duck_db} dB under speech`, onclick: () => openDrawer("sound") });
      const w = wave(S.settings.music); const span = w?.seconds ? Math.min(total, w.seconds) : total;
      const sv = waveSvg(w, 0, span); if (sv) b.append(sv);
      b.append(h("span", { class: "ed-blkt", text: `${S.settings.music.split("/").pop()} · dips under speech` }));
      b.style.left = "0px"; b.style.width = `${Math.max(20, span * z - 2)}px`; mu.append(b);
    } else mu.append(h("button", { type: "button", class: "ed-add", id: "edAddMusic", onclick: () => { S.panel = "media"; drawLeft(); sheet("left"); } }, ico("plus"), "Add music"));
    // captions
    const cp = h("div", { class: "ed-track captions", "aria-label": "Captions track" });
    if (S.settings.captions) {
      for (const e of L) {
        const txt = linesOf(e.shot).map((l) => l.text || "").join(" "); if (!txt) continue;
        const b = h("button", { type: "button", class: `ed-blk cap${S.sel === e.id ? " on" : ""}`, title: txt, onclick: () => select(e.id, true) }, h("span", { class: "ed-blkt", text: txt }));
        b.style.left = `${e.start * z}px`; b.style.width = `${Math.max(8, e.dur * z - 2)}px`; cp.append(b);
      }
    } else cp.append(h("button", { type: "button", class: "ed-add", onclick: () => edit(() => { S.settings.captions = true; }) }, ico("plus"), "Captions are off: turn on"));
    const head = h("div", { class: "ed-head", id: "edHead", "aria-hidden": "true" }, h("span", { class: "ed-headknob" }));
    tr.replaceChildren(ruler, vt, tt, vo, mu, cp, head);
    hydrateIcons(tr);
    placeHead();
    // seek by clicking or dragging on the ruler / empty track space
    tr.onpointerdown = (ev) => {
      if (ev.button !== 0 || ev.target.closest(".ed-clip,.ed-blk,.ed-add,.ed-join")) return;
      const at = (x) => (x - tr.getBoundingClientRect().left) / S.zoom;
      const was = S.playing; if (was) stop();
      seek(at(ev.clientX)); tr.setPointerCapture?.(ev.pointerId);
      tr.onpointermove = (m) => seek(at(m.clientX));
      tr.onpointerup = () => { tr.onpointermove = null; tr.onpointerup = null; };
    };
  }
  /** Text blocks: drag to move, drag an edge to change when it starts or ends (snapping like clips). */
  function textEvents(b, o) {
    b.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selectText(o.id, true); }
      else if (ev.altKey && (ev.key === "ArrowLeft" || ev.key === "ArrowRight")) { ev.preventDefault(); edit(() => { o.start = r3(Math.max(0, o.start + (ev.key === "ArrowLeft" ? -0.1 : 0.1))); }); q(`[data-text="${o.id}"]`)?.focus(); }
    });
    b.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return; ev.preventDefault(); ev.stopPropagation();
      const mode = ev.target.closest(".ed-h.l") ? "l" : ev.target.closest(".ed-h.r") ? "r" : "move";
      b.setPointerCapture?.(ev.pointerId);
      const x0 = ev.clientX, s0 = o.start, d0 = o.dur, z = S.zoom, total = model.total(S.sl);
      const pts = [...new Set(model.layout(S.sl).flatMap((x) => [x.start, x.start + x.dur]).concat([S.t], S.overlays.filter((x) => x !== o).flatMap((x) => [x.start, x.start + x.dur])))];
      let moved = false, before = "";
      const mv = (m) => {
        const dx = m.clientX - x0; if (!moved && Math.abs(dx) < 4) return;
        if (!moved) { moved = true; before = snap(); b.classList.add("drag"); }
        if (mode === "move") { let ns = model.snap(s0 + dx / z, S.snap, pts); const ne = model.snap(s0 + d0 + dx / z, S.snap, pts); if (Math.abs(ne - (s0 + d0 + dx / z)) < Math.abs(ns - (s0 + dx / z))) ns = ne - d0; o.start = r3(Math.max(0, Math.min(Math.max(0, total - 0.2), ns))); }
        else if (mode === "l") { const ns = Math.max(0, Math.min(s0 + d0 - 0.2, model.snap(s0 + dx / z, S.snap, pts))); o.dur = r3(s0 + d0 - ns); o.start = r3(ns); }
        else o.dur = r3(Math.max(0.2, model.snap(s0 + d0 + dx / z, S.snap, pts) - s0));
        b.style.left = `${o.start * z}px`; b.style.width = `${Math.max(12, o.dur * z - 2)}px`;
        tip(b, `${model.tc(o.start)} → ${model.tc(o.start + o.dur)}`);
      };
      const up = () => {
        b.removeEventListener("pointermove", mv); b.removeEventListener("pointerup", up); b.removeEventListener("pointercancel", up); b.classList.remove("drag"); tip(null);
        if (!moved) { selectText(o.id, true); return; }
        S.undo.push(before); S.redo = []; S.selText = o.id; S.sel = null; touch(); drawAll();
      };
      b.addEventListener("pointermove", mv); b.addEventListener("pointerup", up); b.addEventListener("pointercancel", up);
    });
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
          if (ci && len && e.shot.source !== "footage") d = Math.min(d, Math.max(0.51, (len - in0) / fxOf(e.id).speed));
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
          if (target) { // ripple-move into another scene: the shot gets that scene's next id and keeps its media
            const m = mediaOf(e.id); const fxSaved = S.fx[e.id];
            const nid = model.moveAcross(S.sl, e.id, target, after, m?.file || "", m?.in0 || 0);
            if (nid) { delete S.fx[e.id]; delete S.trims[e.id]; if (fxSaved) S.fx[nid] = fxSaved; S.undo.push(before); S.redo = []; touch(); S.sel = nid; drawAll(); toast?.(`Moved ${e.id} (now ${nid})`); return; }
            say("A scene keeps at least one shot, so this one cannot leave it.", "warn");
          }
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
    S.sel = id; S.selText = null;
    root.querySelectorAll("[data-text]").forEach((el) => el.classList.remove("on"));
    if (S.pane !== "insp" && !root.classList.contains("ed-narrow")) showPane("insp");
    root.querySelectorAll("[data-shot]").forEach((el) => el.classList.toggle("on", el.dataset.shot === id));
    const e = model.layout(S.sl).find((x) => x.id === id);
    if (e && !(S.t >= e.start && S.t < e.start + e.dur)) { if (S.playing) stop(); seek(e.start); }
    drawInspector();
    if (["make", "trans", "looks", "media", "text"].includes(S.panel)) drawLeft();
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
    const a = assetsOf(e.id).assets || {}; const fx = fxOf(e.id);
    const key = `${e.id}|${a.clip}|${a.still}|${fx.fit}`;
    if (P.cur !== key) {
      P.cur = key;
      let vis;
      if (a.clip) vis = h("video", { src: media(a.clip), poster: a.still ? media(a.still) : undefined, muted: true, playsinline: true, preload: "auto", "aria-label": `Clip for ${e.id}` });
      else if (a.still) vis = h("img", { src: media(a.still), alt: `Picture for ${e.id}` });
      else vis = h("div", { class: "ed-empty" }, ico("image"), h("span", { class: "ed-emptyt", text: e.shot.action || "No picture yet: use Make" }));
      if (vis.tagName === "IMG" && S.playing) { vis.classList.add("kb"); vis.style.animationDuration = `${e.dur}s`; }
      vis.classList.add("ed-vis", `fit-${fx.fit}`);
      const bg = fx.fit === "blur" && a.still ? h("div", { class: "ed-blurbg", "aria-hidden": "true" }) : null;
      if (bg) bg.style.backgroundImage = `url("${media(a.still)}")`;
      scr.replaceChildren(...[bg, vis, h("div", { class: "ed-texts", id: "edTexts", "aria-hidden": "true" }), h("div", { class: "ed-cap", id: "edCap", dir: "auto" }), h("span", { class: "ed-badge", text: e.id })].filter(Boolean));
      hydrateIcons(scr);
    }
    const vis = scr.querySelector(".ed-vis"); if (vis) vis.style.filter = cssFilter(fx) || "none";
    const v = scr.querySelector("video");
    if (v) {
      const want = inOf(e) + off * fx.speed;
      v.playbackRate = fx.speed; v.muted = !S.playing || fx.mute; v.volume = Math.max(0, Math.min(1, fx.volume));
      if (!S.playing || Math.abs(v.currentTime - want) > 0.35) { try { v.currentTime = want; } catch { /* not loaded yet */ } }
      if (S.playing && v.paused) v.play().catch(() => {});
    }
    joinAt(e, off); caption(e); overlaysAt(S.t);
  }
  /** Preview the join into the next shot (dissolve, fades, wipes, slides) like the export's xfade does. */
  function joinAt(e, off) {
    const scr = q("#edScreen"); if (!scr) return;
    const d = e ? model.trS(e.shot) : 0;
    const L = e ? model.layout(S.sl) : [];
    const nx = e ? L[L.findIndex((x) => x.id === e.id) + 1] : null;
    let layer = scr.querySelector(".ed-txl"), fade = scr.querySelector(".ed-txfade");
    if (!e || !d || !nx || off < e.dur - d) { layer?.remove(); fade?.remove(); return; }
    const p = Math.max(0, Math.min(1, (off - (e.dur - d)) / d));
    const a = assetsOf(nx.id).assets || {}; const nfx = fxOf(nx.id);
    if (!layer || layer.dataset.id !== nx.id) {
      layer?.remove();
      layer = a.clip ? h("video", { src: media(a.clip), poster: a.still ? media(a.still) : undefined, muted: true, playsinline: true, preload: "auto" })
        : a.still ? h("img", { src: media(a.still), alt: "" }) : h("div", { class: "ed-empty" });
      layer.classList.add("ed-txl", `fit-${nfx.fit}`); layer.dataset.id = nx.id; layer.setAttribute("aria-hidden", "true");
      scr.append(layer);
    }
    if (!fade) { fade = h("div", { class: "ed-txfade", "aria-hidden": "true" }); scr.append(fade); }
    if (layer.tagName === "VIDEO") {
      const want = inOf(nx) + (off - (e.dur - d)) * nfx.speed;
      if (!S.playing || Math.abs(layer.currentTime - want) > 0.35) { try { layer.currentTime = want; } catch { /* not loaded yet */ } }
      if (S.playing && layer.paused) layer.play().catch(() => {});
    }
    const kind = e.shot.transition_out?.type || "dissolve";
    let op = 1, clip = "none", tf = "none", fo = 0, fc = "#000";
    if (kind === "fade_black" || kind === "fade_white") { fc = kind === "fade_white" ? "#fff" : "#000"; op = p < 0.5 ? 0 : 1; fo = 1 - Math.abs(p * 2 - 1); }
    else if (kind === "wipe_left") clip = `inset(0 0 0 ${((1 - p) * 100).toFixed(2)}%)`;
    else if (kind === "wipe_right") clip = `inset(0 ${((1 - p) * 100).toFixed(2)}% 0 0)`;
    else if (kind === "slide_left") tf = `translateX(${((1 - p) * 100).toFixed(2)}%)`;
    else if (kind === "slide_right") tf = `translateX(${(-(1 - p) * 100).toFixed(2)}%)`;
    else op = p; // dissolve, and any other join the export knows, previews as a cross-fade
    layer.style.opacity = String(op); layer.style.clipPath = clip; layer.style.transform = tf;
    layer.style.filter = cssFilter(nfx) || "none";
    fade.style.background = fc; fade.style.opacity = String(fo);
  }
  /** Text items showing at time t, placed like the export (position grid, size as a share of the height). */
  function overlaysAt(t) {
    const box = q("#edTexts"); if (!box) return;
    const on = S.overlays.filter((o) => t >= o.start && t < o.start + o.dur);
    const sig = on.map((o) => `${o.id}|${o.text}|${o.pos}|${o.size}|${o.color}|${o.style}|${S.selText === o.id}`).join("/");
    if (box.dataset.sig === sig) return; box.dataset.sig = sig;
    box.replaceChildren(...on.map((o) => { const el = h("div", { class: `ed-ot pos-${o.pos} tx-${o.style}${S.selText === o.id ? " on" : ""}`, dir: "auto", text: o.text }); el.style.setProperty("--fs", String(o.size)); el.style.color = o.color; return el; }));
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
  /** A labelled slider with a live value and a reset; `apply` runs on release (one undo step). */
  function slider(id, label, v, min, max, step, fmt, apply, def) {
    const out = h("output", { class: "ed-live", id: `${id}Val`, text: fmt(v) });
    const r = h("input", { type: "range", class: "ed-range", id, min: String(min), max: String(max), step: String(step), value: String(v), "aria-label": label, "aria-valuetext": fmt(v) });
    r.addEventListener("input", () => { out.textContent = fmt(Number(r.value)); r.setAttribute("aria-valuetext", out.textContent); });
    r.addEventListener("change", () => apply(Number(r.value)));
    const reset = h("button", { type: "button", class: "icon-btn sm ed-reset", "aria-label": `Reset ${label}`, title: "Reset", hidden: v === def, onclick: () => apply(def) }, ico("refresh"));
    return h("div", { class: "ed-field" }, h("div", { class: "ed-flrow" }, h("span", { class: "ed-fl", text: label }), out, reset), r);
  }
  function drawInspector() {
    const box = q("#sbInsp"); if (!box || !S.sl) return;
    const close = h("button", { type: "button", class: "icon-btn sm ed-sheetx", "aria-label": "Close", onclick: () => sheet("") }, ico("x"));
    if (S.selText && textOf(S.selText)) { drawTextInspector(box, textOf(S.selText), close); return; }
    const f = S.sel && model.find(S.sl, S.sel);
    if (!f) {
      const L = model.layout(S.sl);
      box.replaceChildren(h("div", { class: "ed-inshead" }, h("b", { text: "Video" }), h("span", { class: "ed-gap" }), close),
        h("div", { class: "ed-insbody" },
          h("p", { class: "muted", text: "Select a clip or a text item in the timeline to change it here." }),
          h("dl", { class: "ed-facts" }, h("dt", { text: "Clips" }), h("dd", { text: String(L.length) }), h("dt", { text: "Text items" }), h("dd", { text: String(S.overlays.length) }),
            h("dt", { text: "Length" }), h("dd", { text: model.tc(model.total(S.sl)) }),
            h("dt", { text: "Shape" }), h("dd", { text: S.sl.aspect || "16:9" }), h("dt", { text: "Frame rate" }), h("dd", { text: `${S.sl.fps || 24} fps` }))));
      hydrateIcons(box); return;
    }
    const shot = f.sc.shots[f.i]; const id = shot.shot_id; const info = assetsOf(id); const a = info.assets || {};
    const e = model.layout(S.sl).find((x) => x.id === id); const fx = fxOf(id);
    const tabs = [["clip", "Clip"], ["look", "Look"], ["voice", "Voice"], ["picture", "Picture"]];
    if (!tabs.some(([k]) => k === S.inspTab)) S.inspTab = "clip";
    const head = h("div", { class: "ed-inshead" }, h("b", { class: "ed-ell", text: `Clip ${id}` }), h("small", { class: "muted", text: `${Number(shot.duration_s).toFixed(2)} s` }), h("span", { class: "ed-gap" }),
      h("button", { type: "button", class: "icon-btn sm", "aria-label": `Duplicate ${id}`, title: "Duplicate (Ctrl+D)", onclick: duplicateSel }, ico("copy")),
      h("button", { type: "button", class: "icon-btn sm", "aria-label": `Remove ${id}`, title: "Delete (Delete)", onclick: removeSel }, ico("trash")), close);
    const tabRow = h("div", { class: "ed-seg ed-itabs", role: "tablist", id: "edInspTabs", "aria-label": "Clip settings" }, ...tabs.map(([k, t]) =>
      h("button", { type: "button", role: "tab", class: "ed-segb", title: t, id: `edIT-${k}`, "aria-selected": String(S.inspTab === k), "aria-checked": String(S.inspTab === k), onclick: () => { S.inspTab = k; drawInspector(); } }, t)));
    const body = h("div", { class: "ed-insbody", id: "edInsBody", role: "tabpanel", "aria-labelledby": `edIT-${S.inspTab}` });
    if (S.inspTab === "clip") {
      const inS = inOf(e); const ci = canIn(e); const len = a.clip_meta?.length_s;
      const inI = h("input", { type: "number", class: "input", id: "edIn", min: "0", step: "0.1", value: String(inS), disabled: !ci, "aria-label": `In point for ${id} (seconds)`, title: ci ? "Start this many seconds into the clip" : "Pictures have no in point" });
      const outI = h("input", { type: "number", class: "input", id: "edOut", min: "0.6", step: "0.1", value: String(r3(inS + Number(shot.duration_s))), "aria-label": `Out point for ${id} (seconds)` });
      const onTrim = () => edit(() => { const r = model.trim(shot, inI.value, outI.value); if (ci) setIn(e, r.in_s); model.fixTx(S.sl); });
      inI.addEventListener("change", onTrim); outI.addEventListener("change", onTrim);
      const last = model.shots(S.sl).slice(-1)[0]?.shot === shot;
      const tx = h("select", { class: "input", id: "edTx", "aria-label": `Transition after ${id}`, disabled: last, title: last ? "The last clip ends with a cut" : "" },
        ...TRANSITIONS.map((t) => h("option", { value: t, text: TX_NAMES[t], selected: (shot.transition_out?.type || "cut") === t })));
      tx.addEventListener("change", () => setTransition(id, tx.value));
      const txLen = h("input", { type: "number", class: "input", id: "edTxLen", min: "0.1", max: "3", step: "0.1", value: String(shot.transition_out?.duration_s || 0.5), disabled: last || (shot.transition_out?.type || "cut") === "cut", "aria-label": "Transition length in seconds" });
      txLen.addEventListener("change", () => setTransition(id, shot.transition_out?.type || "cut", Math.max(0.1, Math.min(3, Number(txLen.value) || 0.5))));
      const fitC = choice(`Fit for ${id}`, [["fit", "Fit"], ["fill", "Fill"], ["blur", "Blur"]], fx.fit, (v) => setFx(id, { fit: v }, true), "ed-choice-3");
      fitC.id = "edFitMode";
      const isVid = !!a.clip;
      const Ls = model.layout(S.sl); const li = Ls.findIndex((x) => x.id === id);
      const sp = info.voice_state !== "missing" && a.speech ? a.speech : null;
      const vfit = linesOf(shot).length ? model.voiceFit(Ls, li, sp, S.view?.rules, words(linesOf(shot).map((l) => l.text || "").join(" ")) / 2.6 + 0.3) : null;
      const locked = S.locks.includes(id);
      const srcS = len ? len / (fx.speed || 1) : 0;
      body.append(
        h("section", { class: "ed-sec" }, h("h4", {}, ico("clock"), "Timing"),
          h("div", { class: "ed-grid2" }, h("label", { class: "ed-col" }, "In (s)", inI), h("label", { class: "ed-col" }, "Out (s)", outI)),
          len ? h("small", { class: "muted", text: `The clip is ${len} s long.` }) : null,
          srcS && srcS < Number(shot.duration_s) - 0.1 ? h("small", { class: "ed-warnline", id: "edHoldWarn", text: `At ${fx.speed}× the clip lasts ${srcS.toFixed(1)} s: its last frame is held for ${(Number(shot.duration_s) - srcS).toFixed(1)} s.` }) : null,
          vfit && !vfit.fits ? h("div", { class: "ed-fitwarn", id: "edFitWarn", role: "alert" },
            h("b", { text: "The voice line does not fit this shot." }),
            h("span", { text: ` It needs ${vfit.need.toFixed(2)} s (it starts ${vfit.lead.toFixed(2)} s in, after the transition in, and ends before the next line); the shot is ${Number(shot.duration_s).toFixed(2)} s.` }),
            h("button", { type: "button", class: "btn sm", id: "edFitOne", disabled: locked, title: locked ? "Unlock the length first" : "Lengthen this shot to fit its line", onclick: () => edit(() => { shot.duration_s = vfit.need; model.fixTx(S.sl); }) }, `Lengthen to ${vfit.need.toFixed(2)} s`)) : null,
          toggle("edLock", "Lock length", "Keep this shot's length when shots are fitted to their voices (a line that does not fit is flagged instead).", locked,
            (on) => edit(() => { S.locks = on ? [...new Set([...S.locks, id])].sort() : S.locks.filter((x) => x !== id); }))),
        h("section", { class: "ed-sec" }, h("h4", {}, ico("gauge"), "Speed"),
          slider("edSpeed", "Speed", fx.speed, 0.5, 2, 0.05, (v) => `${Number(v).toFixed(2)}×`, (v) => setFx(id, { speed: r3(v) }, true), 1),
          isVid ? null : h("small", { class: "muted", text: "Pictures hold for the clip length; speed changes video clips." })),
        h("section", { class: "ed-sec" }, h("h4", {}, ico("volume"), "Clip sound"),
          slider("edVol", "Volume", fx.volume, 0, 2, 0.05, (v) => `${Math.round(v * 100)}%`, (v) => setFx(id, { volume: r3(v) }, true), 1),
          toggle("edMute", "Mute this clip", "Silence the clip's own sound (voices and music still play).", fx.mute, (on) => setFx(id, { mute: on }, true))),
        h("section", { class: "ed-sec" }, h("h4", {}, ico("image"), "Fit in the frame"), fitC,
          h("small", { class: "muted", text: { fit: "Whole picture, with bars if the shape differs.", fill: "Fills the frame; the edges are cropped.", blur: "Whole picture over a blurred copy of itself." }[fx.fit] })),
        h("section", { class: "ed-sec" }, h("h4", {}, ico("link"), "Into the next clip"),
          h("div", { class: "ed-grid2" }, h("label", { class: "ed-col" }, "Transition", tx), h("label", { class: "ed-col" }, "Length (s)", txLen))));
    } else if (S.inspTab === "look") {
      body.append(h("section", { class: "ed-sec" }, h("h4", {}, ico("sun"), "Look"),
        h("div", { class: "ed-chips ed-lookchips", role: "radiogroup", "aria-label": `Look for ${id}` }, ...LOOKS.map(([k, t]) => h("button", { type: "button", role: "radio", class: "sb-chip", "aria-checked": String(fx.look === k), dataset: { look: k }, onclick: () => setFx(id, { look: k }, true) }, t)))),
        h("section", { class: "ed-sec" }, h("h4", {}, ico("sliders"), "Adjust"),
          slider("edBright", "Brightness", fx.brightness, -0.5, 0.5, 0.01, (v) => `${v > 0 ? "+" : ""}${Math.round(v * 100)}`, (v) => setFx(id, { brightness: r3(v) }, true), 0),
          slider("edContrast", "Contrast", fx.contrast, 0.5, 2, 0.01, (v) => `${Math.round(v * 100)}%`, (v) => setFx(id, { contrast: r3(v) }, true), 1),
          slider("edSat", "Saturation", fx.saturation, 0, 2, 0.01, (v) => `${Math.round(v * 100)}%`, (v) => setFx(id, { saturation: r3(v) }, true), 1)));
    } else if (S.inspTab === "voice") {
      const sv = h("section", { class: "ed-sec" }, h("h4", {}, ico("mic"), "Voice"));
      const ls = linesOf(shot);
      for (const ln of ls) sv.append(lineBox(shot, ln, info));
      if (!ls.length) sv.append(h("p", { class: "muted small", text: "No spoken line in this clip." }),
        h("button", { type: "button", class: "btn sm", onclick: () => edit(() => { shot.vo = { lang: lang0(), text: "New line." }; }) }, ico("plus"), "Add a spoken line"));
      body.append(sv);
    } else {
      const takes = a.takes || [];
      const sp = h("section", { class: "ed-sec" }, h("h4", {}, ico("image"), "Picture and clip"),
        shot.source === "footage" ? h("p", { class: "muted small", text: `Plays ${String(shot.footage?.file || "").split("/").pop()} from ${Number(shot.footage?.in_s || 0).toFixed(2)} s.` }) : null,
        h("div", { class: "ed-row" },
          h("button", { type: "button", class: "btn sm", id: "edNewClip", disabled: shot.source !== "generate", title: "Make a new take of this clip (the current one is kept)", onclick: () => regen(id, "clip") }, ico("refresh"), "New clip"),
          h("button", { type: "button", class: "btn ghost sm", id: "edNewPic", disabled: shot.source !== "generate", onclick: () => regen(id, "still") }, ico("image"), "New picture")));
      if (takes.length) {
        const sel = h("select", { class: "input", id: "edTakes", "aria-label": `Switch take for ${id}` }, h("option", { value: "", text: `Current take (${takes.length} older)` }),
          ...takes.map((t) => h("option", { value: String(t.n), text: `Use take ${t.n}` })));
        sel.addEventListener("change", async () => {
          if (!sel.value) return;
          if (!(await save())) return;
          try { const r = await call("/regenerate", { project: S.proj, shot: id, use_version: Number(sel.value) }); say(r.message); if (r.project) { adopt(r.project, true); P.cur = null; drawAll(); } else reload(); } catch (e2) { fail(e2); }
        });
        sp.append(h("label", { class: "ed-col" }, "Takes", sel));
      }
      const det = h("details", { class: "ed-det", open: true }, h("summary", { text: "Describe the picture and motion" }));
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
      sp.append(det); body.append(sp);
    }
    box.replaceChildren(head, tabRow, body);
    hydrateIcons(box);
  }
  function drawTextInspector(box, o, close) {
    const head = h("div", { class: "ed-inshead" }, h("b", { text: "Text" }), h("small", { class: "muted", text: `${model.tc(o.start)} · ${o.dur.toFixed(1)} s` }), h("span", { class: "ed-gap" }),
      h("button", { type: "button", class: "icon-btn sm", "aria-label": "Delete this text", title: "Delete (Delete)", onclick: removeSel }, ico("trash")), close);
    const ta = h("textarea", { class: "input ed-line", id: "edTextBody", rows: "3", maxlength: "300", dir: "auto", "aria-label": "Text" }); ta.value = o.text;
    let tm = false; ta.addEventListener("focus", () => { tm = false; });
    ta.addEventListener("input", () => { if (!ta.value.trim()) return; if (!tm) { mark(); tm = true; } o.text = ta.value; touch(); overlaysAt(S.t); const b = q(`.ed-blk.text[data-text="${o.id}"] .ed-blkt`); if (b) b.textContent = o.text;
      const li = q(`.ed-titem[data-text="${o.id}"]`); if (li) { li.title = o.text; li.firstChild.textContent = o.text; } });
    const set = (patch) => edit(() => { Object.assign(o, patch); return true; }, true);
    const grid = h("div", { class: "ed-posgrid", role: "radiogroup", "aria-label": "Position", id: "edTextPos" }, ...POS.map((p) => h("button", { type: "button", role: "radio", class: "ed-posb", "aria-checked": String(o.pos === p), "aria-label": POS_NAME[p], title: POS_NAME[p], dataset: { pos: p }, onclick: () => set({ pos: p }) }, h("span", { class: "ed-posdot" }))));
    const sw = h("div", { class: "ed-swatches", role: "radiogroup", "aria-label": "Colour" }, ...COLOURS.map((c) => { const b = h("button", { type: "button", role: "radio", class: "ed-sw", "aria-checked": String(o.color === c), "aria-label": `Colour ${c}`, title: c, dataset: { c }, onclick: () => set({ color: c }) }); b.style.background = c; return b; }),
      (() => { const ci = h("input", { type: "color", class: "ed-swpick", value: o.color, "aria-label": "Any colour", title: "Any colour" }); ci.addEventListener("change", () => set({ color: ci.value.toLowerCase() })); return ci; })());
    const st = h("input", { type: "number", class: "input", id: "edTextStart", min: "0", step: "0.1", value: String(o.start), "aria-label": "Starts at (seconds)" });
    const du = h("input", { type: "number", class: "input", id: "edTextDur", min: "0.2", step: "0.1", value: String(o.dur), "aria-label": "Shows for (seconds)" });
    st.addEventListener("change", () => set({ start: r3(Math.max(0, Number(st.value) || 0)) }));
    du.addEventListener("change", () => set({ dur: r3(Math.max(0.2, Math.min(600, Number(du.value) || 1))) }));
    box.replaceChildren(head, h("div", { class: "ed-insbody" },
      h("section", { class: "ed-sec" }, h("h4", {}, ico("edit"), "Words"), ta),
      h("section", { class: "ed-sec" }, h("h4", {}, ico("star"), "Style"), choice("Text style", TEXT_STYLES, o.style, (v) => set({ style: v }), "ed-choice-2 ed-textstyles")),
      h("section", { class: "ed-sec" }, h("h4", {}, ico("target"), "Position and size"),
        h("div", { class: "ed-posrow" }, grid, h("div", { class: "ed-possz" }, slider("edTextSize", "Size", o.size, 2, 20, 0.5, (v) => `${Number(v).toFixed(1)}%`, (v) => set({ size: r3(v) }), 7)))),
      h("section", { class: "ed-sec" }, h("h4", {}, ico("sun"), "Colour"), sw),
      h("section", { class: "ed-sec" }, h("h4", {}, ico("clock"), "Timing"),
        h("div", { class: "ed-grid2" }, h("label", { class: "ed-col" }, "Starts at (s)", st), h("label", { class: "ed-col" }, "Shows for (s)", du)),
        h("button", { type: "button", class: "btn ghost sm", onclick: () => set({ start: r3(S.t) }) }, ico("target"), "Start at the playhead"))));
    hydrateIcons(box);
  }
  function lineBox(shot, ln, info) {
    const obj = model.line(shot, ln.key);
    const box = h("div", { class: "ed-linebox" });
    const ta = textBox(shot, ln.key, `${ln.who} line in ${shot.shot_id}`, 3);
    const langSel = langPick(obj?.lang, `Language and accent for ${shot.shot_id}`); langSel.classList.add("sb-lang");
    const voiceSel = h("select", { class: "input sb-voice" });
    const hint = h("small", { class: "muted ed-hint" });
    const fill = () => { const L = voicePick(voiceSel, langSel.value, obj?.voice, `Voice for ${shot.shot_id}`); hint.textContent = langHint(langSel.value, L); };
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
      ta, h("div", { class: "ed-grid2" }, langSel, voiceSel), hint, h("div", { class: "ed-row" }, prev), audio);
    return box;
  }

  // ---------- settings drawer: four plain sections, exact numbers under "More options"
  const DUCK = [["Soft", 6], ["Medium", 12], ["Strong", 18]];
  const XFADE = [["None", 0], ["Quick", 0.3], ["Smooth", 0.8]];
  const CAP_STYLES = [["classic", "Classic"], ["box", "On a box"]];
  const CAP_SIZES = [["small", "Small"], ["medium", "Medium"], ["large", "Large"]];
  const PLATFORM_NAMES = { "": "Standard: YouTube and social media", broadcast_eu: "TV (Europe)", broadcast_jp: "TV (Japan)", broadcast_us: "TV (USA)", whatsapp_status: "WhatsApp Status", x: "X", vk: "VK", youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram", facebook: "Facebook", linkedin: "LinkedIn", bilibili: "Bilibili", douyin: "Douyin", kuaishou: "Kuaishou" };
  const nearest = (list, v, tol) => { let best = null; for (const [, n] of list) if (Math.abs(n - Number(v)) <= tol && (best === null || Math.abs(n - v) < Math.abs(best - v))) best = n; return best; };
  const ENV_DEFAULTS = { duck_db: 12, crossfade_s: 0.3, captions: true, caption_style: "classic", caption_size: "medium", platform: "", ai_label: "default" };
  const LABEL_HINT = "Some platforms and laws (e.g. YouTube, TikTok, EU AI Act) require disclosing realistic AI content; you're responsible for that.";
  function openDrawer(section) {
    const d = q("#edDrawer"); if (!d) return;
    drawDrawer(); showPane("settings");
    if (section) d.querySelector(`[data-sec="${section}"]`)?.scrollIntoView({ block: "start" });
    d.querySelector("#edDrawerX")?.focus();
  }
  function closeDrawer() { if (S.pane === "settings") { showPane("insp"); q("#edGear")?.focus(); } }
  /** A row of choice buttons that keeps its own highlight. `cur` is a value or null (nothing chosen). */
  function choice(name, opts, cur, pick, extra = "") {
    const box = h("div", { class: `ed-seg ed-choice ${extra}`, role: "radiogroup", "aria-label": name });
    for (const [v, t] of opts) box.append(h("button", { type: "button", role: "radio", class: "ed-segb", title: t, dataset: { v: String(v) }, "aria-checked": String(cur !== null && String(v) === String(cur)),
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
    // optional, on by default: off means no on-screen label and no AI metadata in the file
    const effLabel = () => (s.ai_label === "default" ? (S.media?.label?.mode || "start") : s.ai_label);
    const aiOn = effLabel() !== "off"; if (s.ai_label !== "off") S.aiPrev = s.ai_label;
    const aiT = toggle("sbAiToggle", "Label it as AI-generated", "On: a small label on the video and an AI note in the file. Off: neither. Your choice.", aiOn, (on) => {
      set("ai_label", on ? (S.aiPrev && S.aiPrev !== "off" ? S.aiPrev : "default") : "off");
      const sel = q("#sbAiLabel"); if (sel) { sel.value = s.ai_label === "off" ? "default" : s.ai_label; sel.disabled = !on; }
    });
    const bt = h("input", { class: "input", id: "sbBrandText", maxlength: "60", placeholder: "e.g. your name or channel", value: s.brand_text || "", "aria-label": "Brand mark text" });
    bt.addEventListener("change", () => set("brand_text", bt.value.trim()));
    const bc = h("select", { class: "input", id: "sbBrandCorner", "aria-label": "Brand mark corner" },
      ...[["br", "Bottom right"], ["bl", "Bottom left"], ["tr", "Top right"], ["tl", "Top left"], ["bc", "Bottom centre"], ["tc", "Top centre"]].map(([v, t]) => h("option", { value: v, text: t, selected: (s.brand_corner || "br") === v })));
    bc.addEventListener("change", () => set("brand_corner", bc.value));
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
      ...[["default", "As in Settings"], ["start", "For the first seconds"], ["always", "All the time"], ["none", "Not on screen (AI note in the file only)"]].map(([v, t]) => h("option", { value: v, text: t, selected: (s.ai_label === "off" ? "default" : s.ai_label) === v })));
    ai.addEventListener("change", () => { set("ai_label", ai.value); S.aiPrev = ai.value; });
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
        card("label", "badge", "AI label", "Optional. On unless you switch it off.", aiT, h("small", { class: "ed-fine", id: "sbLabelHint", text: LABEL_HINT })),
        card("brand", "edit", "Brand mark", "Your own text in a corner. Leave empty for none.", h("div", { class: "ed-row" }, bt, bc)),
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
    const wf = q("#sbWordFiles"); if (wf) wf.replaceChildren(h("small", { class: "muted", title: S.words.user_file, text: "Your word list is kept in your Mewlith settings and used by every video." }));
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
    stop();
    const p = q("#edExportP"); if (!p) return;
    drawExport(); showPane("export");
    p.querySelector("#sbRender:not([disabled]),button")?.focus();
  }
  function closeExport() { if (S.pane === "export") showPane("insp"); }
  function drawExport() {
    const p = q("#edExportP"); if (!p) return;
    const r = S.status?.render || {}; const running = r.state === "running" && r.project === S.proj;
    const nFx = Object.keys(S.fx).filter((k) => model.find(S.sl, k)).length; const nTx = model.shots(S.sl).filter(({ shot }) => (shot.transition_out?.type || "cut") !== "cut").length;
    const bits = [model.tc(model.total(S.sl)), S.sl.aspect || "16:9", `${S.sl.fps || 24} fps`, S.settings.captions ? "captions on" : "captions off",
      S.overlays.length ? `${S.overlays.length} text` : "", nTx ? `${nTx} transition${nTx === 1 ? "" : "s"}` : "", nFx ? `${nFx} clip edit${nFx === 1 ? "" : "s"}` : ""].filter(Boolean);
    p.replaceChildren(
      h("div", { class: "ed-dhead" }, h("b", { text: "Export video" }), h("span", { class: "ed-gap" }), h("button", { type: "button", class: "icon-btn sm", "aria-label": "Close export", onclick: closeExport }, ico("x"))),
      h("div", { class: "ed-dbody" },
        h("div", { class: "ed-sumcard" }, h("b", { text: S.sl.title || S.view.name }), h("span", { class: "muted", id: "edExpSum", text: bits.join(" · ") }),
          h("span", { class: "ed-fine ed-ell", title: `exports/${S.view.name}_Storyboard_Final.mp4`, text: `${S.view.name}_Storyboard_Final.mp4` })),
        h("div", { class: "ed-row ed-nowrap" },
          h("button", { type: "button", class: "btn primary ed-bigbtn", id: "sbRender", disabled: running, onclick: startExport }, ico("download"), running ? "Exporting…" : "Export"),
          h("button", { type: "button", class: "btn", id: "sbStop", hidden: !running, onclick: async () => { try { say((await call("/render/cancel", {})).message); } catch (e) { fail(e); } poll(); } }, ico("stop"), "Stop")),
        h("div", { class: "ed-prog", id: "edProg", hidden: !running }, h("span", { id: "edProgTxt" }), h("progress", { id: "edExpBar", max: String(r.n || 8), value: String(r.i || 0), "aria-label": "Export progress" })),
        h("details", { class: "ed-more ed-steps", id: "edStepsBox", open: running }, h("summary", {}, h("span", { text: "What happens" }), ico("chev_down")), h("ol", { class: "sb-steps", id: "sbSteps" })),
        h("div", { id: "sbOut" }),
        !running && S.view.sync && !(r.state === "done" && r.project === S.proj) ? h("div", { class: "ed-lastsync" }, h("small", { class: "muted", text: "Last export:" }), syncCard(S.view.sync)) : null,
        h("button", { type: "button", class: "ed-link ed-tosettings", onclick: () => openDrawer("sound") }, ico("settings"), "Change loudness, captions and more"),
        S.view.exports?.length ? h("details", { class: "ed-more" }, h("summary", {}, h("span", { text: `Earlier exports (${S.view.exports.length})` }), ico("chev_down")),
          h("ul", { class: "ed-exports" }, ...S.view.exports.map((f) => h("li", {}, h("a", { href: media(f, true), download: "", text: f }))))) : null));
    drawSteps();
    hydrateIcons(p);
  }
  /** The export's sync check: voice lines inside their shots, no overlaps, captions on time. */
  function syncCard(sy) {
    const ok = !!sy.ok; const drift = typeof sy.max_caption_drift_s === "number" ? `captions within ${Math.round(sy.max_caption_drift_s * 1000)} ms` : "no captions";
    return h("div", { class: `sb-note ${ok ? "good" : "bad"} ed-sync`, id: "edSync", role: ok ? "status" : "alert" },
      h("b", { text: ok ? "Sync check passed" : "Sync check found problems" }),
      h("span", { text: ` · ${sy.overlaps || 0} overlapping line${sy.overlaps === 1 ? "" : "s"} · ${drift}` }),
      ok ? null : h("ul", {}, ...(sy.problems || []).slice(0, 12).map((t) => h("li", { text: t }))));
  }
  /** Lengthen every shot whose line does not fit (the server measures the recorded lines; locked lengths stay). */
  async function fitVoices() {
    if (!S.proj) return;
    await save();
    try {
      const r = await call("/fit", { project: S.proj, voices: false });
      adopt(r.view, true); drawAll();
      const grown = (r.plan || []).filter((x) => x.extended_to); const tight = (r.plan || []).filter((x) => x.fits === false);
      toast?.(grown.length ? `Lengthened ${grown.map((x) => `${x.shot_id} to ${x.extended_to} s`).join(", ")}` : "Every recorded line already fits its shot", tight.length ? "warn" : "good");
      if (tight.length) say(`These lines still do not fit: ${tight.map((x) => `${x.shot_id} needs ${x.need_s} s${x.locked ? " (length locked)" : ""}`).join(", ")}.`, "warn");
      const un = model.shots(S.sl).filter(({ shot }) => linesOf(shot).length && assetsOf(shot.shot_id).voice_state === "missing").length;
      if (un) say(`${un} line${un === 1 ? " is" : "s are"} not recorded yet: they are measured and fitted when you export.`, "warn");
    } catch (e) { fail(e); }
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
    if (r.state === "done" && r.sync) out.append(syncCard(r.sync));
    if (r.state === "error") out.append(h("div", { class: "sb-note bad", role: "alert" }, md(r.error)));
    if (r.state === "cancelled") out.append(h("p", { class: "muted", text: "Stopped. Files already made are kept." }));
    if (r.state === "done" && r.output) {
      if (sb) sb.open = false;
      if(r.chat_artifact?.scope_id && r.chat_artifact?.revision?.number) {
        out.append(h("div",{class:"ed-lastsync"},h("p",{class:"muted"},"Verified video copy saved to chat."),
          h("a",{class:"btn sm",href:"#/c/"+encodeURIComponent(r.chat_artifact.scope_id)},"Open output chat")));
      } else if(r.chat_artifact_error) out.append(h("p",{class:"muted"},r.chat_artifact_error));
      out.append(h("div", { class: "ed-result" },
        h("video", { src: media(r.output) + `&t=${Math.round(r.finished || 0)}`, controls: true, preload: "metadata", class: "ed-player", "aria-label": "Finished video" }),
        h("div", { class: "ed-row" },
          h("a", { class: "btn primary", id: "edDownload", href: media(r.output, true), download: "" }, ico("download"), "Download"),
          h("button", { type: "button", class: "btn", onclick: () => { const v = out.querySelector("video"); v.requestFullscreen?.().catch(() => {}); v.play().catch(() => {}); } }, ico("play"), "Watch")),
        h("p", { class: "small muted" }, "Saved in this video's exports folder as ", h("b", { text: r.output.split("/").pop() }))));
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
    if (document.querySelector(".modal:not([hidden]), dialog[open]")) return; // the app's own dialogs come first
    const typing = ev.target.closest?.("input:not([type=range]):not([type=checkbox]):not([type=radio]),textarea,select,[contenteditable]");
    const mod = ev.ctrlKey || ev.metaKey;
    if (ev.key === "Escape") { if (!q("#edHelp")?.hidden) { help(false); return; } closeDrawer(); closeExport(); sheet(""); return; }
    if (mod && ev.key.toLowerCase() === "s") { ev.preventDefault(); save().then((ok) => ok && toast?.("Saved")); return; }
    if (typing) return;
    if (mod && ev.key.toLowerCase() === "z") { ev.preventDefault(); ev.shiftKey ? redo() : undo(); return; }
    if (mod && ev.key.toLowerCase() === "y") { ev.preventDefault(); redo(); return; }
    if (mod && ev.key.toLowerCase() === "d") { ev.preventDefault(); duplicateSel(); return; }
    if (mod || ev.altKey && !/^Arrow/.test(ev.key)) return;
    if (ev.key === "?" ) { ev.preventDefault(); help(q("#edHelp")?.hidden); return; }
    if (ev.target.closest?.("button,a") && (ev.key === " " || ev.key === "Enter")) return;
    if (ev.target.closest?.(".ed-clip,.ed-blk.text") && (ev.key === " " || ev.key === "Enter" || ev.altKey || ev.key === "," || ev.key === ".")) return;
    const k = ev.key.length === 1 ? ev.key.toLowerCase() : ev.key;
    if (k === " ") { ev.preventDefault(); S.playing ? stop() : play(); }
    else if (k === "s") { ev.preventDefault(); splitAt(); }
    else if (k === "t") { ev.preventDefault(); addText(); }
    else if (k === "+" || k === "=") { ev.preventDefault(); zoom(1.4); }
    else if (k === "-" || k === "_") { ev.preventDefault(); zoom(1 / 1.4); }
    else if (k === "Home") { ev.preventDefault(); seek(0); }
    else if (k === "End") { ev.preventDefault(); seek(model.total(S.sl)); }
    else if (k === "Delete" || k === "Backspace") { if (S.sel || S.selText) { ev.preventDefault(); removeSel(); } }
    else if (k === "ArrowLeft" || k === "ArrowRight") { ev.preventDefault(); seek(S.t + (k === "ArrowLeft" ? -1 : 1) * (ev.shiftKey ? 1 : 0.1)); }
  };
  // one editor at a time: drop the handlers of an earlier mount so a key never acts twice
  if (LIVE.key) document.removeEventListener("keydown", LIVE.key);
  if (LIVE.resize) window.removeEventListener("resize", LIVE.resize);
  LIVE.key = onKey;
  document.addEventListener("keydown", onKey);
  const onResize = () => { if (!root.isConnected) { window.removeEventListener("resize", onResize); return; } if (S.proj && q("#edTracks")) { const was = root.classList.contains("ed-narrow"); narrow(); applyLayout(); if (was !== root.classList.contains("ed-narrow")) { showPane("insp"); sheet(""); } drawTimeline(); } };
  LIVE.resize = onResize;
  window.addEventListener("resize", onResize);
  const onLeave = () => { stop(); if (dirty()) save(); };
  window.addEventListener("hashchange", onLeave, { once: true });
  window.addEventListener("beforeunload", (ev) => { if (root.isConnected && dirty()) { save(); ev.preventDefault(); } });

  // ---------- boot
  (async () => {
    root.replaceChildren(h("p", { class: "muted ed-loading", text: "Loading…" }));
    await Promise.all([loadStatus(), loadProjects(), loadAI(), call("/voices").then((v) => { S.voices = v; }).catch(fail), loadLangs()]);
    const want = startNew ? "" : sessionStorage.getItem(PROJECT_KEY);
    if (want) await openProject(want); else home();
  })();
  return host;
}

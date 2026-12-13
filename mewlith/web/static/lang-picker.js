/* Language picker: multi-select, searchable, with native names and an honest line for each language about who can voice it.
   Used by Make a video (voice step) and Settings > AI providers > Video & media. Everything typed or fetched is put on the
   page with textContent (never as HTML). Works with the keyboard (arrows, Space or Enter, Esc, Backspace) and with touch.
   Each picked language also gets a recommendation card (recommendationCard) when the server sends one: the voice we
   recommend, why, the other options and the ones we do not use, with a Copy button. Without that data the plain
   coverage line is shown instead, so older servers still read honestly. */
import { copyText, announce } from "./copy.js";

const STATUS = {
  local: ["ok", "Voice on this computer"],
  fallback: ["warn", "Fallback voice"],
  none: ["", "No local voice"],
};

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = String(v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) n.append(c.nodeType ? c : document.createTextNode(String(c)));
  return n;
}

/** One honest sentence about who voices a language: from the voice catalogue, never guessed. */
export function coverageText(l) {
  if (!l) return "";
  const engines = (l.engines || []).map((e) => e.name.replace(/\s*\(.*\)$/, "").replace(/-82M.*$/, "").replace(/ v1\.0$/, ""));
  if (l.status === "local") return "Spoken on this computer by " + engines.join(" or ") + "." + (l.note && /sign-in|needs/i.test(l.note) ? " " + l.note.split(/(?<=\.)\s/).find((x) => /sign-in|needs/i.test(x)) : "");
  if (l.fallback) return l.native.split(" / ")[0] + " has no voice of its own: it is spoken in " + l.fallback.label + ", labelled as a fallback. " + (l.verified ? "" : "(Unverified: no open Sylheti voice is known.)");
  return "No licensed local voice: you get copy-ready lines and free options (nothing is faked).";
}

/** "Bangla (Bengali)" -> "Bangla", "English - British" -> "English (British)": the short name people say. */
export const shortName = (n) => { const m = String(n || "").match(/^(.*?)\s+-\s+(.*)$/); return m ? m[1] + " (" + m[2] + ")" : String(n || "").replace(/\s*\(.*?\)\s*$/, ""); };
const norm = (s) => String(s || "").normalize("NFKD").toLowerCase();

const BADGE = { fallback: "Fallback", none: "No voice", choice: "Your choice" };
const pickLine = (p) => [p.engine_name, p.voice, p.size_label].filter(Boolean).join(" · ");

/**
 * One recommendation card for a language row from GET /languages (row.recommendation from the server).
 * Returns null when there is no recommendation data, so callers can fall back to the coverage line.
 * Shared by the picker (Make a video and Settings) and the editor's Voices tab.
 */
export function recommendationCard(lang) {
  const rec = lang && lang.recommendation;
  if (!rec || typeof rec !== "object") return null;
  const name = shortName(lang.name) || lang.code || "";
  const status = rec.status || (rec.pick ? "recommended" : "none");
  const pick = rec.pick || null;
  const badge = BADGE[status] || (pick ? (pick.offline ? "Offline" : "Online") : "No voice");
  const alts = Array.isArray(rec.alternatives) ? rec.alternatives.filter(Boolean) : [];
  const notUsed = [...(Array.isArray(rec.refused) ? rec.refused : []), ...(Array.isArray(rec.unverified) ? rec.unverified : [])].filter(Boolean);
  const facts = (Array.isArray(rec.justification) ? rec.justification : []).filter(Boolean);
  const copyBtn = el("button", { type: "button", class: "rec-copy", "aria-label": "Copy the " + name + " voice recommendation", text: "Copy" });
  copyBtn.addEventListener("click", async () => {
    const text = rec.copy_text || [name + " voice recommendation", pick ? pickLine(pick) : "No voice available yet", rec.explanation || "", ...facts].filter(Boolean).join("\n");
    const ok = await copyText(text);
    clearTimeout(copyBtn._recTimer);
    copyBtn.textContent = ok ? "Copied" : "Couldn't copy";
    copyBtn.classList.toggle("copied", ok);
    copyBtn.dataset.copyState = ok ? "copied" : "failed";
    announce(ok ? "Copied" : "Couldn't copy. Select the text and press Ctrl+C.");
    copyBtn._recTimer = setTimeout(() => { copyBtn.textContent = "Copy"; copyBtn.classList.remove("copied"); delete copyBtn.dataset.copyState; }, 1500);
  });
  // One Copy button per install command (pip, winget, brew), next to the command itself.
  const cmds = (pick && Array.isArray(pick.install_commands) ? pick.install_commands : []).filter((c) => c && c.command);
  const cmdRows = cmds.map((c) => {
    const b = el("button", { type: "button", class: "rec-cmd-copy", "aria-label": "Copy the install command: " + c.command, text: "Copy" });
    b.addEventListener("click", async () => {
      const ok = await copyText(c.command);
      clearTimeout(b._recTimer);
      b.textContent = ok ? "Copied" : "Couldn't copy";
      b.classList.toggle("copied", ok);
      b.dataset.copyState = ok ? "copied" : "failed";
      announce(ok ? "Copied" : "Couldn't copy. Select the text and press Ctrl+C.");
      b._recTimer = setTimeout(() => { b.textContent = "Copy"; b.classList.remove("copied"); delete b.dataset.copyState; }, 1500);
    });
    return el("div", { class: "rec-cmd" }, el("span", { class: "rec-cmd-label", text: c.label || "Install" }), el("code", { class: "rec-cmd-text", text: c.command }), b);
  });
  const details = (cls, summary, items) => items.length
    ? el("details", { class: cls }, el("summary", { text: summary }), el("ul", {}, items.map((t) => el("li", { text: t })))) : null;
  return el("article", { class: "rec-card", "data-code": lang.code || "", "data-status": status },
    el("header", { class: "rec-head" },
      el("span", { class: "rec-lang", text: name }),
      el("span", { class: "rec-badge rec-badge-" + badge.toLowerCase().replace(/\s+/g, "-"), text: badge })),
    el("p", { class: "rec-pick", text: pick ? pickLine(pick) : "No voice available yet" }),
    rec.explanation ? el("p", { class: "rec-why", text: rec.explanation }) : null,
    rec.nagri ? el("p", { class: "rec-nagri", text: rec.nagri }) : null,
    facts.length ? el("ul", { class: "rec-facts" }, facts.map((f) => el("li", { text: f }))) : null,
    cmdRows.length ? el("div", { class: "rec-cmds" }, cmdRows) : null,
    details("rec-alts", "Other options", alts.map((a) =>
      [a.engine_name, a.voice, a.licence, a.size_label, a.offline ? "Offline" : "Online"].filter(Boolean).join(" · ") + (a.reason ? " — " + a.reason : ""))),
    details("rec-refused", "Not used", notUsed.map((r) => (r.name || r.id || "") + (r.why ? " — " + r.why : ""))),
    copyBtn);
}

/** createLangPicker({languages, selected, onChange, label, max}) -> {root, get, set, focus, onUser}. */
export function createLangPicker({ languages = [], selected = [], onChange = () => {}, label = "Languages", max = 8, id = "langPick" } = {}) {
  const byCode = new Map(languages.map((l) => [l.code, l]));
  let sel = selected.filter((c) => byCode.has(c)).slice(0, max);
  let open = false, active = 0, query = "";
  const listId = id + "List";
  const chips = el("div", { class: "lp-chips" });
  const input = el("input", { type: "text", class: "lp-input", id: id + "Input", autocomplete: "off", spellcheck: "false", role: "combobox", "aria-autocomplete": "list",
    "aria-expanded": "false", "aria-controls": listId, "aria-label": label + ": type to search, for example Bangla, বাংলা or Sylheti", placeholder: "Add a language: Bangla, বাংলা, Sylheti, Hindi…" });
  const list = el("div", { class: "lp-list", id: listId, role: "listbox", "aria-multiselectable": "true", "aria-label": label, hidden: true });
  const cov = el("div", { class: "lp-cov", role: "group", "aria-label": "Who speaks each language" });
  const box = el("div", { class: "lp-box" }, chips, input);
  const root = el("div", { class: "lp", id }, box, list, cov);
  const api = { root, onUser: () => {} };

  const nameOf = (c) => { const l = byCode.get(c); return l ? shortName(l.name) : c; };
  const visible = () => {
    const q = norm(query.trim());
    return languages.filter((l) => !q || [l.name, l.native, l.code, ...(l.aliases || [])].some((x) => norm(x).includes(q)))
      .sort((a, b) => (sel.includes(b.code) - sel.includes(a.code)) || (["local", "fallback", "none"].indexOf(a.status) - ["local", "fallback", "none"].indexOf(b.status)));
  };
  const drawChips = () => {
    chips.replaceChildren(...sel.map((c, i) => {
      const l = byCode.get(c);
      return el("span", { class: "lp-chip", "data-code": c, title: l ? coverageText(l) : c },
        el("span", { class: "lp-chip-n", lang: l && l.script === "latin" ? undefined : c.split("-")[0], text: l ? l.native.split(" / ")[0] : c }),
        el("small", { text: nameOf(c) + (i === 0 && sel.length > 1 ? " · first" : "") }),
        el("button", { type: "button", class: "lp-x", "aria-label": "Remove " + nameOf(c), onclick: (e) => { e.stopPropagation(); toggle(c, true); } }, "×"));
    }));
    cov.replaceChildren(...sel.map((c) => {
      const l = byCode.get(c);
      return recommendationCard(l) || el("p", { class: "lp-cov-line lp-cov-" + (l ? l.status : "none") }, el("b", { text: nameOf(c) + ": " }), coverageText(l));
    }));
  };
  const drawList = () => {
    const rows = visible();
    active = Math.max(0, Math.min(active, rows.length - 1));
    list.replaceChildren(...(rows.length ? rows.map((l, i) => {
      const on = sel.includes(l.code); const [cls, txt] = STATUS[l.status] || STATUS.none;
      return el("div", { class: "lp-opt" + (i === active ? " act" : "") + (on ? " on" : ""), role: "option", id: id + "Opt" + i, "aria-selected": String(on), "data-code": l.code,
        onmousedown: (e) => e.preventDefault(), onclick: () => { toggle(l.code); input.focus(); } },
        el("span", { class: "lp-tick", "aria-hidden": "true", text: on ? "✓" : "" }),
        el("span", { class: "lp-nat", lang: l.script === "latin" ? undefined : l.code.split("-")[0], text: l.native }),
        el("span", { class: "lp-en", text: l.name }),
        el("span", { class: "pill " + cls, text: txt }));
    }) : [el("div", { class: "lp-none", text: "No language matches. Try another spelling." })]));
    input.setAttribute("aria-activedescendant", rows.length ? id + "Opt" + active : "");
    const a = list.querySelector(".act"); if (a && a.scrollIntoView) a.scrollIntoView({ block: "nearest" });
  };
  const setOpen = (v) => { open = v; list.hidden = !v; input.setAttribute("aria-expanded", String(v)); if (v) drawList(); };
  function toggle(code, fromChip = false) {
    const i = sel.indexOf(code);
    if (i >= 0) sel.splice(i, 1); else if (sel.length < max) sel.push(code); else return;
    query = ""; input.value = ""; drawChips(); if (open) drawList();
    api.onUser(); onChange(sel.slice());
  }
  input.addEventListener("focus", () => setOpen(true));
  input.addEventListener("input", () => { query = input.value; active = 0; setOpen(true); });
  input.addEventListener("keydown", (e) => {
    const rows = visible();
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); active = Math.min(rows.length - 1, active + 1); drawList(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); active = Math.max(0, active - 1); drawList(); }
    else if (e.key === "Enter" || (e.key === " " && !query)) { if (open && rows[active]) { e.preventDefault(); toggle(rows[active].code); } }
    else if (e.key === "Escape") { if (open) { e.preventDefault(); e.stopPropagation(); setOpen(false); } }
    else if (e.key === "Backspace" && !input.value && sel.length) toggle(sel[sel.length - 1], true);
  });
  box.addEventListener("click", () => input.focus());
  document.addEventListener("click", (e) => { if (open && !root.contains(e.target)) setOpen(false); });
  drawChips();
  return Object.assign(api, {
    get: () => sel.slice(),
    set: (codes, { silent = true } = {}) => { sel = codes.filter((c) => byCode.has(c)).slice(0, max); drawChips(); if (open) drawList(); if (!silent) onChange(sel.slice()); },
    focus: () => input.focus(),
    nameOf,
  });
}

/** The text of the "Detected: Bangla, English (change)" chip. */
export function detectedText(det, names) {
  const n = (c) => (names && names[c]) || c;
  if (!det || !det.languages || !det.languages.length) return "";
  const from = det.asked && det.asked.length ? "from your prompt" : "from the text";
  return "Detected: " + det.languages.map((c) => shortName(n(c))).join(", ") + " (" + from + ")";
}

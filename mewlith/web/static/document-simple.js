// @ts-check
/* Documents: say what you need, get a finished document, then ask for changes or edit the page directly.
   One draft per document, saved as you go. Document and PDF come from the same source as before; the advanced
   editor (#/documents/advanced) is still there for page styles, references and imported Office files. */
import { h, iconNode } from "./app-dom.js";
import { copyText } from "./copy.js";
import { mwConfirm, mwPrompt } from "./ui-kit.js";

const STARTERS = Object.freeze([
  ["file", "A report", "Write a report about "],
  ["mail", "A letter", "Write a letter to "],
  ["user", "A CV", "Write a CV for "],
  ["book", "An essay", "Write an essay on "],
  ["list", "Meeting notes", "Turn these notes into tidy meeting notes: "],
  ["idea", "A proposal", "Write a short proposal for "],
]);
const QUICK = Object.freeze(["Make it shorter", "Make it more formal", "Fix spelling and grammar", "Add a short summary at the top"]);
const FILE_TYPES = ".docx,.doc,.odt,.rtf,.pdf,.md,.txt,.csv,.xlsx,.xls,.pptx,.ppt";
/* Formats with a dedicated editor: edits are saved as a new copy in the same
   format and the original file is never modified. Legacy .doc/.xls/.ppt are
   convert-only and say so plainly. */
const FORMAT_EXTS = new Set(["docx", "txt", "md", "csv", "xlsx", "pptx", "pdf", "doc", "xls", "ppt"]);
const EDITOR_CARDS = Object.freeze([
  ["file", "Document", "Documents, text and notes", ".docx,.doc,.txt,.md,.odt,.rtf"],
  ["sheet", "Spreadsheet", "Spreadsheet and CSV tables", ".xlsx,.xls,.csv"],
  ["file", "Slides", "Slide presentations", ".pptx,.ppt"],
  ["file", "PDF", "Read and add pages", ".pdf"],
]);
const FORMAT_ASK_HINT = {
  docx: 'Try: replace "draft" with "final", or append paragraph: …',
  csv: "Try: set cell B2 to 42, or add row: Ada, 42, London",
  xlsx: "Try: set cell B2 to 42, or set cell Sheet1!B2 to =SUM(A1:A2)",
  pptx: "Try: set slide 2 title to Results, or add slide: Title | Body text",
  pdf: "PDF is append-only here. Try: append page: Correction — …",
  txt: "Try: append line: …", md: "Try: add heading 2: Details",
};
const MAX_CHARS = 120000;

/* ------------------------------------------------------------------ Markdown <-> page
   Only the small Markdown the document export understands: headings, paragraphs, bullet and numbered lists,
   tables, quotes, **bold**, *italic*, `code`, links and --- page breaks. Everything is escaped first. */
const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ESC[c]);

function inline(text) {
  let s = esc(text);
  s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (_m, t, u) => `<a href="${u}" target="_blank" rel="noopener">${t}</a>`);
  s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
  s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  // Gaps the person should fill in are real buttons: [Your name] and
  // {{name}} (not links, and not citations like [1]).
  s = s.replace(/\{\{\s*([^{}]{1,60}?)\s*\}\}/g,
    (_m, t) => `<button type="button" class="ds-fill" data-gap="${t}" aria-label="Gap to fill: ${t}">{{${t}}}</button>`);
  s = s.replace(/\[([^\]\n<>]{1,60})\](?!\()/g,
    (m, t) => (/^\d+$/.test(t.trim()) ? m
      : `<button type="button" class="ds-fill" data-gap="${t}" aria-label="Gap to fill: ${t}">[${t}]</button>`));
  return s;
}

export function markdownToHtml(markdown) {
  const lines = String(markdown || "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let para = [];
  const flush = () => { if (para.length) { out.push(`<p>${inline(para.join(" "))}</p>`); para = []; } };
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i], line = raw.trim();
    if (!line) { flush(); continue; }
    let m;
    if ((m = /^(#{1,6})\s+(.+)$/.exec(line))) { flush(); const n = Math.min(m[1].length, 4); out.push(`<h${n}>${inline(m[2])}</h${n}>`); continue; }
    if (line === "---" || line === "***" || line === "\\pagebreak") { flush(); out.push('<hr class="ds-break" contenteditable="false" data-label="Page break">'); continue; }
    if (line.startsWith(">")) { flush(); out.push(`<blockquote>${inline(line.replace(/^>\s?/, ""))}</blockquote>`); continue; }
    if (/^([-*+]|\d+[.)])\s+/.test(line)) {
      flush();
      const ordered = /^\d/.test(line);
      const tag = ordered ? "ol" : "ul";
      const items = [];
      while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
        const sub = /^\s{2,}/.test(lines[i]);
        const text = lines[i].replace(/^\s*([-*+]|\d+[.)])\s+/, "");
        if (sub && items.length) items[items.length - 1].kids.push(text); else items.push({ text, kids: [] });
        i++;
      }
      i--;
      out.push(`<${tag}>` + items.map((it) => `<li>${inline(it.text)}${it.kids.length ? "<ul>" + it.kids.map((k) => `<li>${inline(k)}</li>`).join("") + "</ul>" : ""}</li>`).join("") + `</${tag}>`);
      continue;
    }
    if (line.startsWith("|")) {
      flush();
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        const cells = lines[i].trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        if (!cells.every((c) => /^:?-{2,}:?$/.test(c))) rows.push(cells);
        i++;
      }
      i--;
      if (rows.length) {
        out.push("<table><tbody>" + rows.map((r, j) => "<tr>" + r.map((c) => (j === 0 ? `<th>${inline(c)}</th>` : `<td>${inline(c)}</td>`)).join("") + "</tr>").join("") + "</tbody></table>");
      }
      continue;
    }
    para.push(line);
  }
  flush();
  return out.join("") || "<p><br></p>";
}

function inlineToMd(node) {
  let s = "";
  for (const n of node.childNodes) {
    if (n.nodeType === 3) { s += n.textContent.replace(/\s+/g, " "); continue; }
    if (n.nodeType !== 1) continue;
    const el = /** @type {HTMLElement} */ (n);
    const tag = el.tagName;
    const inner = inlineToMd(el);
    if (tag === "BR") s += " ";
    else if (tag === "STRONG" || tag === "B") s += inner.trim() ? `**${inner.trim()}**` : "";
    else if (tag === "EM" || tag === "I") s += inner.trim() ? `*${inner.trim()}*` : "";
    else if (tag === "CODE") s += inner ? "`" + inner + "`" : "";
    else if (tag === "BUTTON" && el.classList.contains("ds-fill")) s += el.textContent;
    else if (tag === "A") { const href = el.getAttribute("href") || ""; s += /^https?:\/\//.test(href) ? `[${inner}](${href})` : inner; }
    else s += inner;
  }
  return s;
}

function listToMd(list, depth) {
  const ordered = list.tagName === "OL";
  const lines = [];
  let n = 1;
  for (const li of list.children) {
    if (li.tagName !== "LI") continue;
    const clone = /** @type {HTMLElement} */ (li.cloneNode(true));
    const kids = [...clone.querySelectorAll(":scope > ul, :scope > ol")];
    kids.forEach((k) => k.remove());
    const text = inlineToMd(clone).trim();
    if (text) lines.push(`${"  ".repeat(depth)}${ordered ? `${n++}.` : "-"} ${text}`);
    for (const k of li.querySelectorAll(":scope > ul, :scope > ol")) lines.push(...listToMd(k, Math.min(depth + 1, 2)));
  }
  return lines;
}

export function htmlToMarkdown(root) {
  const blocks = [];
  const walk = (parent) => {
    for (const n of parent.childNodes) {
      if (n.nodeType === 3) { const t = n.textContent.trim(); if (t) blocks.push(t); continue; }
      if (n.nodeType !== 1) continue;
      const el = /** @type {HTMLElement} */ (n);
      const tag = el.tagName;
      if (/^H[1-6]$/.test(tag)) { const t = inlineToMd(el).trim(); if (t) blocks.push(`${"#".repeat(+tag[1])} ${t}`); }
      else if (tag === "UL" || tag === "OL") { const l = listToMd(el, 0); if (l.length) blocks.push(l.join("\n")); }
      else if (tag === "BLOCKQUOTE") { const t = inlineToMd(el).trim(); if (t) blocks.push(`> ${t}`); }
      else if (tag === "HR") blocks.push("---");
      else if (tag === "TABLE") {
        const rows = [...el.querySelectorAll("tr")].map((tr) => [...tr.children].map((c) => inlineToMd(c).trim().replace(/\|/g, "/")));
        if (rows.length) {
          const width = Math.max(...rows.map((r) => r.length));
          const pad = (r) => r.concat(Array(width - r.length).fill(""));
          const md = [`| ${pad(rows[0]).join(" | ")} |`, `| ${Array(width).fill("---").join(" | ")} |`, ...rows.slice(1).map((r) => `| ${pad(r).join(" | ")} |`)];
          blocks.push(md.join("\n"));
        }
      } else if (tag === "DIV" && el.querySelector("p,h1,h2,h3,h4,ul,ol,table,blockquote,hr")) walk(el);
      else { const t = inlineToMd(el).trim(); if (t) blocks.push(t); }
    }
  };
  walk(root);
  return blocks.join("\n\n");
}

/* ------------------------------------------------------------------ helpers */
const MEW = () => {
  const t = document.createElement("template");
  t.innerHTML = '<svg viewBox="0 0 110 110" width="18" height="18" aria-hidden="true"><g transform="translate(5 8)" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path stroke-width="7.4" d="M15 45 L24 10 L42 22 Q50 20 58 22 L76 10 L85 45 Q89 58 82 69 Q77 80 65 85 L65 63 L50 75 L35 63 L35 85 Q23 80 18 69 Q11 58 15 45 Z"/><path stroke-width="5.2" d="M35 37 L44 44 L35 51 M52 51 H62"/></g></svg>';
  return t.content.firstElementChild;
};
const prettyName = (file) => file.replace(/\.document\.json$/, "").replace(/-[0-9a-f]{12}$/, "").replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase()) || "Untitled document";
const ago = (secs) => {
  const d = (secs * 1000 - Date.now()) / 1000;
  const rtf = new Intl.RelativeTimeFormat("en-GB", { numeric: "auto" });
  for (const [u, s] of /** @type {[Intl.RelativeTimeFormatUnit, number][]} */ ([["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]])) {
    if (Math.abs(d) >= s) return rtf.format(Math.round(d / s), u);
  }
  return "just now";
};
const autosize = (ta) => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 220) + "px"; };

/* ------------------------------------------------------------------ the screen */
let abort = new AbortController(); // page-wide listeners from the previous visit are removed on the next one

export async function mountSimpleDocuments({ api, toast, uploadFile }) {
  abort.abort(); abort = new AbortController();
  const view = document.getElementById("view");
  const title = document.getElementById("pageTitle");
  if (title) title.textContent = "Files";
  const doc = { path: /** @type {string|null} */ (null), name: "", markdown: "" };
  /** @type {{role:"user"|"assistant", text:string, error?:boolean, retry?:string, setup?:boolean}[]} */
  const thread = [];
  /** @type {{name:string, markdown:string}[]} */
  const undo = [], redo = [];
  /** Dedicated-format state: the copy being edited, pinned by hash. */
  let formatDoc = null; // {path, sha256, format, label, convert_only, convert_to, placeholders, note}
  const formatUndo = [], formatRedo = [];
  let busy = false, saveTimer = 0, editTimer = 0, burstTimer = 0, typingBurst = false;
  let lastRequest = "", pdfOk = true, mobilePane = "page", saveChain = Promise.resolve();

  const root = h("div", { class: "ds-root", "data-view": "start" });
  view.replaceChildren(root);
  view.focus({ preventScroll: true });

  /* ---------------- start view */
  const startInput = h("textarea", { class: "ds-input", rows: "3", id: "dsStartInput", maxlength: "4000",
    placeholder: "Describe it in a sentence or two. For example: a one-page cover letter for a junior designer role" });
  const startSend = h("button", { type: "button", class: "ds-send", "aria-label": "Write it" }, iconNode("arrow_up"));
  const fileInput = h("input", { type: "file", multiple: true, hidden: true });
  const queue = h("div", { class: "ds-queue", "aria-label": "Files you added" });
  const dropZone = h("button", { type: "button", class: "ds-drop" },
    iconNode("upload"), h("strong", null, "Drop files here, or tap to choose"),
    h("span", null, "Spreadsheet, document, slides, PDF, CSV, text — we spot the type and open the right editor. Even if the name ends in the wrong letters."));
  const attach = h("button", { type: "button", class: "ds-ghost" }, iconNode("clip"), h("span", null, "Choose files"));
  const recent = h("div", { class: "ds-recent", "aria-label": "Recent documents" });
  const start = h("section", { class: "ds-start", "aria-labelledby": "dsHello" },
    h("div", { class: "ds-start-inner" },
      h("h2", { id: "dsHello", class: "ds-hello" }, "All your files, one place"),
      h("p", { class: "ds-sub" }, "Drop any file in. We spot what it is and open the right editor — edit it yourself, or ask AI in plain words. Your original is never changed."),
      dropZone, queue,
      h("div", { class: "ds-composer ds-composer-big" },
        h("label", { class: "ds-sr", for: "dsStartInput" }, "What would you like to write?"),
        startInput,
        h("div", { class: "ds-composer-row" }, attach, fileInput, h("span", { class: "ds-grow" }), startSend)),
      h("p", { class: "ds-or" }, "Or start something new:"),
      h("nav", { class: "ds-sections", "aria-label": "Editors" },
        ...EDITOR_CARDS.map(([ic,label,sub,accept]) =>
          h("button", { type: "button", class: "ds-section", dataset: { accept } }, iconNode(ic),
            h("span", null, label), h("small", null, sub)))),
      h("div", { class: "ds-starters" },
        ...STARTERS.map(([ic, label, text]) => h("button", { type: "button", class: "ds-chip", dataset: { text } }, iconNode(ic), h("span", null, label)))),
      h("a", { class: "ds-ghost", href: "#/documents/advanced" }, iconNode("sliders"), h("span", null, "Advanced editor")),
      recent));

  /* ---------------- work view */
  const nameInput = h("input", { class: "ds-name", id: "dsName", maxlength: "100", "aria-label": "Document name", placeholder: "Untitled document" });
  const saved = h("span", { class: "ds-saved", role: "status", "aria-live": "polite" }, "");
  const undoBtn = h("button", { type: "button", class: "ds-icon-btn", "aria-label": "Undo the last change", title: "Undo (Ctrl+Z)", disabled: true }, iconNode("back"));
  const redoBtn = h("button", { type: "button", class: "ds-icon-btn", "aria-label": "Redo the change you undid", title: "Redo (Ctrl+Shift+Z)", disabled: true }, iconNode("forward"));
  const gapPill = h("button", { type: "button", class: "ds-gap-pill", hidden: true }, "");
  const copyBtn = h("button", { type: "button", class: "ds-btn", title: "Copy the whole document" }, iconNode("copy"), h("span", null, "Copy"));
  const sizeBtn = h("button", { type: "button", class: "ds-btn", title: "Text size" }, h("span", null, "Text size"));
  const dlBtn = h("button", { type: "button", class: "ds-btn ds-primary", "aria-haspopup": "menu", "aria-expanded": "false" }, iconNode("download"), h("span", null, "Download"));
  const dlMenu = h("div", { class: "ds-menu", role: "menu", hidden: true },
    h("button", { type: "button", role: "menuitem", dataset: { fmt: "docx" } }, iconNode("file"), h("span", null, "Document"), h("small", null, ".docx")),
    h("button", { type: "button", role: "menuitem", dataset: { fmt: "pdf" } }, iconNode("file"), h("span", null, "PDF"), h("small", null, ".pdf")),
    h("button", { type: "button", role: "menuitem", dataset: { fmt: "md" } }, iconNode("file"), h("span", null, "Markdown"), h("small", null, ".md")),
    h("button", { type: "button", role: "menuitem", dataset: { fmt: "txt" } }, iconNode("file"), h("span", null, "Plain text"), h("small", null, ".txt")),
    h("button", { type: "button", role: "menuitem", dataset: { fmt: "csv" } }, iconNode("file"), h("span", null, "Spreadsheet (CSV)"), h("small", null, ".csv")),
    h("button", { type: "button", role: "menuitem", dataset: { fmt: "xlsx" } }, iconNode("file"), h("span", null, "Spreadsheet"), h("small", null, ".xlsx")),
    h("button", { type: "button", role: "menuitem", dataset: { fmt: "pptx" } }, iconNode("file"), h("span", null, "Slides"), h("small", null, ".pptx")));
  const moreBtn = h("button", { type: "button", class: "ds-icon-btn", "aria-label": "More", title: "More", "aria-haspopup": "menu", "aria-expanded": "false" }, iconNode("more"));
  const moreMenu = h("div", { class: "ds-menu ds-menu-right", role: "menu", hidden: true },
    h("button", { type: "button", role: "menuitem", dataset: { act: "new" } }, iconNode("plus"), h("span", null, "New document")),
    h("button", { type: "button", role: "menuitem", dataset: { act: "file" } }, iconNode("upload"), h("span", null, "Start from a file")),
    h("button", { type: "button", role: "menuitem", dataset: { act: "advanced" } }, iconNode("sliders"), h("span", null, "Advanced editor"), h("small", null, "page styles, references")));
  const page = h("article", { class: "ds-page", contenteditable: "true", spellcheck: "true", "aria-label": "Your document. Click to edit." });
  const pageHint = h("p", { class: "ds-page-hint" }, "Click anywhere on the page to edit it yourself. Highlighted bits are for you to fill in.");
  const pageWrap = h("div", { class: "ds-canvas" }, pageHint, h("div", { class: "ds-paper" }, page));
  const log = h("div", { class: "ds-log", role: "log", "aria-live": "polite", "aria-label": "Conversation" });
  const askInput = h("textarea", { class: "ds-input", rows: "1", id: "dsAskInput", maxlength: "4000", placeholder: "Ask for a change, like “add a section on costs”" });
  const askSend = h("button", { type: "button", class: "ds-send", "aria-label": "Send" }, iconNode("arrow_up"));
  const quick = h("div", { class: "ds-quick" }, ...QUICK.map((q) => h("button", { type: "button", class: "ds-chip ds-chip-sm", dataset: { quick: q } }, q)));
  const toggle = h("div", { class: "ds-toggle", role: "group", "aria-label": "Show" },
    h("button", { type: "button", "aria-pressed": "false", dataset: { pane: "chat" } }, "Chat"),
    h("button", { type: "button", "aria-pressed": "true", dataset: { pane: "page" } }, "Document"));
  /* Dedicated format editor panel (docx/csv/xlsx/pptx/pdf, legacy convert-only). */
  const fmtTitle = h("h3", { class: "ds-fmt-title" }, "");
  const fmtNote = h("p", { class: "ds-fmt-note" }, "");
  const fmtGaps = h("div", { class: "ds-fmt-gaps" });
  const fmtAsk = h("input", { class: "ds-fmt-ask", maxlength: "4000", "aria-label": "Ask for a change to this file" });
  const fmtAskBtn = h("button", { type: "button", class: "ds-btn ds-primary" }, "Ask AI");
  const fmtManual = h("div", { class: "ds-manual", "aria-label": "Edit it yourself" });
  const fmtCheckBtn = h("button", { type: "button", class: "ds-btn" }, iconNode("check"), h("span", null, "Check before sharing"));
  const fmtDlBtn = h("button", { type: "button", class: "ds-btn" }, iconNode("download"), h("span", null, "Download my copy"));
  const fmtChecks = h("ul", { class: "ds-fmt-checks", "aria-live": "polite" });
  const fmtPanel = h("section", { class: "ds-fmt", hidden: true, "aria-label": "Edit this file in its own format" },
    fmtTitle, fmtNote, fmtManual, fmtGaps,
    h("p", { class: "ds-fmt-note" }, "Or ask AI in plain words:"),
    h("div", { class: "ds-fmt-row" }, fmtAsk, fmtAskBtn),
    h("div", { class: "ds-fmt-row" }, fmtCheckBtn, fmtDlBtn),
    fmtChecks);
  const work = h("section", { class: "ds-work", "aria-label": "Document" },
    h("aside", { class: "ds-side" }, log,
      h("div", { class: "ds-side-foot" }, quick,
        h("div", { class: "ds-composer" },
          h("label", { class: "ds-sr", for: "dsAskInput" }, "Ask for a change"),
          askInput, h("div", { class: "ds-composer-row" }, h("span", { class: "ds-grow" }), askSend)))),
    h("div", { class: "ds-main" },
      h("header", { class: "ds-bar" }, toggle, nameInput, saved, gapPill, h("span", { class: "ds-grow" }), undoBtn, redoBtn, copyBtn, sizeBtn,
        h("div", { class: "ds-pop" }, dlBtn, dlMenu), h("div", { class: "ds-pop" }, moreBtn, moreMenu)),
      fmtPanel, pageWrap));
  root.append(start, work);

  /* ---------------- rendering */
  function show(which) { root.dataset.view = which; if (which === "work") setPane(mobilePane); }
  function setPane(p) {
    mobilePane = p; root.dataset.pane = p;
    for (const b of toggle.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.pane === p));
  }
  function renderPage() { (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(page, markdownToHtml(doc.markdown)) : (page.textContent = '')); refreshGaps(); } // allowlisted: every text run is escaped in markdownToHtml
  function refreshGaps() {
    const gaps = page.querySelectorAll("button.ds-fill").length;
    gapPill.hidden = gaps === 0;
    gapPill.textContent = gaps === 1 ? "1 gap to fill — next" : `${gaps} gaps to fill — next`;
  }
  function gapCount() { return page.querySelectorAll("button.ds-fill").length; }
  function renderLog() {
    log.replaceChildren(...thread.map((m) => {
      if (m.role === "user") return h("div", { class: "ds-msg ds-user" }, h("p", null, m.text));
      const body = h("div", { class: "ds-msg-body" }, h("p", null, m.text));
      if (m.setup) body.append(h("a", { class: "ds-btn", href: "#/settings" }, "Set up AI"));
      if (m.retry) body.append(h("button", { type: "button", class: "ds-btn", dataset: { retry: m.retry } }, "Try again"));
      return h("div", { class: "ds-msg ds-ai" + (m.error ? " ds-error" : "") }, h("span", { class: "ds-avatar", "aria-hidden": "true" }, MEW()), body);
    }));
    if (busy) log.append(h("div", { class: "ds-msg ds-ai ds-thinking" }, h("span", { class: "ds-avatar", "aria-hidden": "true" }, MEW()),
      h("div", { class: "ds-msg-body" }, h("p", null, doc.markdown ? "Making your changes" : "Writing your document"), h("span", { class: "ds-dots", "aria-hidden": "true" }, h("i"), h("i"), h("i")))));
    log.scrollTop = log.scrollHeight;
  }
  function setBusy(on) {
    busy = on;
    root.classList.toggle("ds-busy", on);
    root.setAttribute("aria-busy", String(on));
    page.setAttribute("contenteditable", on || formatDoc ? "false" : "true");
    for (const b of [askSend, startSend, dlBtn, moreBtn, copyBtn, sizeBtn, nameInput, fmtAskBtn, fmtCheckBtn, fmtDlBtn,
                     ...quick.querySelectorAll("button")]) /** @type {HTMLButtonElement} */ (b).disabled = on;
    refreshHistory();
    renderLog();
  }
  function setSaved(text) { saved.textContent = text; }
  function refreshHistory() {
    const canUndo = formatDoc ? formatUndo.length : undo.length;
    const canRedo = formatDoc ? formatRedo.length : redo.length;
    /** @type {HTMLButtonElement} */ (undoBtn).disabled = !canUndo || busy;
    /** @type {HTMLButtonElement} */ (redoBtn).disabled = !canRedo || busy;
  }
  const refreshUndo = refreshHistory;
  /* One history for AI changes and direct typing alike. */
  function pushHistory() {
    const top = undo[undo.length - 1];
    if (top && top.markdown === doc.markdown && top.name === doc.name) return;
    undo.push({ name: doc.name, markdown: doc.markdown });
    if (undo.length > 50) undo.shift();
    redo.length = 0;
    refreshHistory();
  }
  function syncFromPage() {
    if (!formatDoc && page.getAttribute("contenteditable") === "true")
      doc.markdown = htmlToMarkdown(page).slice(0, MAX_CHARS);
  }
  /* Flush typed text before ask/download/copy/undo so nothing is stale. */
  async function flush() {
    clearTimeout(editTimer); clearTimeout(saveTimer);
    syncFromPage(); refreshGaps();
    if (!formatDoc) await save();
  }

  /* ---------------- saving */
  function scheduleSave(now = false) {
    clearTimeout(saveTimer);
    setSaved("Saving…");
    saveTimer = window.setTimeout(save, now ? 0 : 900);
  }
  function save() { saveChain = saveChain.then(doSave, doSave); return saveChain; }
  async function doSave() {
    if (formatDoc) { setSaved("Original preserved"); return; }
    if (!doc.markdown.trim()) { setSaved(""); return; }
    try {
      const r = await api("/api/documents/write/save", { name: doc.name || "Untitled document", markdown: doc.markdown.slice(0, MAX_CHARS), path: doc.path });
      doc.path = r.path;
      setSaved("Saved");
    } catch (e) {
      if (doc.path && e.status === 409) { doc.path = null; return doSave(); }
      setSaved("Not saved");
      toast("Couldn't save: " + e.message, "bad");
    }
  }

  /* ---------------- talking to the AI */
  function historyForAI() {
    return thread.filter((m) => !m.error).slice(-8).map((m) => ({ role: m.role, content: m.text.slice(0, 2000) }));
  }
  async function ask(request) {
    request = request.trim();
    if (!request || busy) return;
    if (formatDoc) { // AI ask edits the file itself, in its own format
      thread.push({ role: "user", text: request }); renderLog();
      fmtAsk.value = request; return applyFormatAsk();
    }
    lastRequest = request;
    await flush();
    const history = historyForAI();
    thread.push({ role: "user", text: request });
    show("work");
    if (!doc.markdown) { root.classList.add("ds-first"); page.replaceChildren(); }
    setBusy(true);
    try {
      const r = await api("/api/documents/write/ai", { request, markdown: doc.markdown || null, name: doc.name || null, history });
      if (doc.markdown) pushHistory();
      doc.markdown = r.markdown;
      if (!doc.name && r.title) doc.name = r.title;
      nameInput.value = doc.name;
      thread.push({ role: "assistant", text: r.note || "Done. Tell me if you'd like anything changed." });
      renderPage();
      page.classList.remove("ds-appear"); void page.offsetWidth; page.classList.add("ds-appear");
      setPane("page"); // on a phone, show the result
      scheduleSave(true);
    } catch (e) {
      const code = e.data?.detail?.code;
      if (code === "no_ai") thread.push({ role: "assistant", error: true, setup: true, text: "There's no AI set up yet, so I can't write this. Set one up and try again; it only takes a minute." });
      else thread.push({ role: "assistant", error: true, retry: request, text: e.message || "Something went wrong. Please try again." });
      if (!doc.markdown) (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(page, markdownToHtml("")) : (page.textContent = ''));
    } finally {
      root.classList.remove("ds-first");
      setBusy(false);
      refreshUndo();
    }
  }

  /* ---------------- files and opening */

  /* Edit-it-yourself controls, plain labels, one job each. Spreadsheet
     keeps the good parts of the full studio: a tappable grid, sheet names,
     undo above; the full grid (sort, filter, styles) is one tap away. */
  function manualField(label, placeholder) {
    const input = h("input", { class: "ds-manual-input", maxlength: "500",
      "aria-label": label, placeholder });
    return { wrap: h("label", { class: "ds-manual-field" }, h("span", null, label), input), input };
  }
  function manualRow(buttonLabel, fields, build) {
    const btn = h("button", { type: "button", class: "ds-btn" }, buttonLabel);
    btn.addEventListener("click", () => {
      const values = fields.map((f) => f.input.value.trim());
      if (values.some((v) => !v)) { toast("Fill in the boxes first.", "bad"); return; }
      const op = build(values);
      if (op) applyFormatOp(op);
    });
    return h("div", { class: "ds-manual-row" }, ...fields.map((f) => f.wrap), btn);
  }
  function renderManual() {
    fmtManual.replaceChildren();
    if (!formatDoc || formatDoc.convert_only) return;
    const f = formatDoc.format, info = formatDoc.inspect || {};
    fmtManual.append(h("p", { class: "ds-fmt-note" }, "Edit it yourself:"));
    if (f === "xlsx" || f === "csv") {
      if (f === "xlsx" && (info.sheet_names || []).length)
        fmtManual.append(h("p", { class: "ds-fmt-note" },
          "Sheets: " + info.sheet_names.join(", ") + ". Tap a box in the table to pick it."));
      const cell = manualField("Box (like B2)", "B2");
      const value = manualField("New value", "42 or =SUM(A1:A2)");
      fmtManual.append(manualRow("Change this box", [cell, value],
        ([c, v]) => ({ type: "set_cell", cell: c.toUpperCase(), value: v })));
      const row = manualField("New row (separate with commas)", "Ada, 42, London");
      fmtManual.append(manualRow("Add row at the end", [row],
        ([v]) => ({ type: "append_row", values: v.split(",").map((x) => x.trim()) })));
      // Tappable grid preview (first sheet / csv header+rows).
      const cells = f === "xlsx" ? (info.sheets?.[0]?.cells || {}) : null;
      if (cells && Object.keys(cells).length) {
        const refs = Object.keys(cells).sort().slice(0, 60);
        const grid = h("div", { class: "ds-grid", role: "group", "aria-label": "Tap a box to edit it" },
          ...refs.map((ref) => {
            const b = h("button", { type: "button", class: "ds-cell" },
              h("small", null, ref), h("span", null, String(cells[ref] ?? "")));
            b.addEventListener("click", () => { cell.input.value = ref;
              value.input.value = String(cells[ref] ?? ""); value.input.focus(); });
            return b;
          }));
        fmtManual.append(grid);
      }
      if (f === "xlsx") {
        const full = h("button", { type: "button", class: "ds-btn" },
          "Open the full spreadsheet grid (sort, filter, styles)");
        full.addEventListener("click", () => { location.hash = "#/spreadsheets"; });
        fmtManual.append(full);
      }
    } else if (f === "pptx") {
      const num = manualField("Slide number", "1");
      const title = manualField("New title", "Results");
      fmtManual.append(manualRow("Change slide title", [num, title],
        ([n, t]) => Number.isInteger(+n) && +n > 0
          ? { type: "set_slide_title", slide: +n, text: t }
          : (toast("Slide number must be 1, 2, 3…", "bad"), null)));
      const t2 = manualField("New slide title", "Next steps");
      const body = manualField("Words on the slide", "Ship it");
      fmtManual.append(manualRow("Add a slide", [t2, body],
        ([t, b]) => ({ type: "add_slide", title: t, body: b })));
      if ((info.slides || []).length)
        fmtManual.append(h("p", { class: "ds-fmt-note" },
          info.slides.map((sl) => `${sl.number}. ${sl.title || "(no title)"}`).join("  ·  ")));
    } else if (f === "pdf") {
      fmtManual.append(h("p", { class: "ds-fmt-note" },
        `${info.pages || "?"} page(s). Original pages stay exactly as they are; you add a new page at the end.`));
      const text = manualField("Words for the new page", "Correction: …");
      fmtManual.append(manualRow("Add page at the end", [text],
        ([t]) => ({ type: "append_page", text: t })));
    } else { // docx, txt, md
      const find = manualField("Find these words", "draft");
      const repl = manualField("Change to", "final");
      fmtManual.append(manualRow("Replace everywhere", [find, repl],
        ([a, b]) => ({ type: "replace_text", find: a, replace: b })));
      const add = manualField(f === "md" ? "New heading" : "Add at the end", "Summary");
      fmtManual.append(manualRow(f === "md" ? "Add heading" : "Add paragraph", [add],
        ([t]) => f === "md" ? { type: "append_heading", text: t, level: 2 }
                            : { type: "append_paragraph", text: t }));
    }
  }
  function renderFormatPanel() {
    fmtPanel.hidden = !formatDoc;
    root.classList.toggle("ds-format", !!formatDoc);
    if (!formatDoc) return;
    const f = formatDoc;
    fmtTitle.textContent = `${f.editor_label || "Editor"} — ${f.label} (.${f.format})`;
    renderManual();
    const quickAsks = { xlsx: ["set cell B2 to 42", "add row: Ada, 42, London"],
      csv: ["set cell B2 to 42", "add row: Ada, 42, London"],
      pptx: ["set slide 1 title to Results", "add slide: Next steps | Ship it"],
      pdf: ["append page: Correction: …"],
      docx: ['replace "draft" with "final"', "append paragraph: Thank you."],
      txt: ["append line: Thank you."], md: ["add heading 2: Details"] }[f.format] || QUICK;
    quick.replaceChildren(...quickAsks.map((q) =>
      h("button", { type: "button", class: "ds-chip ds-chip-sm", dataset: { quick: q } }, q)));
    fmtNote.textContent = f.convert_only
      ? `This is a legacy file and is convert-only here: convert a copy to .${f.convert_to} first, then edit that copy. Your original .${f.format} is never modified.`
      : `${f.note || ""} Every change is saved as a new copy; your original file is never modified. The page below is a reading copy.`;
    fmtAsk.placeholder = FORMAT_ASK_HINT[f.format] || "Ask for a change";
    fmtAsk.disabled = fmtAskBtn.disabled = !!f.convert_only || busy;
    fmtGaps.replaceChildren(...(f.placeholders || []).map((name) => {
      const input = h("input", { maxlength: "500", "aria-label": `Fill in ${name}`, placeholder: name });
      const btn = h("button", { type: "button", class: "ds-btn ds-btn-sm" }, "Fill");
      btn.addEventListener("click", () => {
        if (input.value.trim()) applyFormatOp({ type: "fill_placeholders", values: { [name]: input.value.trim() } });
      });
      return h("div", { class: "ds-fmt-gap" }, h("span", null, `{{${name}}}`), input, btn);
    }));
    if ((f.placeholders || []).length)
      fmtGaps.prepend(h("p", { class: "ds-fmt-note" }, "Gaps to fill in this file:"));
  }
  function showChecks(check) {
    fmtChecks.replaceChildren(...(check.checks || []).map((c) =>
      h("li", { class: "ds-check-" + c.status }, `${c.status === "pass" ? "✓" : c.status === "warn" ? "!" : "✕"} ${c.name} — ${c.detail}`)));
    toast(check.ok ? "Ready to share." : "Not ready to share yet — see the checks.", check.ok ? undefined : "bad");
  }
  async function applyFormatAsk() {
    const askText = fmtAsk.value.trim();
    if (!askText || !formatDoc || busy) return;
    fmtAsk.value = "";
    await applyFormatOp(null, askText);
  }
  async function applyFormatOp(op, askText) {
    if (!formatDoc || busy) return;
    setBusy(true);
    try {
      const r = await api("/api/documents/edit/apply",
        { path: formatDoc.path, sha256: formatDoc.sha256, ...(askText ? { ask: askText } : { op }) });
      formatUndo.push({ ...formatDoc });
      formatRedo.length = 0;
      formatDoc = { path: r.path, sha256: r.sha256, format: r.format, label: r.label, note: r.note,
                    convert_only: r.convert_only, convert_to: r.convert_to, placeholders: r.placeholders,
                    editor_label: r.editor_label, inspect: r.inspect, detection: r.detection };
      thread.push({ role: "assistant", text: r.message });
      showChecks(r.publish_check);
      await refreshFormatPreview();
    } catch (e) {
      thread.push({ role: "assistant", error: true, text: e.message || "That change could not be made." });
    } finally { setBusy(false); renderFormatPanel(); renderLog(); refreshHistory(); }
  }
  async function refreshFormatPreview() {
    if (!formatDoc) return;
    const info = formatDoc.inspect || {};
    if (typeof info.text === "string" && info.text) doc.markdown = info.text.slice(0, MAX_CHARS);
    else if (Array.isArray(info.slides))
      doc.markdown = info.slides.map((sl) => `## ${sl.title || "Slide " + sl.number}\n\n${sl.text || ""}`).join("\n\n");
    else if (Array.isArray(info.sheets))
      doc.markdown = info.sheets.map((sh) => `## ${sh.name}\n\n` +
        Object.entries(sh.cells || {}).map(([k, v]) => `- ${k}: ${v}`).join("\n")).join("\n\n");
    else try {
      const d = await api("/api/documents/open?path=" + encodeURIComponent(formatDoc.path));
      doc.markdown = String(d.markdown ?? d.extracted_text ?? "").slice(0, MAX_CHARS);
    } catch { /* keep the previous reading copy */ }
    renderPage();
  }
  async function openFormat(path, fallbackName, preloaded) {
    const r = preloaded || await api("/api/documents/edit/inspect", { path });
    resetDoc();
    formatDoc = { path: r.path, sha256: r.sha256, format: r.format, label: r.label, note: r.note,
                  convert_only: r.convert_only, convert_to: r.convert_to, placeholders: r.placeholders,
                    editor_label: r.editor_label, inspect: r.inspect, detection: r.detection };
    doc.name = (fallbackName || r.name || "").replace(/\.[a-z0-9]+$/i, "");
    nameInput.value = doc.name;
    await refreshFormatPreview();
    if (!doc.markdown) doc.markdown = r.convert_only
      ? `This legacy .${r.format} file is convert-only here. Convert a copy to .${r.convert_to} first, then edit that copy.`
      : "";
    thread.push({ role: "assistant", text: r.message });
    renderPage(); renderLog(); renderFormatPanel(); show("work"); refreshHistory();
    page.setAttribute("contenteditable", "false");
    setSaved("Original preserved");
  }
  async function openPath(path, fallbackName) {
    // Spot the real type first (magic bytes, not just the name) so a file
    // with the wrong ending still lands in the right editor.
    if (!path.endsWith(".document.json")) {
      try {
        const r = await api("/api/documents/edit/inspect", { path });
        return openFormat(path, fallbackName, r);
      } catch (e) {
        if (e.status !== 422) throw e;
        // Not a format we edit directly: fall through to a reading copy.
      }
    }
    const d = await api("/api/documents/open?path=" + encodeURIComponent(path));
    resetDoc();
    if (d.editable && typeof d.markdown === "string") {
      doc.markdown = d.markdown;
      doc.name = d.name || fallbackName || "";
      doc.path = d.kind === "draft" ? d.path : null; // an imported .md or .txt is copied into a new draft
    } else {
      doc.markdown = String(d.extracted_text || "").slice(0, MAX_CHARS);
      doc.name = (fallbackName || d.name || "").replace(/\.[a-z0-9]+$/i, "");
      thread.push({ role: "assistant", text: "I've made an editable copy of your file. Your original stays exactly as it was. What would you like me to do with it?" });
    }
    nameInput.value = doc.name;
    renderPage(); renderLog(); show("work");
    if (!doc.path) scheduleSave(true);
  }
  async function fromFiles(files) {
    const list = [...(files || [])].filter(Boolean);
    if (!list.length) return;
    const pending = startInput.value.trim();
    let first = true;
    for (const file of list) {
      try {
        toast("Opening " + file.name + "…");
        const item = await uploadFile(file, "uploads");
        // Ask the server what it really is, then show it in the queue.
        let label = file.name;
        try {
          const r = await api("/api/documents/edit/inspect", { path: item.path });
          label = `${file.name} → ${r.editor_label}` +
            (r.detection?.mismatch ? ` (really .${r.format})` : "");
        } catch { label = file.name + " → reading copy"; }
        const chip = h("button", { type: "button", class: "ds-queue-item" }, label);
        chip.addEventListener("click", () => openPath(item.path, file.name)
          .catch((e) => toast(file.name + ": " + e.message, "bad")));
        queue.append(chip);
        if (first) {
          first = false;
          await openPath(item.path, file.name);
          if (pending) { startInput.value = "";
            if (formatDoc) { fmtAsk.value = pending; applyFormatAsk(); } else ask(pending); }
        }
      } catch (e) { toast(file.name + ": " + e.message, "bad"); }
    }
    if (list.length > 1) toast("First file is open. The rest are in your list on the Files page.");
  }
  const fromFile = (file) => fromFiles(file ? [file] : []);
  function resetDoc() {
    doc.path = null; doc.name = ""; doc.markdown = "";
    formatDoc = null; formatUndo.length = 0; formatRedo.length = 0;
    thread.length = 0; undo.length = 0; redo.length = 0; refreshHistory(); renderFormatPanel();
    page.setAttribute("contenteditable", "true");
    nameInput.value = ""; setSaved("");
  }
  async function loadRecent() {
    try {
      const r = await api("/api/documents/list");
      pdfOk = r.libreoffice !== false;
      const drafts = (r.documents || []).filter((d) => d.kind === "draft").slice(0, 6);
      if (!drafts.length) { recent.replaceChildren(); return; }
      recent.replaceChildren(h("h3", null, "Pick up where you left off"),
        h("div", { class: "ds-recent-list" }, ...drafts.map((d) => h("button", { type: "button", class: "ds-recent-item", dataset: { path: d.path } },
          iconNode("file"), h("span", { class: "ds-recent-name" }, prettyName(d.name)), h("span", { class: "ds-recent-time" }, ago(d.mtime))))));
    } catch { recent.replaceChildren(); }
  }

  function downloadBlob(text, filename, type) {
    const a = h("a", { href: URL.createObjectURL(new Blob([text], { type })), download: filename });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }
  function markdownToCsv(markdown) {
    const rows = [];
    for (const line of markdown.split("\n")) {
      const t = line.trim();
      if (!t.startsWith("|")) { if (rows.length) break; continue; }
      const cells = t.replace(/^\||\|$/g, "").split("|").map((c) => c.trim().replace(/\*\*|\*/g, ""));
      if (!cells.every((c) => /^:?-{2,}:?$/.test(c))) rows.push(cells);
    }
    const escCell = (c) => (/[",\n]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c);
    if (rows.length) return rows.map((r) => r.map(escCell).join(",")).join("\n") + "\n";
    return markdown.split("\n").filter((l) => l.trim()).map((l) => escCell(l.replace(/^#+\s*/, ""))).join("\n") + "\n";
  }
  async function download(fmt) {
    closeMenus();
    await flush();
    if (formatDoc && fmt === formatDoc.format) return downloadFormatCopy();
    if (!doc.markdown.trim()) { toast("There's nothing to download yet.", "bad"); return; }
    const gaps = gapCount();
    if (gaps && !(await mwConfirm(`${gaps} gap${gaps === 1 ? " is" : "s are"} still unfilled. Download anyway?`))) {
      page.querySelector("button.ds-fill")?.focus();
      return;
    }
    const base = (doc.name || "Untitled document").replace(/[\\/:*?"<>|]/g, "").trim() || "document";
    if (fmt === "md") return downloadBlob(doc.markdown, base + ".md", "text/markdown");
    if (fmt === "txt") return downloadBlob(page.innerText.trim() + "\n", base + ".txt", "text/plain");
    if (fmt === "csv") return downloadBlob(markdownToCsv(doc.markdown), base + ".csv", "text/csv");
    if (fmt === "pdf" && !pdfOk) { toast("PDF needs LibreOffice on this computer. The document download works now.", "bad"); return; }
    setSaved(fmt === "pdf" ? "Making your PDF…" : "Making your file…");
    try {
      const r = (fmt === "xlsx" || fmt === "pptx")
        ? await api("/api/documents/create", { name: doc.name || "Untitled document", format: fmt, markdown: doc.markdown })
        : await api("/api/documents/export", { name: doc.name || "Untitled document", markdown: doc.markdown, format: fmt });
      const a = h("a", { href: "/api/files/download?path=" + encodeURIComponent(r.path), download: "" });
      document.body.append(a); a.click(); a.remove();
      setSaved("Downloaded");
    } catch (e) {
      setSaved("");
      toast(e.status === 501 ? "PDF needs LibreOffice on this computer. The document download works now."
        : fmt === "xlsx" ? "A spreadsheet needs a table in the document first. " + e.message
        : "Couldn't make the file: " + e.message, "bad");
    }
  }
  async function downloadFormatCopy() {
    if (!formatDoc) return;
    try {
      const check = await api("/api/documents/edit/check",
        { path: formatDoc.path, sha256: formatDoc.sha256, publish: true });
      showChecks(check);
      if (!check.ok && !(await mwConfirm("The publish checks above are not all passing. Download this copy anyway?"))) return;
    } catch (e) { toast(e.message, "bad"); return; }
    const a = h("a", { href: "/api/files/download?path=" + encodeURIComponent(formatDoc.path), download: "" });
    document.body.append(a); a.click(); a.remove();
    setSaved("Downloaded");
  }
  async function copyDocument() {
    await flush();
    const plain = page.innerText.trim();
    if (!plain) { toast("There's nothing to copy yet.", "bad"); return; }
    const gaps = gapCount();
    if (gaps && !(await mwConfirm(`${gaps} gap${gaps === 1 ? " is" : "s are"} still unfilled. Copy anyway?`))) return;
    try {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([page.innerHTML], { type: "text/html" }),
        "text/plain": new Blob([plain], { type: "text/plain" }),
      })]);
    } catch { if (!(await copyText(plain))) { toast("Couldn't copy. Select the text and press Ctrl+C.", "bad"); return; } }
    toast("Copied");
  }

  /* ---------------- menus */
  function closeMenus(returnFocus = false) {
    for (const [b, m] of [[dlBtn, dlMenu], [moreBtn, moreMenu]]) {
      if (returnFocus && !m.hidden) b.focus();
      m.hidden = true; b.setAttribute("aria-expanded", "false");
    }
  }
  for (const menu of [dlMenu, moreMenu]) menu.addEventListener("keydown", (e) => {
    const items = [...menu.querySelectorAll("button")];
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length]?.focus(); }
    else if (e.key === "Escape") { e.preventDefault(); closeMenus(true); }
  });
  function toggleMenu(b, m) {
    const open = m.hidden;
    closeMenus();
    if (open) { m.hidden = false; b.setAttribute("aria-expanded", "true"); /** @type {HTMLElement} */ (m.querySelector("button"))?.focus(); }
  }

  /* ---------------- events */
  const enterSends = (ta, fn) => ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); fn(); }
  });
  const sendStart = () => { const v = startInput.value; if (v.trim()) { startInput.value = ""; resetDoc(); ask(v); } };
  const sendAsk = () => { const v = askInput.value; if (v.trim()) { askInput.value = ""; autosize(askInput); ask(v); } };
  enterSends(startInput, sendStart); enterSends(askInput, sendAsk);
  startSend.addEventListener("click", sendStart); askSend.addEventListener("click", sendAsk);
  startInput.addEventListener("input", () => autosize(startInput)); askInput.addEventListener("input", () => autosize(askInput));
  start.querySelector(".ds-starters").addEventListener("click", (e) => {
    const b = /** @type {HTMLElement} */ (e.target).closest("[data-text]"); if (!b) return;
    startInput.value = b.dataset.text; startInput.focus(); startInput.setSelectionRange(startInput.value.length, startInput.value.length); autosize(startInput);
  });
  recent.addEventListener("click", async (e) => {
    const b = /** @type {HTMLElement} */ (e.target).closest("[data-path]"); if (!b) return;
    try { await openPath(b.dataset.path, b.querySelector(".ds-recent-name")?.textContent || ""); } catch (err) { toast(err.message, "bad"); }
  });
  attach.addEventListener("click", () => { fileInput.accept = ""; fileInput.click(); });
  dropZone.addEventListener("click", () => { fileInput.accept = ""; fileInput.click(); });
  start.querySelector(".ds-sections").addEventListener("click", (e) => {
    const b = e.target.closest("[data-accept]"); if (!b) return;
    fileInput.accept = b.dataset.accept; fileInput.click();
  });
  for (const ev of ["dragenter", "dragover"]) root.addEventListener(ev, (e) => {
    e.preventDefault(); root.classList.add("ds-dropping");
  });
  root.addEventListener("dragleave", (e) => { if (e.target === root) root.classList.remove("ds-dropping"); });
  root.addEventListener("drop", (e) => {
    e.preventDefault(); root.classList.remove("ds-dropping");
    fromFiles(e.dataTransfer?.files);
  });
  fileInput.addEventListener("change", () => { fromFiles(fileInput.files); fileInput.value = ""; });
  quick.addEventListener("click", (e) => { const b = /** @type {HTMLElement} */ (e.target).closest("[data-quick]"); if (b) ask(b.dataset.quick); });
  log.addEventListener("click", (e) => { const b = /** @type {HTMLElement} */ (e.target).closest("[data-retry]"); if (b) { thread.pop(); thread.pop(); ask(b.dataset.retry || lastRequest); } });
  nameInput.addEventListener("input", () => { doc.name = nameInput.value.trim(); if (!formatDoc) scheduleSave(); });
  page.addEventListener("input", () => {
    if (!typingBurst) { pushHistory(); typingBurst = true; } // typing is undoable
    clearTimeout(editTimer); clearTimeout(burstTimer);
    setSaved("Editing…");
    editTimer = window.setTimeout(() => {
      syncFromPage(); refreshGaps(); scheduleSave(true);
      burstTimer = window.setTimeout(() => { typingBurst = false; }, 1200);
    }, 600);
  });
  page.addEventListener("paste", (e) => { // keep the page clean: paste as plain text
    e.preventDefault();
    const text = e.clipboardData?.getData("text/plain") || "";
    document.execCommand("insertText", false, text);
  });
  page.addEventListener("click", async (e) => {
    const gap = /** @type {HTMLElement} */ (e.target).closest("button.ds-fill");
    if (gap && !formatDoc) {
      const label = gap.dataset.gap || gap.textContent;
      const answer = await mwPrompt(`Fill in: ${label}`, "");
      if (answer && answer.trim()) {
        syncFromPage(); pushHistory();
        gap.replaceWith(document.createTextNode(answer.trim()));
        syncFromPage(); refreshGaps(); scheduleSave(true);
      }
      return;
    }
    const a = /** @type {HTMLElement} */ (e.target).closest("a");
    if (a && !(e.ctrlKey || e.metaKey)) e.preventDefault();
  });
  gapPill.addEventListener("click", () => page.querySelector("button.ds-fill")?.focus());
  async function doUndo() {
    if (busy) return;
    await flush();
    if (formatDoc) {
      const prev = formatUndo.pop(); if (!prev) return;
      formatRedo.push({ ...formatDoc }); formatDoc = prev;
      await refreshFormatPreview(); renderFormatPanel(); refreshHistory();
      toast("Went back to the earlier copy. The original is still preserved.");
      return;
    }
    const prev = undo.pop(); if (!prev) return;
    redo.push({ name: doc.name, markdown: doc.markdown });
    doc.markdown = prev.markdown; doc.name = prev.name; nameInput.value = doc.name;
    typingBurst = false;
    renderPage(); scheduleSave(true); refreshHistory(); toast("Went back to the earlier version");
  }
  async function doRedo() {
    if (busy) return;
    await flush();
    if (formatDoc) {
      const next = formatRedo.pop(); if (!next) return;
      formatUndo.push({ ...formatDoc }); formatDoc = next;
      await refreshFormatPreview(); renderFormatPanel(); refreshHistory();
      toast("Redid the change.");
      return;
    }
    const next = redo.pop(); if (!next) return;
    undo.push({ name: doc.name, markdown: doc.markdown });
    doc.markdown = next.markdown; doc.name = next.name; nameInput.value = doc.name;
    typingBurst = false;
    renderPage(); scheduleSave(true); refreshHistory(); toast("Redid the change");
  }
  undoBtn.addEventListener("click", doUndo);
  redoBtn.addEventListener("click", doRedo);
  copyBtn.addEventListener("click", copyDocument);
  fmtAskBtn.addEventListener("click", applyFormatAsk);
  fmtAsk.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); applyFormatAsk(); } });
  fmtCheckBtn.addEventListener("click", async () => {
    if (!formatDoc) return;
    try {
      showChecks(await api("/api/documents/edit/check",
        { path: formatDoc.path, sha256: formatDoc.sha256, publish: true }));
    } catch (e) { toast(e.message, "bad"); }
  });
  fmtDlBtn.addEventListener("click", downloadFormatCopy);
  /* Text size: standard / large / extra large, remembered. */
  const SIZES = ["standard", "large", "xlarge"];
  const applySize = (size) => {
    root.dataset.text = SIZES.includes(size) ? size : "standard";
    sizeBtn.setAttribute("aria-label", `Text size: ${root.dataset.text}. Tap to change.`);
  };
  applySize(localStorage.getItem("ds-text-size") || "standard");
  sizeBtn.addEventListener("click", () => {
    const next = SIZES[(SIZES.indexOf(root.dataset.text) + 1) % SIZES.length];
    applySize(next);
    localStorage.setItem("ds-text-size", next);
    toast(`Text size: ${next === "xlarge" ? "extra large" : next}`);
  });
  dlBtn.addEventListener("click", () => toggleMenu(dlBtn, dlMenu));
  moreBtn.addEventListener("click", () => toggleMenu(moreBtn, moreMenu));
  dlMenu.addEventListener("click", (e) => { const b = /** @type {HTMLElement} */ (e.target).closest("[data-fmt]"); if (b) download(b.dataset.fmt); });
  moreMenu.addEventListener("click", async (e) => {
    const b = /** @type {HTMLElement} */ (e.target).closest("[data-act]"); if (!b) return;
    closeMenus();
    if (b.dataset.act === "new") { await flush(); resetDoc(); show("start"); loadRecent(); startInput.focus(); }
    else if (b.dataset.act === "file") { fileInput.accept = ""; fileInput.click(); }
    else { await flush(); location.hash = "#/documents/advanced"; }
  });
  toggle.addEventListener("click", (e) => { const b = /** @type {HTMLElement} */ (e.target).closest("[data-pane]"); if (b) setPane(b.dataset.pane); });
  document.addEventListener("click", (e) => { if (!(/** @type {HTMLElement} */ (e.target).closest(".ds-pop"))) closeMenus(); }, { signal: abort.signal });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeMenus(true); return; }
    const mod = e.ctrlKey || e.metaKey;
    if (!mod || root.dataset.view !== "work") return;
    const inField = /** @type {HTMLElement} */ (e.target).closest("input, textarea");
    const k = e.key.toLowerCase();
    if (k === "s") { e.preventDefault(); flush().then(() => toast("Saved")); }
    else if (!inField && k === "z" && !e.shiftKey) { e.preventDefault(); doUndo(); }
    else if (!inField && ((k === "z" && e.shiftKey) || k === "y")) { e.preventDefault(); doRedo(); }
  }, { signal: abort.signal });
  window.addEventListener("beforeunload", () => { syncFromPage(); }, { signal: abort.signal });

  show("start");
  loadRecent();
  startInput.focus();
}

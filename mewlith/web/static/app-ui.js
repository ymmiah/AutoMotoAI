// @ts-check
// Shared UI helpers (MEW-02): toasts, dialogs, markdown rendering and copy
// helpers, all on the MEW-01 ui-kit primitives (mwToast, mwDialog, mwConfirm,
// mwPrompt, mwCopyBtn). dialogContent builds the rich dialog content node;
// it is the one allowlisted place that parses caller dialog markup.
import { hydrateIcons } from "./icons.js";
import { copyText as copyToClipboard, flash as flashCopied, installCopyButtons } from "./copy.js";
import { mwConfirm, mwPrompt, mwDialog, mwToast, mwCopyBtn } from "./ui-kit.js";
import { $, $$, esc, h, iconNode, setIcon } from "./app-dom.js";

/**
 * @param {any} ctx unused today; kept so every factory takes the same ctx
 * @returns {any} toast, mwDialog, dialogContent, confirmDialog, promptDialog, renderMarkdown, copyText, publicLink, publicLinkNode, timeAgo, fmtTime, sleep
 */
export function createUi(ctx) {
  void ctx;
  /** @param {string} msg @param {string} [kind] @param {{copy?: boolean}} [opts] */
  function toast(msg, kind = "", { copy = false } = {}) {
    // MEW-01: shared ui-kit toast (flat card, Copy button on errors).
    const t = mwToast(msg, kind || "ok", { copy, timeout: kind === "bad" ? 8000 : 3600 });
    const host = $("#toasts");
    const composer = $("#composer");
    if (host && composer) {
      const room = composer.getBoundingClientRect().top - host.getBoundingClientRect().top - 8;
      host.style.maxHeight = Math.max(0, room) + "px";
    }
    return t;
  }

  /**
   * Rich dialog content node for mwDialog: caller HTML is already escaped at
   * every interpolation site (esc()); the kit itself never parses markup.
   * A DOM node (MEW-02 node-built dialogs) is wrapped as-is.
   * @param {string|Node} html @returns {HTMLDivElement}
   */
  function dialogContent(html) {
    const div = document.createElement("div");
    div.className = "modal-box";
    if (typeof html === "string") (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(div, html) : (div.textContent = '')); // allowlisted: dialog markup, escaped by callers
    else div.append(html);
    hydrateIcons(/** @type {any} */ (div));
    return div;
  }

  /** @param {string} text @param {{ok?: string, danger?: boolean}} [opts] @returns {Promise<boolean>} */
  function confirmDialog(text, { ok = "Delete", danger = true } = {}) {
    // MEW-01: confirm/prompt go through the shared ui-kit dialog, never native.
    return mwConfirm(text, { ok, danger });
  }

  /** @param {string} title @param {string} [value] @param {{ok?: string}} [opts] @returns {Promise<string|null>} */
  function promptDialog(title, value = "", { ok = "Save" } = {}) {
    return /** @type {Promise<string|null>} */ (/** @type {any} */ (mwPrompt(title, value, { ok })));
  }

  /** @param {number} ts @returns {string} */
  function timeAgo(ts) {
    const s = Date.now() / 1000 - ts;
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
    return new Date(ts * 1000).toLocaleDateString();
  }
  const fmtTime = (ts) => new Date(ts * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // Markdown: marked + DOMPurify (both vendored). The sanitised HTML and the
  // hljs output are the two allowlisted innerHTML writes here.
  if (window.DOMPurify) {
    DOMPurify.addHook("afterSanitizeAttributes", (n) => {
      if (n.tagName === "A") { n.setAttribute("target", "_blank"); n.setAttribute("rel", "noopener noreferrer"); }
    });
  }
  /** @param {string} text @returns {HTMLElement} */
  function renderMarkdown(text) {
    const raw = window.marked ? marked.parse(String(text || ""), { gfm: true, breaks: true }) : esc(text);
    const html = window.DOMPurify ? DOMPurify.sanitize(raw, { FORBID_TAGS: ["style", "form", "input"], FORBID_ATTR: ["style"] }) : esc(text);
    const div = document.createElement("div");
    div.className = "md";
    (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(div, html) : (div.textContent = '')); // allowlisted: DOMPurify-sanitised markdown
    $$("pre > code", div).forEach((code) => {
      const lang = ([...code.classList].find((c) => c.startsWith("language-")) || "").replace("language-", "");
      const pre = code.parentElement;
      const head = h("div", "code-head", h("span", null, lang || "code"),
        mwCopyBtn({ getText: () => code.textContent, label: "code", small: true }));
      const wrap = h("div", "code", head);
      pre.replaceWith(wrap);
      wrap.appendChild(pre);
      try {
        if (window.hljs) {
          if (lang && hljs.getLanguage(lang)) hljs.highlightElement(code);
          else { (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(code, hljs.highlightAuto(code.textContent).value) : (code.textContent = '')); code.classList.add("hljs"); } // allowlisted: hljs output
        }
      } catch { /* plain text is fine */ }
    });
    return div;
  }

  /** @param {string} text @param {Element} [btn] @returns {Promise<boolean>} */
  async function copyText(text, btn) {
    const ok = await copyToClipboard(text);
    if (btn) flashCopied(btn, ok);
    else { flashCopied(null, ok); toast(ok ? "Copied" : "Couldn't copy. Select the text and press Ctrl+C.", ok ? undefined : "warn"); }
    return ok;
  }

  // These controls copy public destination URLs, never the key entered next to them.
  /** @param {string} value @param {string} label @returns {any} node or null */
  function publicLinkNode(value, label) {
    try {
      const u = new URL(value);
      if (u.protocol !== "https:" || u.username || u.password) return null;
      return h("span", "public-link", h("a", {
        href: u.href, target: "_blank", rel: "noopener noreferrer",
        dataset: { copy: u.href, copyLabel: "link" },
      }, label));
    } catch { return null; }
  }
  /** String form for HTML-string contexts. @param {string} value @param {string} label @returns {string} */
  const publicLink = (value, label) => publicLinkNode(value, label)?.outerHTML || "";

  installCopyButtons(document.body);

  return { toast, mwDialog, dialogContent, confirmDialog, promptDialog, timeAgo, fmtTime, sleep, renderMarkdown, copyText, publicLink, publicLinkNode };
}

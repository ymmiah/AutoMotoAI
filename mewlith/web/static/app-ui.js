// @ts-check
// Shared UI helpers (MEW-02): toasts, the modal dialog, markdown rendering
// and copy helpers. Dialog markup still arrives as an HTML string (the
// MEW-01 dialog redesign is separate); openModal is the one allowlisted
// place that parses it, and it also accepts a node for new callers.
import { hydrateIcons } from "./icons.js";
import { copyButton, copyText as copyToClipboard, flash as flashCopied, installCopyButtons } from "./copy.js";
import { $, $$, esc, h, iconNode, setIcon } from "./app-dom.js";

/**
 * @param {any} ctx unused today; kept so every factory takes the same ctx
 * @returns {any} toast, openModal, confirmDialog, promptDialog, renderMarkdown, copyText, publicLink, publicLinkNode, timeAgo, fmtTime, sleep
 */
export function createUi(ctx) {
  void ctx;
  /** @param {string} msg @param {string} [kind] @param {{copy?: boolean}} [opts] */
  function toast(msg, kind = "", { copy = false } = {}) {
    // Themed toast: icon + text + close, stacked bottom-right, no coloured edge bar (5.6.2 refresh).
    const host = $("#toasts"); if (!host) return;
    const ico = kind === "bad" ? "bad_circle" : kind === "warn" ? "warn_circle" : kind === "info" ? "info" : "ok_circle";
    const acts = h("span", "toast-acts");
    const t = h("div", { class: "toast " + kind, role: kind === "bad" ? "alert" : "status" },
      h("span", { class: "toast-ico", "aria-hidden": "true" }, iconNode(ico)),
      h("span", "toast-msg", msg), acts);
    if (copy || kind === "bad") {
      const c = h("button", { type: "button", class: "toast-btn", "aria-label": "Copy message", title: "Copy" }, iconNode("copy"));
      c.onclick = async () => setIcon(c, (await copyToClipboard(msg)) ? "check" : "alert");
      acts.appendChild(c);
    }
    const x = h("button", { type: "button", class: "toast-btn", "aria-label": "Dismiss", title: "Dismiss" }, iconNode("x"));
    acts.appendChild(x);
    host.appendChild(t);
    while (host.children.length > 4) host.firstElementChild.remove();
    let timer;
    const dismiss = () => { clearTimeout(timer); t.classList.add("out"); setTimeout(() => t.remove(), 260); };
    const arm = () => { timer = setTimeout(dismiss, kind === "bad" ? 8000 : 3600); };
    x.onclick = dismiss;
    // Keep the stack above the composer: in a short or zoomed window a full stack
    // would otherwise cover the microphone and Send buttons. Extra toasts scroll.
    const composer = $("#composer");
    if (composer) {
      const room = composer.getBoundingClientRect().top - host.getBoundingClientRect().top - 8;
      host.style.maxHeight = Math.max(0, room) + "px";
    } else host.style.maxHeight = "";
    t.addEventListener("mouseenter", () => clearTimeout(timer));
    t.addEventListener("mouseleave", arm);
    t.addEventListener("focusin", () => clearTimeout(timer));
    arm();
  }

  /**
   * Show a modal. `html` is an HTML string (existing dialogs, studios) or a
   * node (new callers). Signature kept from app.js.
   * @param {string|Node} html @param {{onMount?: Function, onDismiss?: Function, label?: string}} [opts]
   * @returns {Function} close
   */
  function openModal(html, { onMount, onDismiss, label = "Dialog" } = {}) {
    const m = $("#modal");
    const prev = document.activeElement;
    if (typeof html === "string") m.innerHTML = `<div class="modal-box">${html}</div>`; // allowlisted: dialog markup
    else m.replaceChildren(h("div", "modal-box", html));
    m.setAttribute("aria-label", label);
    m.hidden = false;
    hydrateIcons(m);
    const close = () => { m.hidden = true; m.replaceChildren(); (/** @type {any} */ (prev))?.focus?.(); onDismiss?.(); };
    m.onclick = (e) => { if (e.target === m) close(); };
    m.onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    onMount?.(m, close);
    ($("input, textarea, select, button.primary", m) || $("button", m))?.focus();
    return close;
  }

  /** @param {string} text @param {{ok?: string, danger?: boolean}} [opts] @returns {Promise<boolean>} */
  function confirmDialog(text, { ok = "Delete", danger = true } = {}) {
    return new Promise((res) => {
      openModal(`<h3>${esc(text)}</h3><div class="row"><button class="btn" data-a="no">Cancel</button><button class="btn ${danger ? "danger" : "primary"}" data-a="yes">${esc(ok)}</button></div>`, {
        label: text,
        onDismiss: () => res(false),
        onMount: (m, close) => {
          $('[data-a="no"]', m).onclick = () => { close(); res(false); };
          $('[data-a="yes"]', m).onclick = () => { res(true); close(); };
          $('[data-a="yes"]', m).focus();
        },
      });
    });
  }

  /** @param {string} title @param {string} [value] @param {{ok?: string}} [opts] @returns {Promise<string|null>} */
  function promptDialog(title, value = "", { ok = "Save" } = {}) {
    return new Promise((res) => {
      openModal(`<h3>${esc(title)}</h3><form><input class="input" name="v" value="${esc(value)}" aria-label="${esc(title)}" maxlength="120"><div class="row"><button type="button" class="btn" data-a="no">Cancel</button><button class="btn primary">${esc(ok)}</button></div></form>`, {
        label: title,
        onDismiss: () => res(null),
        onMount: (m, close) => {
          const inp = $("input", m); inp.select();
          $('[data-a="no"]', m).onclick = () => { close(); res(null); };
          $("form", m).onsubmit = (e) => { e.preventDefault(); const v = inp.value.trim(); res(v || null); close(); };
        },
      });
    });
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
    div.innerHTML = html; // allowlisted: DOMPurify-sanitised markdown
    $$("pre > code", div).forEach((code) => {
      const lang = ([...code.classList].find((c) => c.startsWith("language-")) || "").replace("language-", "");
      const pre = code.parentElement;
      const head = h("div", "code-head", h("span", null, lang || "code"),
        // @ts-expect-error copy.js JSDoc omits getText; it is supported
        copyButton({ getText: () => code.textContent, label: "code", cls: "icon-btn sm" }));
      const wrap = h("div", "code", head);
      pre.replaceWith(wrap);
      wrap.appendChild(pre);
      try {
        if (window.hljs) {
          if (lang && hljs.getLanguage(lang)) hljs.highlightElement(code);
          else { code.innerHTML = hljs.highlightAuto(code.textContent).value; code.classList.add("hljs"); } // allowlisted: hljs output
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

  return { toast, openModal, confirmDialog, promptDialog, timeAgo, fmtTime, sleep, renderMarkdown, copyText, publicLink, publicLinkNode };
}

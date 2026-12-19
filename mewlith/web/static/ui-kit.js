/* Mewlith UI kit (MEW-01): the five shared primitives.
   Button, Dialog, Banner/Toast, Toolbar and CopyButton in one place, so
   studios stop inventing their own modals, banners and button rows.
   Security: every node is built with createElement and textContent.
   No markup strings are parsed, so untrusted text can never become HTML.
   Copying reuses copy.js, which falls back safely when the clipboard API
   is blocked (for example inside WebView2) and refuses secret-looking text. */
import { copyText, copyableText, looksSecret, announce } from "./copy.js";

let dialogQueue = Promise.resolve();
let toastHost = null;
let dialogSeq = 0;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = String(text);
  return node;
}

/** A flat Mewlith button. kind: primary | secondary | ghost | danger. */
export function mwButton(label, { kind, variant, small = false, onClick, title } = {}) {
  kind = kind || variant || "secondary";
  const btn = el("button", "mw-btn" + (kind !== "secondary" ? " mw-btn--" + kind : "") + (small ? " mw-btn--sm" : ""), label);
  btn.type = "button";
  if (title) btn.title = title;
  if (onClick) btn.addEventListener("click", onClick);
  return btn;
}

function runDialog(build) {
  let closeFn = null;
  const run = () => new Promise((resolve) => {
    const prevFocus = document.activeElement;
    const overlay = el("div", "mw-overlay");
    const box = el("div", "mw-dialog");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    overlay.append(box);
    let settled = false;
    const close = (value) => {
      if (settled) return;
      settled = true;
      document.removeEventListener("keydown", onKey, true);
      overlay.remove();
      if (prevFocus && prevFocus.isConnected) prevFocus.focus({ preventScroll: true });
      build.onClose?.(value);
      resolve(value);
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(build.cancelValue); }
      if (e.key === "Tab") {
        const focusables = [...box.querySelectorAll("button, input, textarea, select, [tabindex]")]
          .filter((n) => !n.disabled && n.offsetParent !== null);
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey, true);
    overlay.addEventListener("mousedown", (e) => { if (e.target === overlay) close(build.cancelValue); });
    closeFn = close;
    build.fill(box, close);
    document.body.append(overlay);
    const target = build.focus?.(box) || box.querySelector("input, button");
    target?.focus();
    if (target && target.tagName === "INPUT") target.select();
  });
  dialogQueue = dialogQueue.then(run, run);
  dialogQueue.close = (value = null) => closeFn?.(value);
  return dialogQueue;
}

/**
 * General dialog. Resolves the chosen action id, or null when dismissed.
 * actions: [{ id, label, kind }] — the last action is the default focus
 * unless it is a danger action, in which case Cancel-style first wins.
 */
export function mwDialog({ title, body = "", content = null, label, wide = false,
                           actions, onMount, onDismiss } = {}) {
  if (!actions) actions = content ? [] : [{ id: "ok", label: "OK", kind: "primary" }];
  const id = "mw-dialog-title-" + (++dialogSeq);
  return runDialog({
    cancelValue: null,
    onClose: (value) => { if (value === null) onDismiss?.(); },
    fill(box, close) {
      if (wide) box.classList.add("mw-dialog--wide");
      if (label) box.setAttribute("aria-label", label);
      if (title) {
        const h = el("h2", "mw-dialog__title", title);
        h.id = id;
        box.setAttribute("aria-labelledby", id);
        box.append(h);
      }
      if (body) box.append(el("p", "mw-dialog__body", body));
      if (content) box.append(content);
      const row = el("div", "mw-dialog__actions");
      for (const action of actions) {
        const btn = mwButton(action.label, { kind: action.kind || "secondary" });
        btn.dataset.action = action.id;
        btn.addEventListener("click", () => close(action.id));
        row.append(btn);
      }
      if (actions.length) box.append(row);
      onMount?.(box, close);
    },
    focus(box) {
      const danger = box.querySelector(".mw-btn--danger");
      if (danger) return box.querySelector(".mw-dialog__actions .mw-btn:not(.mw-btn--danger)") || danger;
      return box.querySelector("input, textarea, select, .mw-btn--primary, button.primary") || box.querySelector(".mw-btn, button");
    },
  });
}

/** Yes/no confirmation. Resolves true only when the OK action is chosen. */
export function mwConfirm(text, { ok = "OK", cancel = "Cancel", danger = false } = {}) {
  return mwDialog({
    title: text,
    actions: [
      { id: "cancel", label: cancel, kind: "secondary" },
      { id: "ok", label: ok, kind: danger ? "danger" : "primary" },
    ],
  }).then((choice) => choice === "ok");
}

/** Text entry. Resolves the trimmed text, or null when cancelled/empty. */
export function mwPrompt(title, value = "", { ok = "Save", cancel = "Cancel", label } = {}) {
  const id = "mw-dialog-title-" + (++dialogSeq);
  return runDialog({
    cancelValue: null,
    fill(box, close) {
      const h = el("h2", "mw-dialog__title", title ?? "");
      h.id = id;
      box.setAttribute("aria-labelledby", id);
      const form = el("form");
      const input = el("input", "mw-dialog__input");
      input.name = "value";
      input.value = String(value ?? "");
      input.maxLength = 500;
      input.setAttribute("aria-label", label || String(title ?? "Value"));
      const row = el("div", "mw-dialog__actions");
      const cancelBtn = mwButton(cancel, { kind: "secondary" });
      cancelBtn.addEventListener("click", () => close(null));
      const okBtn = mwButton(ok, { kind: "primary" });
      okBtn.type = "submit";
      row.append(cancelBtn, okBtn);
      form.append(input, row);
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const v = input.value.trim();
        close(v || null);
      });
      box.append(h, form);
    },
    focus(box) { return box.querySelector("input"); },
  });
}

/** Banner/Toast: a flat status card with a semantic dot, never a neon fill. */
export function mwToast(message, kind = "ok", options = {}) {
  if (kind && typeof kind === "object") { options = kind; kind = options.kind || "ok"; }
  const { copy = false, timeout = 6000 } = options;
  const legacyHost = document.getElementById("toasts");
  if (legacyHost) toastHost = legacyHost;
  else if (!toastHost || !toastHost.isConnected) {
    toastHost = el("div", "mw-toast-host");
    toastHost.setAttribute("aria-live", "polite");
    document.body.append(toastHost);
  }
  const toast = el("div", "toast mw-toast" + (kind && kind !== "ok" ? " " + kind + " mw-toast--" + kind : ""));
  toast.setAttribute("role", kind === "bad" ? "alert" : "status");
  toast.append(el("span", "mw-toast__dot"), el("span", "toast-msg mw-toast__msg", message));
  if (copy || kind === "bad") toast.append(mwCopyBtn({ text: String(message), label: "message", small: true }));
  const dismiss = mwButton("Dismiss", { kind: "ghost", small: true });
  let timer = null;
  const remove = () => { clearTimeout(timer); toast.remove(); };
  dismiss.addEventListener("click", remove);
  toast.append(dismiss);
  toastHost.append(toast);
  while (toastHost.children.length > 4) toastHost.firstElementChild.remove();
  const arm = () => { timer = setTimeout(remove, kind === "bad" ? Math.max(timeout, 9000) : timeout); };
  toast.addEventListener("mouseenter", () => clearTimeout(timer));
  toast.addEventListener("mouseleave", arm);
  toast.addEventListener("focusin", () => clearTimeout(timer));
  arm();
  announce(String(message));
  return toast;
}

/** Inline banner variant of the toast card, for placing in page flow. */
export function mwBanner(message, kind = "info", options = {}) {
  if (kind && typeof kind === "object") { options = kind; kind = options.kind || "info"; }
  const copy = options.copy || options.copyText;
  const banner = el("div", "mw-banner" + (kind ? " mw-toast--" + kind : ""));
  banner.setAttribute("role", kind === "bad" ? "alert" : "status");
  banner.append(el("span", "mw-toast__dot"), el("span", "mw-toast__msg", message));
  if (copy || kind === "bad") banner.append(mwCopyBtn({ text: typeof copy === "string" ? copy : String(message), label: "message", small: true }));
  return banner;
}

/**
 * Copy button with a clear copied/failed state.
 * Pass text, or getText() to read the value at click time.
 */
export function mwCopyBtn(options = {}, extra = {}) {
  if (typeof options === "string") options = { text: options, ...extra };
  const { text, getText, label = "text", small = false, cls = "", labelText = "Copy" } = options;
  const btn = mwButton(labelText, { kind: "secondary", small });
  btn.classList.add("mw-copy-btn");
  if (cls) btn.classList.add(...cls.split(/\s+/).filter(Boolean));
  btn.setAttribute("aria-label", "Copy " + label);
  btn.title = "Copy " + label;
  let timer = null;
  btn.addEventListener("click", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const value = copyableText(String(getText ? getText() ?? "" : text ?? ""));
    const ok = !!value.trim() && !looksSecret(value) && await copyText(value);
    clearTimeout(timer);
    btn.textContent = ok ? "Copied ✓" : "Press Ctrl+C";
    btn.dataset.copyState = ok ? "copied" : "failed";
    announce(ok ? "Copied" : "Couldn't copy. Select the text and press Ctrl+C.");
    timer = setTimeout(() => { btn.textContent = labelText; delete btn.dataset.copyState; }, 1800);
  });
  return btn;
}

/**
 * Toolbar: at most `max` primary actions inline (default 5);
 * the rest go into a "More" overflow menu.
 * actions: [{ label, kind, danger, onClick, title, disabled }]
 */
export function mwToolbar(actions = [], { max = 5, label = "Actions" } = {}) {
  const bar = el("div", "mw-toolbar");
  bar.setAttribute("role", "toolbar");
  bar.setAttribute("aria-label", label);
  const visible = actions.slice(0, max);
  const overflow = actions.slice(max);
  for (const action of visible) {
    const btn = mwButton(action.label, {
      kind: action.danger ? "danger" : (action.kind || "secondary"),
      small: true, title: action.title,
    });
    btn.disabled = !!action.disabled;
    btn.addEventListener("click", () => action.onClick?.());
    bar.append(btn);
  }
  if (overflow.length) {
    const wrap = el("span", "mw-toolbar__overflow");
    const more = mwButton("More", { kind: "secondary", small: true });
    more.setAttribute("aria-haspopup", "menu");
    more.setAttribute("aria-expanded", "false");
    const menu = el("div", "mw-menu");
    menu.setAttribute("role", "menu");
    menu.hidden = true;
    const setOpen = (open) => { menu.hidden = !open; more.setAttribute("aria-expanded", String(open)); };
    for (const action of overflow) {
      const item = el("button", "mw-menu__item" + (action.danger ? " mw-menu__item--danger" : ""), action.label);
      item.type = "button";
      item.setAttribute("role", "menuitem");
      item.disabled = !!action.disabled;
      item.addEventListener("click", () => { setOpen(false); action.onClick?.(); });
      menu.append(item);
    }
    more.addEventListener("click", (e) => { e.stopPropagation(); setOpen(menu.hidden); });
    document.addEventListener("click", (e) => { if (!wrap.contains(e.target)) setOpen(false); });
    wrap.append(more, menu);
    bar.append(wrap);
  }
  return bar;
}

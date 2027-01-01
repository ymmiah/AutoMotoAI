// @ts-check
// DOM builders for the Mewlith GUI (MEW-02). Dynamic content is built with
// createElement/textContent here instead of HTML template strings, so values
// from the server or the user can never become markup. The only innerHTML in
// this module is iconNode(): icon() returns our own static SVG shapes from
// icons.js (no user data), parsed once centrally.
import { icon } from "./icons.js";

/** @param {string} s @param {ParentNode} [r] @returns {any} */
export const $ = (s, r = document) => r.querySelector(s);
/** @param {string} s @param {ParentNode} [r] @returns {any[]} */
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/**
 * Escape a value for the few remaining HTML-string contexts (dialogs passed
 * to openModal, studio page() strings). Behaviour is unchanged from app.js.
 * @param {any} s @returns {string}
 */
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/**
 * Append children (nodes, strings, numbers, nested arrays; null/false are
 * skipped) to a parent. Strings always become text nodes.
 * @param {Node} parent @param {...any} children @returns {Node}
 */
export function append(parent, ...children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false || child === "") continue;
    parent.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return parent;
}

/**
 * Create an element. attrs may be a class string or an object: class, dataset,
 * style (string or object) and text are special; true sets a bare attribute,
 * false/null/undefined omit it, anything else is set as an attribute (so
 * value/checked/selected keep their template meaning).
 * @param {string} tag @param {any} [attrs] @param {...any} children @returns {any}
 */
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  if (typeof attrs === "string") attrs = { class: attrs };
  if (attrs && typeof attrs === "object" && !(attrs instanceof Node) && !Array.isArray(attrs)) {
    for (const [key, value] of Object.entries(/** @type {Record<string, any>} */ (attrs))) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") el.className = value;
      else if (key === "dataset") { for (const [k, v] of Object.entries(value)) if (v != null) el.dataset[k] = String(v); }
      else if (key === "style" && typeof value === "object") Object.assign(el.style, value);
      else if (key === "text") el.textContent = String(value);
      else el.setAttribute(key, value === true ? "" : String(value));
    }
  } else if (attrs !== undefined) children.unshift(attrs);
  append(el, ...children);
  return el;
}

/** @param {...any} children @returns {DocumentFragment} */
export function frag(...children) {
  const f = document.createDocumentFragment();
  append(f, ...children);
  return f;
}

/**
 * An icon as a node. icon() only ever returns static shapes from icons.js.
 * @param {string} name @param {string} [cls] @returns {Node}
 */
export function iconNode(name, cls = "") {
  const t = document.createElement("template");
  (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(t, icon(name, cls)) : (t.textContent = '')); // allowlisted: static icon shapes only
  return t.content.firstElementChild;
}

/** Replace an element's content with one icon. @param {Element} el @param {string} name @param {string} [cls] */
export function setIcon(el, name, cls = "") {
  el.replaceChildren(iconNode(name, cls));
}

/** A status pill node: class and label both come from the status word. @param {any} s @returns {any} */
export const statusPillNode = (s) => h("span", { class: `pill ${s}` }, String(s).replace("_", " "));
/** String form for the remaining HTML-string contexts (dialogs, shell rows). @param {any} s @returns {string} */
export const statusPill = (s) => statusPillNode(s).outerHTML;

/** Small "Recommended" badge node, or null. @param {any} p @returns {any} */
export function recPillNode(p) {
  if (!p || !p.recommended) return null;
  const why = String(p.recommended_why || "");
  return h("span", { class: "pill rec", title: why }, (why.split(":")[0] || "Recommended").slice(0, 24));
}
/** String form for HTML-string contexts. @param {any} p @returns {string} */
export const recPill = (p) => recPillNode(p)?.outerHTML || "";

/**
 * A table with text headers and node rows.
 * @param {string} cls @param {string[]} heads @param {any[]} rows @returns {any}
 */
export function tableNode(cls, heads, rows) {
  return h("table", cls,
    h("thead", null, h("tr", null, heads.map((t) => h("th", null, t)))),
    h("tbody", null, rows.length ? rows : h("tr", null, h("td", { colspan: heads.length, class: "muted" }, "Nothing here yet."))));
}

/** @param {any} value @param {string} label @param {any} [attrs] @returns {any} */
export const optionNode = (value, label, attrs = {}) => h("option", { value, ...attrs }, label);

/**
 * Fill an existing table element with text headers and node rows.
 * @param {any} table @param {string[]} heads @param {any[]} rows @param {string} [empty]
 */
export function fillTable(table, heads, rows, empty = "Nothing here yet.") {
  table.replaceChildren(
    h("thead", null, h("tr", null, heads.map((t) => h("th", null, t)))),
    h("tbody", null, rows.length ? rows : h("tr", null, h("td", { colspan: heads.length, class: "muted" }, empty))));
}

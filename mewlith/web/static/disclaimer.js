// First-launch disclaimer: a branded dialog with an "I agree" checkbox and Continue. The text comes from
// /api/disclaimer (mewlith/disclaimer.md, one file with a version). It shows again only when that version changes.
// Browser automation (navigator.webdriver) skips it unless the URL has ?disclaimer=force.
// SPDX-License-Identifier: AGPL-3.0-only
const CAT = '<svg viewBox="0 0 110 110" aria-hidden="true"><g fill="none" stroke="#fff" stroke-linecap="round" stroke-linejoin="round"><path stroke-width="7.4" d="M15 45 L24 10 L42 22 Q50 20 58 22 L76 10 L85 45 Q89 58 82 69 Q77 80 65 85 L65 63 L50 75 L35 63 L35 85 Q23 80 18 69 Q11 58 15 45 Z"/><path stroke-width="5.2" d="M35 37 L44 44 L35 51 M52 51 H62"/><path stroke-width="4.8" d="M5 46 L16 48 M5 57 L17 55 M84 48 L95 46 M83 55 L95 57"/></g></svg>';

function esc(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }

/** Tiny Markdown subset: # headings, - lists, links, paragraphs. The source is our own file, still escaped. */
export function renderText(md) {
  const out = [];
  for (const block of String(md).trim().split(/\n\s*\n/)) {
    const lines = block.split("\n");
    const link = (t) => esc(t).replace(/(https:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
    if (/^#\s/.test(lines[0])) { out.push("<h2>" + esc(lines[0].replace(/^#\s*/, "")) + "</h2>"); if (lines.length > 1) out.push("<p>" + link(lines.slice(1).join(" ")) + "</p>"); continue; }
    if (/^##\s/.test(lines[0])) { out.push("<h3>" + esc(lines[0].replace(/^##\s*/, "")) + "</h3>"); if (lines.length > 1) out.push("<p>" + link(lines.slice(1).join(" ")) + "</p>"); continue; }
    if (lines.every((l) => /^-\s/.test(l))) { out.push("<ul>" + lines.map((l) => "<li>" + link(l.replace(/^-\s*/, "")) + "</li>").join("") + "</ul>"); continue; }
    out.push("<p>" + link(lines.join(" ")) + "</p>");
  }
  return out.join("");
}

function ensureCss() {
  if (document.querySelector("link[data-mw-disclaimer]")) return;
  const l = document.createElement("link");
  l.rel = "stylesheet"; l.href = "/static/disclaimer.css"; l.dataset.mwDisclaimer = "1";
  document.head.appendChild(l);
}

/** Show the dialog when this install has not agreed to the current text. Resolves when it is closed. */
export async function maybeShowDisclaimer({ api, hosted = false, force = false } = {}) {
  if (hosted && !force) return;
  let st;
  try { st = await api("/api/disclaimer"); } catch { return; }
  if (!st || (st.accepted && !force)) return;
  // let the launch intro finish first
  for (let i = 0; i < 200 && document.querySelector(".mi-intro, .mi-cover"); i++) await new Promise((r) => setTimeout(r, 100));
  ensureCss();
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.className = "mw-disc";
    wrap.setAttribute("role", "dialog");
    wrap.setAttribute("aria-modal", "true");
    wrap.setAttribute("aria-labelledby", "mwDiscTitle");
    (window.mewlithSetSafeHtml ? window.mewlithSetSafeHtml(wrap, '<div class="mw-disc-card"><div class="mw-disc-head"><span class="mw-disc-logo">' + CAT + '</span><div><h1 id="mwDiscTitle">Welcome to Mewlith</h1><p>Please read and agree before you start.</p></div></div>' +
      '<div class="mw-disc-body" tabindex="0">' + renderText(st.text) + '</div>' +
      '<div class="mw-disc-foot"><label class="mw-disc-agree"><input type="checkbox" id="mwDiscAgree"> I agree to these terms</label>' +
      '<span class="mw-disc-ver">Version ' + esc(st.version) + '</span><button type="button" class="mw-disc-go" id="mwDiscGo" disabled>Continue</button></div>' +
      '<p class="mw-disc-err" role="alert" hidden></p></div>') : (wrap.textContent = ''));
    const others = [...document.body.children].filter((n) => n !== wrap && n.tagName !== "SCRIPT");
    others.forEach((n) => { n.inert = true; });
    document.body.appendChild(wrap);
    const box = wrap.querySelector("#mwDiscAgree"), go = wrap.querySelector("#mwDiscGo"), err = wrap.querySelector(".mw-disc-err");
    box.addEventListener("change", () => { go.disabled = !box.checked; });
    setTimeout(() => box.focus(), 50);
    go.addEventListener("click", async () => {
      go.disabled = true;
      try {
        await api("/api/disclaimer/accept", { agree: true, version: st.version });
        wrap.classList.add("mw-disc-out");
        setTimeout(() => { wrap.remove(); others.forEach((n) => { n.inert = false; }); resolve(true); }, 320);
      } catch (e) {
        err.hidden = false; err.textContent = "Could not save: " + (e && e.message ? e.message : e); go.disabled = !box.checked;
      }
    });
    wrap.addEventListener("keydown", (e) => {
      if (e.key !== "Tab") return;
      const f = [box, go].filter((x) => !x.disabled);
      if (!f.length) return;
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
    });
  });
}

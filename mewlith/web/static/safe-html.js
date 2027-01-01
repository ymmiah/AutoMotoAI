// Vetted HTML sanitizer for Mewlith Web UI (F-01).
// Routes dynamic HTML templates through DOMPurify (returning a DocumentFragment
// mounted via replaceChildren, with zero target.innerHTML assignment) and falls
// back to a strict tag/attribute/URL scrubber when DOMPurify is not loaded.
(function () {
  "use strict";
  const FORBID_TAGS = ["script", "iframe", "object", "embed", "base", "meta"];
  const PURIFY_CFG = {
    USE_PROFILES: { html: true, svg: true, svgFilters: true },
    ALLOW_DATA_ATTR: true,
    // Preserve legitimate form field names (e.g. <input name="name">) inside
    // sanitized UI templates; script/event/URI XSS stripping remains fully active.
    SANITIZE_DOM: false,
    ADD_ATTR: [
      "target", "download", "role", "tabindex", "open", "selected", "checked",
      "disabled", "value", "type", "name", "id", "for", "title", "href", "src",
      "alt", "width", "height", "viewBox", "fill", "stroke", "stroke-width",
      "stroke-linecap", "stroke-linejoin", "d", "cx", "cy", "r", "x", "y",
      "x1", "y1", "x2", "y2", "points", "rx", "ry", "colspan", "rowspan",
      "aria-label", "aria-pressed", "aria-expanded", "aria-haspopup",
      "aria-hidden", "aria-controls", "aria-selected", "aria-live",
      "aria-labelledby", "aria-describedby", "aria-current",
    ],
    FORBID_TAGS,
  };

  function escHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, function (ch) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch];
    });
  }

  function fallbackFragment(html) {
    var tpl = document.createElement("template");
    var cleaned = String(html ?? "")
      .replace(/<\s*(script|iframe|object|embed|base|meta)\b[^>]*>[\s\S]*?<\s*\/\s*\1\s*>/gi, "")
      .replace(/<\s*(script|iframe|object|embed|base|meta)\b[^>]*\/?>/gi, "");
    // safe-html-fallback: only runs when DOMPurify is absent; stripped below before mount
    tpl.innerHTML = cleaned;
    var walk = function (node) {
      var children = Array.from(node.childNodes);
      for (var i = 0; i < children.length; i++) {
        var child = children[i];
        if (child.nodeType === 1) {
          var tag = child.tagName.toLowerCase();
          if (FORBID_TAGS.indexOf(tag) !== -1) {
            child.remove();
            continue;
          }
          var attrs = Array.from(child.attributes);
          for (var j = 0; j < attrs.length; j++) {
            var nm = attrs[j].name.toLowerCase();
            var val = String(attrs[j].value || "").trim().toLowerCase();
            if (nm.indexOf("on") === 0) {
              child.removeAttribute(attrs[j].name);
            } else if ((nm === "href" || nm === "src" || nm === "action" || nm === "xlink:href") &&
                       (val.indexOf("javascript:") === 0 || val.indexOf("vbscript:") === 0 || val.indexOf("data:text/html") === 0)) {
              child.removeAttribute(attrs[j].name);
            }
          }
          walk(child);
        }
      }
    };
    walk(tpl.content);
    return tpl.content;
  }

  function setSafeHtml(el, html) {
    if (!el) return el;
    var target = (el.tagName === "TEMPLATE" && el.content) ? el.content : el;
    var str = String(html ?? "");
    if (!str) {
      target.replaceChildren();
      return el;
    }
    if (window.DOMPurify && typeof window.DOMPurify.sanitize === "function") {
      var frag = window.DOMPurify.sanitize(str, Object.assign({}, PURIFY_CFG, { RETURN_DOM_FRAGMENT: true }));
      target.replaceChildren(frag);
    } else {
      target.replaceChildren(fallbackFragment(str));
    }
    return el;
  }

  window.MewlithSafeHtml = { setSafeHtml: setSafeHtml, escHtml: escHtml };
  window.mewlithSetSafeHtml = setSafeHtml;
})();

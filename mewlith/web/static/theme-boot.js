// Applies the saved theme/accent before first paint (no flash). Not secret: theme only.
// Theme names are midnight | cloud | violet | system; "system" resolves to
// midnight/cloud by OS preference. Legacy stored values ("dark"/"light") resolve
// to midnight/cloud. The resolved name (never dark/light) goes on dataset.theme.
//
// This file owns the single theme/layout resolver for the app: window.MewlithTheme
// (resolveTheme / resolveLayout / onAccentFor). app.js uses these same functions
// instead of re-implementing them, so boot and the running app can never disagree.
(function () {
  function resolveTheme(stored) {
    if (stored === "cloud" || stored === "light") return "cloud";
    if (stored === "violet") return "violet";
    if (stored === "system") {
      try {
        return window.matchMedia("(prefers-color-scheme: dark)").matches ? "midnight" : "cloud";
      } catch (e) { return "midnight"; }
    }
    return "midnight";
  }
  function resolveLayout(stored) {
    return stored === "workbench" ? "workbench" : "centred";
  }
  function luminance(hex) {
    var rgb = [1, 3, 5].map(function (i) { return parseInt(hex.slice(i, i + 2), 16) / 255; });
    var lin = rgb.map(function (c) { return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); });
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
  }
  function contrastRatio(a, b) {
    var la = luminance(a), lb = luminance(b);
    var hi = Math.max(la, lb), lo = Math.min(la, lb);
    return (hi + 0.05) / (lo + 0.05);
  }
  // Text colour for an accent: black or white, whichever reads better (WCAG).
  // The server only accepts accents readable against at least one of them.
  function onAccentFor(accent) {
    if (!/^#[0-9a-fA-F]{6}$/.test(accent || "")) return "#FFFFFF";
    return contrastRatio(accent, "#FFFFFF") >= contrastRatio(accent, "#000000") ? "#FFFFFF" : "#000000";
  }
  window.MewlithTheme = {
    resolveTheme: resolveTheme,
    resolveLayout: resolveLayout,
    onAccentFor: onAccentFor,
    contrastRatio: contrastRatio,
  };
  // One-time rename: preferences saved as automoto_* / automoto.* (before AutoMoto AI became Mewlith) are
  // copied to the matching mewlith_* / mewlith.* key unless that already exists. The old keys are left alone.
  try {
    for (var i = 0; i < localStorage.length; i++) {
      var k = localStorage.key(i);
      if (k && /^automoto[._]/.test(k)) {
        var nk = "mewlith" + k.slice(8);
        if (localStorage.getItem(nk) === null) localStorage.setItem(nk, localStorage.getItem(k));
      }
    }
  } catch (e) {}
  try {
    var t = localStorage.getItem("mewlith_theme") || "midnight";
    var a = localStorage.getItem("mewlith_accent");
    var resolved = resolveTheme(t);
    document.documentElement.dataset.theme = resolved;
    // The code highlighter sheet must match the resolved theme from the first
    // paint, not only after app.js loads: a saved Cloud theme otherwise
    // first-paints code with the dark highlighter.
    var hljs = document.getElementById("hljsTheme");
    if (hljs) hljs.href = "/static/vendor/hljs-" + (resolved === "cloud" ? "light" : "dark") + ".css";
    if (a) {
      document.documentElement.style.setProperty("--accent", a);
      document.documentElement.style.setProperty("--on-accent", onAccentFor(a));
    }
    document.documentElement.dataset.layout = resolveLayout(localStorage.getItem("mewlith_layout"));
  } catch (e) {}
  // Same three-pane layout on every platform. The Windows app draws its own caption ("custom",
  // set by chrome.js); everywhere else (browser, server, macOS and Linux apps with their native
  // frame) the page shows the in-page top bar with the menus and no window controls ("bar").
  try {
    var d = document.documentElement, ua = navigator.userAgent || "", p = navigator.platform || "";
    d.dataset.os = /Mac|iPhone|iPad/.test(p + ua) ? "mac" : /Win/.test(p + ua) ? "windows" : /Android/.test(ua) ? "android" : "linux";
    if (window.__TAURI_INTERNALS__) d.dataset.native = "1";
    if (d.dataset.chromeFallback && !window.__MEWLITH_FORCE_CHROME__ && d.dataset.chrome !== "custom") d.dataset.chrome = d.dataset.chromeFallback;
  } catch (e) {}
})();

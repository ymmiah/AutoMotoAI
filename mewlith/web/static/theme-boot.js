// Applies the saved theme/accent before first paint (no flash). Not secret: theme only.
// Theme names are midnight | cloud | violet | system; "system" resolves to
// midnight/cloud by OS preference. Legacy stored values ("dark"/"light") resolve
// to midnight/cloud. The resolved name (never dark/light) goes on dataset.theme.
(function () {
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
    var resolved;
    if (t === "cloud" || t === "light") resolved = "cloud";
    else if (t === "violet") resolved = "violet";
    else if (t === "system") resolved = window.matchMedia("(prefers-color-scheme: dark)").matches ? "midnight" : "cloud";
    else resolved = "midnight";
    document.documentElement.dataset.theme = resolved;
    if (a) document.documentElement.style.setProperty("--accent", a);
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

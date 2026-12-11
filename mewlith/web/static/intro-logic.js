// Launch intro and "What's new": the pure decisions, with no DOM, WebGL or audio.
// Loaded by intro.js in the browser and by apps/desktop/test/intro-logic.cjs in
// Node, so every rule below is unit-tested on its own.
//
// SPDX-License-Identifier: AGPL-3.0-only (commercial licence available; see COMMERCIAL-LICENSE.md)
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.MewlithIntroLogic = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  // Timeline of the 3D intro, in seconds. intro.js, the 2D fallback, the CSS
  // captions and the synthesised sting all read these so they stay in step.
  const TIMELINE = Object.freeze({
    flyEnd: 1.6,        // shards have locked into the Mewlith mark
    pullBack: 2.5,      // the camera starts to pull back
    split: 2.9,         // the mark splits into AutoMoto and Mew
    captionA: 3.5,      // AutoMoto's one-line intro
    captionM: 3.8,      // Mew's one-line intro
    merge: 5.2,         // both merge back into the mark
    ready: 5.8,         // the mark has re-formed: "Ready" + a soft shimmer, held so it never just vanishes
    dissolve: 7.8,      // after about 2 s of "Ready", the mark dissolves into the app
    end: 8.6,           // overlay cross-fades away, the normal app is showing
  });
  // Reduced motion: no movement at all, just a short cross-fade of the same words.
  const REDUCED_END = 4.6;

  // Strict-enough version test for "did the app change version?". Accepts
  // 5.6.1, 5.6.0-beta.3, the PEP 440 form 5.6.2b1, 5.6.1+2. Anything else is unknown.
  const VERSION_RE = /^\d+\.\d+\.\d+(?:-beta\.\d+|b\d+)?(?:\+[0-9A-Za-z.]{1,16})?$/;
  /** 5.6.2b1 and 5.6.2-beta.1 are the same release; build suffixes are ignored. */
  function versionKey(v) {
    return String(v || "").replace(/-beta\./, "b").replace(/\+.*$/, "");
  }
  /** The form shown to people: 5.6.2b1 -> 5.6.2-beta.1. */
  function displayVersion(v) {
    return String(v || "").replace(/(\d+\.\d+\.\d+)b(\d+)/, "$1-beta.$2");
  }

  /**
   * Should the intro play on this page load, and how?
   *   version      running app version (from the page meta tag)
   *   seenVersion  version the intro last played for, or null/"" if never
   *   priorUse     true when this browser/profile was used before the intro existed
   *   enabled      the "Play intro on updates" setting (default true)
   *   automated    navigator.webdriver: browser tests never see the overlay
   *   param        ?intro= value: "force" (play now), "force-3d" (play now in 3D even on a
   *                software GPU; for screenshots and tests), "off" (never this load)
   *   reducedMotion, webgl, weakDevice  feed the render mode
   * Returns { show, kind, mode, markSeen } where kind is first | update | replay | none.
   */
  function decideIntro(o) {
    const opts = o || {};
    const version = String(opts.version || "");
    const seen = opts.seenVersion ? String(opts.seenVersion) : "";
    const none = { show: false, kind: "none", mode: "none", markSeen: false };
    if (opts.param === "off") return none;
    const mode = renderMode(opts);
    if (opts.param === "force" || opts.param === "force-3d") {
      const forcedMode = opts.param === "force-3d" && !opts.reducedMotion ? "3d" : mode;
      return { show: true, kind: seen && seen !== version ? "update" : "replay", mode: forcedMode, markSeen: false };
    }
    // Automation (Playwright, Selenium) never gets an overlay unless asked for
    // with ?intro=force, so existing browser tests and screenshots are unchanged.
    if (opts.automated) return none;
    if (!VERSION_RE.test(version)) return none;
    let kind;
    if (!seen) kind = opts.priorUse ? "update" : "first";
    else if (seen !== version) kind = "update";
    else return none;
    // First launch always plays once; the switch only governs updates.
    if (kind === "update" && opts.enabled === false) return { ...none, markSeen: true };
    return { show: true, kind, mode, markSeen: true };
  }

  /** "3d" | "2d" | "reduced". */
  function renderMode(o) {
    const opts = o || {};
    if (opts.reducedMotion) return "reduced";
    if (opts.webgl === false || opts.weakDevice) return "2d";
    return "3d";
  }

  /** Coarse "weak device" test from what the browser exposes. */
  function weakDevice(nav) {
    const n = nav || {};
    const cores = Number(n.hardwareConcurrency || 0);
    const memory = Number(n.deviceMemory || 0);
    return (cores > 0 && cores <= 2) || (memory > 0 && memory < 2);
  }

  /**
   * Low-FPS check for the first second of the 3D scene: true when the median
   * frame took longer than 1000/minFps ms. Needs at least 12 frames to judge.
   */
  function fpsTooLow(frameMs, minFps) {
    const limit = 1000 / (minFps || 24);
    const xs = (frameMs || []).filter((x) => Number.isFinite(x) && x > 0).slice().sort((a, b) => a - b);
    if (xs.length < 12) return false;
    return xs[Math.floor(xs.length / 2)] > limit;
  }

  /** Is a keyboard event one that should skip the intro? Tab moves focus, modifiers alone do nothing. */
  function isSkipKey(key) {
    return !["Tab", "Shift", "Control", "Alt", "Meta", "CapsLock", "Fn", "OS", "Unidentified"].includes(String(key || ""));
  }

  // ---------------------------------------------------------- What's new data
  const WHATS_NEW_ICONS = Object.freeze(["mew", "automoto", "palette", "layout", "wand", "touch", "sparkle",
    "gauge", "sidebar", "queue", "settings", "shield", "chip"]);
  const LIMITS = Object.freeze({ title: 60, body: 240, why: 160, cards: 8, releaseTitle: 70 });

  /** Validate the parsed whats-new.json. Returns a list of problems (empty = valid). */
  function validateWhatsNew(data) {
    const problems = [];
    if (!data || typeof data !== "object") return ["the file must be a JSON object"];
    if (data.schema !== 1) problems.push("schema must be 1");
    if (!Array.isArray(data.releases) || !data.releases.length) return problems.concat("releases must be a non-empty list");
    const versions = new Set();
    const ids = new Set();
    data.releases.forEach((rel, ri) => {
      const where = `releases[${ri}]`;
      if (!rel || typeof rel !== "object") { problems.push(`${where} must be an object`); return; }
      const v = rel.version;
      if (!(v === "unreleased" || VERSION_RE.test(String(v || "")))) problems.push(`${where}.version must be a version like 5.6.1 or "unreleased"`);
      if (versions.has(v)) problems.push(`${where}.version ${v} is listed twice`);
      versions.add(v);
      if (typeof rel.title !== "string" || !rel.title.trim() || rel.title.length > LIMITS.releaseTitle) problems.push(`${where}.title must be 1-${LIMITS.releaseTitle} characters`);
      if (!Array.isArray(rel.cards) || !rel.cards.length || rel.cards.length > LIMITS.cards) { problems.push(`${where}.cards must hold 1-${LIMITS.cards} cards`); return; }
      rel.cards.forEach((c, ci) => {
        const at = `${where}.cards[${ci}]`;
        if (!c || typeof c !== "object") { problems.push(`${at} must be an object`); return; }
        if (typeof c.id !== "string" || !/^[a-z0-9-]{2,40}$/.test(c.id)) problems.push(`${at}.id must be lower-case-with-dashes`);
        else if (ids.has(c.id)) problems.push(`${at}.id ${c.id} is used twice`);
        else ids.add(c.id);
        if (!WHATS_NEW_ICONS.includes(c.icon)) problems.push(`${at}.icon must be one of ${WHATS_NEW_ICONS.join(", ")}`);
        for (const [field, max] of [["title", LIMITS.title], ["body", LIMITS.body], ["why", LIMITS.why]]) {
          const val = c[field];
          if (typeof val !== "string" || !val.trim()) problems.push(`${at}.${field} is required`);
          else if (val.length > max) problems.push(`${at}.${field} is longer than ${max} characters`);
          else if (/[<>]/.test(val)) problems.push(`${at}.${field} must be plain text (no < or >)`);
        }
        const extra = Object.keys(c).filter((k) => !["id", "icon", "title", "body", "why"].includes(k));
        if (extra.length) problems.push(`${at} has unknown fields: ${extra.join(", ")}`);
      });
    });
    return problems;
  }

  /**
   * Cards to show for the running version: the "unreleased" block (changes on
   * main that ship with this build) first, then the block for this version.
   * If neither exists, the newest released block. Returns { title, cards }.
   */
  function whatsNewFor(data, version) {
    const rels = (data && Array.isArray(data.releases)) ? data.releases : [];
    const key = versionKey(version);
    const pick = rels.filter((r) => r && (r.version === "unreleased" || versionKey(r.version) === key));
    const chosen = pick.length ? pick : rels.filter((r) => r && r.version !== "unreleased").slice(0, 1);
    const cards = [];
    chosen.forEach((r) => (r.cards || []).forEach((c) => cards.push(c)));
    return { title: chosen.length ? chosen[0].title : "What's new", cards };
  }

  // ------------------------------------------------------------ brand mark
  // The Mewlith cat mark, the same three strokes as static/brand/mewlith-cat-*.svg
  // (viewBox 0 0 110 110, drawn at translate(5 8)). Sampled into points for the 3D
  // shards, so the intro always matches the shipped logo.
  const CAT_PATHS = Object.freeze([
    { w: 7.4, d: "M15 45 L24 10 L42 22 Q50 20 58 22 L76 10 L85 45 Q89 58 82 69 Q77 80 65 85 L65 63 L50 75 L35 63 L35 85 Q23 80 18 69 Q11 58 15 45 Z" },
    { w: 5.2, d: "M35 37 L44 44 L35 51 M52 51 H62" },
    { w: 4.8, d: "M5 46 L16 48 M5 57 L17 55 M84 48 L95 46 M83 55 L95 57" },
  ]);

  /** Parse the small path subset the mark uses (M L H V Q Z, absolute) into segments. */
  function pathSegments(d) {
    const toks = String(d).match(/[MLHVQZ]|-?\d*\.?\d+/g) || [];
    const segs = [];
    let i = 0, cmd = "", x = 0, y = 0, sx = 0, sy = 0;
    const num = () => parseFloat(toks[i++]);
    while (i < toks.length) {
      if (/[MLHVQZ]/.test(toks[i])) cmd = toks[i++];
      if (cmd === "M") { x = sx = num(); y = sy = num(); cmd = "L"; continue; }
      if (cmd === "L") { const nx = num(), ny = num(); segs.push({ t: "L", a: [x, y], b: [nx, ny] }); x = nx; y = ny; }
      else if (cmd === "H") { const nx = num(); segs.push({ t: "L", a: [x, y], b: [nx, y] }); x = nx; }
      else if (cmd === "V") { const ny = num(); segs.push({ t: "L", a: [x, y], b: [x, ny] }); y = ny; }
      else if (cmd === "Q") { const cx = num(), cy = num(), nx = num(), ny = num(); segs.push({ t: "Q", a: [x, y], c: [cx, cy], b: [nx, ny] }); x = nx; y = ny; }
      else if (cmd === "Z") { if (x !== sx || y !== sy) segs.push({ t: "L", a: [x, y], b: [sx, sy] }); x = sx; y = sy; }
      else i++;
    }
    return segs;
  }

  function segPoint(s, t) {
    if (s.t === "L") return [s.a[0] + (s.b[0] - s.a[0]) * t, s.a[1] + (s.b[1] - s.a[1]) * t];
    const u = 1 - t;
    return [u * u * s.a[0] + 2 * u * t * s.c[0] + t * t * s.b[0], u * u * s.a[1] + 2 * u * t * s.c[1] + t * t * s.b[1]];
  }

  function segLength(s) {
    if (s.t === "L") return Math.hypot(s.b[0] - s.a[0], s.b[1] - s.a[1]);
    let len = 0, prev = segPoint(s, 0);
    for (let k = 1; k <= 16; k++) { const p = segPoint(s, k / 16); len += Math.hypot(p[0] - prev[0], p[1] - prev[1]); prev = p; }
    return len;
  }

  /** Deterministic PRNG so the intro looks the same every time (and in tests). */
  function rng(seed) {
    let s = seed >>> 0 || 1;
    return function () { s ^= s << 13; s >>>= 0; s ^= s >> 17; s ^= s << 5; s >>>= 0; return s / 4294967296; };
  }

  /**
   * n points spread evenly along the mark's strokes, each jittered inside its
   * stroke width and given a little depth. Coordinates are centred on the mark
   * and scaled so the mark spans about -1..1 horizontally; y points up.
   */
  function sampleCatMark(n, seed) {
    const rand = rng(seed || 7);
    const all = [];
    CAT_PATHS.forEach((p) => pathSegments(p.d).forEach((s) => all.push({ s, w: p.w, len: segLength(s) })));
    const total = all.reduce((a, b) => a + b.len * b.w, 0);
    const out = [];
    all.forEach((e) => {
      const count = Math.max(1, Math.round(n * (e.len * e.w) / total));
      for (let k = 0; k < count && out.length < n; k++) {
        const t = (k + rand()) / count;
        const p = segPoint(e.s, Math.min(1, t));
        const q = segPoint(e.s, Math.min(1, t + 0.01));
        const dx = q[0] - p[0], dy = q[1] - p[1], l = Math.hypot(dx, dy) || 1;
        const off = (rand() - 0.5) * e.w;
        const px = p[0] + (-dy / l) * off, py = p[1] + (dx / l) * off;
        // Mark centre in path units is about (50, 47.5); 50 units -> 1.0.
        out.push([(px - 50) / 50, -(py - 47.5) / 50, (rand() - 0.5) * 0.16]);
      }
    });
    while (out.length < n) out.push(out[Math.floor(rand() * out.length)].slice());
    return out;
  }

  return {
    TIMELINE, REDUCED_END, VERSION_RE, WHATS_NEW_ICONS, LIMITS, CAT_PATHS,
    decideIntro, renderMode, weakDevice, fpsTooLow, isSkipKey,
    validateWhatsNew, whatsNewFor, versionKey, displayVersion, pathSegments, sampleCatMark, rng,
  };
});

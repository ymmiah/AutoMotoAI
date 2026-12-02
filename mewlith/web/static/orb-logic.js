// In-chat assistant orb: the pure rules, with no DOM, WebGL or audio. Loaded by
// orb.js in the browser and by apps/desktop/test/orb-logic.cjs in Node, so each
// rule is unit-tested on its own.
//
// SPDX-License-Identifier: AGPL-3.0-only (commercial licence available; see COMMERCIAL-LICENSE.md)
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.MewlithOrbLogic = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const STATES = Object.freeze(["idle", "listening", "speaking", "thinking"]);
  const AGENTS = Object.freeze(["automoto", "mew"]);
  const FPS = 30; // the orb never draws faster than this
  const LABELS = Object.freeze({ idle: "", listening: "Listening…", speaking: "Speaking…", thinking: "Thinking…" });

  /** A fresh orb model: nothing running, AutoMoto (the default agent) in charge. */
  function initial() {
    return { listening: false, speaking: false, running: false, label: "", agents: ["automoto"], listenId: null, speakId: null };
  }

  /** Only known agent ids, de-duplicated, AutoMoto first; never empty. */
  function normaliseAgents(ids) {
    const out = [];
    (Array.isArray(ids) ? ids : []).forEach((x) => {
      const id = String((x && x.id) || x || "").toLowerCase().replace(/^@/, "");
      if (AGENTS.includes(id) && !out.includes(id)) out.push(id);
    });
    out.sort((a, b) => AGENTS.indexOf(a) - AGENTS.indexOf(b));
    return out.length ? out : ["automoto"];
  }

  const clean = (s) => String(s == null ? "" : s).replace(/\s+/g, " ").trim().slice(0, 80);

  /**
   * Apply one event and return the new model (the input is never changed).
   *   run-start {label?}      a reply started: thinking, AutoMoto unless told otherwise
   *   run-label {label}       the step text the chat shows, e.g. "Searching the web…"
   *   run-agents {agents}     who leads and helps this turn (the server's "agents" event)
   *   run-step {agent}        an agent did a step: it joins the set
   *   run-end                 the reply finished, failed or was stopped
   *   listen-start / listen-end   voice typing on / off
   *   speak-start / speak-end     read aloud on / off
   */
  function reduce(model, ev) {
    const m = { ...(model || initial()) };
    const e = ev || {};
    switch (e.type) {
      case "run-start": m.running = true; m.label = clean(e.label) || LABELS.thinking; m.agents = normaliseAgents(e.agents); break;
      case "run-label": if (m.running && clean(e.label)) m.label = clean(e.label); break;
      case "run-agents": if (m.running) m.agents = normaliseAgents(e.agents); break;
      case "run-step": if (m.running && e.agent) m.agents = normaliseAgents([...m.agents, e.agent]); break;
      case "run-end": m.running = false; m.label = ""; m.agents = ["automoto"]; break;
      // Ids stop a late "end" from an earlier session (read aloud restarted on another
      // reply, say) from hiding the session that is running now.
      case "listen-start": m.listening = true; m.listenId = e.id == null ? null : e.id; break;
      case "listen-end": if (e.id == null || m.listenId == null || e.id === m.listenId) m.listening = false; break;
      case "speak-start": m.speaking = true; m.speakId = e.id == null ? null : e.id; break;
      case "speak-end": if (e.id == null || m.speakId == null || e.id === m.speakId) m.speaking = false; break;
      default: return model || initial();
    }
    return m;
  }

  /** The one state to show. The user's own voice wins, then the reply being read, then work. */
  function stateOf(model) {
    const m = model || initial();
    if (m.listening) return "listening";
    if (m.speaking) return "speaking";
    if (m.running) return "thinking";
    return "idle";
  }

  /**
   * Where each view goes. The large centred orb (the voice stage) shows only while
   * voice is in use; the compact orb in the reply's working line shows while a
   * reply is being worked on.
   */
  function views(model) {
    const m = model || initial();
    const st = stateOf(m);
    return {
      stage: st === "listening" || st === "speaking" ? st : null,
      compact: m.running ? "thinking" : null,
      label: st === "thinking" ? (m.label || LABELS.thinking) : LABELS[st],
      agents: m.agents && m.agents.length ? m.agents.slice() : ["automoto"],
    };
  }

  /** Text for the polite live region, or "" when nothing needs saying. */
  function announcement(prev, next) {
    const a = views(prev), b = views(next);
    if (b.stage && b.stage !== a.stage) return b.stage === "listening" ? "Listening" : "Reading the reply aloud";
    if (!b.stage && a.stage) return b.compact ? b.label : "";
    if (!b.stage && b.compact && b.label !== a.label) return b.label;
    return "";
  }

  /** Is the orb on at all? Off in browser automation unless ?orb=force, so tests and baselines stay put. */
  function enabled(o) {
    const opts = o || {};
    if (opts.param === "off") return false;
    if (opts.param === "force" || opts.param === "force-3d") return true;
    if (opts.automated) return false;
    return opts.setting !== false;
  }

  /** "3d" | "2d" | "reduced": the same rules the launch intro uses. */
  function renderMode(o) {
    const opts = o || {};
    if (opts.reducedMotion) return "reduced";
    if (opts.webgl === false || opts.weakDevice) return "2d";
    return "3d";
  }

  /** Coarse "weak device" test (same as the intro's). */
  function weakDevice(nav) {
    const n = nav || {};
    const cores = Number(n.hardwareConcurrency || 0);
    const memory = Number(n.deviceMemory || 0);
    return (cores > 0 && cores <= 2) || (memory > 0 && memory < 2);
  }

  /**
   * How the listening orb follows the voice. "analyser" reads the microphone level
   * with a Web Audio AnalyserNode, but only when the browser already has microphone
   * permission (no extra prompt) and not on Android, where a second capture stops
   * voice typing. Otherwise "events": it pulses on the speech recogniser's own events.
   */
  function micSource(o) {
    const opts = o || {};
    if (!opts.getUserMedia || !opts.audioContext) return "events";
    if (opts.android) return "events";
    return opts.permission === "granted" ? "analyser" : "events";
  }

  /** RMS of 8-bit time-domain samples (128 = silence) mapped to 0..1 with a speech-friendly gain. */
  function levelFromBytes(bytes) {
    const n = bytes ? bytes.length : 0;
    if (!n) return 0;
    let sum = 0;
    for (let i = 0; i < n; i++) { const v = (bytes[i] - 128) / 128; sum += v * v; }
    return Math.min(1, Math.sqrt(sum / n) * 4);
  }

  /** Smooth a level: quick to rise, slower to fall, so the orb breathes instead of flickering. */
  function smooth(prev, target, dt) {
    const p = Number.isFinite(prev) ? prev : 0, t = Math.min(1, Math.max(0, Number(target) || 0));
    const k = 1 - Math.exp(-(t > p ? 18 : 5) * Math.max(0, dt || 0));
    return p + (t - p) * k;
  }

  /**
   * Level when there is no audio to measure (read aloud, or voice typing without
   * an analyser): a gentle rhythm plus a pulse that decays after each word or
   * speech event. t and lastPulse are in seconds.
   */
  function synthLevel(t, lastPulse) {
    const base = 0.22 + 0.10 * Math.sin(t * 5.1) + 0.06 * Math.sin(t * 8.3 + 1.3);
    const since = Number.isFinite(lastPulse) ? t - lastPulse : Infinity;
    const pulse = since >= 0 && since < 0.6 ? 0.5 * Math.exp(-since * 6) : 0;
    return Math.min(1, Math.max(0, base + pulse));
  }

  /** Frame cap: draw only when at least one frame interval (minus a little slack) has passed. */
  function shouldDraw(now, last, fps) {
    if (!Number.isFinite(last)) return true;
    return now - last >= 1000 / (fps || FPS) - 2;
  }

  /** Low-FPS check (same idea as the intro): median frame slower than 1000/minFps ms over 12+ frames. */
  function fpsTooLow(frameMs, minFps) {
    const limit = 1000 / (minFps || 20);
    const xs = (frameMs || []).filter((x) => Number.isFinite(x) && x > 0).slice().sort((a, b) => a - b);
    if (xs.length < 12) return false;
    return xs[Math.floor(xs.length / 2)] > limit;
  }

  return {
    STATES, AGENTS, FPS, LABELS,
    initial, normaliseAgents, reduce, stateOf, views, announcement,
    enabled, renderMode, weakDevice, micSource, levelFromBytes, smooth, synthLevel, shouldDraw, fpsTooLow,
  };
});

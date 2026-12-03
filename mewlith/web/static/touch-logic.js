// Touch and sound for the animated orb and the launch intro: the pure maths, with no
// DOM, WebGL or audio, so each rule is unit-tested in Node. Loaded by orb.js and
// intro.js in the browser and by apps/desktop/test/touch-logic.cjs.
//
// The numbers are the ones tuned on the website (mewlith.com "What's new" orb):
// a gravity well that pulls the particles toward the finger and springs them back on
// release, a ring pulse on a tap, and a vibration that follows the sound's loudness
// (bass, mids and highs). The shaders in orb.js are built from TUNING, so there is one
// source of truth.
//
// SPDX-License-Identifier: AGPL-3.0-only (commercial licence available; see COMMERCIAL-LICENSE.md)
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.MewlithTouchLogic = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  /** Distances are in units of the orb's radius R. */
  const TUNING = Object.freeze({
    pull: 0.35,        // peak displacement toward the finger (R)
    well: 0.9,         // pull radius at full strength (R)
    core: 0.18,        // inside this distance the pull fades out, so particles don't jitter on the finger (R)
    waveSpeed: 3.4,    // tap ring speed (R per second)
    waveBand: 0.08,    // tap ring thickness (R squared)
    waveGain: 0.3,     // tap ring push (R)
    waveLife: 1.1,     // seconds a tap ring lasts
    maxWaves: 3,
    bass: 0.13,        // outward thump at full bass (R)
    vibe: 0.05,        // radial shake at full mids / highs (fraction of the radius)
    reach: 1.5,        // the chat orb sits in a bigger canvas than the website's, so its reference radius R is 1.5 x the sphere's
    stiff: 140, damp: 12, // the finger spring (damping ratio about 0.5: a small bounce on release)
    kMin: -0.3, kMax: 1.1,
    tapMs: 350, tapSlop: 8, // a tap is a press shorter than this that moves less than this many px
    buzzMs: 12, buzzGapMs: 120,
  });

  const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

  /** One step of the finger spring. s = { k, v }; target is 1 while pressed, else 0. Returns s. */
  function stepSpring(s, target, dt) {
    const d = Math.min(0.05, Math.max(0, Number(dt) || 0));
    const a = TUNING.stiff * (target - s.k) - TUNING.damp * s.v;
    s.v += a * d;
    s.k = clamp(s.k + s.v * d, TUNING.kMin, TUNING.kMax);
    if (s.k === TUNING.kMin || s.k === TUNING.kMax) s.v = 0;
    return s;
  }

  /**
   * Gravity well: how far a particle moves toward the finger. (dx, dy) runs from the
   * particle to the finger, R is the orb radius (same units), k the spring value.
   * A negative k (the bounce after release) pushes away a little.
   */
  function pullOffset(dx, dy, R, k) {
    const dist = Math.hypot(dx, dy) + 1e-6;
    const well = clamp(Math.abs(k), 0.05, 1) * TUNING.well * R;
    const mag = k * TUNING.pull * R * Math.min(1, dist / (TUNING.core * R)) / (1 + (dist * dist) / (well * well + 1e-9));
    return [(dx / dist) * mag, (dy / dist) * mag];
  }

  /** Tap ring: the push on a particle at (rx, ry) from the tap point, `age` seconds after the tap. */
  function waveOffset(rx, ry, R, age) {
    if (!(age >= 0) || age >= TUNING.waveLife) return [0, 0];
    const rd = Math.hypot(rx, ry) + 1e-6;
    const front = age * R * TUNING.waveSpeed;
    const band = Math.exp(-((rd - front) ** 2) / (R * R * TUNING.waveBand));
    const mag = band * (TUNING.waveLife - age) * R * TUNING.waveGain;
    return [(rx / rd) * mag, (ry / rd) * mag];
  }

  /** Bass thump: outward from the centre, with the particle's own rhythm (phase 0..2pi). */
  function bassOffset(rx, ry, R, bass, t, phase) {
    const rd = Math.hypot(rx, ry) + 1e-6;
    const mag = clamp(bass, 0, 1) * TUNING.bass * R * (0.6 + 0.4 * Math.sin(phase + t * 9));
    return [(rx / rd) * mag, (ry / rd) * mag];
  }

  /** Radial shake factor (about 1) from the mids and highs; r is the particle's random 0..1. */
  function vibration(t, r, mid, high) {
    return 1 + (Math.sin(t * 38 + r * 18.84) * clamp(high, 0, 1) * TUNING.vibe + Math.sin(t * 17 + r * 6.28) * clamp(mid, 0, 1) * TUNING.vibe) * 1.2;
  }

  /** Loudness (0..1) and three bands from an analyser's frequency bytes (0..255 per bin). */
  function bandsFromBytes(bytes) {
    const out = { level: 0, bass: 0, mid: 0, high: 0 };
    const n = bytes ? bytes.length : 0;
    if (!n) return out;
    const a = Math.max(1, Math.floor(n * 0.08)), b = Math.max(a + 1, Math.floor(n * 0.4));
    let sb = 0, sm = 0, sh = 0;
    for (let i = 0; i < n; i++) { const v = bytes[i]; if (i < a) sb += v; else if (i < b) sm += v; else sh += v; }
    out.bass = Math.min(1, sb / a / 200);
    out.mid = Math.min(1, sm / Math.max(b - a, 1) / 140);
    out.high = Math.min(1, sh / Math.max(n - b, 1) / 90);
    out.level = Math.min(1, (sb + sm + sh) / n / 110);
    return out;
  }

  /** Bands when there is no audio to measure (read aloud): follow the synthetic level and word pulses. */
  function synthBands(level, t, lastPulse) {
    const lv = clamp(Number(level) || 0, 0, 1);
    const since = Number.isFinite(lastPulse) ? t - lastPulse : Infinity;
    const p = since >= 0 && since < 0.6 ? Math.exp(-since * 6) : 0;
    return { level: lv, bass: lv * 0.9, mid: lv * 0.6, high: Math.min(1, lv * (0.25 + p)) };
  }

  /** Ease bands toward a target (quick to rise, slower to fall). Mutates and returns `cur`. */
  function easeBands(cur, target, dt) {
    const k = 1 - Math.exp(-14 * Math.max(0, dt || 0));
    for (const key of ["level", "bass", "mid", "high"]) cur[key] += ((target[key] || 0) - cur[key]) * k;
    return cur;
  }

  /** Was this press a tap (short, and barely moved)? */
  function isTap(downMs, upMs, movedPx) {
    return upMs - downMs <= TUNING.tapMs && movedPx <= TUNING.tapSlop;
  }

  /** Reference radius R in clip space (-1..1) for a camera `z` away (0.9 rad field of view, sphere radius 0.42), times TUNING.reach. */
  function clipRadius(z, fov) {
    return TUNING.reach * 0.42 / (Math.tan((fov || 0.9) / 2) * z);
  }

  return { TUNING, stepSpring, pullOffset, waveOffset, bassOffset, vibration, bandsFromBytes, synthBands, easeBands, isTap, clipRadius };
});

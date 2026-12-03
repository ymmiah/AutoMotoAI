// Unit tests (no browser) for the orb's touch and sound maths: the gravity well, the spring
// back, tap rings, the bass/mid/high bands and the tap rule. The same numbers drive the
// shaders in orb.js and intro.js and match the website's orb.
// SPDX-License-Identifier: AGPL-3.0-only
const assert = require('node:assert/strict');
const path = require('node:path');
const root = path.resolve(__dirname, '../../..');
const T = require(path.join(root, 'mewlith/web/static/touch-logic.js'));

let n = 0;
const test = (name, fn) => { fn(); n++; console.log(`ok ${n} - ${name}`); };
const near = (a, b, eps, msg) => assert.ok(Math.abs(a - b) <= eps, `${msg || ''} ${a} vs ${b}`);

test('tuning matches the website orb', () => {
  assert.equal(T.TUNING.pull, 0.35);
  assert.equal(T.TUNING.well, 0.9);
  assert.equal(T.TUNING.core, 0.18);
  assert.equal(T.TUNING.waveSpeed, 3.4);
  assert.equal(T.TUNING.waveLife, 1.1);
  assert.equal(T.TUNING.maxWaves, 3);
  assert.ok(Object.isFrozen(T.TUNING));
});

test('the pull goes toward the finger, never past the cap, and fades inside the core', () => {
  const R = 100;
  for (const [dx, dy] of [[60, 0], [0, -80], [-120, 90], [200, 50]]) {
    const [ox, oy] = T.pullOffset(dx, dy, R, 1);
    assert.ok(ox * dx + oy * dy > 0, 'moves toward the finger');
    assert.ok(Math.hypot(ox, oy) <= T.TUNING.pull * R + 1e-9, 'at most 0.35 R');
    near(ox / Math.hypot(ox, oy), dx / Math.hypot(dx, dy), 1e-6, 'straight at it');
  }
  const [cx, cy] = T.pullOffset(1, 0, R, 1);
  const full = Math.hypot(...T.pullOffset(T.TUNING.core * R, 0, R, 1));
  assert.ok(Math.hypot(cx, cy) < full * 0.1, 'no jitter on the finger itself');
  assert.deepEqual(T.pullOffset(50, 0, R, 0).map((v) => Math.abs(v)), [0, 0]);
  assert.ok(T.pullOffset(50, 0, R, -0.2)[0] < 0, 'the bounce after release pushes away a little');
});

test('the pull is strongest near the orb and weakens far away', () => {
  const near1 = Math.hypot(...T.pullOffset(50, 0, 100, 1)), far = Math.hypot(...T.pullOffset(400, 0, 100, 1));
  assert.ok(near1 > far * 4, `${near1} vs ${far}`);
});

test('the finger spring rises to 1 while pressed, overshoots a little on release, and settles at 0', () => {
  const s = { k: 0, v: 0 };
  for (let i = 0; i < 60; i++) T.stepSpring(s, 1, 1 / 30);
  near(s.k, 1, 0.03, 'held');
  let min = 0;
  for (let i = 0; i < 90; i++) { T.stepSpring(s, 0, 1 / 30); min = Math.min(min, s.k); }
  assert.ok(min < -0.005 && min >= T.TUNING.kMin, `a small bounce (${min.toFixed(3)})`);
  near(s.k, 0, 0.01, 'settled');
  assert.equal(T.stepSpring({ k: 0.5, v: 0 }, 1, -1).k, 0.5, 'a negative step changes nothing');
  assert.ok(T.stepSpring({ k: 0.5, v: 0 }, 1, 100).k < T.TUNING.kMax + 1e-9, 'a long stall is capped');
});

test('a tap ring starts at the tap, travels out, peaks on its front and is gone after its life', () => {
  const R = 100;
  const at = (age, r) => Math.hypot(...T.waveOffset(r, 0, R, age));
  const front = 0.2 * R * T.TUNING.waveSpeed;
  assert.ok(at(0.2, front) > at(0.2, front + 80) * 5, 'strongest on the front');
  assert.ok(at(0.2, front) > at(0.2, front - 60) * 5, 'and weak inside it');
  assert.ok(T.waveOffset(front, 0, R, 0.2)[0] > 0, 'pushes outward');
  assert.deepEqual(T.waveOffset(50, 0, R, T.TUNING.waveLife), [0, 0]);
  assert.deepEqual(T.waveOffset(50, 0, R, -1), [0, 0]);
  assert.ok(at(0.9, 0.9 * R * 3.4) < at(0.1, 0.1 * R * 3.4), 'fades with age');
});

test('bass thumps outward; vibration shakes about 1 and stays small', () => {
  const [bx, by] = T.bassOffset(30, 40, 100, 1, 1, 0);
  assert.ok(bx > 0 && by > 0 && Math.hypot(bx, by) <= T.TUNING.bass * 100 + 1e-9);
  assert.deepEqual(T.bassOffset(30, 40, 100, 0, 1, 0), [0, 0]);
  let lo = 9, hi = 0;
  for (let t = 0; t < 2; t += 0.01) { const v = T.vibration(t, 0.3, 1, 1); lo = Math.min(lo, v); hi = Math.max(hi, v); }
  assert.ok(lo > 0.85 && hi < 1.15 && hi - lo > 0.05, `${lo}..${hi}`);
  assert.equal(T.vibration(3, 0.3, 0, 0), 1, 'silent: no shake');
});

test('bands: silence is zero; a low tone is bass, a high tone is highs; all within 0..1', () => {
  const silent = T.bandsFromBytes(new Uint8Array(256));
  assert.deepEqual(silent, { level: 0, bass: 0, mid: 0, high: 0 });
  assert.deepEqual(T.bandsFromBytes(null), { level: 0, bass: 0, mid: 0, high: 0 });
  const low = new Uint8Array(256); low.fill(255, 0, 20);
  const hi = new Uint8Array(256); hi.fill(255, 160, 256);
  const a = T.bandsFromBytes(low), b = T.bandsFromBytes(hi);
  assert.ok(a.bass > 0.9 && a.high === 0 && a.level > 0.05);
  assert.ok(b.high > 0.9 && b.bass === 0 && b.level > 0.2);
  for (const v of [a, b, T.bandsFromBytes(new Uint8Array(256).fill(255))]) for (const k of Object.keys(v)) assert.ok(v[k] >= 0 && v[k] <= 1);
});

test('without audio the bands follow the level and each word pulse; easing never overshoots', () => {
  const calm = T.synthBands(0.2, 5, -10), word = T.synthBands(0.2, 5, 4.95);
  assert.ok(word.high > calm.high, 'a word makes the highs jump');
  assert.equal(T.synthBands(7, 1, NaN).bass <= 0.9, true);
  assert.deepEqual(T.synthBands(0, 1, 0.99).bass, 0);
  const cur = { level: 0, bass: 0, mid: 0, high: 0 };
  T.easeBands(cur, { level: 1, bass: 1, mid: 1, high: 1 }, 0.1);
  assert.ok(cur.bass > 0.5 && cur.bass < 1);
  for (let i = 0; i < 100; i++) T.easeBands(cur, { level: 1, bass: 1, mid: 1, high: 1 }, 0.1);
  near(cur.bass, 1, 1e-6);
});

test('a tap is short and barely moves; a drag or a long press is not a tap', () => {
  assert.equal(T.isTap(0, 120, 2), true);
  assert.equal(T.isTap(0, T.TUNING.tapMs, T.TUNING.tapSlop), true);
  assert.equal(T.isTap(0, 600, 2), false);
  assert.equal(T.isTap(0, 100, 30), false);
});

test('the orb radius in clip space follows the camera (nearer is bigger)', () => {
  near(T.clipRadius(2.15), 0.404 * T.TUNING.reach, 0.008);
  assert.ok(T.clipRadius(1.75) > T.clipRadius(2.15));
});

console.log(`touch-logic: ${n} passed`);

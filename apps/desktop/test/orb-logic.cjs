// Unit tests for the in-chat assistant orb's rules (no browser): the state machine,
// which views show, announcements, when it is on, the render fallbacks, the mic
// level source, level maths and the frame cap.
// SPDX-License-Identifier: AGPL-3.0-only
const assert = require('node:assert/strict');
const path = require('node:path');
const root = path.resolve(__dirname, '../../..');
const L = require(path.join(root, 'mewlith/web/static/orb-logic.js'));
const I = require(path.join(root, 'mewlith/web/static/intro-logic.js'));

let n = 0;
const test = (name, fn) => { fn(); n++; console.log(`ok ${n} - ${name}`); };
const run = (...evs) => evs.reduce((m, e) => L.reduce(m, e), L.initial());

test('starts idle with nothing showing', () => {
  const m = L.initial();
  assert.equal(L.stateOf(m), 'idle');
  assert.deepEqual(L.views(m), { stage: null, compact: null, label: '', agents: ['automoto'] });
});
test('a reply starts: thinking in the compact orb with the default label', () => {
  const m = run({ type: 'run-start' });
  assert.equal(L.stateOf(m), 'thinking');
  assert.equal(L.views(m).compact, 'thinking');
  assert.equal(L.views(m).stage, null);
  assert.equal(L.views(m).label, 'Thinking…');
});
test('step labels follow the chat (e.g. Searching the web…) and are tidied', () => {
  const m = run({ type: 'run-start', label: 'Working on it…' }, { type: 'run-label', label: '  Searching   the web… ' });
  assert.equal(L.views(m).label, 'Searching the web…');
  assert.equal(run({ type: 'run-start' }, { type: 'run-label', label: 'x'.repeat(200) }).label.length, 80);
  assert.equal(run({ type: 'run-start', label: 'A' }, { type: 'run-label', label: '   ' }).label, 'A', 'blank labels are ignored');
});
test('labels, agents and steps are ignored when nothing is running', () => {
  const m = run({ type: 'run-label', label: 'Searching' }, { type: 'run-agents', agents: ['mew'] }, { type: 'run-step', agent: 'mew' });
  assert.deepEqual(m, L.initial());
});
test('run-end returns to idle and resets the agents', () => {
  const m = run({ type: 'run-start' }, { type: 'run-agents', agents: [{ id: 'mew' }] }, { type: 'run-end' });
  assert.equal(L.stateOf(m), 'idle');
  assert.deepEqual(m.agents, ['automoto']);
  assert.equal(m.label, '');
});
test('agents: Mew alone, both, unknown ids dropped, AutoMoto first, never empty', () => {
  assert.deepEqual(run({ type: 'run-start' }, { type: 'run-agents', agents: [{ id: 'mew', role: 'lead' }] }).agents, ['mew']);
  assert.deepEqual(run({ type: 'run-start' }, { type: 'run-agents', agents: [{ id: 'mew' }, { id: 'automoto' }] }).agents, ['automoto', 'mew']);
  assert.deepEqual(run({ type: 'run-start' }, { type: 'run-agents', agents: ['@Mew', 'nobody', 'MEW'] }).agents, ['mew']);
  assert.deepEqual(L.normaliseAgents([]), ['automoto']);
  assert.deepEqual(L.normaliseAgents(null), ['automoto']);
  assert.deepEqual(run({ type: 'run-start' }, { type: 'run-step', agent: 'mew' }).agents, ['automoto', 'mew'], 'a helper step adds the agent');
});
test('voice typing shows the large orb as listening, above any work', () => {
  const m = run({ type: 'run-start' }, { type: 'listen-start', id: 1 });
  assert.equal(L.stateOf(m), 'listening');
  assert.deepEqual([L.views(m).stage, L.views(m).compact], ['listening', 'thinking']);
  assert.equal(L.views(m).label, 'Listening…');
});
test('read aloud shows the large orb as speaking; listening wins over speaking', () => {
  assert.equal(L.stateOf(run({ type: 'speak-start', id: 'u1' })), 'speaking');
  assert.equal(L.views(run({ type: 'speak-start', id: 'u1' })).stage, 'speaking');
  assert.equal(L.stateOf(run({ type: 'speak-start', id: 'u1' }, { type: 'listen-start', id: 2 })), 'listening');
});
test('a late end from an earlier session does not hide the current one', () => {
  const m = run({ type: 'speak-start', id: 'old' }, { type: 'speak-start', id: 'new' }, { type: 'speak-end', id: 'old' });
  assert.equal(L.stateOf(m), 'speaking');
  assert.equal(L.stateOf(L.reduce(m, { type: 'speak-end', id: 'new' })), 'idle');
  const l = run({ type: 'listen-start', id: 'a' }, { type: 'listen-start', id: 'b' }, { type: 'listen-end', id: 'a' });
  assert.equal(l.listening, true);
  assert.equal(L.reduce(l, { type: 'listen-end' }).listening, false, 'an end without an id always ends');
});
test('the full voice flow: listening -> thinking -> speaking -> idle', () => {
  const seq = [{ type: 'listen-start', id: 1 }, { type: 'listen-end', id: 1 }, { type: 'run-start' }, { type: 'run-label', label: 'Searching the web…' },
    { type: 'run-end' }, { type: 'speak-start', id: 2 }, { type: 'speak-end', id: 2 }];
  let m = L.initial(); const states = [];
  for (const e of seq) { m = L.reduce(m, e); states.push(L.stateOf(m)); }
  assert.deepEqual(states, ['listening', 'idle', 'thinking', 'thinking', 'idle', 'speaking', 'idle']);
});
test('reduce never mutates its input and ignores unknown events', () => {
  const m = L.initial(); const frozen = JSON.stringify(m);
  L.reduce(m, { type: 'run-start' });
  assert.equal(JSON.stringify(m), frozen);
  assert.equal(L.reduce(m, { type: 'nope' }), m);
  assert.deepEqual(L.reduce(undefined, undefined), L.initial());
});
test('announcements: one polite line per change, nothing for no change', () => {
  const a = L.initial(), b = L.reduce(a, { type: 'run-start' }), c = L.reduce(b, { type: 'run-label', label: 'Searching the web…' });
  assert.equal(L.announcement(a, b), 'Thinking…');
  assert.equal(L.announcement(b, c), 'Searching the web…');
  assert.equal(L.announcement(c, c), '');
  const d = L.reduce(c, { type: 'listen-start', id: 1 });
  assert.equal(L.announcement(c, d), 'Listening');
  assert.equal(L.announcement(d, L.reduce(d, { type: 'listen-end', id: 1 })), 'Searching the web…', 'back to the work in progress');
  assert.equal(L.announcement(L.initial(), L.reduce(L.initial(), { type: 'speak-start' })), 'Reading the reply aloud');
  assert.equal(L.announcement(b, L.reduce(b, { type: 'run-end' })), '');
});
test('on/off: setting, automation stays off unless ?orb=force, ?orb=off always wins', () => {
  assert.equal(L.enabled({}), true, 'on by default');
  assert.equal(L.enabled({ setting: false }), false);
  assert.equal(L.enabled({ automated: true }), false, 'browser tests and baselines never see it');
  assert.equal(L.enabled({ automated: true, param: 'force' }), true);
  assert.equal(L.enabled({ param: 'off' }), false);
  assert.equal(L.enabled({ param: 'force', setting: false }), true);
});
test('render fallbacks match the launch intro: reduced motion, no WebGL, weak device', () => {
  const cases = [{}, { reducedMotion: true }, { webgl: false }, { weakDevice: true }, { reducedMotion: true, webgl: false }];
  for (const c of cases) assert.equal(L.renderMode(c), I.renderMode(c), JSON.stringify(c));
  assert.equal(L.renderMode({}), '3d');
  assert.equal(L.renderMode({ webgl: false }), '2d');
  assert.equal(L.renderMode({ weakDevice: true }), '2d');
  assert.equal(L.renderMode({ reducedMotion: true, webgl: true }), 'reduced');
  for (const nav of [{ hardwareConcurrency: 2 }, { deviceMemory: 1 }, { hardwareConcurrency: 8, deviceMemory: 8 }, {}]) {
    assert.equal(L.weakDevice(nav), I.weakDevice(nav), JSON.stringify(nav));
  }
});
test('mic level: analyser only with permission already granted, never on Android, else speech events', () => {
  const ok = { getUserMedia: true, audioContext: true, android: false };
  assert.equal(L.micSource({ ...ok, permission: 'granted' }), 'analyser');
  assert.equal(L.micSource({ ...ok, permission: 'prompt' }), 'events', 'never causes a new prompt');
  assert.equal(L.micSource({ ...ok, permission: 'denied' }), 'events');
  assert.equal(L.micSource({ ...ok, permission: 'granted', android: true }), 'events', 'a second capture stops Android voice typing');
  assert.equal(L.micSource({ ...ok, getUserMedia: false, permission: 'granted' }), 'events');
  assert.equal(L.micSource({ ...ok, audioContext: false, permission: 'granted' }), 'events');
  assert.equal(L.micSource(), 'events');
});
test('levels: silence is 0, loud is capped at 1, smoothing rises fast and falls slowly', () => {
  assert.equal(L.levelFromBytes(new Uint8Array(256).fill(128)), 0);
  assert.equal(L.levelFromBytes(new Uint8Array(0)), 0);
  const loud = new Uint8Array(256).map((_, i) => (i % 2 ? 255 : 0));
  assert.equal(L.levelFromBytes(loud), 1);
  const quiet = new Uint8Array(256).map((_, i) => 128 + (i % 2 ? 8 : -8));
  assert.ok(L.levelFromBytes(quiet) > 0.2 && L.levelFromBytes(quiet) < 0.3);
  const up = L.smooth(0, 1, 0.05), down = 1 - L.smooth(1, 0, 0.05);
  assert.ok(up > down, 'attack faster than release');
  assert.equal(L.smooth(0.5, 0.5, 1), 0.5);
  assert.equal(L.smooth(NaN, 2, 10), 1, 'clamped and safe with bad input');
});
test('synthetic rhythm stays in 0..1 and a word pulse lifts it, then decays', () => {
  for (let t = 0; t < 20; t += 0.037) { const v = L.synthLevel(t, -10); assert.ok(v >= 0 && v <= 1); }
  assert.ok(L.synthLevel(5.0, 5.0) > L.synthLevel(5.0, -10) + 0.3, 'pulse right after a word');
  assert.equal(L.synthLevel(5.0, 4.0), L.synthLevel(5.0, -10), 'gone after 0.6 s');
});
test('frame cap: at most 30 fps, first frame always draws', () => {
  assert.equal(L.FPS, 30);
  assert.equal(L.shouldDraw(100, NaN), true);
  assert.equal(L.shouldDraw(110, 100), false);
  assert.equal(L.shouldDraw(132, 100), true);
  let draws = 0, last = NaN;
  for (let t = 0; t <= 1000; t += 1000 / 144) if (L.shouldDraw(t, last)) { draws++; last = t; }
  assert.ok(draws <= 31 && draws >= 28, `144 Hz screen draws ${draws} frames a second`);
});
test('low FPS drops to 2D only on real evidence', () => {
  assert.equal(L.fpsTooLow([80, 80, 80]), false, 'needs 12 frames');
  assert.equal(L.fpsTooLow(Array(20).fill(70)), true);
  assert.equal(L.fpsTooLow(Array(20).fill(34)), false, '30 fps cap is fine');
});
console.log(`orb-logic: ${n} passed`);

// Unit tests for the launch intro and What's new decisions (no browser).
// SPDX-License-Identifier: AGPL-3.0-only
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const root = path.resolve(__dirname, '../../..');
const L = require(path.join(root, 'mewlith/web/static/intro-logic.js'));
const data = JSON.parse(fs.readFileSync(path.join(root, 'mewlith/web/static/whats-new.json'), 'utf8'));
const version = fs.readFileSync(path.join(root, 'pyproject.toml'), 'utf8').match(/^version\s*=\s*"([^"]+)"/m)[1];

let n = 0;
const test = (name, fn) => { fn(); n++; console.log(`ok ${n} - ${name}`); };
const base = { version: '5.6.2', seenVersion: '', priorUse: false, enabled: true, automated: false, param: '', reducedMotion: false, webgl: true, weakDevice: false };
const d = (o) => L.decideIntro({ ...base, ...o });

test('first launch plays once, in 3D, and marks the version seen', () => {
  assert.deepEqual(d({}), { show: true, kind: 'first', mode: '3d', markSeen: true });
});
test('same version again: nothing plays and nothing is written', () => {
  assert.deepEqual(d({ seenVersion: '5.6.2' }), { show: false, kind: 'none', mode: 'none', markSeen: false });
});
test('version change plays the update intro', () => {
  const r = d({ seenVersion: '5.6.1' });
  assert.equal(r.show, true); assert.equal(r.kind, 'update'); assert.equal(r.markSeen, true);
});
test('a profile used before the intro existed counts as an update', () => {
  assert.equal(d({ priorUse: true }).kind, 'update');
});
test('"Play intro on updates" off: no update intro, but the version is still recorded', () => {
  assert.deepEqual(d({ seenVersion: '5.6.1', enabled: false }), { show: false, kind: 'none', mode: 'none', markSeen: true });
});
test('the switch does not stop the one-time first-launch intro', () => {
  assert.equal(d({ enabled: false }).show, true);
});
test('reduced motion plays the still, fade-only version', () => {
  assert.equal(d({ reducedMotion: true }).mode, 'reduced');
  assert.equal(d({ reducedMotion: true, webgl: false }).mode, 'reduced');
});
test('no WebGL or a weak device gets the 2D intro', () => {
  assert.equal(d({ webgl: false }).mode, '2d');
  assert.equal(d({ weakDevice: true }).mode, '2d');
});
test('browser automation never sees the overlay unless forced', () => {
  assert.equal(d({ automated: true }).show, false);
  assert.equal(d({ automated: true }).markSeen, false);
  assert.equal(d({ automated: true, param: 'force' }).show, true);
  assert.equal(d({ automated: true, param: 'force-3d', webgl: false }).mode, '3d');
  assert.equal(d({ automated: true, param: 'force-3d', reducedMotion: true }).mode, 'reduced');
});
test('?intro=off wins over everything', () => {
  assert.equal(d({ param: 'off' }).show, false);
});
test('force keeps the right kind and never marks seen', () => {
  assert.equal(d({ param: 'force', seenVersion: '5.6.1' }).kind, 'update');
  assert.equal(d({ param: 'force', seenVersion: '5.6.2' }).kind, 'replay');
  assert.equal(d({ param: 'force' }).markSeen, false);
  assert.equal(d({ param: 'force-3d', seenVersion: '5.6.1' }).kind, 'update');
});
test('an unknown version string never triggers the intro', () => {
  assert.equal(d({ version: '__MEWLITH_VERSION__' }).show, false);
  assert.equal(d({ version: '' }).show, false);
  assert.equal(d({ version: '5.6.1+2' }).show, true);
  assert.equal(d({ version: '5.6.0-beta.3' }).show, true);
  assert.equal(d({ version: '5.6.2b1' }).show, true);
});
test('weak device detection', () => {
  assert.equal(L.weakDevice({ hardwareConcurrency: 2 }), true);
  assert.equal(L.weakDevice({ hardwareConcurrency: 8, deviceMemory: 1 }), true);
  assert.equal(L.weakDevice({ hardwareConcurrency: 8, deviceMemory: 8 }), false);
  assert.equal(L.weakDevice({}), false);
});
test('low FPS check', () => {
  assert.equal(L.fpsTooLow(Array(20).fill(16.7)), false);
  assert.equal(L.fpsTooLow(Array(20).fill(60)), true);
  assert.equal(L.fpsTooLow(Array(5).fill(200)), false, 'too few frames to judge');
  assert.equal(L.fpsTooLow([...Array(15).fill(16), ...Array(4).fill(500)]), false, 'a few hitches are fine');
});
test('skip keys: any key except focus movement and bare modifiers', () => {
  for (const k of ['Escape', 'Enter', ' ', 'a', 'ArrowRight']) assert.equal(L.isSkipKey(k), true, k);
  for (const k of ['Tab', 'Shift', 'Control', 'Alt', 'Meta']) assert.equal(L.isSkipKey(k), false, k);
});
test('timeline is 6-9 seconds, in order, and holds Ready for about 2 s', () => {
  const T = L.TIMELINE;
  const order = ['flyEnd', 'pullBack', 'split', 'captionA', 'captionM', 'merge', 'ready', 'dissolve', 'end'].map((k) => T[k]);
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
  assert.ok(T.end >= 6 && T.end <= 9);
  assert.ok(T.dissolve - T.ready >= 1.8, 'the final Ready state is held, not dropped');
  assert.ok(L.REDUCED_END < T.end);
});
test('the shipped whats-new.json is valid', () => {
  assert.deepEqual(L.validateWhatsNew(data), []);
});
test('the running version (or the unreleased block) has cards', () => {
  const w = L.whatsNewFor(data, version);
  assert.ok(w.cards.length > 0, `no cards for ${version}`);
  assert.equal(new Set(w.cards.map((c) => c.id)).size, w.cards.length);
});
test('PEP 440 and dashed beta versions are the same release', () => {
  assert.equal(L.versionKey('5.6.2b1'), '5.6.2b1');
  assert.equal(L.versionKey('5.6.2-beta.1'), '5.6.2b1');
  assert.equal(L.displayVersion('5.6.2b1'), '5.6.2-beta.1');
  assert.equal(L.displayVersion('5.6.2-beta.1'), '5.6.2-beta.1');
  const fake = { schema: 1, releases: [
    { version: '5.6.2-beta.1', title: 'Beta', cards: [{ id: 'b', icon: 'mew', title: 't', body: 'b', why: 'w' }] },
  ] };
  assert.deepEqual(L.whatsNewFor(fake, '5.6.2b1').cards.map((c) => c.id), ['b']);
  assert.deepEqual(L.whatsNewFor(fake, '5.6.2-beta.1').cards.map((c) => c.id), ['b']);
});
test('unreleased cards come first, then this version; unknown versions get the newest release', () => {
  const fake = { schema: 1, releases: [
    { version: 'unreleased', title: 'Next', cards: [{ id: 'u', icon: 'mew', title: 't', body: 'b', why: 'w' }] },
    { version: '2.0.0', title: 'Two', cards: [{ id: 'two', icon: 'mew', title: 't', body: 'b', why: 'w' }] },
    { version: '1.0.0', title: 'One', cards: [{ id: 'one', icon: 'mew', title: 't', body: 'b', why: 'w' }] },
  ] };
  assert.deepEqual(L.whatsNewFor(fake, '2.0.0').cards.map((c) => c.id), ['u', 'two']);
  assert.deepEqual(L.whatsNewFor(fake, '9.9.9').cards.map((c) => c.id), ['u']);
  assert.deepEqual(L.whatsNewFor({ ...fake, releases: fake.releases.slice(1) }, '9.9.9').cards.map((c) => c.id), ['two']);
  assert.deepEqual(L.whatsNewFor(null, '1.0.0').cards, []);
});
test('validation rejects bad data', () => {
  const card = { id: 'ok-card', icon: 'mew', title: 'Title', body: 'Body', why: 'Why' };
  const rel = (cards, v = '1.0.0') => ({ schema: 1, releases: [{ version: v, title: 'T', cards }] });
  assert.ok(L.validateWhatsNew(null).length);
  assert.ok(L.validateWhatsNew({ schema: 2, releases: [] }).length);
  assert.ok(L.validateWhatsNew(rel([card], 'v1')).some((p) => /version/.test(p)));
  assert.ok(L.validateWhatsNew(rel([card, card])).some((p) => /used twice/.test(p)));
  assert.ok(L.validateWhatsNew(rel([{ ...card, icon: 'rocket' }])).some((p) => /icon/.test(p)));
  assert.ok(L.validateWhatsNew(rel([{ ...card, body: '' }])).some((p) => /body is required/.test(p)));
  assert.ok(L.validateWhatsNew(rel([{ ...card, title: 'x'.repeat(61) }])).some((p) => /longer/.test(p)));
  assert.ok(L.validateWhatsNew(rel([{ ...card, body: '<script>' }])).some((p) => /plain text/.test(p)));
  assert.ok(L.validateWhatsNew(rel([{ ...card, extra: 1 }])).some((p) => /unknown fields/.test(p)));
  assert.ok(L.validateWhatsNew(rel(Array.from({ length: 9 }, (_, i) => ({ ...card, id: `c-${i}` })))).some((p) => /cards/.test(p)));
  assert.deepEqual(L.validateWhatsNew(rel([card])), []);
});
test('the 3D shards sample the shipped cat mark', () => {
  const pts = L.sampleCatMark(2000, 11);
  assert.equal(pts.length, 2000);
  for (const [x, y, z] of pts) { assert.ok(Math.abs(x) <= 1.1 && Math.abs(y) <= 1.1 && Math.abs(z) <= 0.1); }
  assert.deepEqual(L.sampleCatMark(50, 3), L.sampleCatMark(50, 3), 'deterministic');
  const brand = fs.readFileSync(path.join(root, 'mewlith/web/static/brand/mewlith-cat-violet.svg'), 'utf8');
  for (const p of L.CAT_PATHS) assert.ok(brand.includes(p.d), 'intro mark must match the brand SVG');
});
console.log(`intro-logic: ${n} passed`);

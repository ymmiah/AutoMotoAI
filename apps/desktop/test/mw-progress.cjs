// The branded progress card: one file shipped to the web UI and the desktop update window, every state worded.
// SPDX-License-Identifier: AGPL-3.0-only
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../../..');
const web = readFileSync(path.join(root, 'mewlith/web/static/mw-progress.js'), 'utf8');
const desk = readFileSync(path.join(__dirname, '../dist/mw-progress.js'), 'utf8');
assert.equal(web, desk, 'mewlith/web/static/mw-progress.js and apps/desktop/dist/mw-progress.js must be identical');
assert.equal(readFileSync(path.join(root, 'mewlith/web/static/mw-progress.css'), 'utf8'), readFileSync(path.join(__dirname, '../dist/mw-progress.css'), 'utf8'));
const m = require(path.join(root, 'mewlith/web/static/mw-progress.js'));
for (const s of ['checking', 'available', 'downloading', 'installing', 'restarting', 'waiting', 'latest', 'store', 'error']) assert.ok(m.STATES.includes(s), s);
const d = m.describe({ state: 'downloading', percent: 42.6, received: 52428800, total: 125829120 });
assert.equal(d.percent, 43);
assert.match(d.line, /^43% · 50\.0 MB of 120\.0 MB$/);
assert.deepEqual(m.describe({ state: 'error', error: 'boom' }).buttons, ['retry', 'close']);
assert.equal(m.describe({ state: 'error', error: 'boom' }).line, 'boom');
assert.equal(m.describe({ state: 'latest', current: '5.6.2' }).line, 'Mewlith 5.6.2 is the latest version.');
assert.equal(m.describe({ state: 'nope' }).state, 'checking');
assert.equal(m.describe({ state: 'downloading', percent: 900 }).percent, 100);
const css = readFileSync(path.join(root, 'mewlith/web/static/mw-progress.css'), 'utf8');
assert.match(css, /prefers-reduced-motion: reduce/);
assert.match(css, /prefers-color-scheme: dark/);
const html = readFileSync(path.join(__dirname, '../dist/updater.html'), 'utf8');
assert.doesNotMatch(html, /style=|<script>/, 'the update window has no inline script or style (CSP)');
const cap = JSON.parse(readFileSync(path.join(__dirname, '../src-tauri/capabilities/updater.json'), 'utf8'));
assert.deepEqual(cap.windows, ['updater']);
assert.ok(cap.permissions.includes('allow-update-action'));
console.log('mw-progress: all passed');

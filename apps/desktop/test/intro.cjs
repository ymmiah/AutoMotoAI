// Browser test for the launch intro overlay and the What's new tour, against the
// real local server. No provider keys or model requests.
// The intro never shows under automation (navigator.webdriver) unless the URL
// asks for it with ?intro=force, which is how this file drives it.
// SPDX-License-Identifier: AGPL-3.0-only
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, readFileSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');

const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-intro-'));
const token = randomBytes(32).toString('hex');
const port = 8881, base = `http://127.0.0.1:${port}`;
const whatsNew = JSON.parse(readFileSync(path.join(root, 'mewlith/web/static/whats-new.json'), 'utf8'));
const versionKey = (v) => String(v || '').replace(/-beta\./, 'b').replace(/\+.*$/, '');
const displayVersion = (v) => String(v || '').replace(/(\d+\.\d+\.\d+)b(\d+)/, '$1-beta.$2');
const server = spawn(process.env.PYTHON || 'python', ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], {
  cwd: root,
  env: { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000' },
  stdio: ['ignore', 'pipe', 'pipe'],
});
let log = '';
server.stdout.on('data', (d) => { log += d; });
server.stderr.on('data', (d) => { log += d; });
const delay = (ms) => new Promise((r) => setTimeout(r, ms));
let browser;
const step = (s) => console.log(`intro: ${s}`);

(async () => {
  for (let i = 0; i < 100; i++) {
    if (server.exitCode !== null) throw new Error(`server exited: ${log}`);
    if (await fetch(`${base}/api/health`).then((r) => r.ok).catch(() => false)) break;
    if (i === 99) throw new Error(`server never started: ${log}`);
    await delay(100);
  }
  browser = await chromium.launch({
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
    args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: 'dark' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const requested = [];
  page.on('request', (r) => requested.push(new URL(r.url()).pathname));
  const settings = () => page.evaluate(() => fetch('/api/settings').then((r) => r.json()));
  const putSettings = (body) => page.evaluate((b) => fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then((r) => r.ok), body);
  const overlayGone = () => page.waitForFunction(() => !document.querySelector('.mi-intro') && ![...document.body.children].some((n) => n.inert));

  // 1. Automation on a fresh install: no overlay, intro.js is never even fetched.
  await page.goto(`${base}/?launch=${token}`);
  await page.locator('.hero h2').waitFor();
  const heroBefore = await page.locator('.hero h2').innerText();
  await delay(500);
  assert.equal(await page.locator('.mi-intro').count(), 0, 'no overlay under automation');
  assert.equal(requested.some((p) => p.endsWith('/static/intro.js')), false, 'intro.js not loaded under automation');
  assert.equal((await settings()).intro_seen_version, null, 'nothing recorded under automation');
  assert.equal((await settings()).intro_on_updates, true);
  assert.equal((await settings()).intro_sound, true);
  step('automation sees no overlay');

  // 2. Forced intro: dialog, focus, live summary, focus trap, mute, skip with a key.
  await page.goto(`${base}/?intro=force`);
  const intro = page.locator('.mi-intro');
  await intro.waitFor();
  assert.equal(await intro.getAttribute('role'), 'dialog');
  assert.equal(await intro.getAttribute('aria-modal'), 'true');
  assert.equal(await page.evaluate(() => document.activeElement?.classList.contains('mi-skip')), true, 'focus starts on Skip');
  assert.equal(await page.locator('.mi-skip').isVisible(), true);
  await page.waitForFunction(() => /AutoMoto/.test(document.querySelector('#miSummary')?.textContent || ''));
  assert.match(await page.locator('#miSummary').textContent(), /Mew.*Escape or any key to skip/);
  assert.equal(await page.locator('#miSummary').getAttribute('aria-live'), 'polite');
  assert.equal(await page.evaluate(() => [...document.body.children].filter((n) => !n.classList.contains('mi-intro') && n.tagName !== 'SCRIPT').every((n) => n.inert)), true, 'the app is inert behind the intro');
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement?.classList.contains('mi-sound')), true, 'Tab stays inside the dialog');
  await page.keyboard.press('Shift+Tab');
  assert.equal(await page.evaluate(() => document.activeElement?.classList.contains('mi-skip')), true);
  await page.locator('.mi-sound').click();
  assert.equal(await intro.count(), 1, 'the sound button does not skip');
  assert.equal(await page.locator('.mi-sound').getAttribute('aria-pressed'), 'false');
  await page.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.intro_sound === false));
  assert.equal(await page.evaluate(() => localStorage.getItem('mewlith_intro_sound')), '0');
  await page.keyboard.press('k');
  await overlayGone();
  assert.equal(await page.locator('.hero h2').innerText(), heroBefore, 'the main screen is unchanged after the intro');
  assert.equal(await page.locator('.wn').count(), 0, 'a replay does not open What\'s new');
  assert.equal((await settings()).intro_seen_version, null, 'a forced intro does not record a version');
  await putSettings({ intro_sound: true });
  step('dialog, focus trap, mute and key skip');

  // 3. Escape skips too; the Skip button skips.
  await page.goto(`${base}/?intro=force`);
  await intro.waitFor();
  await page.keyboard.press('Escape');
  await overlayGone();
  await page.goto(`${base}/?intro=force`);
  await intro.waitFor();
  await page.locator('.mi-skip').click();
  await overlayGone();
  step('Escape and Skip');

  // 4. Update: version forms under the logo, a click skips, then What's new opens.
  assert.equal(await putSettings({ intro_seen_version: '5.0.0' }), true);
  await page.goto(`${base}/?intro=force`);
  await intro.waitFor();
  assert.equal(await intro.getAttribute('data-kind'), 'update');
  const version = await page.evaluate(() => document.querySelector('meta[name="mewlith-version"]').content);
  assert.equal((await page.locator('.mi-ver').textContent()).replace(/\s+/g, ' ').trim(), `Version ${displayVersion(version)}`);
  await page.mouse.click(300, 300);
  const tour = page.locator('.wn');
  await tour.waitFor();
  await page.waitForFunction(() => !document.querySelector('.mi-intro')); // the tour is its own dialog
  const expected = [...whatsNew.releases.filter((r) => r.version === 'unreleased' || versionKey(r.version) === versionKey(version))].flatMap((r) => r.cards);
  assert.ok(expected.length > 0);
  assert.equal(await page.locator('.wn-card').count(), expected.length);
  assert.equal(await tour.getAttribute('role'), 'dialog');
  assert.equal(await page.locator('.wn-card:not([hidden]) h3').innerText(), expected[0].title);
  assert.equal(await page.locator('.wn-back').isDisabled(), true);
  assert.equal(await page.locator('#wnPos').innerText(), `Card 1 of ${expected.length}`);
  await page.locator('.wn-next').click();
  assert.equal(await page.locator('.wn-card:not([hidden]) h3').innerText(), expected[1].title);
  await page.locator('.wn-back').click();
  assert.equal(await page.locator('.wn-card:not([hidden]) h3').innerText(), expected[0].title);
  await page.keyboard.press('ArrowRight');
  assert.equal(await page.evaluate(() => window.__mewlithWhatsNew.index), 1);
  // Swipe left (pointer drag) = next, swipe right = back.
  const box = await page.locator('.wn-track').boundingBox();
  const swipe = async (from, to) => { await page.mouse.move(from, box.y + 80); await page.mouse.down(); await page.mouse.move(to, box.y + 85, { steps: 4 }); await page.mouse.up(); };
  await swipe(box.x + box.width - 30, box.x + 30);
  assert.equal(await page.evaluate(() => window.__mewlithWhatsNew.index), 2);
  await swipe(box.x + 30, box.x + box.width - 30);
  assert.equal(await page.evaluate(() => window.__mewlithWhatsNew.index), 1);
  for (let i = 1; i < expected.length - 1; i++) await page.locator('.wn-next').click();
  assert.equal(await page.locator('.wn-next').innerText(), 'Done');
  await page.locator('.wn-next').click();
  await page.waitForFunction(() => !document.querySelector('.wn-wrap') && ![...document.body.children].some((n) => n.inert));
  step('update intro, then What\'s new: Next, Back, arrows, swipe, Done');

  // 5. The intro ends by itself in about 8.6 s (Ready is held ~2 s) (real time; the upper bound is loose so a loaded CI runner does not flake), leaving the app as it was.
  await page.goto(`${base}/?intro=force`);
  await intro.waitFor();
  const shownAt = Date.now();
  await page.waitForFunction(() => !document.querySelector('.mi-intro'), null, { timeout: 15000 });
  const took = (Date.now() - shownAt) / 1000;
  assert.ok(took > 5 && took < 14, `intro closed itself after ${took.toFixed(1)} s`);
  // the update kind opens the tour at the end too; close it with Escape
  await page.locator('.wn').waitFor();
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.querySelector('.wn-wrap') && ![...document.body.children].some((n) => n.inert));
  assert.equal(await page.locator('.hero h2').innerText(), heroBefore);
  step('plays to the end by itself; Escape closes What\'s new');

  // 6. 3D path: shaders compile and the scene runs when WebGL exists.
  const page3 = await ctx.newPage();
  page3.on('pageerror', (e) => errors.push(e.message));
  await page3.goto(`${base}/?intro=force-3d`);
  await page3.locator('.mi-intro').waitFor();
  const hasGl = await page3.evaluate(() => !!document.createElement('canvas').getContext('webgl'));
  await delay(600);
  if (hasGl) assert.equal(await page3.evaluate(() => window.__mewlithIntro.mode), '3d', '3D scene must start when WebGL exists');
  else console.log('intro: WebGL not available in this browser; 3D path not exercised');
  // The particles follow the sting: an analyser taps the master gain (it needs the browser to allow audio).
  const audio = await page3.evaluate(async () => {
    const snd = window.__mewlithIntro.sound;
    if (!snd.scheduled) return { scheduled: false };
    let peak = 0;
    for (let i = 0; i < 40 && peak === 0; i++) { peak = Math.max(0, ...snd.freq()); await new Promise((r) => setTimeout(r, 100)); }
    return { scheduled: true, bins: snd.freq().length, peak };
  });
  if (audio.scheduled) { assert.equal(audio.bins, 256, 'frequency bins from the analyser'); assert.ok(audio.peak > 0, 'the sting reaches the analyser'); }
  else console.log('intro: the browser blocked audio here; sting analyser not exercised');
  await page3.keyboard.press('Escape');
  await page3.close();
  step(`3D scene ${hasGl ? 'ran' : 'skipped (no WebGL)'}`);

  // 7. Reduced motion: still, fade-only version.
  const reduced = await browser.newContext({ storageState: await ctx.storageState(), viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, colorScheme: 'dark', reducedMotion: 'reduce' });
  const rp = await reduced.newPage();
  rp.on('pageerror', (e) => errors.push(e.message));
  await rp.goto(`${base}/?intro=force`);
  await rp.locator('.mi-intro').waitFor();
  assert.equal(await rp.locator('.mi-intro').getAttribute('data-mode'), 'reduced');
  await rp.locator('.mi-skip').tap();
  await rp.waitForFunction(() => !document.querySelector('.mi-intro'));
  await rp.locator('.wn').waitFor(); // update kind, so the tour follows
  await rp.locator('.wn-x').tap();
  await rp.waitForFunction(() => !document.querySelector('.wn-wrap'));
  await reduced.close();
  step('reduced motion');

  // 8. Settings > Appearance and Help.
  const p2 = await ctx.newPage();
  p2.on('pageerror', (e) => errors.push(e.message));
  await p2.goto(`${base}/#/settings`);
  await p2.locator('.set-nav [data-set="look"]').click();
  await p2.locator('#introOnUpdates').waitFor();
  await p2.waitForFunction(() => document.querySelector('#introOnUpdates').checked && document.querySelector('#introSound').checked);
  await p2.locator('#introOnUpdates').click();
  await p2.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.intro_on_updates === false));
  await p2.locator('#introOnUpdates').click();
  await p2.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.intro_on_updates === true));
  await p2.locator('#introReplay').click();
  await p2.locator('.mi-intro').waitFor();
  assert.equal(await p2.locator('.mi-intro').getAttribute('data-kind'), 'replay');
  await p2.keyboard.press('Escape');
  await p2.waitForFunction(() => !document.querySelector('.mi-intro'));
  assert.equal(await p2.locator('.wn').count(), 0);
  assert.equal(await p2.evaluate(() => document.activeElement?.id), 'introReplay', 'focus returns to the button that opened the intro');
  await p2.locator('#whatsNewOpen').click();
  await p2.locator('.wn').waitFor();
  assert.equal(await p2.evaluate(() => document.activeElement?.classList.contains('wn-next')), true);
  await p2.keyboard.press('Escape');
  await p2.waitForFunction(() => !document.querySelector('.wn-wrap'));
  assert.equal(await p2.evaluate(() => document.activeElement?.id), 'whatsNewOpen');
  await p2.goto(`${base}/#/help`);
  await p2.locator('#helpWhatsNew').click();
  await p2.locator('.wn').waitFor();
  await p2.locator('.wn-x').click();
  await p2.waitForFunction(() => !document.querySelector('.wn-wrap'));
  step('Settings switches, Replay intro, Show what\'s new, Help');

  // 9. The sting is synthesised (no audio files), about 7 s, and not silent.
  const sting = await p2.evaluate(async () => {
    const { scheduleSting } = await import(`/static/intro.js?v=${document.querySelector('meta[name="mewlith-version"]').content}`);
    const rate = 22050, ctx = new OfflineAudioContext(2, rate * 8, rate);
    scheduleSting(ctx, 0, 0.55);
    const buf = await ctx.startRendering();
    const d = buf.getChannelData(0);
    let peak = 0, lastLoud = 0, bad = 0;
    for (let i = 0; i < d.length; i++) { const v = Math.abs(d[i]); if (!Number.isFinite(v)) bad++; if (v > peak) peak = v; if (v > 0.01) lastLoud = i / rate; }
    return { peak, lastLoud, bad };
  });
  assert.equal(sting.bad, 0);
  assert.ok(sting.peak > 0.05 && sting.peak <= 1, `sting peak ${sting.peak}`);
  assert.ok(sting.lastLoud > 6 && sting.lastLoud < 8.1, `sting length ${sting.lastLoud}`);
  assert.equal(requested.some((p) => /\.(mp3|ogg|wav|m4a)$/.test(p)), false, 'no audio files are fetched');
  step(`sting renders offline: peak ${sting.peak.toFixed(2)}, audible to ${sting.lastLoud.toFixed(1)} s`);

  // 10. Settings API validation.
  const bad = await p2.evaluate(async () => (await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ intro_seen_version: '<x>' }) })).status);
  assert.equal(bad, 400);
  assert.deepEqual(errors, [], 'no browser script errors');
  console.log('intro: all passed');
})().catch((e) => { console.error(e); console.error(log.slice(-2000)); process.exitCode = 1; }).finally(async () => {
  await browser?.close();
  server.kill();
  rmSync(data, { recursive: true, force: true });
});

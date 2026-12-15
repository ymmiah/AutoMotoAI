// Browser test for the animated assistant orb in the chat, against the real local
// server. The agent run is mocked at the network layer with the server's real event
// shapes, and voice typing / read aloud use small fakes (headless Chromium has no
// speech engine). No provider keys, no model requests, nothing remote.
// The orb never shows under automation (navigator.webdriver) unless the URL has
// ?orb=force, so ui-smoke and the visual baselines are unchanged.
// SPDX-License-Identifier: AGPL-3.0-only
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');

const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-orb-'));
const token = randomBytes(32).toString('hex');
const port = 8885, base = `http://127.0.0.1:${port}`;
const server = spawn(process.env.PYTHON || 'python', ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], {
  cwd: root,
  env: { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_OFFLINE: '0', MEWLITH_RATE_LIMIT: '10000' },
  stdio: ['ignore', 'pipe', 'pipe'],
});
let log = '';
server.stdout.on('data', (d) => { log += d; });
server.stderr.on('data', (d) => { log += d; });
const delay = (ms) => new Promise((r) => setTimeout(r, ms));
const step = (s) => console.log(`orb: ${s}`);
let browser;

// Fakes for the page: a BYOK key so Send works, a speech recogniser that "hears" a
// few words, speech synthesis that reports word boundaries, and a getUserMedia spy.
const FAKES = () => {
  try { sessionStorage.setItem('mewlith_keys', JSON.stringify({ groq: 'test-not-a-key' })); } catch {}
  window.__gum = 0;
  if (navigator.mediaDevices?.getUserMedia) {
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = (c) => { window.__gum++; return real(c); };
  }
  class FakeSR {
    start() {
      window.__srStarted = (window.__srStarted || 0) + 1;
      this._t = [setTimeout(() => { this.onsoundstart?.(); this.onresult?.({ results: [[{ transcript: 'Find the release notes' }]] }); }, 200)];
    }
    stop() { (this._t || []).forEach(clearTimeout); setTimeout(() => this.onend?.(), 20); }
    abort() { this.stop(); }
  }
  window.SpeechRecognition = window.webkitSpeechRecognition = FakeSR;
  const synth = {
    speaking: false, cancelled: 0,
    speak(u) { this.speaking = true; this._u = u; this._t = setInterval(() => u.onboundary?.({ name: 'word' }), 200); },
    cancel() { this.cancelled++; clearInterval(this._t); if (this.speaking) { this.speaking = false; setTimeout(() => this._u?.onend?.({}), 10); } },
    getVoices() { return []; },
  };
  Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });
};

// Geometry of the working line relative to its message (the message itself may still be sliding in).
const geom = (page) => page.evaluate(() => {
  const bot = [...document.querySelectorAll('.msg.bot')].pop();
  const m = bot.getBoundingClientRect();
  const r = (s) => { const b = bot.querySelector(s).getBoundingClientRect(); return [b.x - m.x, b.y - m.y, b.width, b.height].map((v) => Math.round(v * 10) / 10); };
  return { typing: r('.typing'), text: r('.st-text'), line: r('.status-line') };
});

async function mockRun(page) {
  const ctl = { events: [], sent: 0, status: 'running' };
  await page.route('**/api/agent', (r) => r.fulfill({ json: { task_id: 'orbtest' } }));
  await page.route('**/api/tasks/orbtest**', (r) => {
    const evs = ctl.events.slice(ctl.sent); ctl.sent = ctl.events.length;
    r.fulfill({ json: { id: 'orbtest', status: ctl.status, events: evs, next: ctl.sent, result: ctl.status === 'done' ? { text: 'Here are the notes.', provider: 'test', model: 'm', steps: 1 } : {} } });
  });
  return ctl;
}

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
  await page.addInitScript(FAKES);
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const requested = [];
  page.on('request', (r) => requested.push(r.url()));
  const orbLoaded = () => requested.some((u) => /\/static\/orb(-logic)?\.(js|css)/.test(u));
  await page.goto(`${base}/?launch=${token}`);
  await page.locator('.hero h2').waitFor();
  assert.equal((await page.evaluate(() => fetch('/api/settings').then((r) => r.json()))).orb_enabled, true, 'on by default');

  // 1. Automation without ?orb=force: nothing loads; the working dots and voice typing work as before.
  let ctl = await mockRun(page);
  ctl.events.push({ type: 'thinking', step: 1 });
  await page.locator('#composerInput').fill('First request');
  await page.locator('#sendBtn').click();
  await page.locator('.msg.bot .typing').waitFor();
  await delay(600);
  assert.equal(await page.locator('.typing.orb-on, .orb-c, .orb-stage').count(), 0);
  const noOrbGeom = await geom(page);
  await page.locator('#micBtn').click();
  await page.waitForFunction(() => window.__srStarted === 1);
  await delay(400);
  assert.equal(await page.locator('.orb-stage').count(), 0, 'no voice orb under automation');
  await page.locator('#micBtn').click();
  ctl.status = 'done';
  await page.locator('.msg.bot .answer p').first().waitFor();
  assert.equal(orbLoaded(), false, 'orb files are never fetched under automation');
  step('automation sees no orb and loads nothing');

  // 2. ?orb=force: the compact orb takes the dots' place without moving anything.
  await page.goto(`${base}/?orb=force`);
  await page.locator('#composerInput').waitFor();
  await page.unrouteAll(); ctl = await mockRun(page);
  ctl.events.push({ type: 'agents', lead: 'automoto', team: [{ id: 'automoto', name: 'AutoMoto', role: 'lead' }] }, { type: 'thinking', step: 1 });
  await page.locator('#composerInput').fill('Find the latest release notes');
  await page.locator('#sendBtn').click();
  await page.locator('.msg.bot .typing.orb-on canvas.orb-c').waitFor();
  assert.deepEqual(await geom(page), noOrbGeom, 'no layout shift: same box as the plain dots');
  assert.equal(await page.locator('.orb-c').getAttribute('aria-hidden'), 'true');
  assert.equal(await page.evaluate(() => window.__mewlithOrb.state), 'thinking');
  assert.match(await page.evaluate(() => window.__mewlithOrb.modes.compact), /^(3d|2d)$/);
  assert.equal(await page.evaluate(() => window.__mewlithOrb.running), true, 'animating');

  // Step label follows the chat, and the live region says it politely.
  ctl.events.push({ type: 'tool_call', id: 'c1', name: 'web_search', label: 'Searching the web', args: {}, agent: 'automoto' });
  await page.waitForFunction(() => window.__mewlithOrb.views?.label === 'Searching the web…');
  await page.waitForFunction(() => document.querySelector('#orbLive')?.textContent === 'Searching the web…');
  assert.equal(await page.locator('#orbLive').getAttribute('aria-live'), 'polite');
  // A Mew step adds Mew's ring.
  ctl.events.push({ type: 'tool_call', id: 'c2', name: 'run_shell', label: 'Reading the failing check', args: {}, agent: 'mew' });
  await page.waitForFunction(() => JSON.stringify(window.__mewlithOrb.views?.agents) === '["automoto","mew"]');
  step('compact orb: thinking, step label, live region, AutoMoto + Mew, no layout shift');

  // Paused while the tab is hidden, back when visible.
  await page.evaluate(() => { Object.defineProperty(document, 'hidden', { configurable: true, get: () => true }); document.dispatchEvent(new Event('visibilitychange')); });
  await delay(150);
  assert.equal(await page.evaluate(() => window.__mewlithOrb.running), false, 'paused when hidden');
  await page.evaluate(() => { delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); });
  await page.waitForFunction(() => window.__mewlithOrb.running);
  step('pauses while the tab is hidden');

  // The answer replaces the working line: the compact orb goes with it.
  ctl.status = 'done';
  await page.locator('.msg.bot .answer p').first().waitFor();
  await page.waitForFunction(() => !document.querySelector('.orb-c') && window.__mewlithOrb.state === 'idle');
  await page.waitForFunction(() => !window.__mewlithOrb.running);
  step('compact orb leaves with the answer and the loop stops');

  // 3. Voice typing: the large orb listens, without asking for the microphone again.
  await page.locator('#micBtn').click();
  await page.locator('.orb-stage.on').waitFor();
  assert.equal(await page.evaluate(() => window.__mewlithOrb.state), 'listening');
  assert.equal(await page.locator('.orb-stage-label').innerText(), 'Listening…');
  await page.waitForFunction(() => document.querySelector('#orbLive')?.textContent === 'Listening');
  assert.equal(await page.evaluate(() => window.__mewlithOrb.mic), 'events', 'no granted permission: follows the recogniser');
  assert.equal(await page.evaluate(() => window.__gum), 0, 'never calls getUserMedia without permission (no new prompt)');
  await page.waitForFunction(() => window.__mewlithOrb.level > 0.05, null, { timeout: 5000 });
  assert.equal(await page.locator('.orb-stop').getAttribute('aria-label'), 'Stop voice typing');
  await page.locator('.orb-stop').click();
  await page.waitForFunction(() => !document.querySelector('.orb-stage'));
  assert.equal(await page.locator('#micBtn').getAttribute('aria-pressed'), 'false', 'Stop ended voice typing');
  step('voice typing: listening orb, no extra mic prompt, Stop works');

  // 4. Read aloud: the large orb speaks along; Stop cancels the speech.
  await page.locator('.msg.bot [data-ma="speak"]').last().click();
  await page.locator('.orb-stage.on').waitFor();
  assert.equal(await page.evaluate(() => window.__mewlithOrb.state), 'speaking');
  assert.equal(await page.locator('.orb-stage-label').innerText(), 'Reading aloud…');
  await page.locator('.orb-stop').click();
  await page.waitForFunction(() => !document.querySelector('.orb-stage'));
  assert.ok(await page.evaluate(() => window.speechSynthesis.cancelled) >= 1);
  assert.equal(await page.locator('.msg.bot [data-ma="speak"]').last().getAttribute('aria-pressed'), 'false');
  step('read aloud: speaking orb, Stop cancels');


  // 4b. Touch and sound: press pulls the particles toward the pointer, release springs them back,
  // a tap sends a ring, and the orb vibrates with the voice. Same maths as the website's orb.
  {
    const p = await ctx.newPage();
    await p.addInitScript(FAKES);
    p.on('pageerror', (e) => errors.push(e.message));
    await p.goto(`${base}/?orb=force-3d`);
    await p.locator('#composerInput').waitFor();
    await p.locator('#micBtn').click();
    await p.locator('.orb-stage.on').waitFor();
    await delay(500);
    const mode3d = await p.evaluate(() => window.__mewlithOrb.modes.stage);
    assert.equal(mode3d, '3d', 'force-3d draws the WebGL orb');
    const cv = p.locator('canvas.orb-s');
    assert.equal(await cv.evaluate((el) => el.classList.contains('orb-live')), true, 'the voice orb accepts touch');
    assert.equal(await cv.evaluate((el) => getComputedStyle(el).touchAction), 'none', 'it is a floating overlay: it keeps the gesture');
    // Brightness-weighted centre of what is drawn, read from a real screenshot of the canvas.
    const centre = async () => {
      const png = (await cv.screenshot()).toString('base64');
      return p.evaluate(async (b64) => {
        const bytes = Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0)); // (the page's CSP blocks fetch of data: URLs)
        const bmp = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
        const c = new OffscreenCanvas(bmp.width, bmp.height), g = c.getContext('2d'); g.drawImage(bmp, 0, 0);
        const d = g.getImageData(0, 0, bmp.width, bmp.height).data; let sx = 0, sy = 0, sw = 0;
        for (let y = 0; y < bmp.height; y++) for (let x = 0; x < bmp.width; x++) { const i = (y * bmp.width + x) * 4; const w = d[i] + d[i + 1] + d[i + 2]; sx += x * w; sy += y * w; sw += w; }
        return [sx / sw / bmp.width, sy / sw / bmp.height];
      }, png);
    };
    const box = await cv.boundingBox();
    const fx = box.x + box.width * 0.78, fy = box.y + box.height * 0.5;
    const rest = await centre();
    await p.mouse.move(fx, fy); await p.mouse.down();
    await p.waitForFunction(() => window.__mewlithOrb.touch?.pull > 0.8, null, { timeout: 3000 });
    await delay(300);
    const held = await centre();
    assert.ok(held[0] - rest[0] > 0.012, `particles gather toward the finger (centre ${rest[0].toFixed(3)} -> ${held[0].toFixed(3)})`);
    await p.mouse.up();
    await p.waitForFunction(() => Math.abs(window.__mewlithOrb.touch?.pull) < 0.05, null, { timeout: 3000 });
    await delay(300);
    const back = await centre();
    assert.ok(Math.abs(back[0] - rest[0]) < Math.abs(held[0] - rest[0]) * 0.5 + 0.004, 'they spring back after release');
    // A quick tap sends one ring; it fades away.
    await p.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5);
    assert.equal(await p.evaluate(() => window.__mewlithOrb.touch.waves), 1, 'a tap starts a pulse ring');
    await p.waitForFunction(() => window.__mewlithOrb.touch.waves === 0, null, { timeout: 3000 });
    // The Stop button still works, and a press that is not on the orb does nothing to it.
    assert.equal(await p.evaluate(() => window.__mewlithOrb.touch.on), false);
    // Vibration follows the voice: the bands move while it is heard, and are zero when nothing is playing.
    await p.waitForFunction(() => { const b = window.__mewlithOrb.bands; return b.bass > 0.05 && b.mid > 0.03; }, null, { timeout: 5000 });
    await p.locator('.orb-stop').click();
    await p.waitForFunction(() => !document.querySelector('.orb-stage'));
    await p.close();
    step('touch: pull toward the pointer, spring back, tap ring; sound bands follow the voice');
  }

  // 5. Fallbacks: no WebGL -> 2D; reduced motion -> one still frame, no animation loop.
  for (const [label, setup, want] of [
    ['no WebGL', async (p) => p.addInitScript(() => { const g = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (t, o) { return /webgl/.test(t) ? null : g.call(this, t, o); }; }), '2d'],
    ['reduced motion', async (p) => p.emulateMedia({ reducedMotion: 'reduce' }), 'reduced'],
  ]) {
    const p = await ctx.newPage();
    await p.addInitScript(FAKES);
    p.on('pageerror', (e) => errors.push(e.message));
    await setup(p);
    await p.goto(`${base}/?orb=force`);
    await p.locator('#composerInput').waitFor();
    await p.locator('#micBtn').click();
    await p.locator('.orb-stage.on').waitFor();
    await delay(300);
    assert.equal(await p.evaluate(() => window.__mewlithOrb.modes.stage), want, label);
    if (want === 'reduced') assert.equal(await p.evaluate(() => window.__mewlithOrb.running), false, 'reduced motion: nothing animates');
    // Touch follows the same rules: reduced motion keeps the orb a still, non-interactive picture; the 2D orb still reacts.
    assert.equal(await p.locator('canvas.orb-s.orb-live').count(), want === 'reduced' ? 0 : 1, `${label}: touch only when the orb animates`);
    if (want === '2d') {
      const b = await p.locator('canvas.orb-s').boundingBox();
      await p.mouse.move(b.x + b.width * 0.85, b.y + b.height * 0.5); await p.mouse.down();
      await p.waitForFunction(() => window.__mewlithOrb.touch?.pull > 0.8, null, { timeout: 3000 });
      await p.mouse.up();
      await p.waitForFunction(() => Math.abs(window.__mewlithOrb.touch?.pull) < 0.05, null, { timeout: 3000 });
    }
    await p.locator('.orb-stop').click();
    await p.close();
  }
  step('fallbacks: 2D without WebGL, still frame for reduced motion');

  // 6. Settings > Appearance: switching it off removes the orb and saves the choice.
  await page.goto(`${base}/?orb=force#/settings`);
  await page.locator('.set-nav [data-set="look"]').click();
  const sw = page.locator('#orbEnabled');
  await sw.waitFor({ state: 'attached' });
  assert.equal(await sw.isChecked(), true);
  assert.match(await page.locator('#orbSettings').innerText(), /Animated assistant orb/);
  await sw.uncheck();
  await page.waitForFunction(() => fetch('/api/settings').then((r) => r.json()).then((s) => s.orb_enabled === false));
  await page.goto(`${base}/?launch=${token}`); // no ?orb=force: the setting decides (and automation keeps it off anyway)
  await page.locator('#composerInput').waitFor();
  assert.equal(await page.evaluate(async () => (await import('/static/orb-bridge.js')).orbSetting()), false, 'the app reads the saved switch as off');
  assert.equal(await page.locator('.orb-c, .orb-stage').count(), 0);
  await page.evaluate(() => fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ orb_enabled: true }) }));
  step('Settings switch turns it off and is saved');

  assert.equal(requested.some((u) => !u.startsWith(base) && !u.startsWith('data:') && !u.startsWith('blob:')), false, 'nothing remote');
  assert.deepEqual(errors, [], 'no browser script errors');
  console.log('orb: all passed');
})().catch((e) => { console.error(e); console.error(log.slice(-2000)); process.exitCode = 1; }).finally(async () => {
  await browser?.close();
  server.kill();
  rmSync(data, { recursive: true, force: true });
});

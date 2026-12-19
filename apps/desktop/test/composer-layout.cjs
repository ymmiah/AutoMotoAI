// Use the actual desktop renderer with a loopback server; no keys or live model requests.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { randomBytes } = require('node:crypto');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');

const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-composer-'));
const token = randomBytes(32).toString('hex');
const port = Number(process.env.COMPOSER_TEST_PORT || 8901);
const base = 'http://127.0.0.1:' + port;
const server = spawn(process.env.PYTHON || 'python', ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], {
  cwd: root, env: { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_WORKSPACE: data,
    MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_OFFLINE: '1' },
  stdio: ['ignore', 'pipe', 'pipe'],
});
server.stdout.resume();
let logs = '';
server.stderr.on('data', chunk => { logs += chunk; });
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
let browser;
async function check() {
  for (let i = 0; i < 120; i++) {
    if (await fetch(base + '/api/health').then(r => r.ok).catch(() => false)) break;
    if (i === 119 || server.exitCode !== null) throw new Error('Local app never started: ' + logs);
    await delay(100);
  }
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] });
  const scenarios = [
    { label: 'standard desktop', w: 1440, zoom: 1, preview: 0, workbench: false },
    { label: 'dock at desktop breakpoint', w: 1101, zoom: 1, preview: 680, workbench: false },
    { label: 'workbench and widest dock', w: 1440, zoom: 1, preview: 980, workbench: true },
    { label: 'zoomed desktop and saved wide dock', w: 1280, zoom: 1.6, preview: 980, workbench: true },
    { label: 'small desktop window', w: 720, zoom: 1.6, preview: 0, workbench: false },
    { label: 'phone-sized viewport in Chat', w: 390, zoom: 1, preview: 0, workbench: false, mode: 'chat' },
    { label: 'zoom 1.25 and widest dock', w: 1440, zoom: 1.25, preview: 980, workbench: true },
    { label: 'zoom 1.5 at desktop breakpoint with dock', w: 1101, zoom: 1.5, preview: 680, workbench: false },
    { label: 'narrow 320 window', w: 320, zoom: 1, preview: 0, workbench: false },
    { label: 'short zoomed window', w: 1100, h: 480, zoom: 1.6, preview: 0, workbench: false },
  ];
  const failures = [];
  for (const opts of scenarios) {
    const ctx = await browser.newContext({ viewport: { width: opts.w, height: opts.h || 920 }, reducedMotion: 'reduce' });
    try {
      const page = await ctx.newPage();
      const posts = [];
      page.on('request', req => { if (req.method() === 'POST') posts.push(new URL(req.url()).pathname); });
      page.on('pageerror', err => posts.push(err.message));
      await page.addInitScript(({ zoom, preview, workbench, mode }) => {
        localStorage.setItem('mewlith.zoom', String(zoom));
        localStorage.setItem('mewlith_info', preview ? '1' : '0');
        localStorage.setItem('mewlith.panel.w', String(preview || 440));
        localStorage.setItem('mewlith_layout', workbench ? 'workbench' : 'centred');
        window.SpeechRecognition = class {
          start() { if (window.__denyTestMic) throw new Error('Test mic refusal'); this.onstart?.(); }
          stop() {
            if (window.__micStopMode === 'throw') throw new Error('InvalidStateError');
            if (window.__micStopMode === 'noop') return; // never fires onend
            this.onend?.();
          }
        };
      }, opts);
      // Mode and layout are server settings now (GET /api/state wins over
      // localStorage), so seed them by overriding the bootstrap state.
      await page.route('**/api/state', async route => {
        const res = await route.fetch();
        const boot = await res.json();
        boot.mode = opts.mode || 'agent';
        if (boot.settings) boot.settings.mode = boot.mode;
        if (opts.workbench) {
          boot.theme = { ...(boot.theme || {}), layout: 'workbench' };
          if (boot.settings) boot.settings.layout = 'workbench';
        }
        await route.fulfill({ response: res, json: boot });
      });
      await page.route('**/api/status', async route => {
        const res = await route.fetch();
        const status = await res.json();
        const local = status.providers?.find(p => p.id === 'local');
        if (local) local.configured = true;
        await route.fulfill({ response: res, json: status });
      });
      const requestPath = opts.mode === 'chat' ? '/api/conversations/chat/stream' : '/api/agent';
      await page.route('**' + requestPath, route => route.fulfill({ status: 400, json: { detail: 'Synthetic response only' } }));
      await page.goto(base + '/?launch=' + token);
      await page.locator('#composer').waitFor();
      await page.waitForFunction(() => document.querySelector('#modelPick option[value=local]')?.disabled === false);
      await page.locator('#composerInput').fill('Draft example');
      const result = await page.evaluate(() => {
        const rect = id => document.getElementById(id).getBoundingClientRect();
        const bar = rect('composer'), mic = rect('micBtn'), send = rect('sendBtn');
        const hit = (r, id) => !!document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest('#' + id);
        const kids = [...document.querySelectorAll('#composer .bar > *')]
          .map(e => ({ id: e.id || e.className, r: e.getBoundingClientRect() }))
          .filter(k => k.r.width > 0 && k.r.height > 0);
        const overlaps = [];
        for (let i = 0; i < kids.length; i++) for (let j = i + 1; j < kids.length; j++) {
          const a = kids[i].r, b = kids[j].r;
          if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) overlaps.push(kids[i].id + '~' + kids[j].id);
        }
        return { gap: +(send.left - mic.right).toFixed(2), micW: +mic.width.toFixed(2),
          sendW: +send.width.toFixed(2), innerW: +bar.width.toFixed(2),
          inside: mic.left >= bar.left && send.right <= bar.right + 1,
          // Every visible bar control (attach, approval chip, model, mic, Send) stays
          // inside the composer card: a squeezed chip must shrink, not spill out.
          barInside: kids.every(k => k.r.left >= bar.left - 1 && k.r.right <= bar.right + 1),
          overlaps,
          targets: hit(mic, 'micBtn') && hit(send, 'sendBtn') };
      });
      console.log(opts.label, JSON.stringify(result));
      if (result.gap < 3 || result.micW < 34 || result.sendW < 34 || !result.inside || !result.barInside || result.overlaps.length || !result.targets) {
        failures.push(opts.label);
        continue;
      }
      await page.locator('#micBtn').click();
      assert.equal(await page.locator('#micBtn').getAttribute('aria-pressed'), 'true', 'dictation click reaches the microphone');
      assert.equal(await page.locator('#composerInput').inputValue(), 'Draft example', 'dictation does not submit the draft');
      await page.locator('#micBtn').click();
      assert.equal(await page.locator('#micBtn').getAttribute('aria-pressed'), 'false', 'dictation can stop');
      await page.evaluate(() => { window.__denyTestMic = true; });
      await page.locator('#micBtn').click();
      assert.equal(await page.locator('#micBtn').getAttribute('aria-pressed'), 'false', 'permission failure resets the microphone');
      await page.evaluate(() => { window.__denyTestMic = false; });
      for (const stopMode of ['throw', 'noop']) {
        await page.locator('#micBtn').click();
        assert.equal(await page.locator('#micBtn').getAttribute('aria-pressed'), 'true', 'dictation restarts before ' + stopMode + ' stop');
        await page.evaluate(mode => { window.__micStopMode = mode; }, stopMode);
        await page.locator('#micBtn').click();
        await page.waitForFunction(() => document.getElementById('micBtn').getAttribute('aria-pressed') === 'false', null, { timeout: 3000 });
        await page.evaluate(() => { window.__micStopMode = ''; });
      }
      if (opts.label === 'short zoomed window') {
        // A stack of notices must not cover the microphone or Send in a short window.
        await page.evaluate(() => { window.__denyTestMic = true; });
        for (let i = 0; i < 3; i++) await page.locator('#micBtn').click();
        await page.evaluate(() => { window.__denyTestMic = false; });
        const toastCover = await page.evaluate(() => {
          const hit = id => { const r = document.getElementById(id).getBoundingClientRect();
            return !!document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest('#' + id); };
          const mic = document.getElementById('micBtn').getBoundingClientRect();
          const send = document.getElementById('sendBtn').getBoundingClientRect();
          const host = document.getElementById('toasts').getBoundingClientRect();
          const covers = [...document.querySelectorAll('#toasts .toast')].some(t => {
            const raw = t.getBoundingClientRect();
            // The stack scrolls inside its host box; only the clipped part is visible.
            const r = { left: Math.max(raw.left, host.left), right: Math.min(raw.right, host.right),
              top: Math.max(raw.top, host.top), bottom: Math.min(raw.bottom, host.bottom) };
            return r.bottom > r.top && [mic, send].some(b => r.left < b.right && b.left < r.right && r.top < b.bottom && b.top < r.bottom);
          });
          return { covers, targets: hit('micBtn') && hit('sendBtn'), toasts: document.querySelectorAll('#toasts .toast').length };
        });
        assert.equal(toastCover.covers, false, 'toast stack does not cover mic or Send: ' + JSON.stringify(toastCover));
        assert.equal(toastCover.targets, true, 'mic and Send stay clickable under a toast stack');
      }
      await page.locator('#composerInput').press('Shift+Enter');
      assert.match(await page.locator('#composerInput').inputValue(), /\n/, 'Shift+Enter still inserts a newline');
      if (process.env.COMPOSER_TEST_SCREENSHOT && opts.label === 'workbench and widest dock') {
        await page.locator('#composer').screenshot({ path: process.env.COMPOSER_TEST_SCREENSHOT });
      }
      if (process.env.COMPOSER_TEST_SCREENSHOT_DIR) {
        const slug = opts.label.replace(/[^a-z0-9]+/gi, '-').toLowerCase();
        await page.screenshot({ path: process.env.COMPOSER_TEST_SCREENSHOT_DIR + '/' + slug + '.png' });
      }
      const [sent] = await Promise.all([
        page.waitForRequest(req => req.method() === 'POST' && new URL(req.url()).pathname === requestPath, { timeout: 6000 }),
        opts.label === 'zoomed desktop and saved wide dock' ? page.locator('#composerInput').press('Enter') : page.locator('#sendBtn').click(),
      ]).catch(async error => { throw new Error(String(error) + '\n' + posts.join(', ') + '\n' + await page.locator('#toasts').innerText(), { cause: error }); });
      assert.equal(sent.postDataJSON().message, 'Draft example');
      if (opts.label === 'standard desktop') {
        await page.getByRole('button', { name: 'Open Offline AI Doctor' }).click();
        await page.getByRole('heading', { name: 'Offline AI Doctor' }).waitFor();
      }
    } finally { await ctx.close(); }
  }
  assert.deepEqual(failures, [], 'each composer has separate, visible click targets');

  // Exercise offline-only with no installed model and no provider credentials.
  const setup = await browser.newPage({ viewport: { width: 1100, height: 920 } });
  setup.setDefaultTimeout(8000);
  try {
    let requestedAI = false;
    await setup.route(/\/api\/(agent|conversations\/chat)/, route => {
      requestedAI = true;
      return route.abort();
    });
    await setup.goto(base + '/?launch=' + token);
    await setup.waitForFunction(() => document.querySelector('#modelPick option[value=local]')?.disabled === true);
    await setup.locator('#composerInput').fill('Hello, keep my draft');
    await setup.locator('#composerInput').press('Enter');
    await setup.locator('[data-set-panel="offline"]').waitFor();
    assert.equal(requestedAI, false, 'offline setup never tries a cloud request');
    assert.match(await setup.locator('#toasts').innerText(), /No API key is needed/);
    await setup.getByRole('button', { name: 'Run offline check' }).click();
    await setup.waitForFunction(() => document.getElementById('offlineTestOut')?.textContent.includes('[no_model]'));
    assert.equal(await setup.locator('#offlineInstall').isVisible(), false, 'no automatic download option without a model');
    await setup.locator('#newChat').click();
    await setup.waitForFunction(() => document.getElementById('composerInput')?.value === 'Hello, keep my draft');
    console.log('Offline setup: opens Offline AI without contacting a provider and keeps the draft.');
  } finally { await setup.close(); }
}
(async () => {
  try { await check(); }
  catch (e) { console.error(e); process.exitCode = 1; }
  finally {
    await browser?.close();
    if (server.exitCode === null) {
      server.kill();
      await Promise.race([new Promise(resolve => server.once('exit', resolve)), delay(1500)]);
      if (server.exitCode === null) server.kill('SIGKILL');
    }
    rmSync(data, { recursive: true, force: true });
  }
})();

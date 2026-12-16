// Settings > AI providers: per-provider explanations and aligned selection controls.
// Real local server, no provider keys and no model requests.
// Checks, at desktop (1440x900) and phone (390x844) width, in the dark and light themes:
//  - every provider row (order list, Add more, Keys for this tab) and every Free AI card has a short
//    "what it is / why" note, and no note mentions a speed or benchmark;
//  - order rows share the same columns: names, status dots, Test/Set up buttons and arrow buttons line up;
//  - the AI-generated label toggle sits next to its text;
//  - "Allowed to use paid" toggles line up in a grid;
//  - the free-router radio buttons line up with their labels, including wrapped text on a phone.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync, mkdirSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');
const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-provlayout-'));
const ws = path.join(data, 'ws'); mkdirSync(ws, { recursive: true });
const token = randomBytes(32).toString('hex');
const port = Number(process.env.PORT || 8899), base = `http://127.0.0.1:${port}`;
const env = { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000', MEWLITH_WORKSPACE: ws,
  GEMINI_API_KEY: 'test-gemini-key-123', GROQ_API_KEY: 'test-groq-key-123' };
const server = spawn(process.env.PYTHON || 'python', ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe'] });
let log = ''; server.stdout.on('data', d => { log += d; }); server.stderr.on('data', d => { log += d; });
const WATCHDOG_MS = Number(process.env.PROVLAYOUT_TIMEOUT_MS || 10 * 60 * 1000);
const delay = ms => new Promise(r => setTimeout(r, ms));
const near = (a, b, tol = 1.5) => Math.abs(a - b) <= tol;
let passed = 0;
const ok = (cond, msg) => { assert.ok(cond, msg); passed++; };
let browser = null;
async function run() {
  for (let i = 0; i < 200; i++) { if (await fetch(base + '/api/health').then(r => r.ok).catch(() => false)) break; await delay(100); }
  browser = await chromium.launch({ args: ['--no-sandbox'], executablePath: process.env.CHROMIUM_PATH || undefined });
  for (const theme of ['midnight', 'cloud']) {
    for (const [w, h] of [[1440, 900], [390, 844]]) {
      const tag = `${theme} ${w}x${h}`;
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: 'reduce' });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.goto(base + '/?launch=' + token + '#/settings'); await delay(1500);
      if (theme === 'cloud') {
        await page.locator('[data-set="look"]').first().click({ force: true }); await delay(300);
        await page.locator('#themeSeg button[data-v="cloud"]').click({ force: true }); await delay(500);
      }
      await page.locator('[data-set="providers"]').first().click({ force: true }); await delay(2000);
      await page.locator('#provMore').evaluate(d => { d.open = true; });
      await page.locator('details', { hasText: 'Allowed to use paid' }).first().evaluate(d => { d.open = true; });
      await delay(300);
      ok(await page.evaluate(() => document.documentElement.dataset.theme) === theme, tag + ': theme applied');

      const info = await page.evaluate(() => {
        const box = el => { const r = el.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height }; };
        const notes = sel => [...document.querySelectorAll(sel)].map(e => e.textContent.trim());
        const rows = sel => [...document.querySelectorAll(sel)].map(row => ({
          name: box(row.querySelector('.prov-name')), dot: box(row.querySelector('.prov-dot')),
          act: row.querySelector('.prov-act .btn') ? box(row.querySelector('.prov-act .btn')) : null,
          up: row.querySelector('[data-u]') ? box(row.querySelector('[data-u]')) : null,
          down: row.querySelector('[data-d]') ? box(row.querySelector('[data-d]')) : null,
        }));
        const sw = document.querySelector('.media-row[data-stage="label"] .switch-row');
        const paid = [...document.querySelectorAll('.paid-grid .paid-opt')].map(l => ({ box: box(l), input: box(l.querySelector('input')), text: box(l.querySelector('span')) }));
        const radios = [...document.querySelectorAll('.free-consent input[type="radio"]')].map(r => ({ input: box(r), text: box(r.parentElement.querySelector('span')) }));
        return {
          orderNotes: notes('#orderList .prov-about'), moreNotes: notes('#moreList .prov-about'), keyNotes: notes('#keyForm .prov-about'), freeNotes: notes('#freeBody .free-about'),
          orderRows: [...document.querySelectorAll('#orderList .prov-row')].length, moreRows: [...document.querySelectorAll('#moreList .prov-row')].length,
          keyFields: document.querySelectorAll('#keyForm .key-field').length, freeRows: document.querySelectorAll('#freeBody .free-row').length,
          order: rows('#orderList .prov-row'), more: rows('#moreList .prov-row'),
          label: sw ? { input: box(sw.querySelector('input')), text: box(sw.querySelector('span')) } : null,
          paid, radios,
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        };
      });
      ok(info.orderRows >= 2 && info.orderNotes.length === info.orderRows && info.orderNotes.every(t => t.length > 40), tag + ': every ordered provider has a note');
      ok(info.moreRows >= 1 && info.moreNotes.length === info.moreRows && info.moreNotes.every(t => t.length > 40), tag + ': every "Add more" provider has a note');
      ok(info.keyFields >= 1 && info.keyNotes.length === info.keyFields, tag + ': every "Keys for this tab" field has a note');
      ok(info.freeRows >= 1 && info.freeNotes.length === info.freeRows, tag + ': every Free AI card has a note');
      const all = [...info.orderNotes, ...info.moreNotes, ...info.freeNotes].join(' ');
      ok(!/fastest|speed|benchmark|tokens\/s|chatgpt/i.test(all), tag + ': notes make no speed or benchmark claims');

      const o = info.order;
      ok(o.every(r => near(r.name.l, o[0].name.l)), tag + ': provider names share one left edge');
      ok(o.every(r => near(r.dot.l, o[0].dot.l)), tag + ': status dots share one column');
      ok(o.every(r => r.act && near(r.act.l, o[0].act.l) && near(r.act.w, o[0].act.w)), tag + ': Test / Set up buttons line up and have one width');
      ok(o.every(r => r.up && near(r.up.l, o[0].up.l)) && o.every(r => r.down && near(r.down.l, o[0].down.l)), tag + ': up and down arrows line up');
      const m = info.more;
      ok(m.every(r => near(r.name.l, m[0].name.l)) && m.every(r => near(r.dot.l, m[0].dot.l)), tag + ': "Add more" names and dots line up');
      if (w > 720) ok(m.every(r => r.act && near(r.act.r, m[0].act.r)), tag + ': "Add more" buttons share one right edge');

      ok(info.label && info.label.text.l >= info.label.input.r && info.label.text.l - info.label.input.r <= 16, tag + ': AI label toggle sits next to its text');
      ok(info.paid.length >= 2 && info.paid.every(p => p.text.l >= p.input.r), tag + ': paid toggles sit before their names');
      const cols = [...new Set(info.paid.map(p => Math.round(p.input.l)))];
      ok(info.paid.every(p => cols.some(c => near(c, p.input.l))), tag + ': paid toggles fall on grid columns');
      if (w <= 560) ok(cols.length === 1, tag + ': paid toggles form one column on a phone');
      ok(info.radios.length === 2 && near(info.radios[0].input.l, info.radios[1].input.l) && near(info.radios[0].text.l, info.radios[1].text.l), tag + ': free-router radios and labels line up');
      ok(info.radios.every(r => r.text.l >= r.input.r && r.text.t < r.input.b), tag + ': radio labels start beside their radio');
      ok(info.overflow <= 1, tag + ': no horizontal overflow (' + info.overflow + ')');
      ok(errors.length === 0, tag + ': no page errors ' + errors.join('; '));
      await ctx.close();
    }
  }
  await checkOfflineSetup();
  console.log(`ai-providers-layout: ${passed} checks passed`);
}
// The desktop web content is real. Simulate only the multi-GB download and local inference
// so CI never needs hardware, a provider key, or an external download.
async function checkOfflineSetup() {
  const ctx = await browser.newContext({ permissions: ['clipboard-read', 'clipboard-write'] });
  try {
    const page = await ctx.newPage();
    const id = 'qwen2.5-1.5b';
    const model = { id, label: 'Test text model', family: 'Qwen', repo: 'Qwen/Qwen2.5-1.5B-Instruct-GGUF',
      can_run: true, can_download: true, downloadable: true, download_gb: 1.1, min_ram_gb: 4, installed: false };
    let download = null, tested = 0, selected = null, useCalls = 0;
    await page.route('**/api/local', (r) => r.fulfill({ json: { gguf: {
      models: [model], best: id, selected, jobs: download ? { [id]: download } : {},
      runtime: { installed: true }, custom: [],
    } } }));
    await page.route('**/api/local/gguf/pull', async (r) => {
      model.installed = true;
      download = { state: 'done', percent: 100 };
      await r.fulfill({ json: download });
    });
    await page.route('**/api/local/test', async (r) => {
      tested++;
      assert.equal(r.request().postDataJSON().model, id);
      assert.equal(useCalls, 0, 'never switch before getting a reply');
      await r.fulfill({ json: tested === 1 ? { ok: false } : { ok: true, seconds: 1.1 } });
    });
    await page.route('**/api/local/gguf/use', async (r) => {
      useCalls++;
      selected = r.request().postDataJSON().id;
      await r.fulfill({ json: { id: selected, selected: true } });
    });

    await page.goto(base + '/?launch=' + token + '#/settings');
    await page.locator('[data-set="providers"]').first().click();
    const provider = page.locator('#freeBody [data-free="groq"]');
    const keyUrl = 'https://console.groq.com/keys';
    assert.equal(await provider.getByRole('link', { name: '1. Get a free key' }).getAttribute('href'), keyUrl);
    await provider.getByRole('link', { name: '1. Get a free key' }).locator('..').getByRole('button', { name: 'Copy link' }).click();
    ok(await page.evaluate(() => navigator.clipboard.readText()) === keyUrl, 'copies the provider URL, not the key');
    // Terms and Source are setup links too: each gets the same copy button, so a
    // link that will not open in the desktop shell can still be pasted into a browser.
    const terms = provider.getByRole('link', { name: 'Terms' });
    const termsUrl = await terms.getAttribute('href');
    ok(/^https:\/\//.test(termsUrl), 'Terms link is an https address');
    await terms.locator('..').getByRole('button', { name: 'Copy link' }).click();
    ok(await page.evaluate(() => navigator.clipboard.readText()) === termsUrl, 'copies the Terms URL');
    const bareExternal = await page.evaluate(() => [...document.querySelectorAll('#freeBody a[href^="http"]')]
      .filter(a => !a.hasAttribute('data-copy')).map(a => a.textContent.trim()));
    ok(bareExternal.length === 0, 'every external Free AI link has a copy button: ' + bareExternal.join(', '));

    await page.locator('[data-set="offline"]').first().click();
    const browse = page.getByRole('link', { name: 'Browse GGUF models' });
    assert.equal(await browse.getAttribute('target'), '_blank');
    await browse.locator('..').getByRole('button', { name: 'Copy link' }).click();
    ok(await page.evaluate(() => navigator.clipboard.readText()) === 'https://huggingface.co/models?library=gguf',
      'copies the model catalogue URL');

    await page.getByRole('button', { name: /Download and use/ }).click();
    await page.getByText('Model is not ready', { exact: true }).waitFor();
    ok(tested === 1 && useCalls === 0, 'empty reply does not switch models');
    await page.locator('.mwp-float').getByRole('button', { name: 'Retry' }).click();
    await page.getByText('Test text model is ready', { exact: true }).waitFor();
    ok(tested === 2 && useCalls === 1 && selected === id, 'successful reply selects the tested model');
  } finally {
    await ctx.close();
  }
}
// Always stop Chromium and the local server, so a failed check can never leave CI hanging until its timeout.
let cleaned = false;
async function cleanup() {
  if (cleaned) return; cleaned = true;
  if (browser) { await Promise.race([browser.close().catch(() => {}), delay(5000)]); }
  try { server.kill(); } catch {}
  await delay(300);
  try { server.kill('SIGKILL'); } catch {}
  rmSync(data, { recursive: true, force: true });
}
const bail = async (label, err) => {
  console.error(label, err && err.stack ? err.stack : err);
  console.error(log.slice(-2000));
  await cleanup();
  process.exit(1);
};
process.on('uncaughtException', e => { bail('uncaught exception:', e); });
process.on('unhandledRejection', e => { bail('unhandled rejection:', e); });
for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(sig, () => { bail('received ' + sig, ''); });
// Hard stop well inside the CI job timeout if anything (server start, browser launch) never returns.
const watchdog = setTimeout(() => { bail('timed out after ' + WATCHDOG_MS + ' ms', ''); }, WATCHDOG_MS);
watchdog.unref();
(async () => {
  try {
    await run();
  } catch (e) {
    console.error(e);
    console.error(log.slice(-2000));
    process.exitCode = 1;
  } finally {
    await cleanup();
  }
  process.exit(process.exitCode || 0);
})();

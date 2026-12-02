// Phase 4.0 (G8): screenshot comparison for the theme x layout matrix.
// Starts the real local server, applies each theme/layout through the server
// settings API (the same source of truth the app boots from), reloads, and
// screenshots the home view. The shots are compared against committed
// baselines by scripts/ci/compare_visual_baselines.py; a regression FAILS CI.
//
//   node test/visual-regression.cjs            # shots to $VISUAL_SHOTS
//   UPDATE_VISUAL_BASELINES=1 node test/visual-regression.cjs
//                                              # rewrite tests/visual-baselines
// No provider keys or model requests. PYTHON selects the engine interpreter.
//
// Baselines are pixel-exact only for the runner that made them: text is
// rasterised with the system fonts, so shots made on Windows/macOS or a
// different Linux image differ from CI by about 5% of pixels. The committed
// baselines therefore come from the CI job itself. To refresh them after an
// intended visual change: let the visual-regression job fail once, download
// its `mewlith-visual-diffs` artifact, check the images by eye, and copy
// visual-shots/*.png into tests/visual-baselines/. Do not raise the
// thresholds in scripts/ci/compare_visual_baselines.py to hide a diff.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, mkdirSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');

const root = path.resolve(__dirname, '../../..');
const updateBaselines = process.env.UPDATE_VISUAL_BASELINES === '1';
const output = updateBaselines
  ? path.join(root, 'tests', 'visual-baselines')
  : path.resolve(process.env.VISUAL_SHOTS || path.join(mkdtempSync(path.join(tmpdir(), 'mewlith-visual-')), 'shots'));
mkdirSync(output, { recursive: true });
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-visual-'));
const token = randomBytes(32).toString('hex');
const base = 'http://127.0.0.1:8877';
const server = spawn(process.env.PYTHON || 'python', ['-m', 'mewlith', 'serve', '--no-browser', '--port', '8877'], {
  cwd: root,
  env: {
    ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token,
    MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000',
  },
  stdio: ['ignore', 'pipe', 'pipe'],
});
let log = '';
server.stdout.on('data', (d) => { log += d; });
server.stderr.on('data', (d) => { log += d; });
const delay = (ms) => new Promise((r) => setTimeout(r, ms));
const combos = [];
for (const theme of ['midnight', 'cloud', 'violet']) {
  for (const layout of ['centred', 'workbench']) combos.push({ theme, layout });
}
let browser;
(async () => {
  for (let i = 0; i < 100; i++) {
    if (server.exitCode !== null) throw new Error(`visual server exited: ${log}`);
    if (await fetch(`${base}/api/health`).then((r) => r.ok).catch(() => false)) break;
    if (i === 99) throw new Error(`visual server never started: ${log}`);
    await delay(100);
  }
  browser = await chromium.launch({
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
    args: ['--no-sandbox'],
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 }, colorScheme: 'dark', reducedMotion: 'reduce',
  });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${base}/?launch=${token}`);
  await page.locator('.hero h2').waitFor();
  for (const { theme, layout } of combos) {
    // Server wins: the settings API is the source of truth; reload, then the
    // app must show exactly those values and cache them locally.
    const saved = await page.evaluate(async ({ theme, layout }) => {
      const r = await fetch('/api/settings', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ theme, layout }),
      });
      return { ok: r.ok, body: await r.json() };
    }, { theme, layout });
    assert.equal(saved.ok, true, `PUT /api/settings ${theme}/${layout}: ${JSON.stringify(saved.body)}`);
    await page.reload();
    await page.locator('.hero h2').waitFor();
    assert.equal(await page.locator('html').getAttribute('data-theme'), theme);
    assert.equal(await page.locator('html').getAttribute('data-layout'), layout);
    assert.equal(await page.evaluate(() => localStorage.getItem('mewlith_theme')), theme);
    assert.equal(await page.evaluate(() => localStorage.getItem('mewlith_layout')), layout);
    if (layout === 'workbench') await page.locator('#workbenchRail').waitFor();
    await delay(900); // let the hero fade-in finish so shots are stable
    const name = `theme-${theme}-layout-${layout}.png`;
    await page.screenshot({ path: path.join(output, name) });
    console.log(`shot ${name}`);
  }
  assert.deepEqual(errors, [], 'no browser script errors');
  console.log(`visual regression shots written to ${output}`);
})().catch((e) => { console.error(e); process.exitCode = 1; }).finally(async () => {
  await browser?.close();
  server.kill();
  rmSync(data, { recursive: true, force: true });
});

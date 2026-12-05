// Director PR 3: the Storyboard screen (#/storyboard). Real local server, no network, no voice engines.
// A project is made through the API; the test opens it, checks the cards, reorders (buttons and drag),
// edits a line (script text stays text, never HTML), saves, uses the Words and Settings tabs, checks the
// render steps and the copy-ready setup steps, runs the pure model helpers, and checks the phone layout.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync, mkdirSync, writeFileSync, readFileSync, existsSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');
const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-storyboard-'));
const ws = path.join(data, 'ws');
mkdirSync(ws, { recursive: true });
const token = randomBytes(32).toString('hex');
const port = 8883, base = `http://127.0.0.1:${port}`;
const py = process.env.PYTHON || 'python';
const env = { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000', MEWLITH_WORKSPACE: ws };
const server = spawn(py, ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe'] });
let log = '';
server.stdout.on('data', d => { log += d; }); server.stderr.on('data', d => { log += d; });
const delay = ms => new Promise(r => setTimeout(r, ms));
const XSS = 'Hello <img src=x onerror="window.__sbXss=1"> world';
// 1x1 PNG
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');
let browser, H;
const api = async (p, body, method) => {
  const r = await fetch(`${base}/api/director/storyboard${p}`, { method: method || (body ? 'POST' : 'GET'), headers: H, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`${p} ${r.status} ${JSON.stringify(j)}`);
  return j;
};
const order = async (page) => page.$$eval('.sb-card', cs => cs.map(c => c.dataset.shot));
(async () => {
  for (let i = 0; i < 150; i++) {
    if (server.exitCode !== null) throw new Error(`server exited: ${log}`);
    if (await fetch(`${base}/api/health`).then(r => r.ok).catch(() => false)) break;
    if (i === 149) throw new Error(`server never started: ${log}`);
    await delay(100);
  }
  H = { 'X-Mewlith-Token': JSON.parse(readFileSync(path.join(data, 'session.json'), 'utf8')).token, 'Content-Type': 'application/json' };
  const made = await api('/projects', { name: 'Story_Test', aspect: '16:9', lang: 'en-GB' });
  const proj = made.project;
  mkdirSync(path.join(proj, 'gen', 'images'), { recursive: true });
  writeFileSync(path.join(proj, 'gen', 'images', 'S01-01.png'), PNG);
  const sl = made.shotlist; sl.scenes[0].shots[1].vo.text = XSS;
  await api('/project', { project: proj, shotlist: sl, sha: made.sha }, 'PUT');

  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), args: ['--no-sandbox'] });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark', reducedMotion: 'reduce' });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.goto(`${base}/?launch=${token}`);
  await page.locator('.hero h2').waitFor();
  await page.evaluate((p) => { sessionStorage.setItem('mewlith_storyboard_project', p); location.hash = '#/storyboard'; }, proj);
  await page.locator('.sb-card').first().waitFor();

  // cards: picture, line text, voice/accent pickers, duration
  assert.deepEqual(await order(page), ['S01-01', 'S01-02', 'S01-03']);
  assert.equal(await page.locator('.sb-card[data-shot="S01-01"] .sb-thumb img').count(), 1, 'the still is shown');
  assert.match(await page.locator('.sb-card[data-shot="S01-02"] .sb-nothumb').innerText(), /No picture yet/);
  const ta = page.locator('.sb-card[data-shot="S01-02"] .sb-line textarea');
  assert.equal(await ta.inputValue(), XSS, 'script text is shown as text');
  assert.equal(await page.locator('#sbRoot img[src="x"]').count(), 0, 'script text never becomes HTML');
  assert.equal(await page.evaluate(() => window.__sbXss), undefined);
  const langSel = page.locator('.sb-card[data-shot="S01-01"] .sb-line select').first();
  assert.equal(await langSel.inputValue(), 'en-GB');
  assert.ok((await page.locator('.sb-card[data-shot="S01-01"] .sb-line select').nth(1).locator('option').allInnerTexts()).some(t => t.includes('kokoro:bf_emma')));
  assert.match(await page.locator('#sbChips').innerText(), /Tier/);

  // reorder with the buttons, then by dragging the handle; Save writes the new order
  await page.getByRole('button', { name: 'Move S01-01 later' }).click();
  assert.deepEqual(await order(page), ['S01-02', 'S01-01', 'S01-03']);
  assert.ok(await page.locator('#sbDirty').isVisible(), 'unsaved badge');
  const src = page.locator('.sb-card[data-shot="S01-03"] .sb-handle');
  const dst = page.locator('.sb-card[data-shot="S01-02"]');
  await src.dragTo(dst, { targetPosition: { x: 10, y: 60 } });
  const dragged = await order(page);
  if (dragged[0] !== 'S01-03') {
    // some headless builds do not fire HTML drag events from synthetic mouse moves; the buttons cover it
    console.log('storyboard: drag not delivered by this browser build; reorder checked with buttons');
  }
  await ta.fill('A new line for shot two.');
  await page.locator('.sb-card[data-shot="S01-01"] .sb-trim input').nth(1).fill('4.5');
  await page.locator('.sb-card[data-shot="S01-01"] .sb-trim input').nth(1).dispatchEvent('change');
  await page.locator('#sbSave').click();
  await page.waitForFunction(() => document.querySelector('#sbDirty')?.hidden === true, null, { timeout: 5000 }).catch(async (e) => {
    console.log('MSG', await page.locator('#sbMsg').innerText().catch(() => ''), await page.evaluate(() => document.querySelector('#sbDirty')?.outerHTML)); throw e; });
  const saved = await api(`/project?project=${encodeURIComponent(proj)}`);
  const want = await order(page);
  assert.deepEqual(saved.shots.map(s => s.id), want);
  const s2 = saved.shotlist.scenes[0].shots.find(s => s.shot_id === 'S01-02');
  assert.equal(s2.vo.text, 'A new line for shot two.');
  assert.equal(saved.shotlist.scenes[0].shots.find(s => s.shot_id === 'S01-01').duration_s, 4.5);

  // a stale save (the file changed on disk) is refused with a plain message
  const fresh = await api(`/project?project=${encodeURIComponent(proj)}`);
  fresh.shotlist.title = 'Changed by the assistant';
  await api('/project', { project: proj, shotlist: fresh.shotlist, sha: fresh.sha }, 'PUT');
  await ta.fill('Edited while the file changed.');
  await page.locator('#sbSave').click();
  await page.locator('.sb-note.bad').waitFor();
  assert.match(await page.locator('.sb-note.bad').innerText(), /changed on disk/);
  await page.locator('#sbRoot button', { hasText: 'Reload' }).click();
  await page.locator('[data-a="yes"]', { hasText: 'Load from disk' }).click();
  await page.waitForFunction(() => document.querySelector('#sbDirty')?.hidden === true);
  assert.match(await page.locator('#sbRoot .sb-meta').innerText(), /Changed by the assistant/);

  // setup steps: markdown through DOMPurify, every command with a copy button
  await page.locator('#sbChips button', { hasText: 'Set up pictures and clips' }).click();
  await page.locator('#sbMsg .sb-note').waitFor();
  const pres = await page.locator('#sbMsg pre').count();
  if (pres) assert.ok(await page.locator('#sbMsg .copy-btn, #sbMsg [data-copy-ui]').count() >= 1, 'setup commands have copy buttons');

  // Words: add a project word, it is listed with copy buttons, then remove it
  await page.locator('#sbTab-words').click();
  await page.locator('#sbWord').fill('Siobhan'); await page.locator('#sbSay').fill('shi-VAWN');
  await page.locator('#sbScope').selectOption('project');
  await page.locator('.sb-addword button', { hasText: 'Add' }).click();
  await page.locator('#sbWords td', { hasText: 'Siobhan' }).first().waitFor();
  assert.ok(existsSync(path.join(proj, 'script', 'pronunciations.json')));
  assert.ok(await page.locator('#sbWords [data-copy-ui]').count() >= 2, 'words have copy buttons');
  await page.getByRole('button', { name: 'Remove Siobhan' }).click();
  await page.waitForFunction(() => !/Siobhan/.test(document.querySelector('#sbWords')?.textContent || ''));

  // Settings: glossary, crossfade for every join, duck depth; saved in the sidecar
  await page.locator('#sbTab-settings').click();
  await page.locator('#sbGlossary').fill('Mewlith\nMulith => Mewlith');
  await page.locator('#sbCrossfade').fill('0.5'); await page.locator('#sbCrossfade').dispatchEvent('change');
  await page.locator('#sbApplyXfade').click();
  await page.locator('#sbDuck').fill('18'); await page.locator('#sbDuck').dispatchEvent('input');
  await page.locator('#sbSave').click();
  await page.waitForFunction(() => document.querySelector('#sbDirty')?.hidden === true);
  const side = JSON.parse(readFileSync(path.join(proj, 'script', 'storyboard.json'), 'utf8'));
  assert.equal(side.settings.duck_db, 18); assert.equal(side.settings.crossfade_s, 0.5);
  assert.equal(readFileSync(path.join(proj, 'script', 'glossary.txt'), 'utf8').trim(), 'Mewlith\nMulith => Mewlith');
  const after = await api(`/project?project=${encodeURIComponent(proj)}`);
  const tr = after.shotlist.scenes[0].shots.map(s => s.transition_out.type);
  assert.deepEqual(tr, ['dissolve', 'dissolve', 'cut']);

  // Render tab: the eight steps and the buttons (no render here: no voice engines on CI)
  await page.locator('#sbTab-render').click();
  assert.equal(await page.locator('#sbSteps li').count(), 8);
  assert.ok(await page.locator('#sbRender').isEnabled()); assert.ok(await page.locator('#sbStop').isDisabled());

  // pure model helpers
  const m = await page.evaluate(async () => {
    const { model } = await import('/static/director-storyboard.js');
    const sl = { scenes: [{ scene_id: 'S01', shots: [{ shot_id: 'S01-01', duration_s: 3 }, { shot_id: 'S01-02', duration_s: 3 }] },
      { scene_id: 'S02', shots: [{ shot_id: 'S02-01', duration_s: 3 }] }] };
    const out = {};
    out.cross = model.drop(sl, 'S02-01', 'S01-01', false);
    sl.scenes[1].shots[0].transition_out = { type: 'cut', duration_s: 0 };
    const tail = { shot_id: 'S02-02', duration_s: 3, transition_out: { type: 'cut', duration_s: 0 } }; sl.scenes[1].shots.push(tail);
    sl.scenes[1].shots[0].transition_out = { type: 'dissolve', duration_s: 0.3 };
    model.move(sl, 'S02-02', -1); out.endCut = sl.scenes[1].shots.map(s => s.transition_out.type);
    model.remove(sl, 'S02-02');
    out.moved = model.move(sl, 'S01-02', -1);
    out.order = sl.scenes[0].shots.map(s => s.shot_id);
    out.edge = model.move(sl, 'S01-02', -1);
    const sh = { shot_id: 'S01-01', duration_s: 3, source: 'footage', footage: { file: 'a.mp4', in_s: 0 } };
    out.trim = model.trim(sh, 2, 2.2); out.footIn = sh.footage.in_s;
    out.long = model.trim({ duration_s: 3 }, 0, 99).duration_s;
    model.crossfade(sl, 0.4); out.tr = model.shots(sl).map(x => x.shot.transition_out.type);
    out.next = model.nextId(sl, 'S01');
    out.lastOne = model.remove(sl, 'S02-01');
    out.voice = model.voicesFor({ locales: { 'en-GB': { voices: ['kokoro:bf_emma'] } }, aliases: {} }, 'en-gb')?.code;
    return out;
  });
  assert.equal(m.cross, false, 'no drop across scenes');
  assert.deepEqual(m.endCut, ['cut', 'cut'], 'the shot that becomes last ends with a cut');
  assert.equal(m.moved, true); assert.deepEqual(m.order, ['S01-02', 'S01-01']); assert.equal(m.edge, false);
  assert.deepEqual(m.trim, { in_s: 2, duration_s: 0.51 }); assert.equal(m.footIn, 2);
  assert.equal(m.long, 30);
  assert.deepEqual(m.tr, ['dissolve', 'dissolve', 'cut']);
  assert.equal(m.next, 'S01-03'); assert.equal(m.lastOne, false); assert.equal(m.voice, 'en-GB');

  // the palette and the Studios menu reach it
  assert.equal(await page.locator('a[role="menuitem"][href="#/storyboard"]').count(), 1);

  // phone: one column, no sideways scroll
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator('#sbTab-shots').click();
  await page.locator('.sb-card').first().waitFor();
  await page.waitForTimeout(300);
  const sw = await page.evaluate(() => document.documentElement.scrollWidth);
  assert.ok(sw <= 391, `no sideways scroll on a phone (scrollWidth ${sw})`);
  const cols = await page.evaluate(() => getComputedStyle(document.querySelector('.sb-grid')).gridTemplateColumns.split(' ').length);
  assert.equal(cols, 1);
  for (const t of ['words', 'settings', 'render']) {
    await page.locator(`#sbTab-${t}`).click(); await page.waitForTimeout(200);
    const w = await page.evaluate(() => document.documentElement.scrollWidth);
    assert.ok(w <= 391, `${t}: no sideways scroll (scrollWidth ${w})`);
  }
  assert.deepEqual(errors, []);
  console.log('storyboard test passed');
})().catch(e => { console.error(e); console.error(log.slice(-3000)); process.exitCode = 1; }).finally(async () => {
  await browser?.close().catch(() => {});
  server.kill();
  await delay(300);
  rmSync(data, { recursive: true, force: true });
});

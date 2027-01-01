// Director: the "Make a video" editor (#/storyboard). Real local server, no network, no voice engines.
// Starts from the home-screen entry point, makes a video with the quick start (no AI on CI: the idea's
// sentences become the lines), then opens a prepared project in the editor: timeline clips, drag to
// reorder, drag an edge to trim, edit a line in the inspector (script text stays text, never HTML),
// autosave, undo/redo, a stale save, the settings drawer (pronunciations, captions, joins, sound), the
// export panel, copy-ready setup steps, the pure model helpers, and the phone layout (bottom sheets).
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
const env = { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000', MEWLITH_WORKSPACE: ws, MEWLITH_OFFLINE: '1' };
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
const order = async (page) => page.$$eval('.ed-track.video .ed-clip', cs => cs.map(c => c.dataset.shot));
const saved = async (page) => page.waitForFunction(() => /Saved/.test(document.querySelector('#edSave')?.textContent || ''), null, { timeout: 8000 });
const shotOf = (v, id) => v.shotlist.scenes.flatMap(s => s.shots).find(s => s.shot_id === id);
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

  // easy access: the home screen, the Studios menu and the command palette all lead here
  assert.equal(await page.locator('a[role="menuitem"][href="#/storyboard/new"]', { hasText: 'Make a video' }).count(), 1, 'Studios menu');
  await page.locator('.workspace-status a.make-video').click();
  await page.locator('#qsIdea').waitFor();
  assert.ok(await page.locator('.ed-video', { hasText: 'Story_Test' }).count() + await page.locator('.ed-video[data-path]').count() >= 1, 'your videos are listed');

  // quick start: idea + shape + length -> a drafted video opens in the editor
  await page.locator('#qsIdea').fill('A fox wakes on the dunes. Waves roll in at sunrise. Coffee steams on a terrace.');
  await page.locator('.ed-segb', { hasText: 'Portrait 9:16' }).click();
  await page.locator('.ed-segb', { hasText: '15 s' }).click();
  await page.locator('#qsGo').click();
  await page.locator('.ed-track.video .ed-clip').first().waitFor({ timeout: 20000 });
  const qsPath = await page.evaluate(() => sessionStorage.getItem('mewlith_storyboard_project'));
  const qs = await api(`/project?project=${encodeURIComponent(qsPath)}`);
  assert.equal(qs.shotlist.aspect, '9:16');
  const qsShots = qs.shotlist.scenes.flatMap(s => s.shots);
  const byAi = /Drafted with your AI/.test(await page.locator('#sbMsg').innerText());
  if (byAi) assert.ok(qsShots.length >= 2 && qsShots.length <= 12, 'an AI draft has 2-12 shots'); // a machine with an AI key set
  else { assert.equal(qsShots.length, 3, 'one shot per sentence'); assert.equal(qsShots[0].vo.text, 'A fox wakes on the dunes.'); }
  assert.ok(qsShots.every(s => s.shot_id.startsWith('S01-') && s.vo?.text), 'every drafted shot has a line');
  assert.equal(qsShots[qsShots.length - 1].transition_out.type, 'cut');
  assert.equal((await order(page)).length, qsShots.length);
  assert.match(await page.locator('#sbMsg').innerText(), /Drafted/);

  // back to Your videos, open the prepared project
  await page.locator('#edHome').click();
  await page.locator(`.ed-video[data-path="${proj.replace(/\\/g, '\\\\')}"]`).click();
  await page.locator('.ed-track.video .ed-clip[data-shot="S01-03"]').waitFor();
  assert.deepEqual(await order(page), ['S01-01', 'S01-02', 'S01-03']);
  assert.match(await page.locator('.ed-clip[data-shot="S01-01"]').evaluate(el => el.style.backgroundImage), /S01-01\.png/, 'the still is the clip thumbnail');
  assert.ok(await page.locator('#edScreen img').count() === 1, 'the preview shows the picture at the playhead');
  assert.equal(await page.locator('.ed-track.voice .ed-blk').count(), 3, 'voice track');
  assert.equal(await page.locator('.ed-track.captions .ed-blk').count(), 3, 'captions track');
  assert.equal(await page.locator('#edAddMusic').count(), 1, 'music track offers Add music');
  assert.match(await page.locator('#edTc').innerText(), /00:00\.0 \/ 00:09\.0/);

  // inspector: script text is text, never HTML
  await page.locator('.ed-clip[data-shot="S01-02"]').click();
  await page.locator('#edIT-voice').click();
  const ta = page.locator('#sbInsp .ed-linebox textarea');
  assert.equal(await ta.inputValue(), XSS, 'script text is shown as text');
  assert.ok((await page.locator('.ed-track.captions').innerText()).includes('<img src=x'));
  assert.equal(await page.locator('#sbRoot img[src="x"]').count(), 0, 'script text never becomes HTML');
  assert.equal(await page.evaluate(() => window.__sbXss), undefined);
  assert.equal(await page.locator('#sbInsp select.sb-lang').inputValue(), 'en-GB');
  assert.ok((await page.locator('#sbInsp select.sb-voice option').allInnerTexts()).some(t => t.includes('kokoro:bf_emma')));

  // drag a clip to reorder (pointer events), then drag its right edge to trim; both autosave
  const box = async (sel) => page.locator(sel).boundingBox();
  let a = await box('.ed-clip[data-shot="S01-03"]'), b = await box('.ed-clip[data-shot="S01-01"]');
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2); await page.mouse.down();
  for (let i = 1; i <= 8; i++) await page.mouse.move(a.x + a.width / 2 + ((b.x + 8) - (a.x + a.width / 2)) * i / 8, a.y + a.height / 2);
  await page.mouse.up();
  assert.deepEqual(await order(page), ['S01-03', 'S01-01', 'S01-02']);
  await saved(page);
  assert.deepEqual((await api(`/project?project=${encodeURIComponent(proj)}`)).shots.map(s => s.id), ['S01-03', 'S01-01', 'S01-02']);
  const c1 = await box('.ed-clip[data-shot="S01-01"]');
  const pxPerS = (c1.width + 2) / 3;
  await page.mouse.move(c1.x + c1.width - 3, c1.y + c1.height / 2); await page.mouse.down();
  for (let i = 1; i <= 6; i++) await page.mouse.move(c1.x + c1.width - 3 + pxPerS * i / 6, c1.y + c1.height / 2);
  await page.mouse.up();
  await saved(page);
  assert.equal(shotOf(await api(`/project?project=${encodeURIComponent(proj)}`), 'S01-01').duration_s, 4, 'right edge drag trims (snapped)');

  // edit a line, autosave, undo, redo
  await page.locator('.ed-clip[data-shot="S01-02"]').click();
  await ta.fill('A new line for shot two.');
  await saved(page);
  assert.equal(shotOf(await api(`/project?project=${encodeURIComponent(proj)}`), 'S01-02').vo.text, 'A new line for shot two.');
  await page.locator('#edUndo').click();
  assert.equal(await page.locator('#sbInsp .ed-linebox textarea').inputValue(), XSS, 'undo');
  await page.locator('#edRedo').click();
  assert.equal(await page.locator('#sbInsp .ed-linebox textarea').inputValue(), 'A new line for shot two.', 'redo');
  await page.locator('#edIT-clip').click();
  await page.locator('#edOut').fill('2.5'); await page.locator('#edOut').dispatchEvent('change');
  await saved(page);
  const v2 = await api(`/project?project=${encodeURIComponent(proj)}`);
  assert.equal(shotOf(v2, 'S01-02').duration_s, 2.5); assert.equal(shotOf(v2, 'S01-02').vo.text, 'A new line for shot two.');
  // a line that does not fit its shot: red block and a warning with a one-click fix; Lock length is saved
  await page.locator('#edOut').fill('1'); await page.locator('#edOut').dispatchEvent('change');
  await page.locator('#edFitWarn').waitFor();
  assert.equal(await page.locator('.ed-blk.voice[data-shot="S01-02"]').getAttribute('data-fits'), 'false');
  assert.ok(await page.locator('.ed-blk.voice.over[data-shot="S01-02"] .ed-vwarn').count() === 1, 'red warning on the voice block');
  const vb = await page.$$eval('.ed-track.voice .ed-blk', bs => bs.map(b => { const r = b.getBoundingClientRect(); return [r.left, r.right]; }).sort((x, y) => x[0] - y[0]));
  for (let i = 1; i < vb.length; i += 1) assert.ok(vb[i][0] >= vb[i - 1][1] - 0.5, 'voice blocks never overlap');
  await page.locator('#edFitOne').click();
  await page.locator('#edFitWarn').waitFor({ state: 'detached' });
  await page.locator('#edLock').check();
  await saved(page);
  const vLock = await api(`/project?project=${encodeURIComponent(proj)}`);
  assert.deepEqual(vLock.locks, ['S01-02']); assert.ok(shotOf(vLock, 'S01-02').duration_s > 1, 'lengthened to fit');
  await page.locator('#edLock').uncheck(); await saved(page);
  assert.ok(await page.locator('#edFitVo').isVisible(), 'Fit to voices in the timeline bar');

  // zoom and play
  const w0 = (await box('.ed-clip[data-shot="S01-02"]')).width;
  await page.locator('#edZoomIn').click();
  assert.ok((await box('.ed-clip[data-shot="S01-02"]')).width > w0 * 1.2, 'zoom in widens clips');
  await page.locator('#edPlay').click();
  assert.equal(await page.locator('#edPlay').getAttribute('aria-label'), 'Pause');
  await page.locator('#edPlay').click();
  assert.equal(await page.locator('#edPlay').getAttribute('aria-label'), 'Play');

  // a stale save (the file changed on disk) is refused; Reload picks up the other version
  const fresh = await api(`/project?project=${encodeURIComponent(proj)}`);
  fresh.shotlist.title = 'Changed by the assistant';
  await api('/project', { project: proj, shotlist: fresh.shotlist, sha: fresh.sha }, 'PUT');
  await page.locator('.ed-clip[data-shot="S01-02"]').click();
  await page.locator('#edIT-voice').click();
  await page.locator('#sbInsp .ed-linebox textarea').fill('Edited while the file changed.');
  await page.locator('#edReload').waitFor({ timeout: 8000 });
  assert.match(await page.locator('#edSave').innerText(), /Changed elsewhere/);
  assert.match(await page.locator('#sbMsg').innerText(), /changed somewhere else/);
  await page.locator('#edReload').click();
  await saved(page);
  assert.equal(await page.locator('#edTitle').inputValue(), 'Changed by the assistant');

  // setup steps: markdown through DOMPurify, every command with a copy button
  await page.locator('#edTab-make').click();
  await page.locator('#sbMake').waitFor();
  if (await page.locator('#sbSetup').count()) {
    await page.locator('#sbSetup').click();
    await page.locator('#sbMsg .sb-note').waitFor();
    if (await page.locator('#sbMsg pre').count()) assert.ok(await page.locator('#sbMsg [data-copy-ui]').count() >= 1, 'setup commands have copy buttons');
  }

  // settings drawer: four plain sections, no jargon on the first screen, auto-saved (no Save button)
  await page.locator('#edGear').click();
  const first = await page.locator('#edDrawer').innerText();
  assert.ok(!/LUFS|crossfade|glossary|\bdB\b/i.test(await page.locator('#edDrawer .ed-card').allInnerTexts().then(a => a.join(' '))), 'no jargon on the first screen');
  assert.ok(await page.locator('#edDrawer .ed-card').count() >= 5, 'sound, captions, transitions, words, AI label');
  assert.equal(await page.locator('#edDrawer button', { hasText: /^\s*Save\s*$/ }).count(), 0, 'no Save button');
  assert.equal(await page.locator('#edMore').evaluate(el => el.open), false, 'More options starts closed');
  assert.equal(await page.locator('#edDSave').innerText(), 'Saved');
  // sound: Soft / Medium / Strong -> duck dB; loudness preset
  assert.equal(await page.locator('#sbDuckLive').innerText(), 'Medium');
  await page.locator('#sbDuckEasy').fill('2'); await page.locator('#sbDuckEasy').dispatchEvent('change');
  assert.equal(await page.locator('#sbDuckLive').innerText(), 'Strong');
  await page.locator('#sbPlatform').selectOption('tiktok');
  // captions: off hides style/size, on again, box style, large size
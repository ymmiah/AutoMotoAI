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
  await page.locator('label[for="sbCaptions"]').click();
  assert.ok(await page.locator('.ed-choice[aria-label="Caption style"] button').first().isDisabled(), 'style is greyed out while captions are off');
  await page.locator('label[for="sbCaptions"]').click();
  await page.locator('.ed-choice[aria-label="Caption style"] button', { hasText: 'On a box' }).click();
  await page.locator('.ed-choice[aria-label="Caption size"] button', { hasText: 'Large' }).click();
  // transitions: None / Quick / Smooth -> every join
  await page.locator('.ed-choice[aria-label="Transitions"] button', { hasText: 'Smooth' }).click();
  // AI label toggle
  await page.locator('label[for="sbAiToggle"]').click();
  // words and names: a pronunciation (copy buttons), and a caption spelling merged into the same list
  await page.locator('#edDrawer #sbWord').fill('Siobhan'); await page.locator('#sbSay').fill('shi-VAWN');
  await page.locator('#sbScope').evaluate(el => { el.closest('details').open = true; });
  await page.locator('#sbScope').selectOption('project');
  await page.locator('#sbWordAdd').click();
  await page.locator('#sbWords .ed-word', { hasText: 'Siobhan' }).first().waitFor();
  assert.ok(existsSync(path.join(proj, 'script', 'pronunciations.json')));
  assert.ok(await page.locator('#sbWords [data-copy-ui]').count() >= 2, 'words have copy buttons');
  assert.ok(await page.getByRole('button', { name: 'Play Siobhan' }).count() === 1, 'inline play');
  await page.locator('.ed-choice[aria-label="What is it for?"] button', { hasText: 'spelled' }).click();
  await page.locator('#sbWord').fill('Mulith'); await page.locator('#sbSay').fill('Mewlith');
  await page.locator('#sbWordAdd').click();
  await page.locator('#sbWords .ed-word', { hasText: 'written “Mewlith”' }).waitFor();
  assert.equal(await page.locator('#sbGlossary').inputValue(), 'Mulith => Mewlith', 'the spelling is kept in the glossary text');
  await page.getByRole('button', { name: 'Remove Siobhan' }).click();
  await page.waitForFunction(() => !/Siobhan/.test(document.querySelector('#sbWords')?.textContent || ''));
  // more options: exact numbers
  assert.equal(await page.locator('#edMore').evaluate(el => el.open), true);
  await page.locator('#sbGlossary').fill('Mewlith\nMulith => Mewlith');
  await page.locator('#sbDuck').fill('18'); await page.locator('#sbDuck').dispatchEvent('change');
  await page.locator('#sbCrossfade').fill('0.5'); await page.locator('#sbCrossfade').dispatchEvent('change');
  await page.locator('#sbApplyXfade').click();
  await saved(page);
  await page.waitForFunction(() => /Saved/.test(document.querySelector('#edDSave')?.textContent || ''));
  const side = JSON.parse(readFileSync(path.join(proj, 'script', 'storyboard.json'), 'utf8'));
  assert.equal(side.settings.duck_db, 18); assert.equal(side.settings.crossfade_s, 0.5);
  assert.equal(side.settings.platform, 'tiktok'); assert.equal(side.settings.caption_style, 'box'); assert.equal(side.settings.caption_size, 'large');
  assert.equal(side.settings.captions, true); assert.equal(side.settings.ai_label, 'off');
  assert.equal(readFileSync(path.join(proj, 'script', 'glossary.txt'), 'utf8').trim(), 'Mewlith\nMulith => Mewlith');
  const after = await api(`/project?project=${encodeURIComponent(proj)}`);
  assert.deepEqual(after.shotlist.scenes[0].shots.map(s => s.transition_out.type), ['dissolve', 'dissolve', 'cut']);
  // reset to defaults keeps words and music, puts the rest back
  await page.locator('#sbReset').click();
  await page.locator('.mw-dialog__actions .mw-btn', { hasText: 'Reset' }).click();
  await saved(page);
  const side2 = JSON.parse(readFileSync(path.join(proj, 'script', 'storyboard.json'), 'utf8'));
  assert.deepEqual([side2.settings.duck_db, side2.settings.crossfade_s, side2.settings.platform, side2.settings.caption_style, side2.settings.caption_size, side2.settings.ai_label], [12, 0.3, '', 'classic', 'medium', 'default']);
  assert.equal(side2.settings.glossary.trim(), 'Mewlith\nMulith => Mewlith');
  assert.equal(await page.locator('#sbDuckLive').innerText(), 'Medium');
  assert.equal(await page.locator('.ed-choice[aria-label="Transitions"] button[aria-checked="true"]').innerText(), 'Quick');
  await page.locator('#edDrawerX').click();
  assert.ok(await page.locator('#edDrawer').isHidden());

  // export panel: one Export button, Stop only while running, the eight steps tucked away (no render here: no voice engines on CI)
  await page.locator('#edExport').click();
  assert.equal(await page.locator('#sbSteps li').count(), 8);
  assert.ok(await page.locator('#sbRender').isEnabled()); assert.ok(await page.locator('#sbStop').isHidden(), 'Stop shows only while exporting');
  assert.equal(await page.locator('#edStepsBox').evaluate(el => el.open), false);
  assert.equal(await page.locator('#edExportP select').count(), 0, 'no settings repeated in the export panel');
  await page.keyboard.press('Escape');
  assert.ok(await page.locator('#edExportP').isHidden());

  // ---- editor features (each one is saved with the project and applied by ffmpeg in the export)
  const P2 = async () => api(`/project?project=${encodeURIComponent(proj)}`);
  const allShots = (v) => v.shotlist.scenes.flatMap(x => x.shots);
  // focused editor: the app's sidebar and rail fold away, the way back is in the editor's top bar
  assert.ok(await page.locator('#sidebar').isHidden(), 'focus mode hides the app sidebar');
  assert.ok(await page.locator('#edHome').isVisible() && await page.locator('#edExit').isVisible(), 'an obvious way back');
  // shortcuts help
  await page.locator('#edTc').click();
  await page.keyboard.press('?');
  await page.locator('#edHelp').waitFor();
  assert.match(await page.locator('#edHelp').innerText(), /Split the clip at the playhead/);
  await page.keyboard.press('Escape');
  assert.ok(await page.locator('#edHelp').isHidden());
  // split at the playhead (S), then undo / redo
  const n0 = (await order(page)).length;
  const c01 = await box('.ed-clip[data-shot="S01-01"]'); const rul = await box('#edRuler');
  await page.mouse.click(c01.x + c01.width / 2, rul.y + rul.height / 2);
  await page.keyboard.press('s');
  await saved(page);
  let v3 = await P2();
  assert.equal(allShots(v3).length, n0 + 1, 'S splits the clip at the playhead');
  const part = allShots(v3).find(x => x.source === 'footage');
  assert.equal(part.footage.file, 'gen/images/S01-01.png', 'the second part plays the same media');
  await page.keyboard.press('Control+z'); await saved(page);
  assert.equal(allShots(await P2()).length, n0, 'undo the split');
  await page.keyboard.press('Control+y'); await saved(page);
  assert.equal(allShots(await P2()).length, n0 + 1, 'redo the split');
  await page.keyboard.press('Control+z'); await saved(page);
  // duplicate (Ctrl+D)
  await page.locator('.ed-clip[data-shot="S01-02"]').click();
  await page.locator('#edDup').click(); await saved(page);
  assert.equal(allShots(await P2()).length, n0 + 1, 'duplicate');
  await page.locator('#edUndo').click(); await saved(page);
  // per-clip speed, volume, fit and look
  await page.locator('.ed-clip[data-shot="S01-01"]').click();
  await page.locator('#edIT-clip').click();
  await page.locator('#edSpeed').fill('1.5'); await page.locator('#edSpeed').dispatchEvent('change');
  await page.locator('#edVol').fill('0.5'); await page.locator('#edVol').dispatchEvent('change');
  await page.locator('#edFitMode button', { hasText: 'Blur' }).click();
  await page.locator('#edTab-looks').click();
  await page.locator('#edPanel [data-look="mono"]').click();
  await page.locator('#edIT-look').click();
  await page.locator('#edBright').fill('0.1'); await page.locator('#edBright').dispatchEvent('change');
  await saved(page);
  v3 = await P2();
  assert.deepEqual(v3.fx['S01-01'], { speed: 1.5, volume: 0.5, fit: 'blur', look: 'mono', brightness: 0.1 }, 'clip edits are saved');
  assert.match(await page.locator('#edScreen .ed-vis').evaluate(el => el.style.filter), /grayscale/, 'the preview shows the look');
  assert.match(await page.locator('.ed-clip[data-shot="S01-01"] .ed-cfx').innerText(), /1\.5×/);
  // transition chooser per join
  await page.locator('#edTab-trans').click();
  await page.locator('#edPanel [data-tx="wipe_left"]').click(); await saved(page);
  assert.equal(shotOf(await P2(), 'S01-01').transition_out.type, 'wipe_left');
  assert.ok(await page.locator('.ed-join').count() >= 1, 'joins show on the timeline');
  // the preview plays the join: half way through the wipe the next shot covers part of the frame
  { const v = await P2(); const all = v.shotlist.scenes.flatMap(sc => sc.shots); const i = all.findIndex(x => x.shot_id === 'S01-01');
    const sh = all[i]; const start = all.slice(0, i).reduce((t, x) => t + Number(x.duration_s), 0);
    const mid = start + sh.duration_s - sh.transition_out.duration_s / 2;
    const scrub = async (t) => page.locator('#edScrub').evaluate((r, t) => { r.value = String(t); r.dispatchEvent(new Event('input', { bubbles: true })); }, t);
    await scrub(mid);
    assert.match(await page.locator('#edScreen .ed-txl').evaluate(el => el.style.clipPath), /inset/, 'the wipe is previewed');
    await scrub(0.05);
    assert.equal(await page.locator('#edScreen .ed-txl').count(), 0, 'no join layer outside the transition'); }
  // text and titles: add at the playhead (T), type, place, colour; shows on the preview
  await page.locator('#edTc').click();
  await page.keyboard.press('t');
  await page.locator('#edTextBody').fill('Hello <b>world</b>');
  await page.locator('#edTextPos [data-pos="tc"]').click();
  await page.locator('.ed-sw[data-c="#ffe066"]').click();
  await saved(page);
  v3 = await P2();
  assert.equal(v3.overlays.length, 1); assert.equal(v3.overlays[0].text, 'Hello <b>world</b>');
  assert.equal(v3.overlays[0].pos, 'tc'); assert.equal(v3.overlays[0].color, '#ffe066');
  assert.equal(await page.locator('.ed-track.text .ed-blk.text').count(), 1);
  assert.equal(await page.locator('#edTexts .ed-ot').innerText(), 'Hello <b>world</b>', 'text stays text on the preview');
  assert.equal(await page.locator('#edTexts b').count(), 0);
  await page.locator('.ed-track.text .ed-blk.text').click();
  await page.locator('#edTc').click();
  await page.keyboard.press('Delete'); await saved(page);
  assert.equal((await P2()).overlays.length, 0, 'Delete removes the text');
  await page.keyboard.press('Control+z'); await saved(page);
  assert.equal((await P2()).overlays.length, 1, 'undo brings it back');
  // import your own media (file picker), then add it to the timeline
  await page.locator('#edTab-media').click();
  await page.locator('#edPick').setInputFiles({ name: 'my picture.png', mimeType: 'image/png', buffer: PNG });
  await page.locator('.ed-mitem.imp[data-file="media/my_picture.png"]').waitFor();
  assert.equal(await page.locator('#edPanel code').count(), 0, 'no internal paths in the media panel');
  await page.locator('.ed-mitem.imp .ed-addm').first().click(); await saved(page);
  v3 = await P2();
  assert.ok(allShots(v3).some(x => x.footage?.file === 'media/my_picture.png'), 'imported media is on the timeline');
  await page.locator('#edUndo').click(); await saved(page);
  // a renamed file is refused by its content
  await page.locator('#edPick').setInputFiles({ name: 'fake.mp4', mimeType: 'video/mp4', buffer: Buffer.from('MZ not a video at all') });
  await page.locator('#sbMsg .sb-note.bad').waitFor();
  assert.match(await page.locator('#sbMsg').innerText(), /not really/);
  // zoom with the keyboard
  const zw = (await box('.ed-clip[data-shot="S01-02"]')).width;
  await page.locator('#edTc').click(); await page.keyboard.press('+');
  assert.ok((await box('.ed-clip[data-shot="S01-02"]')).width > zw * 1.2, '+ zooms in');
  await page.keyboard.press('-');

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
    out.ins = model.insertAfter(sl, 'S01-02', 'en-GB'); out.insOrder = sl.scenes[0].shots.map(s => s.shot_id);
    out.layout = model.layout(sl).map(e => [e.id, e.start]); out.total = model.total(sl);
    out.tc = model.tc(75.25); out.snap = [model.snap(1.13, true), model.snap(1.13, true, [1.2]), model.snap(1.137, false)];
    const s2 = { scenes: [{ scene_id: 'S01', shots: [{ shot_id: 'S01-01', duration_s: 4, source: 'generate', vo: { lang: 'en', text: 'x' }, transition_out: { type: 'dissolve', duration_s: 0.5 } }, { shot_id: 'S01-02', duration_s: 3, transition_out: { type: 'cut', duration_s: 0 } }] },
      { scene_id: 'S02', shots: [{ shot_id: 'S02-01', duration_s: 3, transition_out: { type: 'cut', duration_s: 0 } }] }] };
    out.split = model.split(s2, 'S01-01', 1.5, 'gen/video/S01-01.mp4', 1, 2);
    const sp = s2.scenes[0].shots[1];
    out.splitShots = s2.scenes[0].shots.map(x => [x.shot_id, x.duration_s, x.transition_out.type]); out.splitIn = sp.footage.in_s; out.splitVo = 'vo' in sp;
    out.tooClose = model.split(s2, 'S01-01', 0.3, 'a.mp4');
    out.dup = model.duplicate(s2, 'S01-02', 'gen/images/S01-02.png', 0);
    out.across = model.moveAcross(s2, 'S01-02', 'S02-01', true, 'gen/video/S01-02.mp4', 0.5);
    out.acrossShots = s2.scenes.map(x => x.shots.map(y => y.shot_id));
    out.lanes = model.lanes([{ start: 0, dur: 2 }, { start: 1, dur: 2 }, { start: 2.5, dur: 1 }]).rows;
    const vs = { scenes: [{ scene_id: 'S01', shots: [{ shot_id: 'A', duration_s: 3, transition_out: { type: 'dissolve', duration_s: 0.3 } },
      { shot_id: 'B', duration_s: 3, transition_out: { type: 'cut', duration_s: 0 } }] }] };
    const VL = model.layout(vs); const rules = { vo_lead: 0.15, vo_tail: 0.15 };
    out.fitA = model.voiceFit(VL, 0, [0, 3.4], rules); out.fitB = model.voiceFit(VL, 1, [0.05, 2.0], rules);
    out.fitEst = model.voiceFit(VL, 1, null, rules, 1).measured;
    return out;
  });
  assert.equal(m.cross, false, 'no drop across scenes');
  assert.deepEqual(m.endCut, ['cut', 'cut'], 'the shot that becomes last ends with a cut');
  assert.equal(m.moved, true); assert.deepEqual(m.order, ['S01-02', 'S01-01']); assert.equal(m.edge, false);
  assert.deepEqual(m.trim, { in_s: 2, duration_s: 0.51 }); assert.equal(m.footIn, 2);
  assert.equal(m.long, 30);
  assert.deepEqual(m.tr, ['dissolve', 'dissolve', 'cut']);
  assert.equal(m.next, 'S01-03'); assert.equal(m.lastOne, false); assert.equal(m.voice, 'en-GB');
  assert.equal(m.ins, 'S01-03'); assert.deepEqual(m.insOrder, ['S01-02', 'S01-03', 'S01-01']);
  assert.deepEqual(m.layout, [['S01-02', 0], ['S01-03', 3], ['S01-01', 6], ['S02-01', 9]]); assert.equal(m.total, 12);
  assert.equal(m.tc, '01:15.3'); assert.deepEqual(m.snap, [1.25, 1.2, 1.14]);
  assert.equal(m.split, 'S01-03');
  assert.deepEqual(m.splitShots, [['S01-01', 1.5, 'cut'], ['S01-03', 2.5, 'dissolve'], ['S01-02', 3, 'cut']]);
  assert.equal(m.splitIn, 4, 'the second part starts 1.5 s later at 2x speed'); assert.equal(m.splitVo, false);
  assert.equal(m.tooClose, '', 'no split closer than half a second to an edge');
  assert.equal(m.dup, 'S01-04');
  assert.equal(m.across, 'S02-02'); assert.deepEqual(m.acrossShots, [['S01-01', 'S01-03', 'S01-04'], ['S02-01', 'S02-02']]);
  assert.equal(m.lanes, 2, 'overlapping text goes on separate rows');
  // voice lines: after the shot and the transition into it, ending before the transition out (same rule as the export)
  assert.equal(m.fitA.lead, 0.15); assert.equal(m.fitA.need, 4); assert.equal(m.fitA.fits, false, '3.4 s of speech does not fit a 3 s shot');
  assert.equal(m.fitB.lead, 0.35, 'starts after the 0.3 s dissolve in'); assert.equal(m.fitB.need, 2.5); assert.equal(m.fitB.fits, true);
  assert.ok(Math.abs(m.fitB.at - 3.4) < 1e-9, 'B speech starts at 3 + 0.35 + 0.05'); assert.equal(m.fitEst, false);

  // phone: preview, timeline, tools and clip settings as bottom sheets; no sideways scroll
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(400);
  assert.ok(await page.locator('#sbRoot.ed-narrow').count() === 1, 'narrow layout');
  assert.ok(await page.locator('.ed-mobilebar').isVisible());
  let sw = await page.evaluate(() => document.documentElement.scrollWidth);
  assert.ok(sw <= 391, `no sideways scroll on a phone (scrollWidth ${sw})`);
  await page.locator('.ed-clip[data-shot="S01-01"]').click();
  await page.waitForFunction(() => document.querySelector('#sbInsp')?.classList.contains('open'));
  await page.locator('#sbInsp .ed-sheetx').click();
  await page.locator('.ed-mobilebar .ed-mtab[data-tab="voices"]').click();
  await page.waitForFunction(() => document.querySelector('#edLeft')?.classList.contains('open'));
  assert.ok(await page.locator('#edAllApply').isVisible());
  await page.locator('#edLeft .ed-sheetx').click();
  await page.locator('.ed-mobilebar .ed-mtab', { hasText: 'Settings' }).click();
  await page.waitForTimeout(250);
  assert.ok(await page.locator('#edDrawer .ed-choice .ed-segb').first().evaluate(el => el.getBoundingClientRect().height) >= 44, 'large touch targets');
  await page.locator('#edMore summary').click();
  await page.waitForTimeout(250);
  sw = await page.evaluate(() => document.documentElement.scrollWidth);
  assert.ok(sw <= 391, `settings: no sideways scroll (scrollWidth ${sw})`);
  await page.keyboard.press('Escape');
  await page.locator('#edHome').click();
  await page.locator('#qsIdea').waitFor();
  sw = await page.evaluate(() => document.documentElement.scrollWidth);
  assert.ok(sw <= 391, `quick start: no sideways scroll (scrollWidth ${sw})`);
  assert.deepEqual(errors, []);
  console.log('storyboard test passed');
})().catch(e => { console.error(e); console.error(log.slice(-3000)); process.exitCode = 1; }).finally(async () => {
  await browser?.close().catch(() => {});
  server.kill();
  await delay(300);
  rmSync(data, { recursive: true, force: true });
});

// Make a video: multi-language voice. Real local server, no network, no voice engines.
// A prompt that asks for Bangla and English picks both languages and says so ("Detected: ..."); the person can change
// them (the picker is a searchable multi-select with native names and an honest line about who speaks each language,
// Sylheti is offered as a labelled Bangla fallback); the quick start tags every line with its language; the editor can
// re-detect each line's language; Settings > Video & media saves the default languages. Set SHOTS=<dir> to save screenshots.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync, mkdirSync, readFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');
const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-lang-'));
const ws = path.join(data, 'ws'); mkdirSync(ws, { recursive: true });
const token = randomBytes(32).toString('hex');
const port = 8898, base = `http://127.0.0.1:${port}`;
const py = process.env.PYTHON || 'python';
const env = { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000', MEWLITH_WORKSPACE: ws };
for (const k of ['GEMINI_API_KEY', 'GROQ_API_KEY', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'OPENROUTER_API_KEY']) delete env[k];
const server = spawn(py, ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe'] });
let log = ''; server.stdout.on('data', d => { log += d; }); server.stderr.on('data', d => { log += d; });
const delay = ms => new Promise(r => setTimeout(r, ms));
const SHOTS = process.env.SHOTS; if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const IDEA = 'Make a video in Bangla and English about a small tea shop. আমাদের দোকানে স্বাগতম। Welcome to our tea shop, we serve the best tea in town. ধন্যবাদ সবাইকে।';
let browser, H;
const api = async (p, body, method) => {
  const r = await fetch(`${base}/api/director/storyboard${p}`, { method: method || (body ? 'POST' : 'GET'), headers: H, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`${p} ${r.status} ${JSON.stringify(j)}`);
  return j;
};
const chips = page => page.$$eval('#qsLangs .lp-chip', cs => cs.map(c => c.dataset.code));
const shot = async (page, name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, name + '.png') }); };
(async () => {
  for (let i = 0; i < 150; i++) {
    if (server.exitCode !== null) throw new Error(`server exited: ${log}`);
    if (await fetch(`${base}/api/health`).then(r => r.ok).catch(() => false)) break;
    if (i === 149) throw new Error(`server never started: ${log}`);
    await delay(100);
  }
  H = { 'X-Mewlith-Token': JSON.parse(readFileSync(path.join(data, 'session.json'), 'utf8')).token, 'Content-Type': 'application/json' };
  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), args: ['--no-sandbox'] });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark', reducedMotion: 'reduce' });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.goto(`${base}/?launch=${token}#/storyboard/new`);
  await page.locator('#qsIdea').waitFor();
  await page.locator('#qsLangs').waitFor();
  assert.deepEqual(await chips(page), ['en-GB'], 'English (UK) is the starting language');
  await shot(page, '01-home-before-typing');

  // 1. the prompt asks for Bangla and English: both get picked, with a visible "Detected" chip
  await page.locator('#qsIdea').fill(IDEA);
  await page.locator('#qsDetect .pill').waitFor({ timeout: 8000 });
  assert.match(await page.locator('#qsDetect .pill').innerText(), /Detected: Bangla, English \(British\)/i);
  assert.match(await page.locator('#qsDetect .pill').innerText(), /from your prompt/i);
  assert.deepEqual(await chips(page), ['bn', 'en-GB']);
  assert.match(await page.locator('#qsLangs .lp-chip[data-code="bn"] .lp-chip-n').innerText(), /বাংলা/);
  assert.match(await page.locator('#qsLangs .lp-cov').innerText(), /Bangla: Spoken on this computer by/i);
  await shot(page, '02-detected-bangla-english');

  // 2. the person can change it: remove English, then "Use these" brings the detection back
  await page.locator('#qsLangs .lp-chip[data-code="en-GB"] .lp-x').click();
  assert.deepEqual(await chips(page), ['bn']);
  await page.locator('#qsDetUse').waitFor();
  await page.locator('#qsDetUse').click();
  assert.deepEqual(await chips(page), ['bn', 'en-GB']);

  // 3. search by native name or spelling; Sylheti is a labelled fallback, never a pretend voice
  await page.locator('#qsLangsInput').click();
  await page.locator('#qsLangsInput').fill('sylhe');
  const opt = page.locator('#qsLangsList .lp-opt[data-code="syl"]');
  await opt.waitFor();
  assert.match(await opt.innerText(), /Fallback voice/i);
  await shot(page, '03-search-sylheti');
  await opt.click();
  assert.deepEqual(await chips(page), ['bn', 'en-GB', 'syl']);
  assert.match(await page.locator('#qsLangs .lp-cov').innerText(), /Sylheti.*no voice of its own.*standard Bangla.*fallback/is);
  await page.locator('#qsLangsInput').fill('');
  await page.locator('#qsLangsInput').fill('தமி');
  const ta = page.locator('#qsLangsList .lp-opt[data-code="ta"]'); await ta.waitFor();
  assert.match(await ta.innerText(), /No local voice/i, 'Tamil has no catalogued voice and says so');
  // keyboard: type, arrow, Enter toggles; Backspace on an empty box removes the last chip; Esc closes
  await page.locator('#qsLangsInput').fill('hind');
  await page.keyboard.press('Enter');
  assert.deepEqual(await chips(page), ['bn', 'en-GB', 'syl', 'hi']);
  await page.keyboard.press('Backspace');
  await page.keyboard.press('Backspace');
  assert.deepEqual(await chips(page), ['bn', 'en-GB', 'syl']);
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#qsLangsList').isHidden(), true);
  await page.locator('#qsLangs .lp-chip[data-code="syl"] .lp-x').click();
  assert.deepEqual(await chips(page), ['bn', 'en-GB']);
  await shot(page, '04-picker-chips-and-coverage');

  // 4. quick start: every line is tagged with the language it is written in
  await page.locator('#qsGo').click();
  await page.locator('.ed-track.video .ed-clip').first().waitFor({ timeout: 20000 });
  const projPath = await page.evaluate(() => sessionStorage.getItem('mewlith_storyboard_project'));
  const got = await api(`/project?project=${encodeURIComponent(projPath)}`);
  const shots = got.shotlist.scenes.flatMap(s => s.shots);
  assert.deepEqual(shots.map(s => s.vo.lang), ['bn', 'bn', 'en-GB', 'bn'].slice(0, shots.length).length === shots.length ? shots.map(s => /[\u0980-\u09ff]/.test(s.vo.text) ? 'bn' : 'en-GB') : []);
  assert.ok(shots.some(s => s.vo.lang === 'bn') && shots.some(s => s.vo.lang === 'en-GB'), 'both languages are used');
  assert.deepEqual([...got.shotlist.languages].sort(), ['bn', 'en']);
  assert.match(await page.locator('#sbMsg').innerText(), /No AI wrote this plan|Drafted/);
  await shot(page, '05-editor-lines-tagged');

  // 5. the editor: a wrongly tagged line is fixed by "Detect the language of every line"
  await page.locator('#edTabvoices, [data-tab="voices"], .ed-tab:has-text("Voices")').first().click().catch(() => {});
  const wrong = shots.find(s => /[\u0980-\u09ff]/.test(s.vo.text));
  const fixed = JSON.parse(JSON.stringify(got.shotlist));
  fixed.scenes.flatMap(s => s.shots).find(s => s.shot_id === wrong.shot_id).vo.lang = 'en-GB';
  await api('/project', { project: projPath, shotlist: fixed, sha: got.sha }, 'PUT');
  await page.reload(); await page.locator('.ed-track.video .ed-clip').first().waitFor({ timeout: 20000 });
  await page.locator('.ed-tab', { hasText: 'Voices' }).first().click();
  await page.locator('#edDetectLangs').click();
  await page.waitForFunction(() => /Saved/.test(document.querySelector('#edSave')?.textContent || ''), null, { timeout: 8000 });
  const after = await api(`/project?project=${encodeURIComponent(projPath)}`);
  assert.equal(after.shotlist.scenes.flatMap(s => s.shots).find(s => s.shot_id === wrong.shot_id).vo.lang, 'bn', 'the Bangla line is back to Bangla');
  await shot(page, '06-detect-each-line');

  // 6. Settings > AI providers > Video & media: the default languages are saved and used next time
  await page.goto(`${base}/#/settings`);
  await page.locator('[data-set="providers"]').first().click();
  await page.locator('#mediaLangPick').waitFor({ timeout: 15000 });
  await page.locator('#mediaLangPickInput').click();
  await page.locator('#mediaLangPickInput').fill('bangla'); await page.keyboard.press('Enter');
  await page.locator('#mediaLangPickInput').fill('english'); await page.keyboard.press('Enter');
  await page.keyboard.press('Escape');
  await page.locator('#mediaLangs').scrollIntoViewIfNeeded();
  await shot(page, '07-settings-video-media-languages');
  await page.locator('#mediaSave').click();
  await page.waitForFunction(() => /Video & media saved/.test(document.body.innerText), null, { timeout: 8000 });
  const st = await (await fetch(`${base}/api/settings`, { headers: H })).json();
  assert.deepEqual(st.media_langs, ['bn', 'en-GB']);
  await page.goto(`${base}/#/storyboard/new`); await page.reload();
  await page.locator('#qsLangs').waitFor();
  assert.deepEqual(await chips(page), ['bn', 'en-GB'], 'the saved languages are the starting point');

  // 7. phone width: the picker is usable and does not overflow
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, colorScheme: 'dark' });
  const pp = await phone.newPage(); pp.on('pageerror', e => errors.push(e.message));
  await pp.goto(`${base}/?launch=${token}#/storyboard/new`); await pp.locator('#qsLangs').waitFor();
  await pp.locator('#qsLangsInput').tap(); await pp.locator('#qsLangsInput').fill('arab');
  await pp.locator('#qsLangsList .lp-opt').first().tap();
  assert.ok((await chips(pp)).length >= 2);
  assert.ok(await pp.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), 'no sideways scroll on a phone');
  assert.deepEqual(errors, [], 'no page errors');
  console.log('languages UI ok');
})().then(async () => { await browser.close(); server.kill(); rmSync(data, { recursive: true, force: true }); })
  .catch(async e => { console.error(e, '\n', log.slice(-1500)); try { await browser?.close(); } catch {} server.kill(); process.exit(1); });

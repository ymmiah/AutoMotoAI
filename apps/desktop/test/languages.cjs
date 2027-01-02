// Make a video: multi-language voice. Real local server, no network, no voice engines.
// A prompt that asks for Bangla and English picks both languages and says so ("Detected: ..."); the person can change
// them (the picker is a searchable multi-select with native names, Sylheti is offered as a labelled Bangla fallback, and
// every picked language gets a recommendation card: which voice, why, the facts, other options, what was refused, a
// Copy button, and one Copy button per install command); the quick start tags every line with its language; the editor can re-detect each line's language and
// shows the same cards in its Voices tab; Settings > Video & media saves the default languages; the cards render in the
// dark (midnight) and light (cloud) themes and at phone width without sideways scroll. Set SHOTS=<dir> for screenshots.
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
const env = { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000', MEWLITH_WORKSPACE: ws, MEWLITH_OFFLINE: '1' };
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
// Recommendation cards (the shared DOM contract): article.rec-card[data-code][data-status] with
// .rec-badge, .rec-pick, .rec-why, ul.rec-facts, details.rec-alts, details.rec-refused, button.rec-copy.
// Card failures are collected and reported together at the end instead of aborting at the first one,
// so the rest of the flow still runs and every missing or wrong card is named in one run.
const cardFailures = [];
const cardCheck = async (label, fn) => {
  try { await fn(); console.log(`card ok: ${label}`); }
  catch (e) { cardFailures.push(`${label}: ${String(e.message || e).split('\n')[0]}`); console.log(`card FAIL: ${label}`); }
};
const card = (page, scope, code) => page.locator(`${scope} .rec-card[data-code="${code}"]`);
const expectCard = async (page, scope, code) => {
  const c = card(page, scope, code);
  await c.waitFor({ timeout: 4000 }).catch(() => {});
  assert.equal(await c.count(), 1, `one recommendation card for ${code} in ${scope}`);
  assert.ok(await c.isVisible(), `the ${code} card is visible`);
  return c;
};
(async () => {
  for (let i = 0; i < 150; i++) {
    if (server.exitCode !== null) throw new Error(`server exited: ${log}`);
    if (await fetch(`${base}/api/health`).then(r => r.ok).catch(() => false)) break;
    if (i === 149) throw new Error(`server never started: ${log}`);
    await delay(100);
  }
  H = { 'X-Mewlith-Token': JSON.parse(readFileSync(path.join(data, 'session.json'), 'utf8')).token, 'Content-Type': 'application/json' };
  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), args: ['--no-sandbox'] });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark', reducedMotion: 'reduce', permissions: ['clipboard-read', 'clipboard-write'] });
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
  // dark theme (midnight is the server default) and one recommendation card per picked language
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'midnight', 'dark theme for this pass');
  await cardCheck('Bangla card in the dark theme', async () => {
    const bn = await expectCard(page, '#qsLangs', 'bn');
    assert.equal(await bn.getAttribute('data-status'), 'recommended');
    assert.match(await bn.locator('.rec-badge').innerText(), /Offline/i);
    assert.match(await bn.locator('.rec-pick').innerText(), /Indic Parler-TTS/i);
    assert.ok((await bn.locator('.rec-why').innerText()).trim().length > 0, 'the card explains the pick');
    assert.ok(await bn.locator('.rec-facts li').count() >= 1, 'the card lists its facts');
    assert.match(await bn.locator('details.rec-alts > summary').innerText(), /Other options/i);
    assert.match(await bn.locator('details.rec-refused > summary').innerText(), /Not used/i);
    assert.match(await bn.locator('button.rec-copy').getAttribute('aria-label') || '', /Copy the .* voice recommendation/i);
  });
  await cardCheck('English (British) card in the dark theme', async () => {
    const en = await expectCard(page, '#qsLangs', 'en-GB');
    assert.equal(await en.getAttribute('data-status'), 'recommended');
    assert.match(await en.locator('.rec-badge').innerText(), /Offline/i);
    assert.match(await en.locator('.rec-pick').innerText(), /bf_emma/);
  });
  await cardCheck('Copy button copies the Bangla recommendation', async () => {
    await card(page, '#qsLangs', 'bn').locator('button.rec-copy').click({ timeout: 4000 });
    let copied = '';
    for (let i = 0; i < 20 && !/Bangla/i.test(copied); i++) { await delay(100); copied = await page.evaluate(() => navigator.clipboard.readText()).catch(() => ''); }
    assert.match(copied, /Bangla/i, 'clipboard holds the recommendation');
    assert.match(copied, /Parler|Aditi/i, 'clipboard names the recommended voice');
  });
  await cardCheck('Bangla card says it is the chosen default and lists the smaller Piper voice first', async () => {
    const bn = card(page, '#qsLangs', 'bn');
    const text = await bn.evaluate(n => n.textContent);
    assert.match(text, /chosen default for Bangla/i);
    assert.match(text, /Piper[^.]*bn_BD[^.]*77 MB/i, 'the smaller Piper voice is named with its size');
    assert.match(text, /share-alike/i);
    assert.doesNotMatch(text, /copyable steps/i, 'no pointer to steps the card does not show');
    assert.match(await bn.locator('details.rec-alts li').first().evaluate(n => n.textContent), /bn_BD/);
    const en = await card(page, '#qsLangs', 'en-GB').evaluate(n => n.textContent);
    assert.match(en, /chosen default for English/i);
    assert.match(en, /en_GB-alba-medium[^.]*63 MB/i);
  });
  await cardCheck('every install command on a real card has its own Copy button that copies exactly that command', async () => {
    const rows = card(page, '#qsLangs', 'bn').locator('.rec-cmd');
    const n = await rows.count(); // 0 when the engine is already installed on this computer
    for (let i = 0; i < n; i++) {
      const row = rows.nth(i);
      const cmd = (await row.locator('.rec-cmd-text').innerText()).trim();
      await row.locator('button.rec-cmd-copy').click({ timeout: 4000 });
      let copied = '';
      for (let k = 0; k < 20 && copied !== cmd; k++) { await delay(100); copied = await page.evaluate(() => navigator.clipboard.readText()).catch(() => ''); }
      assert.equal(copied, cmd, 'clipboard holds the install command');
      assert.match(await row.locator('button.rec-cmd-copy').getAttribute('aria-label'), /Copy the install command/);
    }
    console.log('  (' + n + ' install command(s) on the real Bangla card)');
  });
  await cardCheck('a card with install commands renders one Copy button per command (synthetic data, always runs)', async () => {
    await page.evaluate(async () => {
      const { recommendationCard } = await import('/static/lang-picker.js');
      const pick = { engine: 'x', engine_name: 'Test engine', voice: 'v', size_label: '10 MB', offline: true, licence: 'Apache-2.0',
        install_commands: [{ label: 'Install with pip', command: 'python -m pip install "a==1" "b>=2"' }, { label: 'macOS', command: 'brew install thing' }] };
      const c = recommendationCard({ code: 'xx', name: 'Testish', recommendation: { status: 'recommended', pick, explanation: 'x <b>not html</b>', justification: ['f <img src=x onerror=alert(1)>'], alternatives: [], refused: [], unverified: [] } });
      c.id = 'synthCard'; document.body.append(c);
    });
    const c = page.locator('#synthCard');
    assert.equal(await c.locator('.rec-cmd').count(), 2);
    assert.equal(await c.locator('button.rec-cmd-copy').count(), 2);
    assert.equal(await c.locator('button.rec-copy').count(), 1, 'the whole-card Copy button is still there');
    assert.equal(await c.locator('b, img').count(), 0, 'catalogue text is shown as text, never as HTML');
    await c.locator('button.rec-cmd-copy').nth(1).click();
    let copied = '';
    for (let i = 0; i < 20 && copied !== 'brew install thing'; i++) { await delay(100); copied = await page.evaluate(() => navigator.clipboard.readText()).catch(() => ''); }
    assert.equal(copied, 'brew install thing');
    assert.equal(await c.locator('button.rec-cmd-copy').nth(1).getAttribute('data-copy-state'), 'copied');
    await page.evaluate(() => document.getElementById('synthCard').remove());
  });
  await page.locator('#qsIdea').click(); // close the language list if the copy click opened it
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
  await cardCheck('Sylheti card is a labelled Bangla fallback', async () => {
    const syl = await expectCard(page, '#qsLangs', 'syl');
    assert.equal(await syl.getAttribute('data-status'), 'fallback');
    assert.match(await syl.locator('.rec-badge').innerText(), /Fallback/i);
    assert.match(await syl.locator('.rec-why').innerText(),
      /Sylheti has no open voice yet, so your lines are spoken in standard Bangla\./);
  });
  await page.locator('#qsLangsInput').fill('');
  await page.locator('#qsLangsInput').fill('தமி');
  const ta = page.locator('#qsLangsList .lp-opt[data-code="ta"]'); await ta.waitFor();
  assert.match(await ta.innerText(), /No local voice/i, 'Tamil has no catalogued voice and says so');
  // keyboard: type, arrow, Enter toggles; Backspace on an empty box removes the last chip; Esc closes
  await page.locator('#qsLangsInput').fill('hind');
  await page.keyboard.press('Enter');
  assert.deepEqual(await chips(page), ['bn', 'en-GB', 'syl', 'hi']);
  await page.keyboard.press('Backspace'); // one press removes only Hindi (the last chip); Sylheti stays
  assert.deepEqual(await chips(page), ['bn', 'en-GB', 'syl']);
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#qsLangsList').isHidden(), true);
  await page.locator('#qsLangs .lp-chip[data-code="syl"] .lp-x').click();
  assert.deepEqual(await chips(page), ['bn', 'en-GB']);
  await shot(page, '04-picker-chips-and-coverage');

  // 4. quick start: every line is tagged with the language it is written in
  await page.locator('#qsGo').click();
  // With no AI set up the server asks each provider in turn before falling back to the person's own
  // sentences; that probing can take well over 20 s on a cold machine, so allow a minute.
  await page.locator('.ed-track.video .ed-clip').first().waitFor({ timeout: 60000 });
  const projPath = await page.evaluate(() => sessionStorage.getItem('mewlith_storyboard_project'));
  const got = await api(`/project?project=${encodeURIComponent(projPath)}`);
  const shots = got.shotlist.scenes.flatMap(s => s.shots);
  assert.ok(shots.length >= 2 && shots.every(s => s.vo?.text), 'every drafted shot has a line');
  assert.deepEqual(shots.map(s => s.vo.lang), shots.map(s => /[\u0980-\u09ff]/.test(s.vo.text) ? 'bn' : 'en-GB'),
    'each line is tagged by the language it is written in');
  assert.ok(shots.some(s => s.vo.lang === 'bn') && shots.some(s => s.vo.lang === 'en-GB'), 'both languages are used');
  assert.deepEqual([...got.shotlist.languages].sort(), ['bn', 'en']);
  assert.match(await page.locator('#sbMsg').innerText(), /No AI wrote this plan|Drafted/);
  await shot(page, '05-editor-lines-tagged');

  // 5. the editor: a wrongly tagged line is fixed by "Detect the language of every line"
  const wrong = shots.find(s => /[\u0980-\u09ff]/.test(s.vo.text));
  const fixed = JSON.parse(JSON.stringify(got.shotlist));
  fixed.scenes.flatMap(s => s.shots).find(s => s.shot_id === wrong.shot_id).vo.lang = 'en-GB';
  await api('/project', { project: projPath, shotlist: fixed, sha: got.sha }, 'PUT');
  // Reload into the editor: the address is still #/storyboard/new, which deliberately starts
  // fresh, so drop the /new first or the reload lands on the quick-start screen.
  await page.evaluate(() => { location.hash = '#/storyboard'; });
  await page.reload(); await page.locator('.ed-track.video .ed-clip').first().waitFor({ timeout: 20000 });
  await page.locator('.ed-tab', { hasText: 'Voices' }).first().click();
  // The editor initially says "Saved" for the old revision. Wait for this click's
  // autosave, otherwise a fast poll can read the deliberately wrong tag back.
  const savedDetectionResponse = page.waitForResponse(response =>
    response.request().method() === 'PUT' &&
    new URL(response.url()).pathname === '/api/director/storyboard/project', { timeout: 10000 });
  const [savedDetection] = await Promise.all([
    savedDetectionResponse,
    page.locator('#edDetectLangs').click(),
  ]);
  assert.ok(savedDetection.ok(), `language detection autosave returned ${savedDetection.status()}`);
  const after = await api(`/project?project=${encodeURIComponent(projPath)}`);
  assert.equal(after.shotlist.scenes.flatMap(s => s.shots).find(s => s.shot_id === wrong.shot_id).vo.lang, 'bn', 'the Bangla line is back to Bangla');
  await cardCheck('editor Voices tab shows a card per line language', async () => {
    assert.match(await page.locator('#edPanel').innerText(), /Why each line got its voice/i);
    await expectCard(page, '#edPanel', 'bn');
    const en = await expectCard(page, '#edPanel', 'en-GB');
    assert.match(await en.locator('.rec-pick').innerText(), /bf_emma/);
  });
  await shot(page, '06-detect-each-line');

  // 6. Settings > AI providers > Video & media: the default languages are saved and used next time
  await page.goto(`${base}/#/settings`);
  await page.locator('[data-set="providers"]').first().click();
  await page.locator('#mediaLangPick').waitFor({ timeout: 15000 });
  await page.locator('#mediaLangPickInput').click();
  await page.locator('#mediaLangPickInput').fill('bangla'); await page.keyboard.press('Enter');
  await page.locator('#mediaLangPickInput').fill('english'); await page.keyboard.press('Enter');
  await page.keyboard.press('Escape');
  await cardCheck('Settings picker shows the same cards', async () => {
    const bn = await expectCard(page, '#mediaLangPick', 'bn');
    assert.match(await bn.locator('.rec-pick').innerText(), /Indic Parler-TTS/i);
    await expectCard(page, '#mediaLangPick', 'en-GB');
  });
  await page.locator('#mediaLangs').scrollIntoViewIfNeeded();
  await shot(page, '07-settings-video-media-languages');
  await page.locator('#mediaSave').click();
  await page.waitForFunction(() => /Video & media saved/.test(document.body.innerText), null, { timeout: 8000 });
  const st = await (await fetch(`${base}/api/settings`, { headers: H })).json();
  assert.deepEqual(st.media_langs, ['bn', 'en-GB']);
  await page.goto(`${base}/#/storyboard/new`); await page.reload();
  await page.locator('#qsLangs').waitFor();
  assert.deepEqual(await chips(page), ['bn', 'en-GB'], 'the saved languages are the starting point');

  // 6b. light theme: the server settings are the theme source of truth (cloud = light, midnight = dark)
  const setTheme = async (theme) => {
    const r = await fetch(`${base}/api/settings`, { method: 'PUT', headers: H, body: JSON.stringify({ theme }) });
    assert.ok(r.ok, `PUT /api/settings theme=${theme}: ${r.status}`);
    await page.reload(); await page.locator('#qsLangs').waitFor();
    assert.equal(await page.locator('html').getAttribute('data-theme'), theme);
    assert.deepEqual(await chips(page), ['bn', 'en-GB']);
  };
  await setTheme('cloud');
  await cardCheck('cards render in the light theme', async () => {
    const bn = await expectCard(page, '#qsLangs', 'bn');
    assert.match(await bn.locator('.rec-badge').innerText(), /Offline/i);
    assert.match(await bn.locator('.rec-pick').innerText(), /Indic Parler-TTS/i);
    const en = await expectCard(page, '#qsLangs', 'en-GB');
    assert.match(await en.locator('.rec-pick').innerText(), /bf_emma/);
  });
  await shot(page, '08-light-theme-cards');
  await setTheme('midnight');

  // 7. phone width: the picker is usable and does not overflow
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, colorScheme: 'dark' });
  const pp = await phone.newPage(); pp.on('pageerror', e => errors.push(e.message));
  await pp.goto(`${base}/?launch=${token}#/storyboard/new`); await pp.locator('#qsLangs').waitFor();
  await pp.locator('#qsLangsInput').tap(); await pp.locator('#qsLangsInput').fill('arab');
  await pp.locator('#qsLangsList .lp-opt').first().tap();
  assert.ok((await chips(pp)).length >= 2);
  await pp.locator('#qsIdea').tap(); // close the language list so the cards are on show
  await cardCheck('cards render at phone width without sideways overflow', async () => {
    await expectCard(pp, '#qsLangs', 'bn');
    assert.ok(await pp.locator('#qsLangs .rec-card').count() >= 2, 'a card for every picked language');
    const boxes = await pp.$$eval('#qsLangs .rec-card', cs => cs.map(c => { const r = c.getBoundingClientRect(); return [r.left, r.right]; }));
    for (const [left, right] of boxes) assert.ok(left >= -1 && right <= 391, `card fits the phone width (${left}..${right})`);
  });
  await shot(pp, '09-phone-cards');
  assert.ok(await pp.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), 'no sideways scroll on a phone');
  assert.deepEqual(errors, [], 'no page errors');
  if (cardFailures.length) throw new Error(`steps 1-7 passed, but ${cardFailures.length} recommendation card assertion(s) failed:\n- ${cardFailures.join('\n- ')}`);
  console.log('languages UI ok');
})().then(async () => { await browser.close(); server.kill(); rmSync(data, { recursive: true, force: true }); })
  .catch(async e => { console.error(e, '\n', log.slice(-1500)); try { await browser?.close(); } catch {} server.kill(); process.exit(1); });

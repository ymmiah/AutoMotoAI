// Director editor layout QA: at five window sizes, in every main state (overview, clip, look, text, transitions,
// filters, media, settings, export, shortcuts), the editor must fit the window with no sideways page scroll, its
// main areas must not overlap, nothing important may sit outside the window, and no label may be cut off
// without an ellipsis (scrollWidth > clientWidth on a box that does not ellipsize or scroll).
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync, mkdirSync, writeFileSync, readFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');
const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-sblayout-'));
const ws = path.join(data, 'ws');
mkdirSync(ws, { recursive: true });
const token = randomBytes(32).toString('hex');
const port = 8884, base = `http://127.0.0.1:${port}`;
const py = process.env.PYTHON || 'python';
const env = { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000', MEWLITH_WORKSPACE: ws };
const server = spawn(py, ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe'] });
let log = '';
server.stdout.on('data', d => { log += d; }); server.stderr.on('data', d => { log += d; });
const delay = ms => new Promise(r => setTimeout(r, ms));
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');
const SIZES = [[1280, 800], [1440, 900], [1920, 1080], [768, 1024], [390, 844]];
let browser, H;
const api = async (p, body, method) => {
  const r = await fetch(`${base}/api/director/storyboard${p}`, { method: method || (body ? 'POST' : 'GET'), headers: H, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`${p} ${r.status} ${JSON.stringify(j)}`);
  return j;
};

// runs in the page: every problem found in the current state
function audit(narrow) {
  const W = window.innerWidth, Hh = window.innerHeight, bad = [];
  const vis = (el) => { if (!el) return false; const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && !el.closest('[hidden]'); };
  const name = (el) => el.id ? `#${el.id}` : `${el.tagName.toLowerCase()}.${[...el.classList].join('.')}${el.textContent ? ` "${el.textContent.trim().slice(0, 30)}"` : ''}`;
  const sw = document.documentElement.scrollWidth;
  if (sw > W + 1) bad.push(`sideways page scroll: scrollWidth ${sw} > ${W}`);
  if (document.scrollingElement.scrollHeight > Hh + 1) bad.push(`the page scrolls down: ${document.scrollingElement.scrollHeight} > ${Hh}`);
  // main areas: inside the window, never on top of each other
  const regions = narrow
    ? ['.ed-top', '.ed-stage', '.ed-tl', '.ed-mobilebar']
    : ['.ed-top', '.ed-left', '.ed-stage', '.ed-right', '.ed-tl'];
  const rs = regions.map(s => [s, document.querySelector(`#sbRoot ${s}`)]).filter(([, el]) => vis(el)).map(([s, el]) => [s, el.getBoundingClientRect()]);
  if (rs.length !== regions.length) bad.push(`missing area: ${regions.filter(s => !rs.find(([x]) => x === s)).join(', ')}`);
  for (const [s, r] of rs) if (r.left < -1 || r.top < -1 || r.right > W + 1 || r.bottom > Hh + 1) bad.push(`${s} outside the window (${Math.round(r.left)},${Math.round(r.top)},${Math.round(r.right)},${Math.round(r.bottom)})`);
  for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++) {
    const [a, A] = rs[i], [b, B] = rs[j];
    const ox = Math.min(A.right, B.right) - Math.max(A.left, B.left), oy = Math.min(A.bottom, B.bottom) - Math.max(A.top, B.top);
    if (ox > 1 && oy > 1) bad.push(`${a} overlaps ${b} (${Math.round(ox)}x${Math.round(oy)})`);
  }
  // an open sheet or pane fits the window
  for (const el of document.querySelectorAll('#sbRoot .ed-left.open, #sbRoot .ed-insp.open, #edDrawer:not([hidden]), #edExportP:not([hidden]), #edHelp:not([hidden]) .ed-helpbox')) {
    if (!vis(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.left < -1 || r.top < -1 || r.right > W + 1 || r.bottom > Hh + 1) bad.push(`${name(el)} outside the window`);
  }
  // the preview keeps its shape and fits its area
  const scr = document.querySelector('#edScreen'), st = document.querySelector('.ed-stage');
  if (vis(scr) && vis(st)) {
    const a = scr.getBoundingClientRect(), b = st.getBoundingClientRect();
    if (a.right > b.right + 1 || a.bottom > b.bottom + 1 || a.left < b.left - 1 || a.top < b.top - 1) bad.push('the preview spills out of its area');
    if (a.width < 120 || a.height < 68) bad.push(`the preview is tiny (${Math.round(a.width)}x${Math.round(a.height)})`);
  }
  // key controls: on screen and not cut by the window
  for (const s of ['#edExport', '#edPlay', '#edTc', '#edUndo', '#edHome']) {
    const el = document.querySelector(s); if (!vis(el)) { if (!(narrow && s === '#edUndo')) bad.push(`${s} is not visible`); continue; }
    const r = el.getBoundingClientRect();
    if (r.left < 0 || r.right > W || r.top < 0 || r.bottom > Hh) bad.push(`${s} is outside the window`);
  }
  // labels: cut off only with an ellipsis (or inside something that scrolls on purpose)
  const scrolls = (el) => { for (let p = el; p && p !== document.body; p = p.parentElement) { const cs = getComputedStyle(p); if (/(auto|scroll)/.test(cs.overflowX) && p !== el) return p; } return null; };
  for (const el of document.querySelectorAll('#sbRoot *')) {
    if (/^(INPUT|TEXTAREA|SELECT|OPTION|svg|path|rect|circle|line|polyline|g|IMG|VIDEO|AUDIO|CANVAS|CODE|PRE)$/i.test(el.tagName)) continue;
    if (![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    if (!vis(el)) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'inline' || cs.display === 'contents') continue;
    if (el.closest('.ed-track')) continue; // timeline blocks clip by design and carry a tooltip
    if (el.scrollWidth > el.clientWidth + 1 && cs.textOverflow !== 'ellipsis' && !/(auto|scroll)/.test(cs.overflowX)) bad.push(`text cut off: ${name(el)} (${el.scrollWidth} > ${el.clientWidth})`);
    if (cs.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1 && !el.title && !el.closest('[title]') && !el.getAttribute('aria-label')) bad.push(`ellipsis without a tooltip: ${name(el)}`);
    // the label itself must stay inside the window (or a scroller)
    const r = el.getBoundingClientRect();
    if ((r.right > W + 1 || r.left < -1) && !scrolls(el)) bad.push(`text outside the window: ${name(el)}`);
  }
  return [...new Set(bad)];
}

(async () => {
  for (let i = 0; i < 150; i++) {
    if (server.exitCode !== null) throw new Error(`server exited: ${log}`);
    if (await fetch(`${base}/api/health`).then(r => r.ok).catch(() => false)) break;
    if (i === 149) throw new Error(`server never started: ${log}`);
    await delay(100);
  }
  H = { 'X-Mewlith-Token': JSON.parse(readFileSync(path.join(data, 'session.json'), 'utf8')).token, 'Content-Type': 'application/json' };
  // a realistic project: long title, long lines, five shots, a text overlay, effects
  const made = await api('/projects', { name: 'Layout_Check_With_A_Rather_Long_Project_Name', aspect: '16:9', lang: 'en-GB' });
  const proj = made.project;
  mkdirSync(path.join(proj, 'gen', 'images'), { recursive: true });
  const sl = made.shotlist;
  const tmpl = sl.scenes[0].shots[0];
  sl.scenes[0].shots = ['01', '02', '03', '04', '05'].map((n, i) => ({ ...JSON.parse(JSON.stringify(tmpl)), shot_id: `S01-${n}`, duration_s: 2 + i,
    vo: { ...tmpl.vo, text: `Line ${n}: the morning light spills over the harbour while the gulls circle and the boats come home slowly.` },
    transition_out: { type: i === 4 ? 'cut' : 'dissolve', duration_s: i === 4 ? 0 : 0.5 } }));
  for (const s of sl.scenes[0].shots) writeFileSync(path.join(proj, 'gen', 'images', `${s.shot_id}.png`), PNG);
  const put = await api('/project', { project: proj, shotlist: sl, sha: made.sha }, 'PUT');
  await api('/project', { project: proj, shotlist: sl, sha: put.sha, fx: { 'S01-02': { speed: 1.5, look: 'warm' } },
    overlays: [{ id: 't1', text: 'Harbour mornings', start: 0.5, dur: 3, pos: 'tc', size: 7, color: '#ffffff', style: 'title' }] }, 'PUT');

  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), args: ['--no-sandbox'] });
  const failures = [];
  for (const [w, hgt] of SIZES) {
    const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, colorScheme: 'dark', reducedMotion: 'reduce' });
    const page = await ctx.newPage();
    const errors = []; page.on('pageerror', e => errors.push(e.message));
    await page.goto(`${base}/?launch=${token}`);
    await page.evaluate((p) => sessionStorage.setItem('mewlith_storyboard_project', p), proj);
    await page.goto(`${base}/#/storyboard`);
    await page.locator('.ed-track.video .ed-clip[data-shot="S01-05"]').waitFor({ timeout: 20000 });
    await page.waitForTimeout(300);
    const narrow = await page.locator('#sbRoot.ed-narrow').count() === 1;
    const check = async (state) => {
      await page.waitForTimeout(200);
      const bad = await page.evaluate(audit, narrow);
      for (const b of bad) failures.push(`${w}x${hgt} ${state}: ${b}`);
    };
    const closeSheets = async () => { if (narrow) { await page.keyboard.press('Escape'); await page.waitForTimeout(150); } };
    await check('overview');
    // clip selected: Clip, Look, Voice, Picture tabs
    await page.locator('.ed-clip[data-shot="S01-02"]').click();
    for (const t of ['clip', 'look', 'voice', 'picture']) { await page.locator(`#edIT-${t}`).click(); await check(`clip ${t} tab`); }
    await closeSheets();
    // text selected
    await page.locator('.ed-track.text .ed-blk.text').first().click();
    await check('text inspector');
    await closeSheets();
    // left panels
    for (const t of ['media', 'titles', 'trans', 'looks', 'make', 'voices', 'text']) {
      const tab = narrow ? page.locator(`.ed-mobilebar .ed-mtab[data-tab="${t}"]`) : page.locator(`#edTab-${t}`);
      if (!await tab.count()) continue;
      await tab.click(); await check(`${t} panel`); await closeSheets();
    }
    // settings, export, shortcuts help
    if (narrow) await page.locator('.ed-mobilebar .ed-mtab', { hasText: 'Settings' }).click(); else await page.locator('#edGear').click();
    await check('settings');
    await page.locator('#edMore summary').click(); await check('settings, more options');
    await page.keyboard.press('Escape'); await page.waitForTimeout(150);
    await page.locator('#edExport').click(); await check('export');
    await page.keyboard.press('Escape'); await page.waitForTimeout(150);
    await page.locator('#edTc').click(); await page.keyboard.press('?'); await check('shortcuts help');
    await page.keyboard.press('Escape');
    // portrait and square videos still fit the preview
    for (const a of ['9:16', '1:1']) {
      await page.locator(`#edAspect [data-v="${a}"]`).evaluate(b => b.click()); await check(`aspect ${a}`);
    }
    await page.locator('#edAspect [data-v="16:9"]').evaluate(b => b.click());
    for (const e of errors) failures.push(`${w}x${hgt}: page error ${e}`);
    await ctx.close();
  }
  if (failures.length) { console.error(failures.join('\n')); throw new Error(`${failures.length} layout problem(s)`); }
  console.log(`storyboard layout test passed (${SIZES.length} sizes)`);
})().catch(e => { console.error(e); console.error(log.slice(-2000)); process.exitCode = 1; }).finally(async () => {
  await browser?.close().catch(() => {});
  server.kill();
  await delay(300);
  rmSync(data, { recursive: true, force: true });
});

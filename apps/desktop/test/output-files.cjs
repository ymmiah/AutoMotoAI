// Output file cards in the chat (artifact_guard + /api/files/action). Real local server, no provider keys.
// Every file the agent made shows as a card: icon, name, type, size, a "Checked" mark (Mewlith opened it),
// Preview / Open / Save as (desktop app) or Download (browser) / Show in folder. Open never runs scripts.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn, spawnSync } = require('node:child_process');
const { mkdtempSync, rmSync, existsSync, readdirSync, mkdirSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');
const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-files-'));
const home = path.join(data, 'home'); mkdirSync(path.join(home, 'Downloads'), { recursive: true });
const token = randomBytes(32).toString('hex');
const port = 8879, base = 'http://127.0.0.1:' + port;
const py = process.env.PYTHON || 'python';
const shots = process.env.UI_SHOTS || '';
// HOME/USERPROFILE point at a temp folder so a "Save as" fallback copy never lands in the runner's real Downloads;
// DISPLAY is cleared so nothing can open a window on the machine running the test.
const env = { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local',
  MEWLITH_RATE_LIMIT: '10000', HOME: home, USERPROFILE: home, DISPLAY: '', WAYLAND_DISPLAY: '' };
const seed = spawnSync(py, ['-'], { cwd: root, env, encoding: 'utf8', input: [
  'import json',
  'from pathlib import Path',
  'from mewlith import sandbox, layout, office_build',
  'from mewlith import artifact_guard as g',
  'from mewlith.conversations import Conversations',
  'layout.ensure()',
  'root = sandbox.default_root()',
  'd = root / "artifacts" / "2026-12-11-recreat-powerpoint"',
  'd.mkdir(parents=True, exist_ok=True)',
  'office_build.create_pptx({"slides": [{"layout": "title", "title": "Recreated"}]}, d / "Recreat in PowerPoint.pptx")',
  '(d / "Recreat in PowerPoint.pdf").write_bytes(b"%PDF-1.4\\n1 0 obj<<>>endobj\\ntrailer<<>>\\n%%EOF\\n")',
  'from PIL import Image',
  'Image.new("RGB", (64, 40), (139, 92, 246)).save(d / "cover.png")',
  '(d / "run-me.bat").write_text("@echo off\\necho hi\\n")',
  '(d / "broken.docx").write_text("not really a document")',
  'def card(p):',
  '    c = g.verify_file(p); rel = sandbox.rel(p)',
  '    return {"path": rel, "name": p.name, "bytes": p.stat().st_size, "type": c.kind, "ext": p.suffix[1:], "verified": c.ok, "problem": c.problem}',
  'names = ["Recreat in PowerPoint.pptx", "Recreat in PowerPoint.pdf", "cover.png", "run-me.bat", "broken.docx"]',
  'files = [card(d / n) for n in names]',
  'c = Conversations(); conv = c.create("Files test")',
  'c.add_message(conv["id"], "user", "Recreate in PowerPoint")',
  'ok_events = [{"type": "verification", "step": 4, "ok": True, "problems": [], "missing": [], "tools": [], "files": [{"path": f["path"], "verified": f["verified"], "problem": f["problem"]} for f in files[:3]], "errors": []},',
  '             {"type": "artifacts", "step": 4, "files": files}]',
  'c.add_message(conv["id"], "assistant", "Done. The deck, a PDF copy and the cover image are below.", {"events": ok_events, "mode": "agent", "steps": 4, "provider": "local", "model": "Meta-Llama-3.1-8B-Instruct"})',
  'c.add_message(conv["id"], "user", "Recreat in PowerPoint")',
  'L = g.Ledger(); L.failure("office_check", 1, "no such file: artifacts/2026-12-11-recreat-powerpoint/Old.pptx", "artifacts/2026-12-11-recreat-powerpoint/Old.pptx")',
  'lie = "Result: PowerPoint deck created with office_create_pptx. File: Old.pptx"',
  'v = g.check_answer(lie, L, tool_names={"office_create_pptx", "office_check"})',
  'bad_events = [{"type": "verify_retry", "step": 2, "problems": v.problems}, {"type": "verification", "step": 3, **v.as_dict(), "files": [], "errors": [{"tool": "office_check", "step": 1, "error": L.failed[0]["error"]}]}]',
  'c.add_message(conv["id"], "assistant", g.annotate(lie, v, L), {"events": bad_events, "mode": "agent", "steps": 3, "provider": "local", "model": "Meta-Llama-3.1-8B-Instruct"})',
  'print(conv["id"])',
].join('\n') });
assert.equal(seed.status, 0, seed.stderr);
const convId = seed.stdout.trim().split('\n').pop();
const server = spawn(py, ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe'] });
let log = '';
server.stdout.on('data', d => { log += d; }); server.stderr.on('data', d => { log += d; });
const delay = ms => new Promise(r => setTimeout(r, ms));
let browser;
async function openConv(ctx) {
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.goto(base + '/?launch=' + token);
  await page.locator('.hero h2').waitFor();
  await page.evaluate(id => { location.hash = '#/c/' + id; }, convId);
  await page.locator('.out-card').first().waitFor();
  await delay(300);
  return { page, errors };
}
(async () => {
  for (let i = 0; i < 150; i++) {
    if (server.exitCode !== null) throw new Error('server exited: ' + log);
    if (await fetch(base + '/api/health').then(r => r.ok).catch(() => false)) break;
    if (i === 149) throw new Error('server never started: ' + log);
    await delay(100);
  }
  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), args: ['--no-sandbox'] });

  // 1) Browser: cards under the answer with type, size and the check result; Download is a real download.
  const bctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark', reducedMotion: 'reduce', acceptDownloads: true, permissions: ['clipboard-read', 'clipboard-write'] });
  const { page, errors } = await openConv(bctx);
  const cards = page.locator('.out-card');
  assert.equal(await cards.count(), 5, 'one card per file made');
  const first = cards.nth(0);
  assert.equal(await first.locator('.out-name').textContent(), 'Recreat in PowerPoint.pptx');
  assert.match(await first.locator('.out-sub').textContent(), /PowerPoint.*KB.*Checked/);
  assert.doesNotMatch(await cards.nth(3).locator('.out-sub').textContent(), /Checked/, 'no check mark for a type Mewlith cannot validate');
  assert.equal(await page.locator('.out-files').evaluate(el => el.previousElementSibling?.classList.contains('answer')), true, 'cards sit right under the answer');
  assert.match(await cards.nth(1).locator('.out-sub').textContent(), /PDF/);
  assert.match(await cards.nth(2).locator('.out-sub').textContent(), /Image/);
  const broken = cards.nth(4);
  assert.equal(await broken.evaluate(el => el.classList.contains('bad')), true, 'a file that does not open is marked');
  assert.match(await broken.locator('.out-bad').textContent(), /not a valid zip/);
  // Browser (not the desktop app): Download shown, Save as hidden. No desktop session here, so Open / Show in folder are hidden.
  assert.equal(await first.locator('[data-out="download"]').isVisible(), true);
  assert.equal(await first.locator('[data-out="save"]').isVisible(), false);
  assert.equal(await first.locator('[data-out="open"]').isVisible(), false);
  const [dl] = await Promise.all([page.waitForEvent('download'), first.locator('[data-out="download"]').click()]);
  assert.equal(dl.suggestedFilename(), 'Recreat in PowerPoint.pptx');
  // copy the path
  await first.locator('.out-copy').click(); await delay(150);
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), 'artifacts/2026-12-11-recreat-powerpoint/Recreat in PowerPoint.pptx');
  // quick preview (image) opens in the side panel
  await cards.nth(2).locator('[data-out="preview"]').click();
  await page.locator('#pvBody img.pv-img').waitFor();
  assert.equal(await cards.nth(3).locator('[data-out="preview"]').count(), 0, 'no preview for a script');
  // The verification banner on the false answer
  const warn = page.locator('.verify-note.warn').last();
  assert.match(await warn.textContent(), /Not verified/);
  assert.match(await page.locator('.msg.bot .answer').last().textContent(), /Not verified[\s\S]*Old\.pptx[\s\S]*unverified/);
  assert.match(await page.locator('.verify-note.ok').first().textContent(), /Checked: 3 of 3 files open correctly/);
  assert.equal(errors.length, 0, errors.join('\n'));
  if (shots) {
    await page.locator('#pvClose, [data-pv-close]').first().click().catch(() => {});
    await first.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(shots, 'output-files-browser-1440.png') });
    await page.locator('.verify-note.warn').last().scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(shots, 'output-files-unverified-1440.png') });
  }
  await bctx.close();

  // 2) Desktop app (the shell sets mewlith_shell=desktop): Save as replaces Download; Open / Show in folder are
  //    offered when the computer can open files. Here we pretend it can, but every action still goes to the real API.
  const dctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark', reducedMotion: 'reduce' });
  await dctx.addCookies([{ name: 'mewlith_shell', value: 'desktop', url: base }]);
  const d = await openConv(dctx);
  const caps = await dctx.request.get(base + '/api/files/actions');  // the session cookie from the page
  assert.equal(caps.status(), 200);
  assert.equal((await caps.json()).desktop, true);
  const same = { Origin: base };  // cookie-authenticated POSTs must come from Mewlith's own page
  await d.page.route('**/api/files/actions', async route => {
    const r = await route.fetch(); const j = await r.json();
    await route.fulfill({ json: { ...j, open: true, reveal: true } });
  });
  await d.page.reload(); await d.page.locator('.out-card').first().waitFor(); await delay(300);
  const dc = d.page.locator('.out-card');
  assert.equal(await dc.nth(0).locator('[data-out="save"]').isVisible(), true, 'desktop: Save as');
  assert.equal(await dc.nth(0).locator('[data-out="download"]').isVisible(), false);
  assert.equal(await dc.nth(0).locator('[data-out="open"]').isVisible(), true);
  assert.equal(await dc.nth(0).locator('[data-out="reveal"]').isVisible(), true);
  if (shots) {
    await dc.nth(0).scrollIntoViewIfNeeded();
    await d.page.screenshot({ path: path.join(shots, 'output-files-desktop-app-1440.png') });
  }
  // Save as: no dialog on this test machine, so the server copies into (temp) Downloads and says so.
  await dc.nth(0).locator('[data-out="save"]').click();
  await d.page.locator('.toast').filter({ hasText: 'a copy went to' }).first().waitFor();
  assert.ok(readdirSync(path.join(home, 'Downloads')).includes('Recreat in PowerPoint.pptx'));
  // Open on a script: refused with a safety warning - the client stops it and the server would too.
  await dc.nth(3).locator('[data-out="open"]').click();
  await d.page.locator('.toast').filter({ hasText: 'for your safety' }).first().waitFor();
  const direct = await dctx.request.post(base + '/api/files/action', { headers: same, data: { path: 'artifacts/2026-12-11-recreat-powerpoint/run-me.bat', action: 'open' } });
  assert.equal(direct.status(), 409, 'the server refuses to open a script');
  // Traversal and no token are refused by the API.
  const trav = await dctx.request.post(base + '/api/files/action', { headers: same, data: { path: '../home/x', action: 'reveal' } });
  assert.ok([400, 404].includes(trav.status()));
  const anon = await (await browser.newContext()).request.post(base + '/api/files/action', { data: { path: 'artifacts/2026-12-11-recreat-powerpoint/cover.png', action: 'open' } });
  assert.equal(anon.status(), 403);
  assert.equal(d.errors.length, 0, d.errors.join('\n'));
  console.log('output files: ok');
})().catch(e => { console.error(e); console.error(log.slice(-3000)); process.exitCode = 1; }).finally(async () => {
  if (browser) await browser.close();
  server.kill();
  await delay(300);
  try { rmSync(data, { recursive: true, force: true }); } catch {}
});

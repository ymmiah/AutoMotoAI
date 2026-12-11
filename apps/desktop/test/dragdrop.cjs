// Make a video: drag and drop like a pro editor, with pointer events (WebView2, WKWebView, browsers, touch, pen).
// Your media -> Video track (insert at the snapped point, splitting a clip at the playhead), Shift = overwrite,
// sound -> Music track, wrong track refused with a hint, several items at once, undo/redo, keyboard (Enter / Add),
// titles -> Text track, a transition onto a cut, files from the computer onto a track, and a touch drag.
// SHOT_DIR=... saves screenshots; BEFORE=1 only tries the first drag and screenshots it (for the old build).
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync, mkdirSync, writeFileSync, readFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');
const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'mewlith-dnd-'));
const ws = path.join(data, 'ws'); mkdirSync(ws, { recursive: true });
const token = randomBytes(32).toString('hex');
const port = 8886, base = 'http://127.0.0.1:' + port;
const env = { ...process.env, MEWLITH_DATA_DIR: data, MEWLITH_LAUNCH_TOKEN: token, MEWLITH_SANDBOX: 'local', MEWLITH_RATE_LIMIT: '10000', MEWLITH_WORKSPACE: ws };
const server = spawn(process.env.PYTHON || 'python', ['-m', 'mewlith', 'serve', '--no-browser', '--port', String(port)], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe'] });
let log = ''; server.stdout.on('data', d => { log += d; }); server.stderr.on('data', d => { log += d; });
const delay = ms => new Promise(r => setTimeout(r, ms));
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');
function wav(seconds = 1, rate = 8000) {
  const n = seconds * rate, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(rate, 24); b.writeUInt32LE(rate * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(3000 * Math.sin(i / 8)), 44 + i * 2);
  return b;
}
const SHOT = process.env.SHOT_DIR || '';
let browser, H, proj;
const api = async (p, body, method) => {
  const r = await fetch(base + '/api/director/storyboard' + p, { method: method || (body ? 'POST' : 'GET'), headers: H, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(p + ' ' + r.status + ' ' + JSON.stringify(j)); return j;
};
const P = () => api('/project?project=' + encodeURIComponent(proj));
const shots = v => v.shotlist.scenes.flatMap(s => s.shots);
const order = page => page.$$eval('.ed-track.video .ed-clip', cs => cs.map(c => c.dataset.shot));
const saved = page => page.waitForFunction(() => /Saved/.test(document.querySelector('#edSave')?.textContent || ''), null, { timeout: 8000 });
const center = async (page, sel) => { const l = page.locator(sel).first(); if (!/ed-track/.test(sel)) await l.scrollIntoViewIfNeeded(); const b = await l.boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2, b }; };
/** A real mouse drag in small steps (pointer events), optionally holding a key. Returns the ghost hint seen just before letting go. */
async function drag(page, from, to, { key, shot } = {}) {
  const a = await center(page, from);
  await page.mouse.move(a.x, a.y); await page.mouse.down();
  if (key) await page.keyboard.down(key);
  const steps = 12;
  for (let i = 1; i <= steps; i++) await page.mouse.move(a.x + (to.x - a.x) * i / steps, a.y + (to.y - a.y) * i / steps);
  await page.mouse.move(to.x, to.y);
  const seen = await page.evaluate(() => ({ ghost: !!document.querySelector('.ed-ghost'), bad: !!document.querySelector('.ed-ghost.bad'), hint: document.querySelector('.ed-ghost .ed-ghint')?.textContent || '', mark: document.querySelector('#edDropMark .ed-dropmlab')?.textContent || '' }));
  if (shot && SHOT) await page.screenshot({ path: path.join(SHOT, shot + '.png') });
  if (key) await page.keyboard.up(key);
  await page.mouse.up();
  return seen;
}
const trackY = async (page, k) => (await center(page, '.ed-track.' + k)).y;
const edgeX = async (page, id, side = 'left') => { const b = await page.locator('.ed-clip[data-shot="' + id + '"]').boundingBox(); return side === 'left' ? b.x + 1 : b.x + b.width + 1; };

(async () => {
  for (let i = 0; i < 150; i++) {
    if (server.exitCode !== null) throw new Error('server exited: ' + log);
    if (await fetch(base + '/api/health').then(r => r.ok).catch(() => false)) break;
    if (i === 149) throw new Error('server never started: ' + log);
    await delay(100);
  }
  H = { 'X-Mewlith-Token': JSON.parse(readFileSync(path.join(data, 'session.json'), 'utf8')).token, 'Content-Type': 'application/json' };
  const made = await api('/projects', { name: 'Drag_Test', aspect: '16:9', lang: 'en-GB' });
  proj = made.project;
  mkdirSync(path.join(proj, 'gen', 'images'), { recursive: true });
  for (const s of shots(made)) writeFileSync(path.join(proj, 'gen', 'images', s.shot_id + '.png'), PNG);
  const vp = { width: Number(process.env.VW || 1440), height: Number(process.env.VH || 900) };
  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), args: ['--no-sandbox'] });
  const ctx = await browser.newContext({ viewport: vp, colorScheme: 'dark', reducedMotion: 'reduce' });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.goto(base + '/?launch=' + token + '#/storyboard/new');
  await page.locator('.ed-video[data-path="' + proj.replace(/\\/g, '\\\\') + '"]').click();
  await page.locator('.ed-track.video .ed-clip').first().waitFor();
  await page.locator('#edTab-media').click();
  await page.locator('#edPick').setInputFiles([
    { name: 'beach one.png', mimeType: 'image/png', buffer: PNG },
    { name: 'beach two.png', mimeType: 'image/png', buffer: PNG },
    { name: 'waves.wav', mimeType: 'audio/wav', buffer: wav(2) }]);
  if (!process.env.BEFORE) await page.locator('.ed-mitem.imp[data-kind="audio"]').waitFor({ timeout: 15000 }); // the old build hid sound from Your media
  await page.locator('.ed-mitem.imp[data-file="media/beach_two.png"]').waitFor();
  const start = await order(page);
  assert.equal(start.length, 3);
  const ONE = '.ed-mitem.imp[data-file="media/beach_one.png"] .ed-mthumb';

  // 1. Your media -> Video track, between the first and second clip: ghost, marker, inserted there
  const seen1 = await drag(page, ONE, { x: await edgeX(page, start[1]), y: await trackY(page, 'video') }, { shot: 'drag-insert' });
  if (process.env.BEFORE) { console.log('before: ghost=' + seen1.ghost + ' mark="' + seen1.mark + '" clips=' + (await order(page)).length); return; }
  assert.ok(seen1.ghost && !seen1.bad, 'a ghost follows the pointer');
  assert.match(seen1.mark, /^Insert at/, 'the drop marker says where it lands');
  await saved(page);
  let o = await order(page);
  assert.equal(o.length, 4); assert.equal(o[0], start[0]); assert.equal(o[2], start[1], 'inserted between clip 1 and 2');
  let v = await P();
  assert.equal(shots(v).find(s => s.shot_id === o[1]).footage.file, 'media/beach_one.png');

  // 2. undo and redo the drop
  await page.keyboard.press('Control+z'); await saved(page);
  assert.equal((await order(page)).length, 3, 'undo removes the dropped clip');
  await page.keyboard.press('Control+y'); await saved(page);
  assert.equal((await order(page)).length, 4, 'redo puts it back');

  // 3. Shift held: overwrite the clip under the pointer (no new clip)
  o = await order(page);
  const last = o[1];
  const lb = await page.locator('.ed-clip[data-shot="' + last + '"]').boundingBox();
  const seen3 = await drag(page, '.ed-mitem.imp[data-file="media/beach_two.png"] .ed-mthumb', { x: lb.x + 24, y: lb.y + lb.height / 2 }, { key: 'Shift', shot: 'drag-overwrite' });
  assert.match(seen3.mark, /^Overwrite/, JSON.stringify({ seen3, lb, vp }));
  await saved(page);
  assert.equal((await order(page)).length, 4, 'overwrite keeps the clip count');
  v = await P(); assert.equal(shots(v).find(s => s.shot_id === last).footage.file, 'media/beach_two.png', 'overwrite replaces that clip');

  // 4. the wrong track: a picture on the Music track is refused with a hint; nothing changes
  const seen4 = await drag(page, ONE, { x: (await center(page, '.ed-track.music')).b.x + 80, y: await trackY(page, 'music') }, { shot: 'drag-refused' });
  assert.ok(seen4.bad); assert.match(seen4.hint, /Pictures and videos go on the Video track/);
  await page.locator('#sbMsg', { hasText: 'Video track' }).waitFor();
  assert.equal((await order(page)).length, 4);

  // 5. sound: refused on the Video track, accepted on the Music track
  const seen5 = await drag(page, '.ed-mitem.imp[data-kind="audio"] .ed-mthumb', { x: await edgeX(page, start[1]), y: await trackY(page, 'video') });
  assert.match(seen5.hint, /Sound goes on the Music track/);
  await drag(page, '.ed-mitem.imp[data-kind="audio"] .ed-mthumb', { x: (await center(page, '.ed-track.music')).b.x + 60, y: await trackY(page, 'music') }, { shot: 'drag-music' });
  await saved(page);
  assert.match((await P()).settings.music, /waves\.wav$/, 'sound dropped on the Music track becomes the music');

  // 6. several at once: Ctrl selects both pictures, one drag adds both (one undo step)
  await page.locator('.ed-mitem.imp[data-file="media/beach_one.png"]').click();
  await page.locator('.ed-mitem.imp[data-file="media/beach_two.png"]').click({ modifiers: ['Control'] });
  assert.equal(await page.locator('.ed-mitem.imp[aria-selected="true"]').count(), 2);
  assert.match(await page.locator('#edAddSel').innerText(), /Add 2/);
  const binOrder = (await page.$$eval('.ed-mitem.imp[aria-selected="true"]', xs => xs.map(x => x.dataset.file)));
  o = await order(page);
  const seen6 = await drag(page, ONE, { x: await edgeX(page, o[0]), y: await trackY(page, 'video') }, { shot: 'drag-multi' });
  assert.ok(/Insert at 00:00\.0/.test(seen6.mark), 'snaps to the start: ' + seen6.mark);
  await saved(page);
  let o6 = await order(page); assert.equal(o6.length, 6, 'both pictures added');
  v = await P(); assert.deepEqual(shots(v).slice(0, 2).map(s => s.footage?.file), binOrder, 'in Your media order, at the start');
  await page.keyboard.press('Control+z'); await saved(page);
  assert.equal((await order(page)).length, 4, 'one undo removes the whole multi drop');

  // 7. keyboard: select an item, press Enter: added after the selected clip
  await page.locator('.ed-clip[data-shot="' + start[0] + '"]').click();
  await page.locator('.ed-mitem.imp[data-file="media/beach_one.png"]').focus();
  await page.keyboard.press('Enter'); await saved(page);
  o = await order(page); assert.equal(o.length, 5); assert.equal(o[0], start[0]);
  v = await P(); assert.equal(shots(v)[1].footage.file, 'media/beach_one.png', 'Enter adds after the selected clip');

  // 8. playhead inside a clip: dropping there splits the clip and inserts at the playhead
  const mid = await page.locator('.ed-clip[data-shot="' + start[0] + '"]').boundingBox();
  const rb = await page.locator('#edRuler').boundingBox();
  await page.mouse.click(mid.x + mid.width / 2, rb.y + rb.height / 2); // ruler drag/click moves the playhead
  const seen8 = await drag(page, ONE, { x: mid.x + mid.width / 2 + 3, y: mid.y + mid.height / 2 }, { shot: 'drag-split' });
  assert.match(seen8.mark, /splits/, 'snaps to the playhead and splits: ' + seen8.mark);
  await saved(page); assert.equal((await order(page)).length, 7, 'split + insert');

  // 9. a title style onto the Text track at the drop point
  await page.locator('#edTab-titles').click();
  const n0 = (await P()).overlays.length;
  const tb = await center(page, '.ed-track.text');
  await drag(page, '.ed-preset', { x: tb.b.x + 200, y: tb.y }, { shot: 'drag-title' });
  await saved(page); assert.equal((await P()).overlays.length, n0 + 1, 'title dropped on the Text track');

  // 10. a transition onto the cut between two clips
  await page.locator('#edTab-trans').click();
  o = await order(page);
  const seen10 = await drag(page, '.ed-txb.tx-dissolve', { x: await edgeX(page, o[2]), y: await trackY(page, 'video') }, { shot: 'drag-transition' });
  assert.match(seen10.mark, /Dissolve between/);
  await saved(page);
  v = await P(); assert.equal(shots(v).find(s => s.shot_id === o[1]).transition_out.type, 'dissolve');

  // 11. a file from the computer dropped straight onto the Video track (HTML5 file drop): imported and placed there
  o = await order(page);
  const x11 = await edgeX(page, o[1]), y11 = await trackY(page, 'video');
  await page.evaluate(async ({ b64, x, y }) => {
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    const dt = new DataTransfer(); dt.items.add(new File([bytes], '../../evil name.png', { type: 'image/png' }));
    const el = document.elementFromPoint(x, y);
    for (const type of ['dragenter', 'dragover', 'drop']) el.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, dataTransfer: dt }));
  }, { b64: PNG.toString('base64'), x: x11, y: y11 });
  await page.waitForFunction(n => document.querySelectorAll('.ed-track.video .ed-clip').length === n, o.length + 1, { timeout: 15000 });
  await saved(page);
  v = await P(); const placed = shots(v)[1];
  assert.equal(placed.footage.file, 'media/evil_name.png', 'name sanitised, kept inside the project, placed at the drop point');

  // 12. touch: a short hold, then drag (synthetic touch pointer events)
  await page.locator('#edTab-media').click();
  o = await order(page);
  const tgt = { x: await edgeX(page, o[0]), y: await trackY(page, 'video') };
  const src = await center(page, ONE);
  await page.evaluate(async ({ s, t }) => {
    const el = document.elementFromPoint(s.x, s.y); const opt = (x, y) => ({ bubbles: true, cancelable: true, pointerId: 7, pointerType: 'touch', isPrimary: true, button: 0, buttons: 1, clientX: x, clientY: y });
    el.dispatchEvent(new PointerEvent('pointerdown', opt(s.x, s.y)));
    await new Promise(r => setTimeout(r, 350));
    for (let i = 1; i <= 10; i++) window.dispatchEvent(new PointerEvent('pointermove', opt(s.x + (t.x - s.x) * i / 10, s.y + (t.y - s.y) * i / 10)));
    const g = { ghost: !!document.querySelector('.ed-ghost'), mark: document.querySelector('#edDropMark')?.textContent || '', el: el.className, at: document.elementFromPoint(t.x, t.y)?.className };
    window.dispatchEvent(new PointerEvent('pointerup', opt(t.x, t.y)));
    return g;
  }, { s: src, t: tgt }).then(g => assert.ok(g.ghost && /Insert at/.test(g.mark), 'touch shows the ghost and marker: ' + JSON.stringify(g)));
  await saved(page); assert.equal((await order(page)).length, o.length + 1, 'touch drag works');

  if (SHOT) { await page.locator('#edTab-media').click(); await page.screenshot({ path: path.join(SHOT, 'after-drops.png') }); }
  assert.deepEqual(errors, []);
  console.log('drag and drop test passed');
})().catch(e => { console.error(e); console.error(log.slice(-3000)); process.exitCode = 1; }).finally(async () => {
  await browser?.close().catch(() => {});
  server.kill(); await delay(300);
  rmSync(data, { recursive: true, force: true });
});

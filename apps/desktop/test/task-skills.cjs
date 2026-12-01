// Save as skill (Tasks page): a finished task's steps open in the skill editor as a draft; nothing is
// saved until Save skill, a renamed draft is stored under its new name, and Cancel keeps nothing.
// Real local server, no provider keys; the finished task and its draft are stubbed with page.route.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, rmSync, readFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { randomBytes } = require('node:crypto');
const root = path.resolve(__dirname, '../../..');
const data = mkdtempSync(path.join(tmpdir(), 'automoto-taskskill-'));
const token = randomBytes(32).toString('hex');
const port = 8879, base = `http://127.0.0.1:${port}`;
const py = process.env.PYTHON || 'python';
const env = { ...process.env, AUTOMOTO_DATA_DIR: data, AUTOMOTO_LAUNCH_TOKEN: token, AUTOMOTO_SANDBOX: 'local', AUTOMOTO_RATE_LIMIT: '10000' };
const server = spawn(py, ['-m', 'automoto', 'serve', '--no-browser', '--port', String(port)], { cwd: root, env, stdio: ['ignore', 'pipe', 'pipe'] });
let log = ''; server.stdout.on('data', d => { log += d; }); server.stderr.on('data', d => { log += d; });
const delay = ms => new Promise(r => setTimeout(r, ms));
const DRAFT = execFileSync(py, ['-c', `
import json
from automoto import task_skills
from automoto.tasks import Task
ev = [{"type": "tool_call", "id": "a", "name": "web_search", "label": "Searching the web for solar panels"},
      {"type": "tool_result", "id": "a", "ok": True},
      {"type": "tool_call", "id": "b", "name": "write_file", "label": "Writing brief.md"},
      {"type": "tool_result", "id": "b", "ok": True}]
print(json.dumps(task_skills.draft(Task(id="t1", title="Write a short brief about solar panels", source="web", status="done", events=ev), taken=set())))`],
  { cwd: root, env, encoding: 'utf8' });
const draft = JSON.parse(DRAFT);
const TASKS = { tasks: [
  { id: 't1', title: 'Write a short brief about solar panels', source: 'web', status: 'done', steps: 3, created: Date.now() / 1000 - 60, result: { text: 'Done.' } },
  { id: 't2', title: 'Still going', source: 'web', status: 'running', steps: 1, created: Date.now() / 1000 - 5 },
] };
let browser;
(async () => {
  for (let i = 0; i < 150; i++) {
    if (server.exitCode !== null) throw new Error(`server exited: ${log}`);
    if (await fetch(`${base}/api/health`).then(r => r.ok).catch(() => false)) break;
    if (i === 149) throw new Error(`server never started: ${log}`);
    await delay(100);
  }
  const H = { 'X-AutoMoto-Token': JSON.parse(readFileSync(path.join(data, 'session.json'), 'utf8')).token };
  const mine = async () => (await (await fetch(`${base}/api/skills`, { headers: H })).json()).skills.filter(s => !s.bundled).map(s => s.name);
  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), args: ['--no-sandbox'] });
  for (const [name, vp] of [['desktop', { width: 1280, height: 800 }], ['phone', { width: 390, height: 844 }]]) {
    const ctx = await browser.newContext({ viewport: vp, colorScheme: 'dark', reducedMotion: 'reduce' });
    const page = await ctx.newPage();
    const errors = []; page.on('pageerror', e => errors.push(e.message));
    const drafts = [];
    await page.route('**/api/tasks', r => r.fulfill({ json: TASKS }));
    await page.route('**/api/tasks/t1/skill-draft', r => { drafts.push(1); r.fulfill({ json: draft }); });
    await page.goto(`${base}/?launch=${token}`);
    await page.locator('.hero h2').waitFor();
    await page.evaluate(() => { location.hash = '#/tasks'; });
    const btn = page.locator('[data-skill="t1"]');
    await btn.waitFor();
    assert.equal(await page.locator('[data-skill]').count(), 1, `${name}: only the finished task offers Save as skill`);
    assert.match(await btn.innerText(), /Save as skill/);

    // Cancel keeps nothing.
    const before = await mine();
    await btn.click();
    const modal = page.locator('.modal form');
    await modal.waitFor();
    assert.equal(drafts.length, 1);
    assert.match(await page.locator('.modal h3').innerText(), /Save as a skill/);
    assert.equal(await modal.locator('[name="name"]').inputValue(), draft.name);
    assert.equal(await modal.locator('[name="name"]').getAttribute('readonly'), null, `${name}: a draft can be renamed`);
    assert.match(await modal.locator('[name="body"]').inputValue(), /1\. Searching the web for solar panels/);
    await modal.locator('[data-x]').click();
    assert.deepEqual(await mine(), before, `${name}: Cancel saved nothing`);

    // Rename, edit and save: stored under the new name, with the edit, and listed as yours.
    await page.evaluate(() => { location.hash = '#/tasks'; });
    await page.locator('[data-skill="t1"]').click();
    await modal.waitFor();
    const skill = `solar-brief-${name}`;
    await modal.locator('[name="name"]').fill(skill);
    const body = await modal.locator('[name="body"]').inputValue();
    await modal.locator('[name="body"]').fill(body.replace('Writing brief.md', 'Writing brief.md with three sources'));
    await modal.locator('button.primary').click();
    await page.locator(`#skList .card[data-name="${skill}"]`).waitFor();
    const saved = await (await fetch(`${base}/api/skills/${skill}`, { headers: H })).json();
    assert.equal(saved.name, skill);
    assert.equal(saved.bundled, false);
    assert.match(saved.body, /three sources/);
    assert.ok(!(await mine()).includes(draft.name), `${name}: the old draft name was not stored`);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    assert.equal(overflow, false, `${name}: nothing scrolls sideways`);
    assert.deepEqual(errors, [], `${name}: no page errors`);
    await ctx.close();
  }
  console.log('task-skills: Save as skill drafts, renames, saves and cancels correctly');
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(async () => {
  if (browser) await browser.close();
  server.kill();
  rmSync(data, { recursive: true, force: true });
});

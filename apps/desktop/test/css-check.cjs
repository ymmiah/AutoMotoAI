// Phase 4.0: zero-dependency CSS sanity check for mewlith/web/static/*.css.
// node --check cannot parse CSS, so this is the offline check that runs in
// CI instead of stylelint (which would need a network install — see the
// workstream A report). It verifies balanced delimiters and that the theme
// tokens live in exactly one place: app.css.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const dir = path.resolve(__dirname, '../../../mewlith/web/static');
const files = fs.readdirSync(dir).filter((f) => f.endsWith('.css')).sort();
assert.ok(files.includes('app.css') && files.includes('shell.css'), 'expected app.css and shell.css');

function strip(css, file) {
  const noComments = css.replace(/\/\*[\s\S]*?\*\//g, '');
  assert.ok(!/\/\*/.test(noComments), `${file}: unclosed comment`);
  return noComments.replace(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g, '""');
}

for (const file of files) {
  const css = strip(fs.readFileSync(path.join(dir, file), 'utf8'), file);
  for (const [open, close] of [['{', '}'], ['[', ']'], ['(', ')']]) {
    let depth = 0;
    for (const ch of css) {
      if (ch === open) depth++;
      if (ch === close) depth--;
      assert.ok(depth >= 0, `${file}: unexpected ${close}`);
    }
    assert.equal(depth, 0, `${file}: unbalanced ${open}${close}`);
  }
  assert.ok(!/data-theme="dark"/.test(css), `${file}: must not reference the dark theme`);
}

const appCss = fs.readFileSync(path.join(dir, 'app.css'), 'utf8');
const themeBlocks = [...appCss.matchAll(/\[data-theme="(\w+)"\] \{([\s\S]*?)\n\}/g)];
assert.deepEqual(themeBlocks.map((m) => m[1]).sort(), ['cloud', 'midnight', 'violet']);
for (const [, name, body] of themeBlocks) {
  for (const token of ['--faint', '--ok', '--accent', '--on-accent', '--rail']) {
    assert.ok(body.includes(token), `app.css ${name} theme block is missing ${token}`);
  }
}
const shellCss = fs.readFileSync(path.join(dir, 'shell.css'), 'utf8');
assert.ok(!/\[data-theme/.test(shellCss), 'shell.css must not duplicate the theme blocks');
console.log(`css-check passed: ${files.length} stylesheets balanced, theme tokens in app.css only.`);

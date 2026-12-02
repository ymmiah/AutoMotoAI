// Phase 4.0: theme-boot.js owns the single theme/layout resolver
// (window.MewlithTheme). This loads it in a stubbed DOM and checks the
// resolution, accent contrast and first-paint behaviour without a browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const bootSrc = fs.readFileSync(
  path.resolve(__dirname, '../../../mewlith/web/static/theme-boot.js'), 'utf8');

function runBoot({ theme, accent, layout, dark = true }) {
  const store = new Map();
  if (theme !== undefined) store.set('mewlith_theme', theme);
  if (accent !== undefined) store.set('mewlith_accent', accent);
  if (layout !== undefined) store.set('mewlith_layout', layout);
  const localStorage = {
    get length() { return store.size; },
    key: (i) => [...store.keys()][i] ?? null,
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
  const styleProps = {};
  const hljs = { href: '/static/vendor/hljs-dark.css' };
  const documentElement = {
    dataset: {},
    style: {
      setProperty: (k, v) => { styleProps[k] = v; },
      getPropertyValue: (k) => styleProps[k] || '',
    },
  };
  const sandbox = {
    console,
    navigator: { userAgent: 'Node', platform: 'Linux' },
    document: {
      documentElement,
      getElementById: (id) => (id === 'hljsTheme' ? hljs : null),
    },
    localStorage,
  };
  sandbox.window = {
    matchMedia: () => ({ matches: dark, addEventListener: () => {} }),
  };
  sandbox.window.window = sandbox.window;
  vm.createContext(sandbox);
  vm.runInContext(bootSrc, sandbox, { filename: 'theme-boot.js' });
  return { MewlithTheme: sandbox.window.MewlithTheme, documentElement, styleProps, hljs, store };
}

// Resolution: legacy values, unknown values and "system" all resolve.
{
  const { MewlithTheme } = runBoot({ theme: 'midnight' });
  assert.equal(MewlithTheme.resolveTheme('dark'), 'midnight');
  assert.equal(MewlithTheme.resolveTheme('light'), 'cloud');
  assert.equal(MewlithTheme.resolveTheme('cloud'), 'cloud');
  assert.equal(MewlithTheme.resolveTheme('violet'), 'violet');
  assert.equal(MewlithTheme.resolveTheme('midnight'), 'midnight');
  assert.equal(MewlithTheme.resolveTheme('bogus'), 'midnight');
  assert.equal(MewlithTheme.resolveTheme(undefined), 'midnight');
  assert.equal(MewlithTheme.resolveLayout('workbench'), 'workbench');
  assert.equal(MewlithTheme.resolveLayout('centred'), 'centred');
  assert.equal(MewlithTheme.resolveLayout('wide'), 'centred');
  assert.equal(MewlithTheme.resolveLayout(undefined), 'centred');
}
{
  const { MewlithTheme } = runBoot({ theme: 'system', dark: true });
  assert.equal(MewlithTheme.resolveTheme('system'), 'midnight');
}
{
  const { MewlithTheme } = runBoot({ theme: 'system', dark: false });
  assert.equal(MewlithTheme.resolveTheme('system'), 'cloud');
}
// Accent contrast: --on-accent is the readable side (WCAG >= 4.5:1).
{
  const { MewlithTheme } = runBoot({ theme: 'midnight' });
  assert.equal(MewlithTheme.onAccentFor('#8B5CF6'), '#000000'); // white on it is 4.23:1
  assert.equal(MewlithTheme.onAccentFor('#7C3AED'), '#FFFFFF');
  assert.equal(MewlithTheme.onAccentFor('#ffb020'), '#000000');
  assert.equal(MewlithTheme.onAccentFor('#112233'), '#FFFFFF');
  assert.equal(MewlithTheme.onAccentFor('#777777'), '#000000');
  assert.ok(MewlithTheme.contrastRatio('#FFFFFF', '#7C3AED') >= 4.5);
}
// First paint: cached Cloud theme swaps the highlighter sheet and sets
// --on-accent from the cached accent; cached layout is applied too.
{
  const { documentElement, styleProps, hljs } = runBoot({
    theme: 'cloud', accent: '#112233', layout: 'workbench',
  });
  assert.equal(documentElement.dataset.theme, 'cloud');
  assert.equal(documentElement.dataset.layout, 'workbench');
  assert.equal(hljs.href, '/static/vendor/hljs-light.css');
  assert.equal(styleProps['--accent'], '#112233');
  assert.equal(styleProps['--on-accent'], '#FFFFFF');
}
{
  const { documentElement, hljs } = runBoot({ theme: 'system', dark: true });
  assert.equal(documentElement.dataset.theme, 'midnight');
  assert.equal(hljs.href, '/static/vendor/hljs-dark.css');
}
console.log('theme-boot passed: one resolver, hljs sheet swap, readable --on-accent.');

// The frameless update window (opened by main.rs for app updates). It shows the same branded card as the
// engine/model downloads in the web UI. Rust pushes states with window.mewlithUpdater(payload); buttons call
// the update_action command, which only this window may use (capabilities/updater.json).
// Preview without Tauri: updater.html?demo=downloading&theme=dark
// SPDX-License-Identifier: AGPL-3.0-only
(function () {
  'use strict';
  var q = new URLSearchParams(location.search);
  var theme = q.get('theme');
  if (theme === 'light' || theme === 'dark') document.documentElement.setAttribute('data-theme', theme);
  var tauri = window.__TAURI_INTERNALS__;
  function act(name) {
    if (tauri) tauri.invoke('update_action', { action: name }).then(function (p) { if (p && p.state) card.set(p); }).catch(function () {});
  }
  var card = window.MewlithProgress.mount(document.getElementById('host'), { onAction: act });
  window.mewlithUpdater = function (p) { card.set(p); };
  var demo = q.get('demo');
  if (demo) {
    card.set({ state: demo, percent: Number(q.get('percent') || 64), received: 82837504, total: 129433600, version: '5.6.3', current: '5.6.2',
      error: q.get('error') || 'The download stopped: the connection was reset.' });
  } else {
    card.set({ state: 'checking' });
    act('ready'); // ask for the latest state (the window may open after the first report)
  }
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') act('close'); });
})();

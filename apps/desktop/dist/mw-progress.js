// Mewlith branded progress card: app updates (desktop updater window) and engine/model downloads (web UI).
// One file, shipped twice: mewlith/web/static/mw-progress.js and apps/desktop/dist/mw-progress.js
// (apps/desktop/test/mw-progress.cjs checks they are identical). No dependencies, no inline styles (CSP).
// SPDX-License-Identifier: AGPL-3.0-only
(function (root) {
  'use strict';
  var R = 54, C = 2 * Math.PI * R;
  // state -> [title, line, ring mode, buttons]
  var STATES = {
    checking: ['Checking for updates', 'Looking for a newer Mewlith', 'spin', []],
    available: ['Update available', 'Mewlith @V is ready to install', 'idle', ['install', 'later']],
    downloading: ['Downloading update', '@P', 'value', ['cancel']],
    paused: ['Download paused', '@P', 'idle', ['resume', 'cancel']],
    installing: ['Installing', 'Checksum matched. Installing the new version.', 'spin', []],
    restarting: ['Restarting Mewlith', 'Mewlith reopens in a moment.', 'spin', []],
    waiting: ['Getting ready', 'Waiting for the engine to start', 'spin', []],
    latest: ['You are up to date', 'Mewlith @C is the latest version.', 'full', ['close']],
    store: ['Updates by the Microsoft Store', 'The Store installs new versions of this copy for you.', 'full', ['close']],
    error: ['The update did not finish', '@E', 'error', ['retry', 'close']]
  };
  var LABELS = {
    install: 'Update now', later: 'Later', cancel: 'Cancel', retry: 'Retry', close: 'Close',
    restart: 'Restart now', minimise: 'Minimise', pause: 'Pause', resume: 'Resume', expand: 'Expand'
  };

  function mb(n) { return (Number(n) / 1048576).toFixed(1) + ' MB'; }
  function fmtSpeed(bps) {
    var v = Number(bps);
    if (!isFinite(v) || v <= 0) return '';
    return v >= 1048576 ? (v / 1048576).toFixed(1) + ' MB/s' : Math.round(v / 1024) + ' KB/s';
  }
  function fmtEta(sec) {
    var s = Math.round(Number(sec));
    if (!isFinite(s) || s < 0) return '';
    if (s < 60) return s + 's left';
    var m = Math.floor(s / 60), r = s % 60;
    return m >= 60 ? Math.floor(m / 60) + 'h ' + (m % 60) + 'm left' : m + 'm ' + (r ? r + 's ' : '') + 'left';
  }
  function pct(p) { var n = Math.round(Number(p)); return isFinite(n) ? Math.max(0, Math.min(100, n)) : 0; }

  /** Words for a payload, without touching the page (unit-tested). */
  function describe(p) {
    p = p || {};
    var s = STATES[p.state] ? p.state : 'checking';
    var d = STATES[s];
    var line = d[1];
    if (s === 'downloading' || s === 'paused') {
      line = pct(p.percent) + '%';
      if (p.received && p.total) line += ' \u00b7 ' + mb(p.received) + ' of ' + mb(p.total);
    }
    line = line.replace('@V', p.version || 'new').replace('@C', p.current || p.version || '').replace('@E', p.error || 'Something went wrong. Check your connection and try again.');
    var parts = [];
    var sp = fmtSpeed(p.speedBps);
    var eta = fmtEta(p.etaSec);
    if (sp) parts.push(sp);
    if (eta) parts.push(eta);
    var metricDetail = parts.join(' \u00b7 ');
    var detail = p.detail ? (metricDetail ? p.detail + ' (' + metricDetail + ')' : p.detail) : metricDetail;
    return {
      state: s,
      title: p.title || d[0],
      line: p.line || line.replace(/\s+\./, '.'),
      detail: detail,
      ring: d[2],
      percent: (s === 'downloading' || s === 'paused') ? pct(p.percent) : (d[2] === 'full' ? 100 : 0),
      buttons: (p.buttons || d[3]).slice()
    };
  }

  var SVG_NS = 'http://www.w3.org/2000/svg';
  function el(tag, cls) { var e = document.createElement(tag); if (cls) e.className = cls; return e; }
  function svgEl(tag, attrs) {
    var e = document.createElementNS(SVG_NS, tag);
    for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) e.setAttribute(k, attrs[k]);
    return e;
  }
  function buildCatSvg() {
    var s = svgEl('svg', { 'class': 'mwp-cat', viewBox: '0 0 110 110', 'aria-hidden': 'true' });
    var g = svgEl('g', { fill: 'none', stroke: 'currentColor', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' });
    g.appendChild(svgEl('path', { 'stroke-width': '7.4', d: 'M15 45 L24 10 L42 22 Q50 20 58 22 L76 10 L85 45 Q89 58 82 69 Q77 80 65 85 L65 63 L50 75 L35 63 L35 85 Q23 80 18 69 Q11 58 15 45 Z' }));
    g.appendChild(svgEl('path', { 'stroke-width': '5.2', d: 'M35 37 L44 44 L35 51 M52 51 H62' }));
    g.appendChild(svgEl('path', { 'stroke-width': '4.8', d: 'M5 46 L16 48 M5 57 L17 55 M84 48 L95 46 M83 55 L95 57' }));
    s.appendChild(g);
    return s;
  }

  /** Mount a card in host. opts: { onAction(name), compact } -> { set(payload), el } */
  function mount(host, opts) {
    opts = opts || {};
    var card = el('section', 'mwp' + (opts.compact ? ' mwp-compact' : ''));
    card.setAttribute('role', 'status');
    card.setAttribute('aria-live', 'polite');
    var art = el('div', 'mwp-art');
    var ringSvg = svgEl('svg', { 'class': 'mwp-ring', viewBox: '0 0 120 120', 'aria-hidden': 'true' });
    ringSvg.appendChild(svgEl('circle', { 'class': 'mwp-track', cx: '60', cy: '60', r: String(R) }));
    var ring = svgEl('circle', { 'class': 'mwp-bar', cx: '60', cy: '60', r: String(R), 'stroke-dasharray': C.toFixed(2), 'stroke-dashoffset': C.toFixed(2) });
    ringSvg.appendChild(ring);
    var logo = el('div', 'mwp-logo');
    logo.appendChild(buildCatSvg());
    logo.appendChild(el('i', 'mwp-sheen'));
    art.appendChild(ringSvg);
    art.appendChild(logo);
    var title = el('h1', 'mwp-title'), line = el('p', 'mwp-line'), detail = el('p', 'mwp-detail');
    var bar = el('div', 'mwp-actions');
    var brand = el('p', 'mwp-brand');
    var brandB = document.createElement('b');
    brandB.textContent = 'Mewlith';
    brand.appendChild(brandB);
    var pill = el('button', 'mwp-pill');
    pill.type = 'button';
    pill.hidden = true;
    var pillDot = el('span', 'mwp-pill-dot');
    var pillText = el('span', 'mwp-pill-text');
    var pillExpand = el('span', 'mwp-pill-expand');
    pillExpand.textContent = 'Expand';
    pill.appendChild(pillDot); pill.appendChild(pillText); pill.appendChild(pillExpand);
    card.appendChild(art); card.appendChild(title); card.appendChild(line); card.appendChild(detail); card.appendChild(bar); card.appendChild(brand);
    host.appendChild(card);
    host.appendChild(pill);
    var minimised = false;
    function setMinimised(flag) {
      minimised = !!flag;
      card.hidden = minimised;
      pill.hidden = !minimised;
      host.classList.toggle('mwp-is-minimised', minimised);
    }
    pill.addEventListener('click', function () { setMinimised(false); if (opts.onAction) opts.onAction('expand'); });
    function set(p) {
      var v = describe(p);
      card.setAttribute('data-state', v.state);
      card.setAttribute('data-ring', v.ring);
      title.textContent = v.title;
      line.textContent = v.line;
      detail.textContent = v.detail;
      detail.hidden = !v.detail;
      pillText.textContent = v.title + ' \u00b7 ' + (v.state === 'downloading' || v.state === 'paused' ? v.percent + '%' : v.line) + (v.detail ? ' \u00b7 ' + v.detail : '');
      pill.setAttribute('data-state', v.state);
      ring.setAttribute('stroke-dashoffset', (C * (1 - v.percent / 100)).toFixed(2));
      card.setAttribute('aria-busy', v.ring === 'spin' || v.ring === 'value' ? 'true' : 'false');
      bar.textContent = '';
      v.buttons.forEach(function (b, i) {
        var btn = el('button', 'mwp-btn' + (i === 0 ? ' mwp-primary' : ''));
        btn.type = 'button';
        btn.textContent = LABELS[b] || b;
        btn.setAttribute('data-action', b);
        btn.addEventListener('click', function () {
          if (b === 'minimise') setMinimised(true);
          if (opts.onAction) opts.onAction(b);
        });
        bar.appendChild(btn);
      });
      return v;
    }
    return { set: set, el: card, pill: pill, setMinimised: setMinimised, isMinimised: function () { return minimised; } };
  }

  var api = { mount: mount, describe: describe, STATES: Object.keys(STATES) };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.MewlithProgress = api;
})(typeof window !== 'undefined' ? window : this);

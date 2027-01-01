"use strict";
/* Hindsight Memory Map v3 scale engine. Own code, no dependency.
   Honest scale rule: never render trillions individually. The store
   aggregates (server/local query returns cluster shards with exact
   counts); this engine clusters again for the current zoom, culls to
   the viewport, and caps rendered bubbles. Counts stay exact. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.HindsightScale = api;
})(typeof self !== "undefined" ? self : this, function () {
  const RENDER_CAP = 900;          // max bubbles drawn in one frame
  const LABEL_CAP = 90;            // max text labels drawn in one frame
  const MIN_ZOOM = 0.02, MAX_ZOOM = 40;

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  /* Adaptive bubble radius in screen px. Few visible -> big readable
     bubbles; as the visible count grows bubbles shrink smoothly.
     Importance and cluster count nudge size, never dominate. */
  function bubbleRadius(visibleCount, importance, count) {
    const base = clamp(215 / Math.sqrt(Math.max(1, visibleCount) + 16), 4.5, 38);
    const imp = 0.72 + clamp(importance == null ? 0.5 : importance, 0, 1) * 0.62;
    const clusterBoost = count && count > 1 ? 1 + Math.min(0.34, Math.log10(count) * 0.055) : 1;
    const cap = visibleCount < 150 ? clamp(2600 / (visibleCount + 40), 14, 46) : 46;
    return clamp(base * imp * clusterBoost, 3.5, cap);
  }

  /* Camera: world point (x,y) at viewport centre, k = px per world unit. */
  function worldToScreen(p, cam, vp) {
    return { x: (p.x - cam.x) * cam.k + vp.w / 2, y: (p.y - cam.y) * cam.k + vp.h / 2 };
  }
  function screenToWorld(p, cam, vp) {
    return { x: (p.x - vp.w / 2) / cam.k + cam.x, y: (p.y - vp.h / 2) / cam.k + cam.y };
  }
  /* Zoom keeping the world point under the cursor/finger fixed. */
  function zoomAt(cam, screenPoint, factor, vp) {
    const before = screenToWorld(screenPoint, cam, vp);
    const k = clamp(cam.k * factor, MIN_ZOOM, MAX_ZOOM);
    const after = { x: (screenPoint.x - vp.w / 2) / k, y: (screenPoint.y - vp.h / 2) / k };
    return { x: before.x - after.x, y: before.y - after.y, k };
  }
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
  /* Pinch: two fingers prev -> next. Scale by distance ratio about the
     moving midpoint, and pan by the midpoint movement. */
  function pinch(cam, prevA, prevB, nextA, nextB, vp) {
    const d0 = dist(prevA, prevB), d1 = dist(nextA, nextB);
    if (d0 < 1 || d1 < 1) return cam;
    const m0 = mid(prevA, prevB), m1 = mid(nextA, nextB);
    let next = zoomAt(cam, m0, d1 / d0, vp);
    next = { x: next.x - (m1.x - m0.x) / next.k, y: next.y - (m1.y - m0.y) / next.k, k: next.k };
    return next;
  }
  function fitCamera(bounds, vp, pad) {
    const w = Math.max(1, bounds.maxX - bounds.minX), h = Math.max(1, bounds.maxY - bounds.minY);
    const k = clamp(Math.min(vp.w / w, vp.h / h) * (pad == null ? 0.92 : pad), MIN_ZOOM, MAX_ZOOM);
    return { x: (bounds.minX + bounds.maxX) / 2, y: (bounds.minY + bounds.maxY) / 2, k };
  }

  /* Grid clustering: exact count sums, count-weighted centroid,
     strongest member keeps the title, sample of member ids kept. */
  function clusterItems(items, cell) {
    const grid = new Map();
    for (const it of items) {
      const key = (Math.floor(it.x / cell) + 50000) * 100000 + (Math.floor(it.y / cell) + 50000);
      let c = grid.get(key);
      if (!c) {
        c = { id: "cluster:" + key, x: 0, y: 0, count: 0, members: 0,
              importance: 0, title: it.title, region: it.region, kind: it.kind,
              sampleIds: [], cluster: true };
        grid.set(key, c);
      }
      const n = it.count || 1;
      c.x += it.x * n; c.y += it.y * n; c.count += n; c.members += 1;
      if ((it.importance || 0) > c.importance) {
        c.importance = it.importance || 0; c.title = it.title;
        c.region = it.region; c.kind = it.kind;
      }
      if (c.sampleIds.length < 8) c.sampleIds.push(it.id);
    }
    const out = [...grid.values()];
    for (const c of out) { c.x /= c.count; c.y /= c.count; c.cluster = c.members > 1 || c.count > 1; }
    return out;
  }

  function viewportWorldRect(cam, vp, marginPx) {
    const m = (marginPx || 0) / cam.k;
    const hw = vp.w / 2 / cam.k + m, hh = vp.h / 2 / cam.k + m;
    return { minX: cam.x - hw, maxX: cam.x + hw, minY: cam.y - hh, maxY: cam.y + hh };
  }
  function cull(items, cam, vp, marginPx) {
    const r = viewportWorldRect(cam, vp, marginPx == null ? 80 : marginPx);
    return items.filter(it => it.x >= r.minX && it.x <= r.maxX && it.y >= r.minY && it.y <= r.maxY);
  }

  /* Level of detail: labels only where there is room. Big bubbles and
     important memories first; hard label cap keeps frames cheap. */
  function labelSet(rendered, visibleCount, cam, vp) {
    const cap = visibleCount <= 16 ? LABEL_CAP : visibleCount <= 40 ? 14 : Math.max(8, Math.min(24, Math.floor(1600 / visibleCount)));
    const scored = rendered.map(it => ({
      it, r: bubbleRadius(visibleCount, it.importance, it.count)
    })).filter(s => visibleCount <= 40 || s.r >= 17 || (s.it.importance || 0) >= 0.97)
      .sort((a, b) => (b.it.importance || 0) - (a.it.importance || 0));
    const accepted = [], placed = [];
    for (const s of scored) {
      if (accepted.length >= cap) break;
      if (cam && vp) {                       // spatial declutter: no overlapping labels
        const p = worldToScreen(s.it, cam, vp);
        const dx = visibleCount <= 40 ? 150 : 215, dy = visibleCount <= 40 ? 34 : 46;
        if (placed.some(q => Math.abs(q.x - p.x) < dx && Math.abs(q.y - p.y) < dy)) continue;
        placed.push(p);
      }
      accepted.push(s.it.id);
    }
    return new Set(accepted);
  }

  /* Full frame selection: cull -> cluster until under cap -> exact counts. */
  function selectRenderItems(items, cam, vp, cap) {
    cap = cap || RENDER_CAP;
    const totalRepresented = items.reduce((s, it) => s + (it.count || 1), 0);
    const inView = cull(items, cam, vp);
    const inViewRepresented = inView.reduce((s, it) => s + (it.count || 1), 0);
    let rendered = inView, cell = 0, rounds = 0;
    if (rendered.length > cap) {
      const rect = viewportWorldRect(cam, vp, 0);
      cell = Math.max(rect.maxX - rect.minX, rect.maxY - rect.minY) / 13;
      while (rendered.length > cap && rounds < 24) {
        rendered = clusterItems(inView, cell);
        cell *= 1.45; rounds += 1;
      }
      if (rendered.length > cap) {           // pathological density guard
        rendered = rendered.slice().sort((a, b) =>
          (b.count - a.count) || ((b.importance || 0) - (a.importance || 0))).slice(0, cap);
      }
    }
    const renderedRepresented = rendered.reduce((s, it) => s + (it.count || 1), 0);
    return {
      rendered, totalRepresented, inViewRepresented, renderedRepresented,
      culledRepresented: totalRepresented - inViewRepresented,
      clusterCount: rendered.filter(it => it.cluster).length,
      labels: labelSet(rendered, rendered.length, cam, vp),
      cellUsed: rounds ? cell / 1.45 : 0
    };
  }

  /* Uniform-grid spatial index for hit-testing / neighbour queries. */
  function spatialIndex(items, cell) {
    cell = cell || 64;
    const grid = new Map();
    for (const it of items) {
      const key = Math.floor(it.x / cell) + ":" + Math.floor(it.y / cell);
      if (!grid.has(key)) grid.set(key, []);
      grid.get(key).push(it);
    }
    return {
      query(x, y, radius) {
        const out = [], r = Math.ceil(radius / cell);
        const cx = Math.floor(x / cell), cy = Math.floor(y / cell);
        for (let i = cx - r; i <= cx + r; i++)
          for (let j = cy - r; j <= cy + r; j++) {
            const bucket = grid.get(i + ":" + j);
            if (bucket) for (const it of bucket)
              if (Math.hypot(it.x - x, it.y - y) <= radius) out.push(it);
          }
        return out;
      }
    };
  }

  function formatCount(n) {
    if (n < 1000) return String(n);
    const units = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "k"]];
    for (const [v, u] of units) if (n >= v) return (n / v).toFixed(n / v >= 100 ? 0 : 1).replace(/\.0$/, "") + u;
    return String(n);
  }
  const exactCount = n => n.toLocaleString("en-GB");

  const REGIONS = ["episodic", "semantic", "procedural", "working"];
  const KINDS = ["decision", "prediction", "action", "outcome", "mistake", "lesson", "correction"];
  const TITLES = ["Export the report", "Verify before claiming", "Use the local model first",
    "Morning report summary", "Release checklist", "Check the folder exists",
    "Approve before sending", "Back up before updating", "Read the error first",
    "Keep one file and update it", "Ask before spending", "Test on every system"];

  /* Deterministic simulated dataset. Small totals are individual
     memories; huge totals arrive as aggregate shards with exact counts
     (that is how a real store must answer: aggregation first, never
     trillions of rows to the screen). */
  function generateSimulated(total, seed) {
    const rnd = mulberry32(seed == null ? 20261231 : seed);
    const rnd2 = mulberry32((seed == null ? 20261231 : seed) + 999); // v4 fields, layout unchanged
    const shardTarget = total <= 20000 ? total : 8000;
    const per = Math.floor(total / shardTarget), extra = total - per * shardTarget;
    const centres = { episodic: [-360, -195], semantic: [360, -195],
                      procedural: [-360, 235], working: [360, 235] };
    const centreScale = clamp(Math.sqrt(shardTarget / 400), 0.32, 1);
    const items = [];
    for (let i = 0; i < shardTarget; i++) {
      const region = REGIONS[i % 4];
      const [cx, cy] = centres[region].map(v => v * centreScale);
      const local = Math.floor(i / 4);
      const angle = local * 2.399963 + (i % 4) * 0.7 + rnd() * 0.3;  // golden-angle spiral
      const coeff = clamp(520 / Math.sqrt(Math.ceil(shardTarget / 4) + 1), 12, 58);
      const radius = coeff * Math.sqrt(local + 1) * (0.72 + rnd() * 0.45);
      const kind = KINDS[Math.floor(rnd() * KINDS.length)];
      const created = Math.round(rnd2() * 1000) / 1000;   // 0 oldest .. 1 newest
      items.push({
        id: i + 1, count: per + (i < extra ? 1 : 0),
        x: cx + Math.cos(angle) * radius, y: cy + Math.sin(angle) * radius * 0.72,
        region, kind,
        title: TITLES[Math.floor(rnd() * TITLES.length)],
        importance: Math.round(rnd() * 100) / 100,
        strength: Math.round(rnd() * 100) / 100,
        confidence: Math.round(rnd2() * 100) / 100,
        decay: Math.round(created * 100) / 100,          // newer = fresher
        created,
        status: kind === "lesson" && rnd2() < 0.45 ? "pending"
              : rnd2() < 0.08 ? "private" : "approved",
        source: ["tasks", "corrections", "approvals", "outcomes"][Math.floor(rnd2() * 4)],
        expected: "It would finish quickly and correctly",
        actual: rnd2() < 0.6 ? "It finished correctly, slower than expected"
                            : "It failed first, then the fix worked"
      });
    }
    return items;
  }
  function boundsOf(items) {
    let minX = 1e18, maxX = -1e18, minY = 1e18, maxY = -1e18;
    for (const it of items) {
      if (it.x < minX) minX = it.x; if (it.x > maxX) maxX = it.x;
      if (it.y < minY) minY = it.y; if (it.y > maxY) maxY = it.y;
    }
    return { minX, maxX, minY, maxY };
  }

  return { RENDER_CAP, LABEL_CAP, MIN_ZOOM, MAX_ZOOM, mulberry32, clamp,
    bubbleRadius, worldToScreen, screenToWorld, zoomAt, pinch, fitCamera,
    clusterItems, viewportWorldRect, cull, labelSet, selectRenderItems,
    spatialIndex, formatCount, exactCount, generateSimulated, boundsOf };
});

"use strict";
/* Hindsight Memory Map — neural visual engine. Own code, no dependency.
   Organic force-relaxed positions inside soft cluster lobes (never
   rows/columns), curved tapered synapse geometry, depth assignment and
   a deterministic starfield. Used by panel.html and the node tests. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.HindsightNeural = api;
})(typeof self !== "undefined" ? self : this, function () {
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  function hash01(n) {  // deterministic 0..1 from an integer id
    let x = (n * 2654435761) >>> 0;
    x ^= x >>> 15; x = (x * 2246822519) >>> 0; x ^= x >>> 13;
    return (x >>> 0) / 4294967296;
  }

  /* Lobe centres as fractions of the item bounds, per region. Lobes
     sit organically (not in quadrants): two high, two low, offset. */
  const LOBES = { episodic: [0.31, 0.37], semantic: [0.63, 0.31],
                  procedural: [0.42, 0.67], working: [0.70, 0.62] };

  function worldRadius(it) { return 30 + (it.importance || 0.5) * 26; }

  /* Give items organic positions: gaussian scatter around their region
     lobe, then force relaxation (grid repulsion + pathway-free lobe
     gravity) and collision resolution for small sets so drawn neurons
     never overlap at few scale. Deterministic. Returns new items. */
  function layoutItems(items, iterations) {
    iterations = iterations == null ? 46 : iterations;
    if (!items.length) return [];
    let minX = 1e18, maxX = -1e18, minY = 1e18, maxY = -1e18;
    for (const it of items) {
      minX = Math.min(minX, it.x); maxX = Math.max(maxX, it.x);
      minY = Math.min(minY, it.y); maxY = Math.max(maxY, it.y);
    }
    const w = Math.max(1, maxX - minX), h = Math.max(1, maxY - minY);
    const spread = Math.min(w, h) * 0.16;
    const out = items.map((it, i) => {
      const [fx, fy] = LOBES[it.region] || [0.5, 0.5];
      const g = () => (hash01(it.id * 3 + i) + hash01(it.id * 7 + i * 13)
                       + hash01(it.id * 11 + i * 29) - 1.5) / 1.5;
      return Object.assign({}, it, {
        x: minX + fx * w + g() * spread * 2,
        y: minY + fy * h + g() * spread * 1.6,
        _depth: Math.round(hash01(it.id * 5 + 1) * 100) / 100
      });
    });
    // force relaxation: short-range repulsion via grid + lobe gravity
    for (let step = 0; step < iterations; step++) {
      const cool = 1 - step / iterations;
      const cell = 90, grid = new Map();
      for (const nd of out) {
        const key = Math.floor(nd.x / cell) + ":" + Math.floor(nd.y / cell);
        if (!grid.has(key)) grid.set(key, []);
        grid.get(key).push(nd);
      }
      for (const nd of out) {
        let fx = 0, fy = 0;
        const gx = Math.floor(nd.x / cell), gy = Math.floor(nd.y / cell);
        for (let i = gx - 1; i <= gx + 1; i++) for (let j = gy - 1; j <= gy + 1; j++) {
          for (const o of grid.get(i + ":" + j) || []) {
            if (o === nd) continue;
            const dx = nd.x - o.x, dy = nd.y - o.y, d2 = dx * dx + dy * dy + 0.01;
            if (d2 < 200 * 200) { const d = Math.sqrt(d2), f = 2600 / d2; fx += dx / d * f; fy += dy / d * f; }
          }
        }
        const [lx, ly] = LOBES[nd.region] || [0.5, 0.5];
        fx += (minX + lx * w - nd.x) * 0.55;
        fy += (minY + ly * h - nd.y) * 0.55;
        const cap = 7 * cool + 0.4;
        nd.x += clamp(fx * 0.06, -cap, cap);
        nd.y += clamp(fy * 0.06, -cap, cap);
      }
    }
    // collision resolution for individual memories (few scale)
    const singles = out.filter(it => (it.count || 1) === 1);
    if (singles.length <= 600) {
      for (let pass = 0; pass < 240; pass++) {
        let moved = false;
        for (let i = 0; i < singles.length; i++) for (let j = i + 1; j < singles.length; j++) {
          const a = singles[i], b = singles[j];
          const dx = b.x - a.x, dy = b.y - a.y;
          const need = worldRadius(a) + worldRadius(b) + 8;
          const d = Math.hypot(dx, dy);
          if (d < need) {
            const ux = d < 0.01 ? 1 : dx / d, uy = d < 0.01 ? 0.3 : dy / d;
            const push = (need - d) / 2;
            a.x -= ux * push; a.y -= uy * push;
            b.x += ux * push; b.y += uy * push;
            moved = true;
          }
        }
        if (!moved) break;
      }
    }
    return out;
  }

  /* Quadratic bezier synapse with a perpendicular bend. Returns the
     control point and sampled points; taper widths shrink to target. */
  function curve(pa, pb, bend) {
    bend = bend == null ? 0.20 : bend;
    const mx = (pa.x + pb.x) / 2, my = (pa.y + pb.y) / 2;
    const dx = pb.x - pa.x, dy = pb.y - pa.y, d = Math.hypot(dx, dy) + 0.01;
    const sign = ((pa.x * 31 + pa.y * 17 + pb.x) % 2 < 1) ? 1 : -1;
    const ctrl = { x: mx - dy / d * d * bend * sign, y: my + dx / d * d * bend * sign };
    return { ctrl, at(t) {
      const u = 1 - t;
      return { x: u * u * pa.x + 2 * u * t * ctrl.x + t * t * pb.x,
               y: u * u * pa.y + 2 * u * t * ctrl.y + t * t * pb.y };
    } };
  }
  function taperWidth(w0, t) { return w0 * (1 - t * 0.72); }

  function starfield(count, w, h, seed) {
    const pts = [];
    for (let i = 0; i < count; i++) {
      pts.push({ x: hash01(seed + i * 3) * w, y: hash01(seed + i * 7) * h,
                 r: 0.6 + hash01(seed + i * 13) * 1.7,
                 a: 0.05 + hash01(seed + i * 17) * 0.22 });
    }
    return pts;
  }

  /* Pairs whose drawn circles overlap at the given screen radii. */
  function overlaps(nodes, radiusOf) {
    const bad = [];
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j];
      if (Math.hypot(b.x - a.x, b.y - a.y) < radiusOf(a) + radiusOf(b) + 2)
        bad.push([a.id, b.id]);
    }
    return bad;
  }

  return { clamp, hash01, LOBES, worldRadius, layoutItems, curve,
           taperWidth, starfield, overlaps };
});

"use strict";
/* Hindsight Memory Map v4 explore engine. Own code, no dependency.
   Semantic zoom, timeline replay, focus mode, visual encoding, filters,
   search suggestions, expected-vs-actual compare, approval queue,
   self-learning insights, export/import, performance guardrails,
   gestures and cold-start onboarding. Pure functions: panel + tests. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.HindsightExplore = api;
})(typeof self !== "undefined" ? self : this, function () {
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  /* Semantic zoom: representation changes with scale, not just size.
     galaxy = region nebulae + exact counts; cluster = grouped bubbles;
     memory = individual memories + pathways; lesson = detail cards. */
  const LEVELS = ["galaxy", "cluster", "memory", "lesson"];
  function semanticLevel(k, rendered, represented) {
    const avg = represented / Math.max(1, rendered);
    if (avg >= 10000 || k < 0.16) return "galaxy";
    if (avg > 20 || k < 0.55) return "cluster";
    if (k < 2.1) return "memory";
    return "lesson";
  }
  const LEVEL_LABEL = {
    galaxy: "Galaxy — regions and exact counts",
    cluster: "Clusters — zoom in to open a group",
    memory: "Memories — pathways and labels",
    lesson: "Lesson detail — expected vs actual"
  };

  /* Deterministic pathways between nearby-in-sequence memories.
     Bounded: at most ~2 edges per rendered bubble, never a hairball. */
  function makeEdges(items, cap) {
    cap = cap || 1400;
    const edges = [];
    for (let i = 0; i < items.length && edges.length < cap; i++) {
      for (const step of [1, 4]) {
        const j = i + step;
        if (j >= items.length || edges.length >= cap) continue;
        if (items[i].region !== items[j].region && step === 4) continue;
        edges.push({
          from: items[i].id, to: items[j].id,
          weight: Math.round(((items[i].strength || 0.5) + (items[j].strength || 0.5)) / 2 * 100) / 100,
          formed: Math.max(items[i].created || 0, items[j].created || 0)
        });
      }
    }
    return edges;
  }

  /* Timeline replay: at time t (0..1) only memories created by then
     exist; a pathway appears when formed and strengthens afterwards,
     so scrubbing shows the map wiring itself up. */
  function timelineState(items, edges, t) {
    t = clamp(t, 0, 1);
    const visible = items.filter(it => (it.created || 0) <= t);
    const ids = new Set(visible.map(it => it.id));
    const liveEdges = edges.filter(e => e.formed <= t && ids.has(e.from) && ids.has(e.to))
      .map(e => ({ ...e, strengthNow: Math.round(
        e.weight * (0.25 + 0.75 * clamp((t - e.formed) / Math.max(0.05, 1 - e.formed), 0, 1)) * 100) / 100 }));
    return {
      t, visible,
      represented: visible.reduce((s, it) => s + (it.count || 1), 0),
      edges: liveEdges,
      formedCount: liveEdges.length
    };
  }

  /* Focus mode: one memory + neighbours stay bright, rest dims.
     Preserves layout (no fisheye distortion of spatial memory). */
  function focusSet(edges, focusId, hops) {
    hops = hops == null ? 1 : hops;
    const bright = new Map([[focusId, 1]]);
    let frontier = [focusId];
    for (let h = 1; h <= hops; h++) {
      const next = [];
      for (const e of edges) {
        for (const [a, b] of [[e.from, e.to], [e.to, e.from]]) {
          if (frontier.includes(a) && !bright.has(b)) {
            bright.set(b, h === 1 ? 0.92 : 0.55); next.push(b);
          }
        }
      }
      frontier = next;
    }
    return { bright, alpha: id => bright.has(id) ? bright.get(id) : 0.12,
             neighbours: [...bright.keys()].filter(id => id !== focusId) };
  }

  /* Visual encoding, never colour alone:
     size = importance (scale.js), ring thickness = confidence,
     opacity = freshness (decay), dashed ring = pending approval,
     dot centre = private, pathway thickness + pulse speed = strength,
     arrowhead = direction (decision -> outcome -> lesson). */
  function encoding(it) {
    return {
      ringWidth: 1 + clamp(it.confidence == null ? 0.5 : it.confidence, 0, 1) * 4,
      opacity: 0.35 + clamp(it.decay == null ? 1 : it.decay, 0, 1) * 0.65,
      dashed: it.status === "pending",
      privateDot: it.status === "private",
      pulseSpeed: 0.4 + clamp(it.strength || 0, 0, 1) * 1.6
    };
  }
  const LEGEND = [
    ["Bubble size", "importance"],
    ["Ring thickness", "confidence"],
    ["Faded bubble", "older, fading memory"],
    ["Dashed ring", "lesson waiting for your approval"],
    ["Centre dot", "private — never sent to a model"],
    ["Pathway thickness + pulse", "pathway strength, direction shown by arrow"]
  ];

  function applyFilters(items, f) {
    f = f || {};
    return items.filter(it =>
      (!f.region || f.region === "all" || it.region === f.region) &&
      (!f.kind || f.kind === "all" || it.kind === f.kind) &&
      (!f.status || f.status === "all" || it.status === f.status) &&
      (!f.source || f.source === "all" || it.source === f.source) &&
      (f.since == null || (it.created || 0) >= f.since) &&
      (f.until == null || (it.created || 0) <= f.until));
  }

  function suggestions(items, q, limit) {
    q = (q || "").trim().toLowerCase(); limit = limit || 6;
    if (!q) return [];
    const seen = new Map();
    for (const it of items) {
      const title = it.title || "";
      const idx = title.toLowerCase().indexOf(q);
      if (idx < 0) continue;
      const score = (idx === 0 ? 2 : 1) + (it.importance || 0);
      if (!seen.has(title) || seen.get(title).score < score)
        seen.set(title, { title, id: it.id, score, count: it.count || 1 });
    }
    return [...seen.values()].sort((a, b) => b.score - a.score).slice(0, limit);
  }

  function compare(it) {
    if (!it) return null;
    const expected = it.expected || "—", actual = it.actual || "—";
    const failed = /fail|slow|wrong|error/i.test(actual);
    return { expected, actual,
      verdict: failed ? "Different from expected — lesson worth keeping"
                      : "Matched expectation",
      lesson: failed ? "Check first, then act: " + (it.title || "this memory")
                     : "Keep doing this: " + (it.title || "this memory") };
  }

  function approvalQueue(items) {
    return items.filter(it => it.status === "pending")
      .sort((a, b) => (b.importance || 0) - (a.importance || 0));
  }
  /* Approve/reject returns a new list; original untouched (undo-friendly). */
  function decide(items, id, decision) {
    if (!["approved", "rejected"].includes(decision)) throw new Error("bad decision");
    return items.map(it => it.id === id ? { ...it, status: decision } : it);
  }

  function insights(items) {
    const byKind = {}, bySource = {};
    let pending = 0, priv = 0, conf = 0, n = 0;
    for (const it of items) {
      byKind[it.kind] = (byKind[it.kind] || 0) + (it.count || 1);
      bySource[it.source] = (bySource[it.source] || 0) + (it.count || 1);
      if (it.status === "pending") pending += it.count || 1;
      if (it.status === "private") priv += it.count || 1;
      conf += (it.confidence || 0) * (it.count || 1); n += it.count || 1;
    }
    const top = obj => Object.entries(obj).sort((a, b) => b[1] - a[1])[0] || ["none", 0];
    return { represented: n, pending, privateCount: priv,
      meanConfidence: n ? Math.round(conf / n * 100) / 100 : 0,
      topKind: top(byKind), topSource: top(bySource) };
  }

  /* Export/import: schema-checked, size-capped, private entries are
     excluded unless explicitly included. Import never trusts fields. */
  const EXPORT_SCHEMA = "mewlith-hindsight-map/1";
  function exportJSON(items, opts) {
    opts = opts || {};
    const rows = items.filter(it => opts.includePrivate || it.status !== "private")
      .slice(0, 20000).map(it => ({
        id: it.id, title: String(it.title || "").slice(0, 300), region: it.region,
        kind: it.kind, status: it.status, source: it.source,
        importance: it.importance, confidence: it.confidence,
        created: it.created, x: it.x, y: it.y, count: it.count || 1
      }));
    return JSON.stringify({ schema: EXPORT_SCHEMA, exported: rows.length, items: rows });
  }
  function importJSON(text) {
    if (typeof text !== "string" || text.length > 5_000_000) throw new Error("import too large");
    const data = JSON.parse(text);
    if (!data || data.schema !== EXPORT_SCHEMA || !Array.isArray(data.items))
      throw new Error("not a Hindsight Memory Map export");
    const regions = ["episodic", "semantic", "procedural", "working"];
    return data.items.slice(0, 20000).filter(it => it && regions.includes(it.region))
      .map((it, i) => ({
        id: "imported-" + i, title: String(it.title || "Imported memory").slice(0, 300),
        region: it.region, kind: String(it.kind || "lesson").slice(0, 40),
        status: it.status === "private" ? "private" : "pending",  // imports re-approve
        source: "import", importance: clamp(Number(it.importance) || 0.5, 0, 1),
        confidence: clamp(Number(it.confidence) || 0.5, 0, 1),
        decay: 1, created: clamp(Number(it.created) || 1, 0, 1),
        x: Number(it.x) || 0, y: Number(it.y) || 0, count: 1, strength: 0.5
      }));
  }

  /* Performance guardrails: if frames run long, shed decoration in
     order — pulses, then labels, then pathways, then DPR — never data. */
  function perfGuard(frameMsSamples) {
    const sorted = frameMsSamples.slice().sort((a, b) => a - b);
    const p95 = sorted.length ? sorted[Math.floor(sorted.length * 0.95)] || sorted[sorted.length - 1] : 0;
    if (p95 <= 16) return { level: "full", pulses: true, labels: true, pathways: true, dprCap: 2, p95 };
    if (p95 <= 33) return { level: "calm", pulses: false, labels: true, pathways: true, dprCap: 1.5, p95 };
    if (p95 <= 66) return { level: "lean", pulses: false, labels: false, pathways: true, dprCap: 1, p95 };
    return { level: "minimum", pulses: false, labels: false, pathways: false, dprCap: 1, p95 };
  }

  /* Phone gestures beyond pinch/drag. */
  function classifyGesture(g) {
    if (g.durationMs >= 480 && g.movedPx < 12) return "long-press-inspect";
    if (g.durationMs < 350 && Math.abs(g.dx) > 70 && Math.abs(g.dx) > Math.abs(g.dy) * 2)
      return g.dx < 0 ? "swipe-timeline-forward" : "swipe-timeline-back";
    if (g.durationMs < 300 && g.movedPx < 10) return "tap";
    return "drag";
  }

  function onboarding(total, optedInCount) {
    if (total === 0) return { stage: "empty", steps: [
      "Your memory map is empty — nothing is recorded yet.",
      "Switch on one learning source, for example tasks.",
      "Finish a task and its outcome becomes your first bubble.",
      "Approve the first lesson and watch a pathway form."] };
    if (!optedInCount) return { stage: "cold", steps: [
      "These are example memories. Learning is still off.",
      "Switch on a source to learn from your own Mewlith activity.",
      "Private mode pauses everything instantly."] };
    if (total < 25) return { stage: "growing", steps: [
      "Bubbles start big while memories are few.",
      "They shrink and cluster automatically as the map grows.",
      "Pinch to zoom, scrub the timeline to replay how pathways formed."] };
    return { stage: "established", steps: [] };
  }

  return { LEVELS, LEVEL_LABEL, semanticLevel, makeEdges, timelineState,
    focusSet, encoding, LEGEND, applyFilters, suggestions, compare,
    approvalQueue, decide, insights, EXPORT_SCHEMA, exportJSON, importJSON,
    perfGuard, classifyGesture, onboarding };
});

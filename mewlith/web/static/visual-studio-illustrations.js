/* Bundled illustrations for Visual Studio (Phase 4.1, G10).
   Drawn in-repo from the same primitives as the icon set (rounded rects,
   lines, icons, text) — no remote assets, no CDN. Each builder returns
   editable canvas elements in one group, positioned inside (x, y, w) with a
   fixed 340x220 footprint scaled to w. Colours use auto_* tags so theme
   switching and brand kits keep working. */
export const ILLUSTRATIONS = [
  { id: "sunrise", name: "Sunrise", build: (p, x, y, w) => {
    const s = w / 340, g = "illus";
    return [
      { type: "rect", group: g, x, y: y + 150 * s, w, h: 70 * s, fill: p.tones[1], radius: 18, auto_fill: "tone1" },
      { type: "rect", group: g, x: x + 130 * s, y: y + 30 * s, w: 80 * s, h: 80 * s, fill: p.tones[0], radius: 40 * s, auto_fill: "tone0" },
      { type: "line", group: g, x1: x + 170 * s, y1: y + 8 * s, x2: x + 170 * s, y2: y + 22 * s, colour: p.accent, stroke_width: 4, auto_colour: "accent" },
      { type: "line", group: g, x1: x + 100 * s, y1: y + 40 * s, x2: x + 112 * s, y2: y + 50 * s, colour: p.accent, stroke_width: 4, auto_colour: "accent" },
      { type: "line", group: g, x1: x + 240 * s, y1: y + 40 * s, x2: x + 228 * s, y2: y + 50 * s, colour: p.accent, stroke_width: 4, auto_colour: "accent" },
      { type: "line", group: g, x1: x, y1: y + 150 * s, x2: x + w, y2: y + 150 * s, colour: p.ink, stroke_width: 3, auto_colour: "ink" },
    ];
  } },
  { id: "mountains", name: "Mountains", build: (p, x, y, w) => {
    const s = w / 340, g = "illus";
    return [
      { type: "icon", group: g, x: x + 30 * s, y: y + 10 * s, w: 56 * s, h: 56 * s, name: "cloud", colour: p.muted, auto_colour: "muted" },
      { type: "line", group: g, x1: x + 60 * s, y1: y + 190 * s, x2: x + 150 * s, y2: y + 60 * s, colour: p.ink, stroke_width: 4, auto_colour: "ink" },
      { type: "line", group: g, x1: x + 150 * s, y1: y + 60 * s, x2: x + 230 * s, y2: y + 190 * s, colour: p.ink, stroke_width: 4, auto_colour: "ink" },
      { type: "line", group: g, x1: x + 180 * s, y1: y + 190 * s, x2: x + 260 * s, y2: y + 100 * s, colour: p.ink, stroke_width: 4, auto_colour: "ink" },
      { type: "line", group: g, x1: x + 260 * s, y1: y + 100 * s, x2: x + 320 * s, y2: y + 190 * s, colour: p.ink, stroke_width: 4, auto_colour: "ink" },
      { type: "line", group: g, x1: x, y1: y + 190 * s, x2: x + w, y2: y + 190 * s, colour: p.accent, stroke_width: 4, auto_colour: "accent" },
      { type: "rect", group: g, x: x + 130 * s, y: y + 150 * s, w: 80 * s, h: 40 * s, fill: p.tones[2], radius: 12, auto_fill: "tone2" },
    ];
  } },
  { id: "waves", name: "Waves", build: (p, x, y, w) => {
    const s = w / 340, g = "illus";
    return [
      { type: "rect", group: g, x, y: y + 30 * s, w: 260 * s, h: 34 * s, fill: p.tones[0], radius: 17, auto_fill: "tone0" },
      { type: "rect", group: g, x: x + 80 * s, y: y + 86 * s, w: 260 * s, h: 34 * s, fill: p.tones[1], radius: 17, auto_fill: "tone1" },
      { type: "rect", group: g, x, y: y + 142 * s, w: 260 * s, h: 34 * s, fill: p.tones[2], radius: 17, auto_fill: "tone2" },
      { type: "icon", group: g, x: x + 270 * s, y: y + 90 * s, w: 54 * s, h: 54 * s, name: "sparkle", colour: p.accent, auto_colour: "accent" },
    ];
  } },
  { id: "confetti", name: "Confetti", build: (p, x, y, w) => {
    const s = w / 340, g = "illus", out = [];
    const spots = [[20, 30, 0], [90, 10, 1], [170, 40, 2], [250, 16, 3], [300, 70, 4],
                   [50, 110, 5], [140, 130, 0], [220, 110, 1], [290, 150, 2], [100, 180, 3]];
    for (const [dx, dy, tone] of spots) {
      out.push({ type: "rect", group: g, x: x + dx * s, y: y + dy * s, w: 18 * s, h: 18 * s, fill: p.tones[tone % 6], radius: 5, auto_fill: "tone" + (tone % 6) });
    }
    out.push({ type: "icon", group: g, x: x + 180 * s, y: y + 60 * s, w: 60 * s, h: 60 * s, name: "star", colour: p.accent, auto_colour: "accent" });
    return out;
  } },
  { id: "target-rings", name: "Goal", build: (p, x, y, w) => {
    const s = w / 340, g = "illus";
    return [
      { type: "rect", group: g, x, y, w, h: 220 * s, fill: p.tones[0], radius: 22, auto_fill: "tone0" },
      { type: "icon", group: g, x: x + 110 * s, y: y + 30 * s, w: 120 * s, h: 120 * s, name: "target", colour: p.ink, auto_colour: "ink" },
      { type: "text", group: g, x: x + 20 * s, y: y + 168 * s, w: w - 40 * s, h: 36 * s, text: "Hit the goal", font_size: 24, colour: p.ink, bold: true, auto_colour: "ink" },
    ];
  } },
  { id: "chat-bubbles", name: "Conversation", build: (p, x, y, w) => {
    const s = w / 340, g = "illus";
    return [
      { type: "rect", group: g, x, y: y + 20 * s, w: 220 * s, h: 70 * s, fill: p.tones[0], radius: 20, auto_fill: "tone0" },
      { type: "line", group: g, x1: x + 22 * s, y1: y + 48 * s, x2: x + 180 * s, y2: y + 48 * s, colour: p.ink, stroke_width: 3, auto_colour: "ink" },
      { type: "rect", group: g, x: x + 120 * s, y: y + 110 * s, w: 220 * s, h: 70 * s, fill: p.tones[1], radius: 20, auto_fill: "tone1" },
      { type: "line", group: g, x1: x + 142 * s, y1: y + 138 * s, x2: x + 300 * s, y2: y + 138 * s, colour: p.ink, stroke_width: 3, auto_colour: "ink" },
      { type: "icon", group: g, x: x + 150 * s, y: y + 60 * s, w: 40 * s, h: 40 * s, name: "users", colour: p.accent, auto_colour: "accent" },
    ];
  } },
  { id: "growth-chart", name: "Growth", build: (p, x, y, w) => {
    const s = w / 340, g = "illus";
    return [
      { type: "icon", group: g, x: x + 40 * s, y: y + 60 * s, w: 110 * s, h: 110 * s, name: "growth", colour: p.accent, auto_colour: "accent" },
      { type: "line", group: g, x1: x + 170 * s, y1: y + 170 * s, x2: x + 320 * s, y2: y + 40 * s, colour: p.ink, stroke_width: 4, auto_colour: "ink" },
      { type: "line", group: g, x1: x + 320 * s, y1: y + 40 * s, x2: x + 285 * s, y2: y + 45 * s, colour: p.ink, stroke_width: 4, auto_colour: "ink" },
      { type: "line", group: g, x1: x + 320 * s, y1: y + 40 * s, x2: x + 312 * s, y2: y + 78 * s, colour: p.ink, stroke_width: 4, auto_colour: "ink" },
      { type: "text", group: g, x: x + 180 * s, y: y + 180 * s, w: 150 * s, h: 34 * s, text: "Growing", font_size: 22, colour: p.ink, bold: true, auto_colour: "ink" },
    ];
  } },
  { id: "shield-badge", name: "Trusted", build: (p, x, y, w) => {
    const s = w / 340, g = "illus";
    return [
      { type: "rect", group: g, x, y, w, h: 220 * s, fill: p.tones[1], radius: 22, auto_fill: "tone1" },
      { type: "icon", group: g, x: x + 120 * s, y: y + 28 * s, w: 100 * s, h: 100 * s, name: "shield", colour: p.ink, auto_colour: "ink" },
      { type: "text", group: g, x: x + 20 * s, y: y + 148 * s, w: w - 40 * s, h: 40 * s, text: "Trusted by design", font_size: 24, colour: p.ink, bold: true, auto_colour: "ink" },
    ];
  } },
  { id: "checklist", name: "Checklist", build: (p, x, y, w) => {
    const s = w / 340, g = "illus", out = [];
    const rows = ["Brief agreed", "Draft reviewed", "Ready to ship"];
    rows.forEach((label, i) => {
      const ry = y + (20 + i * 62) * s;
      out.push({ type: "icon", group: g, x, y: ry, w: 40 * s, h: 40 * s, name: "check", colour: p.accent, auto_colour: "accent" });
      out.push({ type: "line", group: g, x1: x + 56 * s, y1: ry + 48 * s, x2: x + (200 + label.length * 4) * s, y2: ry + 48 * s, colour: p.muted, stroke_width: 3, auto_colour: "muted" });
      out.push({ type: "text", group: g, x: x + 56 * s, y: ry - 2 * s, w: 280 * s, h: 44 * s, text: label, font_size: 22, colour: p.ink, auto_colour: "ink" });
    });
    return out;
  } },
  { id: "globe-orbit", name: "Worldwide", build: (p, x, y, w) => {
    const s = w / 340, g = "illus";
    return [
      { type: "icon", group: g, x: x + 100 * s, y: y + 30 * s, w: 140 * s, h: 140 * s, name: "globe", colour: p.accent, auto_colour: "accent" },
      { type: "icon", group: g, x: x + 20 * s, y: y + 30 * s, w: 44 * s, h: 44 * s, name: "sparkle", colour: p.ink, auto_colour: "ink" },
      { type: "icon", group: g, x: x + 276 * s, y: y + 140 * s, w: 44 * s, h: 44 * s, name: "star", colour: p.ink, auto_colour: "ink" },
      { type: "text", group: g, x: x + 20 * s, y: y + 180 * s, w: w - 40 * s, h: 36 * s, text: "Made locally, shared widely", font_size: 22, colour: p.ink, bold: true, auto_colour: "ink" },
    ];
  } },
];

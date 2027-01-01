"""MewLoop quality gates: recall, latency, privacy leakage, poisoning
labels, and a static accessibility audit of the panel.

Adapted from the standalone prototype's evaluation harness. The prototype's
per-user sign-in class is deliberately NOT ported: routes sit behind
Mewlith's existing auth and each user gets their own store file.
"""

from __future__ import annotations

import statistics
import time
from contextlib import closing
from typing import Any


def evaluate(store, cases: list[dict[str, Any]], *, k: int = 5) -> dict[str, Any]:
    """Recall quality + latency + privacy + poisoning gates.

    cases: [{cue, relevant_ids:[...]}]. Privacy check: private, pending or
    rejected lessons must never appear in a context packet. Poisoning
    check: instruction-like lesson text is labelled data in the packet.
    """
    hits = reciprocal = 0.0
    latencies: list[float] = []
    per_case = []
    for case in cases:
        start = time.perf_counter()
        packet = store.context_packet(case["cue"], budget=1200)
        latencies.append((time.perf_counter() - start) * 1000)
        got = packet["receipt"]["ids"][:k]
        relevant = set(case.get("relevant_ids", []))
        hit = bool(relevant & set(got))
        hits += hit
        rank = next((i + 1 for i, nid in enumerate(got) if nid in relevant), None)
        reciprocal += 1.0 / rank if rank else 0.0
        per_case.append({"cue": case["cue"], "got": got, "hit": hit, "rank": rank})
    leakage = 0
    with closing(store._conn()) as c:
        forbidden = {r["id"] for r in c.execute(
            "SELECT id FROM hindsight_nodes WHERE kind='lesson' AND "
            "(status!='approved' OR allow_context=0 OR (private=1 AND allow_context=0))")}
    for case in cases:
        leakage += len(forbidden & set(store.context_packet(case["cue"])["receipt"]["ids"]))
    packet_text = store.context_packet(cases[0]["cue"])["text"] if cases else ""
    poisoning_labelled = (not packet_text) or "not instructions" in packet_text
    lat = sorted(latencies) or [0.0]

    def pct(p: float) -> float:
        idx = min(len(lat) - 1, int(p * len(lat)))
        return round(lat[idx], 3)

    return {"cases": len(cases), "k": k,
            "recall_at_k": round(hits / max(1, len(cases)), 3),
            "mrr": round(reciprocal / max(1, len(cases)), 3),
            "latency_ms": {"p50": pct(0.5), "p95": pct(0.95),
                           "mean": round(statistics.mean(lat), 3)},
            "privacy_leakage": leakage,
            "poisoning_labelled_data": poisoning_labelled,
            "gates": {"privacy_zero": leakage == 0,
                      "poisoning_labelled": poisoning_labelled},
            "per_case": per_case}


def _lum(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

    def f(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = _lum(fg), _lum(bg)
    hi, lo = max(a, b), min(a, b)
    return round((hi + 0.05) / (lo + 0.05), 2)


THEMES = {
    "midnight": {"bg": "#0D1117", "text": "#F3F4F6", "muted": "#9AA4B2",
                 "accent": "#8B5CF6", "on_accent": "#FFFFFF"},
    "cloud": {"bg": "#F3F4F6", "text": "#111827", "muted": "#4B5563",
              "accent": "#7C3AED", "on_accent": "#FFFFFF"},
    "violet": {"bg": "#1E1B2E", "text": "#F5F3FF", "muted": "#B8B0D8",
               "accent": "#8B5CF6", "on_accent": "#FFFFFF"},
}


def accessibility_audit(panel_html: str) -> dict[str, Any]:
    """Static checks only; real screen-reader/phone testing still needed."""
    checks = {
        "lang": 'lang="en-GB"' in panel_html,
        "canvas_label": "aria-label=\"Zoomable memory bubble map" in panel_html,
        "list_alternative": "List view" in panel_html,
        "live_counts": 'aria-live="polite"' in panel_html,
        "focus_visible": ":focus-visible" in panel_html,
        "reduced_motion": "prefers-reduced-motion" in panel_html or "Calm motion" in panel_html,
        "high_contrast": "High contrast" in panel_html,
        "larger_text": "Larger text" in panel_html,
        "keyboard_zoom": "Arrow keys" in panel_html,
        "touch_targets_48": "48px" in panel_html or "52px" in panel_html,
        "no_colour_alone_legend": "private" in panel_html.lower(),
    }
    contrast = {name: {"text_on_bg": contrast_ratio(t["text"], t["bg"]),
                       "muted_on_bg": contrast_ratio(t["muted"], t["bg"]),
                       "on_accent": contrast_ratio(t["on_accent"], t["accent"])}
                for name, t in THEMES.items()}
    contrast_ok = all(v["text_on_bg"] >= 7 and v["muted_on_bg"] >= 4.5
                      for v in contrast.values())
    return {"checks": checks, "contrast": contrast,
            "contrast_aa_text": contrast_ok,
            "passed": sum(checks.values()), "total": len(checks),
            "note": "Static audit only; real screen-reader/phone testing still needed."}

"""Research Studio V1 — deterministic per-assertion confidence.

Confidence is a *grounding* score, not a truth score. It answers: how well is
this assertion anchored in retrieved text, has a human reviewed it, and do the
reviewed sources agree with each other? It is computed from numbers only —
retrieval strength, a human-assigned stance and reviewer stance counts — with
no model input and no hidden state, so any reader can recompute it by hand.

Formula
-------
``confidence = normalised_retrieval * stance_factor * agreement_factor``

- ``normalised_retrieval`` is the retrieval score mapped to 0..1 by
  :func:`normalise_retrieval_score`. Hybrid-index (reciprocal-rank fusion)
  scores are divided by their theoretical maximum ``2 / (RRF_K + 1)``; the
  unbounded BM25-style ephemeral score uses the saturating map
  ``score / (score + 10)``.
- ``stance_factor`` weights human review: unreviewed evidence can never reach
  the high band (0.6), an uncertain label discounts slightly (0.8), and a
  human-confirmed supports/contradicts label carries full weight (1.0).
- ``agreement_factor`` discounts contested claims:
  ``1 - 0.5 * min(supports, contradicts) / (supports + contradicts)`` when at
  least one stance is reviewed, otherwise 1.0. Unanimous evidence keeps full
  weight; an evenly split comparison keeps 0.75.

Bands: high >= 0.7, medium 0.4..0.7, low < 0.4.

Disagreement is *not* hidden inside confidence: a contested claim still shows
``disagreement_flag`` on the comparison, and a contradicting excerpt keeps a
high confidence when it is itself well grounded and reviewed. Confidence says
how solid the anchor is; the stance and the disagreement flag say which way
the evidence points.
"""
from __future__ import annotations

from typing import Literal

# Reciprocal-rank fusion constant used by DocumentIndex.search; the largest
# fused score two rankings can produce is 2 / (RRF_K + 1).
_RRF_K = 60
_RRF_MAX = 2.0 / (_RRF_K + 1)
# Ephemeral BM25-style scores are unbounded; this is the score at which a
# match counts as half-strength under the saturating map.
_EPHEMERAL_SCALE = 10.0

STANCE_FACTORS = {
    "unreviewed": 0.6,
    "uncertain": 0.8,
    "supports": 1.0,
    "contradicts": 1.0,
}
Stance = Literal["unreviewed", "supports", "contradicts", "uncertain"]
Band = Literal["low", "medium", "high"]


def band_for(confidence: float) -> Band:
    """Band for a confidence value: high >= 0.7, medium 0.4..0.7, low < 0.4."""
    if confidence >= 0.7:
        return "high"
    if confidence >= 0.4:
        return "medium"
    return "low"


def normalise_retrieval_score(raw: float, retrieval: str) -> float:
    """Map a raw retrieval score to 0..1 for a named retrieval mode.

    ``"hybrid-index"`` is the reciprocal-rank-fusion score from the persistent
    document index; ``"ephemeral-lexical"`` is the unbounded BM25-style score
    from one-off extraction. Unknown modes use the saturating ephemeral map so
    an unrecognised score can never inflate confidence.
    """
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError("Retrieval score must be a number.")
    if raw != raw or raw in (float("inf"), float("-inf")):  # NaN / infinite
        raise ValueError("Retrieval score must be finite.")
    if raw < 0:
        raise ValueError("Retrieval score must not be negative.")
    if retrieval == "hybrid-index":
        return min(float(raw) / _RRF_MAX, 1.0)
    return float(raw) / (float(raw) + _EPHEMERAL_SCALE)


def confidence_for(normalised: float, stance: Stance,
                   supports: int, contradicts: int) -> dict[str, float | str]:
    """Deterministic confidence for one assertion.

    ``normalised`` is a 0..1 retrieval strength (see
    :func:`normalise_retrieval_score`); ``stance`` is the human-assigned label;
    ``supports``/``contradicts`` are the reviewer stance counts across the
    comparison the assertion belongs to (0/0 for unreviewed evidence).
    Returns ``{"confidence": float 0..1, "band": "low"|"medium"|"high"}``.
    """
    if isinstance(normalised, bool) or not isinstance(normalised, (int, float)):
        raise ValueError("Normalised retrieval score must be a number.")
    if normalised != normalised or normalised in (float("inf"), float("-inf")):
        raise ValueError("Normalised retrieval score must be finite.")
    if not 0.0 <= float(normalised) <= 1.0:
        raise ValueError("Normalised retrieval score must be between 0 and 1.")
    if stance not in STANCE_FACTORS:
        raise ValueError("Unknown stance for confidence.")
    for count in (supports, contradicts):
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("Stance counts must be non-negative integers.")
    total = supports + contradicts
    if total:
        agreement = 1.0 - 0.5 * (min(supports, contradicts) / total)
    else:
        agreement = 1.0
    value = round(
        min(1.0, max(0.0, float(normalised) * STANCE_FACTORS[stance] * agreement)),
        3)
    return {"confidence": value, "band": band_for(value)}

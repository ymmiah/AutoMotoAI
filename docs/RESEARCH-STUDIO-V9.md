# AutoMoto AI Research Studio V9 — Research Plans, Persistent-Index Studio Search and Calibrated Confidence

**Phase 3 V1 (studio workstream).** V9 is a development change stacked on the
V1–V8 Research Studio. It does **not** merge any earlier version, publish
AutoMoto, approve academic claims or submit a Microsoft Store package.

## Purpose

Three gaps from the Phase 3 audit
(`research-assistant-audit-2026-11-29.md`) are closed here, all inside the
studio's existing evidence-first rules:

1. There was no research plan step: a project jumped straight from a question
   to retrieval. V9 adds a human-authored plan — question decomposition,
   per-provider search strategy and intended source plan — stored as a
   create-only immutable snapshot before any retrieval happens.
2. Studio projects could only search 1–5 sources ephemerally, even though the
   Document Assistant V8 persistent index (FTS5/BM25 + vectors, reciprocal-rank
   fusion) already existed. V9 lets a studio project search that index for up
   to 50 pinned sources, or the whole live index when no sources are pinned.
3. Evidence carried only a raw lexical `retrieval_score` and no confidence.
   V9 adds a deterministic, documented confidence scale carried through
   evidence → comparison matrix → (publishing, by the V1 publishing
   workstream).

## Supported workflow

1. Write a research plan first: question, sub-questions with a rationale each,
   a search strategy naming providers and their queries, and a source plan of
   intended source kinds and counts. Use **Research Studio → Plan → Create**.
   The plan is saved as an immutable snapshot; it records intent only and
   performs no retrieval, makes no claims and calls no model.
2. Optionally link the plan to a saved studio project (`project_id`). A plan
   may be written before its project exists; the link is a format-checked
   reference, not a live join.
3. Create a studio project as before, or with **use index** enabled: index the
   chosen sources once (`POST /api/documents/research/index`), then save the
   project with `use_index: true`. With an empty source list the whole live
   index is searched; stale pinned sources are excluded and reported, and a
   pinned SHA that no longer matches its file is refused with 409 exactly as
   on the ephemeral path.
4. Compare excerpts as before (V3). Matrix rows now carry a confidence value
   and band, plus retraction/licence/access flags passed through from the
   underlying evidence.

## Confidence

Confidence is a *grounding* score, not a truth score, defined in
`automoto/research_confidence.py`:

```
confidence = normalised_retrieval * stance_factor * agreement_factor
```

- `normalised_retrieval` maps the raw score to 0..1: hybrid-index RRF scores
  are divided by their theoretical maximum `2 / (RRF_K + 1)`; the unbounded
  BM25-style ephemeral score uses the saturating map `score / (score + 10)`.
- `stance_factor`: unreviewed 0.6, uncertain 0.8, supports/contradicts 1.0.
  Unreviewed evidence can never reach the high band — human review is
  required before an assertion is called high-confidence.
- `agreement_factor`: `1 - 0.5 * min(supports, contradicts) /
  (supports + contradicts)` when at least one stance is reviewed, otherwise
  1.0. Unanimous evidence keeps full weight; an evenly split comparison
  keeps 0.75.

Bands: high >= 0.7, medium 0.4..0.7, low < 0.4. The formula is deterministic
and takes no model input; any reader can recompute it by hand.

Disagreement is **not** hidden inside confidence. A contradicting excerpt
keeps a high confidence when it is itself well grounded and reviewed;
confidence says how solid the anchor is, while the stance and the
`disagreement_flag` say which way the evidence points.

## API

| Route | Operation |
| --- | --- |
| `POST /api/research/studio/plan/create` | Save a human-authored research plan as a create-only snapshot |
| `GET /api/research/studio/plan/list` | List privately saved plans |
| `GET /api/research/studio/plan/open?path=...` | Open one saved plan |
| `POST /api/research/studio/query` | As V1, plus `use_index` projects (see below) |
| `POST /api/research/studio/save` | As V1, plus `use_index` projects |
| `POST /api/research/studio/compare/preview` | Matrix rows now carry `confidence`, `confidence_band`, `retraction_flag`, `licence`, `access` |
| `POST /api/research/studio/compare/save` | As V3, with the same row fields stored |

Plan snapshots live in the same private `artifacts/research/` folder as studio
projects, under the same conventions: file names
`research-plan-<24 hex>.research.json`, 65 KB cap, 150-plan limit, no symlinks,
tenant-scoped. Plan endpoints are wired into `server.py` and the hosted
allowlist, and agent tools exist for them (`research_plan_create`,
`research_plan_list` in `automoto/research_studio_tools.py`, alongside new
tools for discovery search/save-source, compare prepare, and bibliography
export). The V5–V8 routes (ai, handoff, acceptance, portable) remain
desktop-only and are deliberately not in the hosted allowlist.

Studio `ProjectIn` gains `use_index: bool` (default `false`). Ephemeral
projects still take 1–5 sources; index projects take 0–50 pinned sources
(0 = whole live index). Saved index projects open correctly even when the
stored `source_count` is below the pinned list, because stale sources are
excluded from the live count.

## What stays human-only

- `automatic_contradiction_detection` remains `False`, untouched. Only humans
  assign support/contradiction labels and method/quality judgements.
- No automatic claim extraction and no model-suggested stances are built in
  V9. The plan is human-authored; there is no model decomposition step.
- No generic web search, no new network access, no source-file modification.
  Retrieval and synthesis remain local-only and offline-first.

## Security and operational limitations

- Plan fields are validated as printable text with strict size caps; provider
  and source-kind names are plain identifiers, never URLs or hosts, so a plan
  cannot name an arbitrary network target. `project_id` must name a saved
  research project inside `artifacts/research/`; path traversal is refused.
- Confidence is derived from server-computed retrieval scores and human
  labels only. Client-supplied confidence values are never accepted: studio
  save recomputes evidence server-side, and comparison recomputes row
  confidence from the stored retrieval score on every preview, save and open.
- Comparison snapshots saved before V9 (without retrieval scores or
  confidence fields) remain readable: the stored-report consistency check
  ignores the V9-derived fields and still validates every human judgement,
  so a tampered stance or count is still rejected.
- The default retrieval stays lexical (hashed adapter); true semantic search
  still needs the opt-in Ollama/sentence-transformers adapter, and any claim
  about "semantic search" must say so.
- Index search reports stale sources instead of searching them, but a source
  that changes *between* index search and confidence attachment is caught by
  the existing post-search SHA re-check, which returns 409.

## Verification and acceptance

```bash
python -m pytest -q tests/test_research_plan.py tests/test_research_studio.py \
  tests/test_document_research.py tests/test_research_comparison.py
python -m pytest -q tests/test_research_discovery.py tests/test_research_publishing.py \
  tests/test_research_ai.py tests/test_research_handoffs.py tests/test_research_acceptance.py \
  tests/test_research_portable.py
```

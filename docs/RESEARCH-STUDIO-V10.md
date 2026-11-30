# AutoMoto AI Research Studio V10 — Versioned History and the Disagreement View

**Phase 3 V2 (history + disagreement workstream).** V10 is a development
change stacked on the V1–V9 Research Studio. It does **not** merge any
earlier version, publish AutoMoto, approve academic claims or submit a
Microsoft Store package.

## Purpose

Two gaps from the Phase 3 V2 plan
(`research-assistant-plan-2026-11-29.md`, items 13–15) are closed here, all
inside the studio's existing evidence-first rules:

1. Studio projects and research plans were single immutable snapshots with
   no lineage: revising a question or a plan meant saving an unrelated new
   file, and nothing recorded which snapshot it came from. V10 adds
   versioned history — a new version is a new file that names its parent
   and its parent's checksum, with a chain walk, a deterministic diff and
   a 409 when a parent has changed or gone missing.
2. A saved comparison's disagreement was a single boolean flag plus a
   matrix the reader had to scan row by row. V10 adds a read-only
   disagreement view that groups the claim's excerpts head-to-head —
   supports, contradicts, uncertain, unreviewed — using only the human
   stance labels already in the snapshot.

Comparisons stay single-version review snapshots in V2: there is no
versioning on `comparison-*.comparison.json`. The evidence board (Contract
1) and non-DOI publishing (Contract 4) are separate V2 workstreams.

## Supported workflow

1. Save a studio project or a plan as before. The saved file is version 1
   and carries no version fields; old snapshots stay readable exactly as
   they were.
2. Revise it with **Research Studio → Version** (project) or
   **Plan → Version**: send the full new body in the same shape as create,
   plus `parent_path` and the parent file's current `parent_sha256`. The
   server re-reads the parent, refuses with 409 if its checksum no longer
   matches, and writes a new file with `parent_path`, `parent_sha256` and
   `version = parent version + 1`. The parent file is never rewritten:
   snapshots stay immutable and create-only, under the same size caps
   (65 KB) and 150-item limits as the create endpoints. A project version
   re-evaluates evidence server-side, exactly like save; a plan version
   records intent only, exactly like create.
3. Compare two versions with **Diff**: a deterministic JSON diff of the
   two snapshots' content, excluding identity and version metadata
   (`created_at`, `path`, `sha256`, `parent_*`, `version`). Output is
   `{added: [dotted paths], removed: [...], changed: [{path, old, new}]}`,
   with values truncated to 200 characters. Dotted paths walk nested
   objects and list positions (`plan.sub_questions.2`).
4. Follow the lineage with **History**: walks the `parent_path` chain from
   the given snapshot, verifying each parent's SHA-256 against the
   checksum the child recorded, and returns newest-first
   `[{version, path, sha256, created_at}]`, capped at 150 entries. A
   missing parent, a parent without a recorded checksum, a checksum
   mismatch or a repeated link fails 409 naming the broken link.
5. Open a saved comparison's disagreement view: the claim's excerpts
   grouped head-to-head, each row carrying the full matrix-row fields
   (source, quote, section/page, stance, rationale, confidence,
   confidence_band, retraction_flag, licence, access), plus the
   comparison's `disagreement_flag` and stance `counts`. Optionally pin
   the snapshot with `sha256`; a changed file then fails 409 instead of
   showing stale labels.

## API

| Route | Operation |
| --- | --- |
| `POST /api/research/studio/version` | Save a new project version linked to its parent |
| `GET /api/research/studio/diff?path=A&other=B` | Deterministic diff of two project snapshots |
| `GET /api/research/studio/history?path=...` | Newest-first version chain of a project |
| `POST /api/research/studio/plan/version` | Save a new plan version linked to its parent |
| `GET /api/research/studio/plan/diff?path=A&other=B` | Deterministic diff of two plan snapshots |
| `GET /api/research/studio/plan/history?path=...` | Newest-first version chain of a plan |
| `GET /api/research/studio/compare/disagreements?path=...` | Head-to-head grouping of a saved comparison |

Version endpoints take the full create body plus `parent_path` and
`parent_sha256`; they return the create response plus `parent_path` and
`version`. Diff and history are reads: they never write a snapshot. The
disagreement view is a read: it never writes a snapshot and never changes
the comparison file. All seven routes are authenticated the same way as
the existing studio routes. Hosted allowlisting for the new routes is a
follow-up for the wiring pass (`hosted.py` owns the allowlist).

## What stays human-only

- `automatic_contradiction_detection` remains `False`, untouched. Only
  humans assign support/contradiction labels and method/quality
  judgements.
- The disagreement view adds no labelling and no automatic stance: the
  grouping is purely the human labels already in the saved comparison.
  A contradicting excerpt keeps its own confidence and band; the view
  shows which way the evidence points, it does not re-score it.
- No automatic claim extraction and no model-suggested stances are built
  in V10. Versioning records lineage; it does not summarise, merge or
  reconcile versions.
- No generic web search, no new network access, no source-file
  modification. Retrieval and history remain local-only and offline-first.

## Security and operational limitations

- Versioning is guarded by the parent checksum: a version request whose
  `parent_sha256` does not match the parent file on disk fails 409, so a
  stale editor cannot silently fork from a snapshot that changed under
  it. History re-verifies every link the same way, so a tampered or
  deleted ancestor is reported as a broken chain instead of silently
  presenting a shorter history.
- Parent paths go through the same prefix + filename checks as open
  (`artifacts/research/research-*.research.json` for projects,
  `research-plan-*.research.json` for plans); path traversal is refused
  with 403 and a missing parent with 404 on version, 409 on history.
- Diff and history validate each snapshot with the existing readers, so
  a corrupt or schema-tampered snapshot fails 422 exactly as open does.
  A snapshot whose optional version fields have the wrong type (for
  example a string `version`) is treated as corrupt, not defaulted.
- The disagreement view re-validates the whole comparison snapshot with
  the existing reader, which recomputes the report from the stored
  evidence and human review: a tampered stance, quote or count is still
  rejected with 422, and a pinned `sha256` that no longer matches fails
  409.
- Two versions branched from the same parent both take the next version
  number; the chain is a line per file, not a merge — there is no
  three-way merge and no conflict resolution in V10.
- The default retrieval stays lexical (hashed adapter); true semantic
  search still needs the opt-in Ollama/sentence-transformers adapter, and
  any claim about "semantic search" must say so.

## Verification and acceptance

```bash
python -m pytest -q tests/test_research_studio.py tests/test_research_plan.py \
  tests/test_research_comparison.py
python -m pytest -q tests/test_research_discovery.py tests/test_research_publishing.py \
  tests/test_research_ai.py tests/test_research_handoffs.py tests/test_research_acceptance.py \
  tests/test_research_portable.py tests/test_research_providers.py \
  tests/test_research_bibliography.py tests/test_research_studio_tools.py \
  tests/test_document_research.py
bandit automoto/research_studio.py automoto/research_plan.py automoto/research_comparison.py
```

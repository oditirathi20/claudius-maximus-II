# Bid Leveler — implementation spec and task breakdown

Status: implementation-ready task plan. This document is generated from the same
task list that seeds `~/AI/local_agents/tasks/tasks.json` as **T90–T149**.
The board is the execution source of truth; this file is the human/agent
readable spec.

Sources of truth, in order:

1. `PROJECT.md` §6.2 — required features.
2. `docs/bid_leveler.md` — component contract, five MCP tools, pipeline.
3. `docs/shared_infrastructure.md` — schemas, docstore, verifier, confidence,
   LLM wrapper, MCP conventions.
4. `docs/scenarios_and_data.md` — S1/S6/S8/S9, traps T1–T12, answer-key format,
   provenance rules.
5. `docs/eval_and_demo.md` — metrics, report, demo.

The current `agents/bid_leveler/` implementation is a **placeholder**. It maps
pre-written `rows` from `data/bids/*.json`, uses fake evidence strings such as
`"page 1, line 10"`, exposes seven tools instead of five, and never reads a real
bid PDF. This plan replaces it; it does not extend the shortcut.

## 1. Non-negotiable behaviour

- Exactly **five** MCP tools: `build_checklist`, `map_bid`, `level_bids`,
  `draft_clarifications`, `explain_ranking`.
- Red-flag detection is a pipeline stage folded into `findings`; it is **not**
  a sixth tool. `run_watchdog` is not part of this server; the Watchdog has its
  own server.
- 3–5 bids per job. Fewer than 3 or more than 5 is a structured input error.
- Every non-silent status/finding claim carries a verbatim quote and page that
  passes `common/verify.py`. A failed quote is dropped or downgraded to
  `unverified`; it never reaches the final result as fact.
- A silent row says so explicitly: evidence kind `silent_search`, with the
  page range searched. It is never an empty string or a fabricated quote.
- Assumed adders are labelled `source: assumption` (or a citation) and never
  presented as quoted facts.
- `unclear`/`conflicting` required rows produce `needs_human` and clarification
  questions; the system abstains instead of guessing.
- No Project Alpha/Beta trap quote, row answer, or ranking is embedded in a
  prompt, source file, or test fixture that the production code reads. Answers
  live only in `data/**/answer_key*.json` and the eval harness.
- Default model backend is the **OpenAI API key** already configured in
  `.env` (`KAYA_LLM_PROVIDER=openai`, `OPENAI_API_KEY`). A local
  OpenAI-compatible server (llama.cpp) is opt-in and must pass the same tests.

## 2. Input and output contract

### Inputs

```json
{
  "job_id": "job-001",
  "spec_doc_ids": ["26_13_00_switchgear.pdf"],
  "bid_doc_ids": ["bidA.pdf", "bidB.pdf", "bidC.pdf"],
  "equipment_type": "switchgear",
  "budget": {"amount": 1200000, "currency": "USD"},
  "need_by": "2027-03-15",
  "assumptions": null
}
```

- `spec_doc_ids`/`bid_doc_ids` are paths relative to the project directory
  (`KAYA_PROJECT_DIR`, default `data/project_alpha`) or absolute paths; they are
  resolved once and persisted as `doc_id`s.
- `budget` and `need_by` are optional.
- `assumptions` is optional; when omitted, load the equipment-type
  `assumptions.yaml`. A caller-supplied list replaces it and is echoed in the
  result with its source.
- `equipment_type` selects the baseline YAML by file name; no Python module or
  hard-coded map is required to add a type.

### Output envelope

`BidLevelerResult` must contain exactly the keys in `docs/bid_leveler.md` §2.
Do not rename them for internal convenience.

```json
{
  "checklist": [
    {"row_id": "r-014", "label": "Startup and commissioning",
     "source": "baseline", "required": true}
  ],
  "matrix": {
    "bidA": {
      "r-014": {
        "status": "included",
        "evidence": [{"doc_id": "bidA.pdf", "page": 3,
                      "quote": "Startup and commissioning is included.",
                      "verified": true, "kind": "verbatim"}],
        "confidence": 0.93
      }
    }
  },
  "findings": [],
  "repriced": [
    {"bid": "bidA", "quoted": 1050000,
     "adders": [{"row_id": "r-014", "amount": 42000,
                 "assumption": "4% of equipment price",
                 "source": "assumption"}],
     "leveled_total": 1092000, "currency": "USD"}
  ],
  "ranking_before": ["bidB", "bidA", "bidC"],
  "ranking_after": ["bidA", "bidC", "bidB"],
  "recommendation": {
    "bid": "bidA",
    "reasons": ["Lowest leveled total after pricing two exclusions."],
    "needs_human": false
  },
  "clarification_questions": {"bidB": ["Is commissioning included?"]}
}
```

Additional internal fields (`job_id`, `checklist_id`, `status_counts`,
`assumptions_used`, `run_meta`) may exist in the persisted result and MCP
wrapper, but the `result` object above is what the Conductor consumes.

## 3. MCP tools

All five take/return Pydantic-validated JSON. Errors are structured
`{"error": {"code": "...", "message": "...", "details": {...}}}` — never a
stack trace. Each tool has a one-line purpose that the Conductor can route on.

### `build_checklist(job_id, spec_doc_ids, equipment_type)`

Loads the baseline YAML, extracts project-specific requirements from every spec
document, verifies every extraction quote, de-duplicates against baseline rows,
assigns stable row ids, persists the checklist, and returns:

```json
{"job_id": "job-001", "checklist_id": "cl-<hash>", "checklist": [...]}
```

### `map_bid(job_id, bid_doc_id, checklist_id)`

Loads the persisted checklist, reads the bid through `common/docstore.py`, maps
every required row, verifies every quote, detects silent rows, and returns:

```json
{"job_id": "job-001", "bid_id": "bidA", "matrix": {...},
 "needs_human": false, "status_counts": {"included": 15, "excluded": 2}}
```

### `level_bids(job_id, bid_ids, assumptions?)`

Maps are required to exist for every bid. Extracts commercial terms, runs the
red-flag pass, re-prices deterministically, ranks before/after, recommends, and
returns `repriced`, `findings`, both rankings, and `recommendation`.

### `draft_clarifications(job_id, bid_id)`

Uses the persisted matrix and the bid text to draft questions for every
`unclear`/`excluded`/`conflicting` row. Each question names the row and quotes
the exact wording when one exists. Returns
`{"job_id", "bid_id", "questions": [{"row_id", "question", "evidence"}]}`.

### `explain_ranking(job_id)`

Returns a human-readable explanation built from persisted repricing, findings,
and evidence links. No model call is required; it must never introduce a claim
that is not in the result. Returns `{"job_id", "explanation", "evidence": []}`.

Document one real example call per tool in `agents/bid_leveler/README.md`.

## 4. Pipeline

1. **Ingest** spec and bids with `common/docstore.py`. Record page count, empty
   pages, and whether text extraction looks scanned. OCR fallback only when
   configured; otherwise the affected pages are `needs_human`.
2. **Baseline checklist** from
   `agents/bid_leveler/checklist_baseline/<equipment_type>.yaml`.
3. **Spec rows** extracted as atomic requirements: ratings, standards,
   certifications, accessories, testing, documentation, spare parts, warranty,
   delivery, payment, validity, escalation. Each row keeps its supporting
   spec quote/page.
4. **Map each bid** row by row. Retrieval narrows pages with
   `docstore.search`, then one structured LLM call per row (or a bounded
   batch). The model returns status, quote, page, and confidence. Code verifies
   the quote; a failed quote is retried once, then the row is `unclear` with
   `needs_human`. No page hit produces `silent_search` evidence listing the
   searched range.
5. **Commercial extraction** deterministically parses the cover letter, price
   table, clarifications/exceptions, and terms: price, currency, Incoterms,
   freight, taxes/duties, validity date, payment milestones, escalation,
   warranty, lead time, partial shipment.
6. **Red-flag pass** combines deterministic rules with one LLM pass over the
   exceptions/clarifications/fine-print pages. Outputs `Finding` objects:
   hidden exclusions, “by others”/N.I.C./allowance/TBD/subject-to, FOB vs
   delivered, short validity, escalation, short warranty, late lead time
   (including testing), front-loaded payment, cross-page contradictions.
7. **Re-pricing** is deterministic. For every required row mapped
   `excluded`/`unclear`, apply the matching assumption(s). Allowed amount types:
   percent of quoted price, lump sum, per-unit × quantity. Never infer an adder
   without an explicit assumption row. Recompute in a common currency using an
   explicit FX assumption when needed.
8. **Ranking** before (quoted base price) vs after (leveled total), with stable
   tie-breaking and flip detection.
9. **Recommendation** names a bid only when the leveled comparison is valid;
   otherwise it returns `needs_human` with reasons. It never averages bids and
   never auto-awards through an `unclear`/`conflicting` required row.
10. **Clarifications** for every remaining unclear/excluded/conflicting row.

## 5. Trust and evidence rules

- `common.verify.verify()` is the only authority on a quote. Mapping and
  red-flag code call it before accepting model output.
- Normalization: case, whitespace, line-break hyphenation, smart quotes/dashes.
  No paraphrase acceptance; fuzzy matching only if explicitly enabled and
  marked `fuzzy=True`.
- Evidence shape: `{doc_id, page, quote, verified, kind}` where `kind` is
  `verbatim` or `silent_search`. Silent evidence also has
  `pages_searched: [start, end]` and a human-readable rationale.
- `Finding` objects come from `common/schemas.py`; status is `verified`,
  `unverified`, or `needs_human`; confidence is 0–1.
- Confidence combines model score, verifier result, and deterministic rule hits
  via `common/confidence.py`. Verifier failure caps confidence below the
  abstention threshold. Default threshold `CONFIDENCE_THRESHOLD=0.6`.
- Any required row that stays `unclear`/`conflicting`, any unverified finding,
  and any tie for the lowest leveled total forces `needs_human=true`.
- Provenance: every quote in an answer key must verify against the cited page
  before the system is run. Tests enforce this.

## 6. Model backends and configuration

Default (no extra setup): `KAYA_LLM_PROVIDER=openai`, `KAYA_MODEL=gpt-4o-mini`,
`OPENAI_API_KEY` from `.env`. This is what `run.sh`, tests and the demo use
unless a task explicitly runs the local backend.

Local, opt-in:

```bash
# llama.cpp server exposing an OpenAI-compatible API
llama-server -m /path/to/model.gguf --port 8080 --ctx-size 8192
export KAYA_LLM_PROVIDER=local
export KAYA_LOCAL_BASE_URL=http://127.0.0.1:8080/v1
export KAYA_LOCAL_MODEL=local-model
# KAYA_LOCAL_API_KEY is optional (llama.cpp usually accepts any value)
```

Requirements:

- `common/llm.py` is the only model entry point for both providers.
- JSON/structured output, one re-ask on invalid JSON, retries, timeout, disk
  cache, token/latency/cost logging all behave identically across providers.
- Cache keys include provider, base URL and model so local and cloud results
  never collide.
- Local calls record `cost_usd=0.0` unless `KAYA_LOCAL_PRICE_IN/OUT` is set.
- Both backends must pass the same mapper/spec-extraction contract tests; the
  tests use a stub server or `set_fake` and do not require a running model.
- A live smoke test is documented but not part of CI.

## 7. Edge cases that must be explicitly handled

| Case | Required handling |
|---|---|
| Base scope plus separately priced options | Extract base and options; level the base scope, list options separately, never silently add options. |
| Alternates | Keep alternate prices distinct from the base quote; a recommendation may prefer the base or a named alternate only with a stated reason. |
| Unit price vs lump sum | Multiply unit price by quantity from the price table; flag ambiguous quantities. |
| Currency differences | Preserve quoted currency; convert only with an explicit FX assumption; label it. |
| Missing/scanned pages | OCR if configured; otherwise affected rows are `unclear`/`needs_human`, never silent “not mentioned”. |
| Different spec revision | Detect and report as a finding; do not map against the wrong revision silently. |
| Tied leveled totals | Stable deterministic order for display, but recommendation is `needs_human` when the lowest total ties. |
| 3–5 bids | Enforce at the tool boundary; return a structured error otherwise. |
| Duplicate assumption rows | Schema loader rejects duplicate `(row_id, selector)` pairs; one selector applies per bid. |
| No matching assumption | The row stays unpriced and the result says so; never invent an adder. |

## 8. Data and answer-key requirements

Write the answer key **before** running the system. The key is the only place
that may contain trap answers.

- `data/project_alpha/spec/26_13_00_switchgear.pdf` is the S1 spec.
- `data/project_alpha/bids/` must contain real PDFs (generated from
  `data/sources/` via `data/build_documents.py`) for bidA, bidB, bidC; D/E for
  S9; a vague bid for S6.
- `data/project_beta/spec/chiller_spec.txt` exists; Beta bids and key are built
  for S8 with a different equipment type and wording.
- S1 must plant T1 and T2 in one cheap bid, plus distribution of T6–T9 and
  T11–T12 across the three bids, with exact page/quote entries.
- S9 has five bids with overlapping and distinct exclusions.
- S6 has vague wording (“commissioning as required”, “subject to site
  conditions”) and expects abstention plus questions that quote the wording.
- `data/PROVENANCE.md` records how every document was made, the date, the
  author, and that synthetic bids are synthetic.
- Answer keys use the `docs/scenarios_and_data.md` §4 format and include
  `expected_rankings.before/after`.
- A validation test verifies every answer-key quote against its cited PDF page
  before any eval run.

## 9. Test and eval gates

Unit/integration (all must pass):

- `tests/test_bid_models.py` — schemas, required keys, serialization.
- `tests/test_llm_local.py` — local/cloud parity, cache keys, errors.
- `tests/test_checklist_baseline.py` — YAML schema, unique ids, both types.
- `tests/test_spec_extract.py` — atomic rows, verified quotes, dedupe.
- `tests/test_mapper.py` — statuses, silent evidence, failed quote handling,
  no Alpha facts in prompts.
- `tests/test_redflags.py` — one test per trap family, evidence verified.
- `tests/test_commercial.py` — dates, terms, currency, base vs options.
- `tests/test_pricing.py` — adder types, currency, unit price, ties, rounding.
- `tests/test_ranking.py` — before/after, flip, tie -> needs_human.
- `tests/test_clarifications.py` — exact wording quoted, no invented facts.
- `tests/test_bid_pipeline.py` — 3–5 bids in one call, exact result keys.
- `tests/test_bid_mcp.py` — exactly five tools; separate stdio client call.
- `tests/test_bid_data.py` — answer-key quotes verify; PDFs exist.
- `tests/test_bid_leveler_dod.py` — S1 flip end to end; zero fabricated
  citations; assumptions labelled.

Eval gates (`eval/run_eval.py`):

- S1: T1 and T2 found with verified quotes; ranking changes as keyed.
- S1/S9: all planted exclusions found; fabricated citations = 0.
- S6: abstains; questions quote the vague wording.
- S8: Beta recall within the agreed margin of Alpha with no Alpha facts.
- Report includes trap recall, false positives/doc, fabricated citations,
  verifier rejection rate, calibration, ranking correctness, cost, latency,
  generalization — real numbers only.

## 10. Open questions / assumptions

These are **assumptions** until a task is questioned with evidence:

1. The default comparison currency is USD; non-USD bids require an explicit FX
   assumption. If the team wants a different base currency, change it in the
   assumptions file and record the decision.
2. Baseline YAMLs are the only source of generic rows; new equipment types are
   new YAML files, not code branches.
3. `KAYA_PROJECT_DIR` points at the project whose `bids/` and `spec/` are used.
   The Conductor passes absolute doc paths if it needs another project.
4. OCR is optional because the synthetic documents are text PDFs. Scanned-page
   handling must still fail safe (abstain), not guess.
5. Local model quality is not assumed; the local backend is a supported runtime,
   but eval numbers are reported separately per model.
6. The answer keys are written by the team and reviewed by a second person; the
   system never reads them during a normal run.

## 11. Task index (T90–T149)

| ID | Phase | Task | Depends on |
|---|---|---|---|
| T90 | Foundations | Freeze Bid Leveler scope in docs/decisions.md | — |
| T91 | Foundations | Add opt-in local OpenAI-compatible backend to common/llm.py | T90 |
| T92 | Foundations | Document local backend and add scripts/llm_smoke.py | T91 |
| T93 | Foundations | Prove local/cloud parity and cache isolation in tests | T91 |
| T94 | Schemas and state | Create Bid Leveler domain models in models.py | — |
| T95 | Schemas and state | Build result envelope and needs_human aggregation | T94 |
| T96 | Schemas and state | Persist Bid Leveler state per job | T94 |
| T97 | Schemas and state | Stable checklist and row id allocation | T94, T96 |
| T98 | Schemas and state | Centralize evidence and assumption-label rules | T94 |
| T99 | Checklists and spec extraction | Validate baseline checklist YAML with a loader | T94 |
| T100 | Checklists and spec extraction | Rewrite switchgear baseline checklist YAML | T99 |
| T101 | Checklists and spec extraction | Rewrite chiller baseline checklist YAML | T99 |
| T102 | Checklists and spec extraction | Extract project-specific requirements from the spec with an LLM | T94, T98 |
| T103 | Checklists and spec extraction | Deduplicate and verify spec rows across documents | T102, T97 |
| T104 | Checklists and spec extraction | Implement build_checklist orchestration and persistence | T100, T101, T103, T96 |
| T105 | Scenario data and answer keys | Author S1 bid source text for bidA/bidB/bidC | — |
| T106 | Scenario data and answer keys | Build S1 bid PDFs from source text | T105 |
| T107 | Scenario data and answer keys | Write S1 answer key BEFORE any system run | T106 |
| T108 | Scenario data and answer keys | Add bidD and bidE for the five-bid S9 scenario | T106 |
| T109 | Scenario data and answer keys | Write S9 five-bid answer key | T108, T107 |
| T110 | Scenario data and answer keys | Author S6 ambiguous bid and answer key | T106 |
| T111 | Scenario data and answer keys | Author held-out Project Beta chiller bids and key | T105, T101 |
| T112 | Scenario data and answer keys | Record provenance for every bid document | T106, T108, T110, T111 |
| T113 | Scenario data and answer keys | Add data validation tests for PDFs and answer keys | T107, T109, T110, T111, T112 |
| T114 | Commercial terms and red flags | Implement commercial term and date parsing | T94 |
| T115 | Commercial terms and red flags | Extract commercial terms from each bid | T114 |
| T116 | Commercial terms and red flags | Rewrite deterministic red-flag rules | T98, T115 |
| T117 | Commercial terms and red flags | Add the LLM red-flag pass over exceptions and fine print | T115, T98 |
| T118 | Commercial terms and red flags | Detect contradictions across bid pages | T115 |
| T119 | Commercial terms and red flags | Apply confidence and abstention to bid rows and findings | T98 |
| T120 | Commercial terms and red flags | Prove planted-trap recall on S1 and S9 | T113, T116, T117, T118 |
| T121 | Bid mapping | Implement page retrieval for checklist-row mapping | T104, T98 |
| T122 | Bid mapping | Map each row with structured LLM output and verification | T121, T119 |
| T123 | Bid mapping | Emit explicit silent-search evidence | T122, T98 |
| T124 | Bid mapping | Enforce status semantics and conflicting rows | T122, T118, T119 |
| T125 | Bid mapping | Implement the map_bid MCP function against persisted checklists | T104, T122, T96, T123, T124 |
| T126 | Re-pricing | Redesign assumptions YAML with selectors and no duplicates | T99 |
| T127 | Re-pricing | Rewrite deterministic re-pricing engine | T126, T94 |
| T128 | Re-pricing | Handle currencies and explicit FX assumptions | T127, T115 |
| T129 | Re-pricing | Separate base scope, options and alternates | T115, T127 |
| T130 | Re-pricing | Support unit-price versus lump-sum pricing | T127, T115 |
| T131 | Re-pricing | Implement stable tie handling and cent rounding | T127 |
| T132 | Ranking and clarification | Rewrite ranking before/after with flip detection | T127 |
| T133 | Ranking and clarification | Implement recommendation policy and reasons | T132, T116, T119, T131 |
| T134 | Ranking and clarification | Rewrite clarification drafting from persisted maps | T122, T98 |
| T135 | Ranking and clarification | Implement explain_ranking from persisted results | T132, T133 |
| T136 | Pipeline, MCP and Conductor | Implement the end-to-end Bid Leveler pipeline runner | T104, T125, T116, T117, T127, T132, T133, T134, T135 |
| T137 | Pipeline, MCP and Conductor | Expose exactly the five spec MCP tools with structured errors | T136 |
| T138 | Pipeline, MCP and Conductor | Register the five tools on the FastMCP server and test a separate client | T137 |
| T139 | Pipeline, MCP and Conductor | Add a CLI entry point for one-shot Bid Leveler runs | T136 |
| T140 | Pipeline, MCP and Conductor | Wire the Bid Leveler into the Conductor through real MCP calls | T138 |
| T141 | Pipeline, MCP and Conductor | Handle budget, need-by and 3-5 bid validation end to end | T136, T115 |
| T142 | Eval, docs and acceptance | Implement Bid Leveler eval metrics | T136, T113 |
| T143 | Eval, docs and acceptance | Run eval S1/S6/S8/S9 and write eval/report.md | T142, T109, T110, T111 |
| T144 | Eval, docs and acceptance | Add a zero-fabricated-citation gate | T143, T98 |
| T145 | Eval, docs and acceptance | Write Bid Leveler usage docs with five tool examples | T136, T138, T143, T112 |
| T146 | Eval, docs and acceptance | Add a deterministic S1 demo script | T136, T139 |
| T147 | Eval, docs and acceptance | Remove placeholder paths and stale Bid Leveler tests | T136, T143 |
| T148 | Eval, docs and acceptance | Add the Bid Leveler definition-of-done test | T143, T144, T140, T138, T141 |
| T149 | Eval, docs and acceptance | Final full-suite and eval gate for Bid Leveler | T145, T146, T147, T148 |

## 12. Running

```bash
cd /home/denver/Projects/hackthon
.venv/bin/python -m agents.bid_leveler.server          # MCP server (stdio)
.venv/bin/python -m agents.bid_leveler.pipeline \
  --project data/project_alpha \
  --spec spec/26_13_00_switchgear.pdf \
  --bids bids/bidA.pdf bids/bidB.pdf bids/bidC.pdf \
  --equipment switchgear --need-by 2027-03-15
.venv/bin/python eval/run_eval.py --scenario S1
```

Local-model run: export the four `KAYA_*` variables in §6, then run the same
commands. The result JSON and `eval/report.md` must state which model produced
the numbers.

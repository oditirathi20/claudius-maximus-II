# Bid Leveler — spec (Person B)

MCP server. Problem from Kaya's brief: teams compare dozens of bids by hand, and one missed exclusion can cost weeks and millions. Bids for the same package almost never cover identical scope, so the cheapest number is often not the cheapest bid.

## 1. Purpose
Map every vendor bid onto a common scope checklist, find hidden exclusions and commercial red flags with verbatim evidence, re-price all bids onto the same scope, and show how the ranking changes.

## 2. Inputs and outputs
**Input:** spec section(s), 3 to 5 bids (PDF/text), equipment type, optional budget and need-by date, optional adder assumptions.
**Output (envelope `result`):**
```json
{
  "checklist": [{"row_id": "r-014", "label": "Startup and commissioning", "source": "baseline|spec", "required": true}],
  "matrix": {"bidA": {"r-014": {"status": "included", "evidence": [...], "confidence": 0.9}}},
  "findings": [ /* Finding[], see shared_infrastructure.md */ ],
  "repriced": [{"bid": "bidA", "quoted": 1050000, "adders": [{"row_id":"r-014","amount":42000,"assumption":"4% of equipment price"}], "leveled_total": 1092000}],
  "ranking_before": ["bidB", "bidA", "bidC"],
  "ranking_after": ["bidA", "bidC", "bidB"],
  "recommendation": {"bid": "bidA", "reasons": ["..."], "needs_human": false},
  "clarification_questions": {"bidB": ["Is commissioning included?"]}
}
```

## 3. MCP tools
| Tool | Purpose |
|---|---|
| `build_checklist(job_id, spec_doc_ids, equipment_type)` | baseline + spec-derived rows |
| `map_bid(job_id, bid_doc_id, checklist_id)` | per-row included/excluded/unclear/conflicting with evidence |
| `level_bids(job_id, bid_ids, assumptions?)` | re-price, rank before/after, recommend |
| `draft_clarifications(job_id, bid_id)` | questions for the vendor about unclear/excluded rows |
| `explain_ranking(job_id)` | human-readable reasoning with evidence links |

## 4. Pipeline
1. **Ingest** bids via `common/docstore.py` (page-indexed text).
2. **Baseline checklist** from `checklist_baseline/<equipment_type>.yaml`.
3. **Spec rows** from the spec: extract requirements (ratings, standards, accessories, certifications, testing, documentation) as additional rows.
4. **Map each bid** to each row. LLM reads relevant pages and returns status + quote + page; code verifies the quote (`verify.py`).
5. **Red-flag pass** (LLM + rules): "by others", "excluded", allowances, "subject to", assumption/clarification paragraphs, conflicting statements across pages.
6. **Commercial extraction** (deterministic parsing where possible): price, freight terms, taxes, validity date, payment terms, escalation clauses, warranty, lead time, partial shipment.
7. **Re-pricing** (`pricing.py`, deterministic): for each excluded/unclear required row, add an adder from the assumptions table; totals recomputed. Every adder labelled with its assumption; user can edit assumptions.
8. **Ranking** before vs after leveling; recommendation with reasons.
9. **Clarifications** for rows that remain unclear.

## 5. Baseline checklist (switchgear example, YAML)
Freight/delivery terms; installation; startup and commissioning; factory acceptance testing; site acceptance testing support; spare parts; training; O&M manuals and documentation; warranty length and scope; taxes/duties; price validity; payment terms; escalation/surcharge clauses; partial shipment; lead time; accessories named in spec; required certifications.
Keep one YAML per equipment type so a second type (e.g. chiller) is just a new file.

## 6. Red flags to detect
- Exclusion hidden in clarifications/assumptions/exceptions paragraphs
- "By others", "N.I.C.", "allowance", "TBD", "subject to"
- Freight FOB factory vs delivered
- Price validity shorter than expected award window
- Escalation clauses, surcharges
- Warranty shorter than spec
- Lead time later than need-by (or ignores testing duration)
- Payment terms heavily front-loaded
- Contradictions between summary page and detail pages

## 7. Statuses and confidence
Row status: `included | excluded | unclear | conflicting`. Evidence required for every status except `unclear`-because-silent (then evidence is "searched pages X-Y, no mention", marked clearly). Confidence blends model score, verifier result, and rule hits. Below threshold -> `needs_human`.

## 8. Adder assumptions
Stored in `assumptions.yaml`, e.g. commissioning = % of equipment price, freight = % or lump sum by weight class, with a `source` field: `"assumption"` or a citation. **Never present an assumed adder as a quoted fact.** The UI and the report always label them.

## 9. Edge cases
- Bid gives price only for a base scope and lists options separately
- Alternate/option pricing
- Unit price vs lump sum
- Currency differences
- Missing pages / scanned PDF (OCR fallback or `needs_human`)
- Bid answers a different spec revision
- Tied totals after leveling

## 10. Tests
- `test_pricing.py`: adders and totals
- Evidence verification on every quote
- Planted-trap recall (traps 1, 2, 6, 7, 8, 9, 10 in `scenarios_and_data.md`)
- Re-ordering test: ranking changes when a known exclusion is priced

## 11. Definition of done
- 3-5 bids processed end to end in one call
- Hidden-exclusion scenario flips the ranking and shows why
- Every claim has verified evidence; zero fabricated quotes in eval
- Assumptions clearly labelled; recommendation explains itself
- Runs as an MCP server and is callable from a separate client

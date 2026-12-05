# PROVENANCE

How every bid document was made or sourced. Update as data files are added.

**Synthetic disclosure: every file listed below is synthetic.** All are
written from scratch for this project by the unattended task-runner
(Claude) under the hackathon task assignments; vendors, projects,
part numbers and prices are fictional. No file is copied from any real
client, and no confidential data is used. No public source or licence
applies to any of these files.

Rules: docs/scenarios_and_data.md §1, §6 (write the key before running;
no built-in answers). Exact answer quotes live **only** in
`data/project_alpha/answer_key.json` (S1, S6, S9) and
`data/project_beta/answer_key.json` (S8) — they are not repeated in this
file and not present in any production code or prompt.

Sources are in `data/sources/`; rebuild with `python data/build_documents.py`.

## Delivery watch set (S3, S10)
| File | How produced | Public source / licence | Date | Checked by |
|---|---|---|---|---|
| project_alpha/po_schedule/pos.csv, schedule.csv | Synthetic, written by us with Claude; fictional vendors | none | 2026-12-04 | pending |
| project_alpha/events/s3_silent_vendor.json, s10_slip_chain.json | Synthetic scripted events | none | 2026-12-04 | pending |
## Trap distribution (high level)

- **S1 (3 bids, Alpha):** `bidB.pdf` is the cheapest and carries the two
  planted exclusions — T1 (startup/commissioning excluded, adder
  commissioning) and T2 (FOB factory, adder freight) — plus T6 (short
  price validity, risk) and T11 (front-loaded payment, commercial flag).
  `bidA.pdf` is mid-priced and complete: T7 (long lead time, risk), T8
  (short warranty, deviation). `bidC.pdf` is highest: T9 (spare parts
  only as an allowance, exclusion), T12 (escalation clause, commercial
  flag).
- **S9 (5 bids, Alpha):** carries the S1 traps on A–C and adds
  `bidD.pdf`: T13 (spare-parts provision, exclusion), T14 (training
  excluded, exclusion), T15 (50% advance, commercial flag);
  `bidE.pdf`: T16 (a named substitution presented as compliant,
  needs_human), T17 (SAT support excluded, exclusion), T18 (longer
  warranty period, deviation).
- **S6 (abstention, Alpha):** `bid_ambiguous.pdf` words every key row
  vaguely (T19–T24); expected outcome is `unclear` / `needs_human`, not
  a confident included/excluded guess.
- **S8 (3 bids, Beta, held out):** `bidB.pdf` is cheapest and carries
  planted exclusions — T25 (commissioning), T26 (FOB factory),
  T27 (spare parts/consumables) — plus T28 (30-day validity, risk) and
  T29 (50% advance, commercial flag). `bidA.pdf`: T30 (12-month
  warranty, deviation), T31 (spare-parts allowance, exclusion),
  T32 (a substitution clause, needs_human). `bidC.pdf`: T33 (480-ton
  rated capacity vs 500-ton spec, deviation), T34 (26-week lead time,
  risk), T35 (copper escalation, commercial flag).
- **S2 (submittals, Alpha):** `subA.pdf` plants T3 (kVA vs kW) and T4
  (seismic qualification missing); `subB.pdf` plants T5 ("as an equal"
  substitution), T10 (conflicting main-bus ratings), a short warranty
  and tin-plated bus.
- **No-cross-contamination:** Beta (S8) reuses no Alpha quote, row id,
  vendor name or ranking; it is keyed against the chiller baseline
  (`c-NNN` rows), not the Alpha switchgear rows.

## project_alpha — spec

| File | How produced | Date | Author |
|---|---|---|---|
| data/sources/project_alpha/spec/26_13_00_switchgear.txt | Synthetic, hand-written three-part spec (Part 1 General / Part 2 Products / Part 3 Execution) modelled on the real 26 13 00 low-voltage switchgear format; fictional Project Alpha; `---PAGE---` page markers | 2026-12-04 | task-runner (Claude), S2 sample data (commit 8af49a8) |
| data/project_alpha/spec/26_13_00_switchgear.pdf | Built from the source above with PyMuPDF (early `build_documents.py` lineage); every source line is present in the extracted PDF text (verified) | 2026-12-04 | task-runner (Claude), commit 8af49a8 |
| data/project_alpha/spec/switchgear_spec.txt | Second, short variant of the switchgear spec text (31 content lines, mostly different wording); not the source of the built PDF; kept next to the built spec for reference | 2026-12-05 | task-runner (Claude) |

## project_alpha — bids

| File | How produced | Date | Author |
|---|---|---|---|
| data/sources/project_alpha/bids/bidA.txt | Synthetic, hand-written 5-page bid (cover letter, price table, scope, clarifications/technical, terms); fictional vendor; mid-priced with the most complete scope; plants T7 (lead time), T8 (short warranty) | 2026-12-05 | task-runner (Claude), task T105 |
| data/sources/project_alpha/bids/bidB.txt | Synthetic, hand-written 5-page bid; fictional vendor; cheapest; plants T1 (commissioning excluded) and T2 (FOB factory) in the clarifications section, plus T6 (short validity), T11 (front-loaded payment) | 2026-12-05 | task-runner (Claude), task T105 |
| data/sources/project_alpha/bids/bidC.txt | Synthetic, hand-written 5-page bid; fictional vendor; highest price; plants T9 (spare-parts allowance), T12 (escalation clause) | 2026-12-05 | task-runner (Claude), task T105 |
| data/sources/project_alpha/bids/bidD.txt | Synthetic, hand-written 5-page bid; fictional vendor, different section names from A–C; plants T13 (spare-parts provision), T14 (training excluded), T15 (50% advance) | 2026-12-05 | task-runner (Claude), task T108 |
| data/sources/project_alpha/bids/bidE.txt | Synthetic, hand-written 5-page bid; fictional vendor, different layout from A–D; plants T16 (named substitution presented as compliant), T17 (SAT support excluded), T18 (longer warranty) | 2026-12-05 | task-runner (Claude), task T108 |
| data/sources/project_alpha/bids/bid_ambiguous.txt | Synthetic, hand-written 5-page bid for the S6 abstention test; fictional vendor; every key row uses deliberately vague wording; plants T19–T24 (expected outcome: needs_human, no confident guess) | 2026-12-05 | task-runner (Claude), task T110 |

## project_alpha — bid PDFs

| File | How produced | Date | Author |
|---|---|---|---|
| data/project_alpha/bids/bidA.pdf | Built from the source above with `.venv/bin/python data/build_documents.py` (PyMuPDF, one `---PAGE---` per PDF page); all source lines present in extracted text; scenario S1/S9, traps T7, T8 | 2026-12-05 | task-runner (Claude), task T106 |
| data/project_alpha/bids/bidB.pdf | Built from the source above, same builder; all source lines present in extracted text; scenarios S1/S9, traps T1, T2, T6, T11 | 2026-12-05 | task-runner (Claude), task T106 |
| data/project_alpha/bids/bidC.pdf | Built from the source above, same builder; all source lines present in extracted text; scenarios S1/S9, traps T9, T12 | 2026-12-05 | task-runner (Claude), task T106 |
| data/project_alpha/bids/bidD.pdf | Built from the source above, same builder; all source lines present in extracted text; scenario S9, traps T13, T14, T15 | 2026-12-05 | task-runner (Claude), task T108 |
| data/project_alpha/bids/bidE.pdf | Built from the source above, same builder; all source lines present in extracted text; scenario S9, traps T16, T17, T18 | 2026-12-05 | task-runner (Claude), task T108 |
| data/project_alpha/bids/bid_ambiguous.pdf | Built from the source above, same builder; all source lines present in extracted text; scenario S6, traps T19–T24 (abstention) | 2026-12-05 | task-runner (Claude), task T110 |

## project_alpha — submittals (S2)

| File | How produced | Date | Author |
|---|---|---|---|
| data/project_alpha/submittals/subA.pdf | Synthetic, built with PyMuPDF (S2 sample data); fictional vendor (Northgate Switchgear Co.); plants T3 (kVA vs kW), T4 (seismic qualification missing) | 2026-12-04 | task-runner (Claude), commit 8af49a8 |
| data/project_alpha/submittals/subB.pdf | Synthetic, built with PyMuPDF (S2 sample data); fictional vendor (Voltline Systems); plants T5 ("as an equal" substitution), T10 (conflicting main-bus ratings), short warranty, tin-plated bus | 2026-12-04 | task-runner (Claude), commit 8af49a8 |
| data/project_alpha/submittals/subA.txt | Early draft submittal text; does **not** match the built PDF (different fictional vendor); kept for history | 2026-12-05 | task-runner (Claude) |
| data/project_alpha/submittals/subB.txt | Early draft submittal text; does **not** match the built PDF (different fictional vendor); kept for history | 2026-12-05 | task-runner (Claude) |
| data/project_alpha/submittals/subambiguous.txt | Draft submittal text with intentionally ambiguous rows (fictional "Unknown Vendor"); no matching built PDF in tree | 2026-12-05 | task-runner (Claude) |

## project_beta — spec

| File | How produced | Date | Author |
|---|---|---|---|
| data/project_beta/spec/chiller_spec.txt | Synthetic, hand-written 500-ton chiller specification (AHRI 550/590, ASHRAE 90.1, AHRI/UL/CE certification, FAT and SAT, as-built/O&M deliverables); held-out equipment type for the S8 generalization test | 2026-12-05 | task-runner (Claude) |

## project_beta — bids

| File | How produced | Date | Author |
|---|---|---|---|
| data/sources/project_beta/bids/bidA.txt | Synthetic, hand-written 5-page chiller bid (transmittal, commercial proposal, technical proposal, qualifications/certifications/testing, terms); fictional vendor (ArctiQ Thermal Systems); plants T30 (12-month warranty), T31 (spare-parts allowance), T32 (a substitution clause) | 2026-12-05 | task-runner (Claude), task T111 |
| data/sources/project_beta/bids/bidB.txt | Synthetic, hand-written 5-page chiller bid (cover letter, offer summary, scope of supply, exclusions and conditions, terms); fictional vendor (Meridian Cooling Technologies); cheapest; plants T25 (commissioning excluded), T26 (FOB factory), T27 (spare parts excluded), T28 (30-day validity), T29 (50% advance) | 2026-12-05 | task-runner (Claude), task T111 |
| data/sources/project_beta/bids/bidC.txt | Synthetic, hand-written 5-page chiller bid (transmittal, pricing, technical data, assumptions and exclusions, conditions of offer); fictional vendor (Northstar Refrigeration Corp.); plants T33 (480-ton rated capacity), T34 (26-week lead time), T35 (copper escalation) | 2026-12-05 | task-runner (Claude), task T111 |

## project_beta — bid PDFs

| File | How produced | Date | Author |
|---|---|---|---|
| data/project_beta/bids/bidA.pdf | Built from the source above with `.venv/bin/python data/build_documents.py` (PyMuPDF); all source lines present in extracted text; scenario S8, traps T30, T31, T32 | 2026-12-05 | task-runner (Claude), task T111 |
| data/project_beta/bids/bidB.pdf | Built from the source above, same builder; all source lines present in extracted text; scenario S8, traps T25, T26, T27, T28, T29 | 2026-12-05 | task-runner (Claude), task T111 |
| data/project_beta/bids/bidC.pdf | Built from the source above, same builder; all source lines present in extracted text; scenario S8, traps T33, T34, T35 | 2026-12-05 | task-runner (Claude), task T111 |

---

Sources are in `data/sources/`; rebuild all bid PDFs with
`.venv/bin/python data/build_documents.py` (run from the repo root).
Answer keys: `data/project_alpha/answer_key.json`,
`data/project_beta/answer_key.json` (written before any system run).

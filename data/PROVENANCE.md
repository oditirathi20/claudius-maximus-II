# PROVENANCE

How every document was made or sourced. Update as data files are added.
All bids and submittals are synthetic unless stated otherwise.
Rules: docs/scenarios_and_data.md §1, §6.

| File | How produced | Public source / licence | Date | Checked by |
|---|---|---|---|---|
| _(none yet — synthetic docs to be built in the order in docs/scenarios_and_data.md §5)_ | | | | |

## Compliance set (S2)
| File | How produced | Public source / licence | Date | Checked by |
|---|---|---|---|---|
| project_alpha/spec/26_13_00_switchgear.pdf | Synthetic, written by us with Claude; three-part spec layout. Companies and products are fictional | none | 2026-12-04 | pending |
| project_alpha/submittals/subA.pdf | Synthetic; traps T3, T4 | none | 2026-12-04 | pending |
| project_alpha/submittals/subB.pdf | Synthetic; traps T5, T10, short warranty, tin-plated bus | none | 2026-12-04 | pending |

Sources are in `data/sources/`; rebuild with `python data/build_documents.py`.

## Delivery watch set (S3, S10)
| File | How produced | Public source / licence | Date | Checked by |
|---|---|---|---|---|
| project_alpha/po_schedule/pos.csv, schedule.csv | Synthetic, written by us with Claude; fictional vendors | none | 2026-12-04 | pending |
| project_alpha/events/s3_silent_vendor.json, s10_slip_chain.json | Synthetic scripted events | none | 2026-12-04 | pending |

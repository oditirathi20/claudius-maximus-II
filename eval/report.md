# Evaluation report

Synthetic documents written by us. Several fixes were made after seeing these results,
so they are not unseen-data scores.

| Scenario | Result |
|---|---|
| S1 bid leveling | 8/8 traps; ranking after leveling B-A-C, key A-C-B: NO MATCH |
| S2 compliance | 5/6 traps, missed T13 |
| S3 delivery watch | pass |
| S6 unclear bid | pass: 12 rows unclear, 15 questions |
| S8 bid leveling | 10/11 traps, missed T30; ranking after leveling B-C-A, key C-B-A: NO MATCH |
| S9 bid leveling | 14/14 traps; ranking after leveling B-D-A-E-C, key D-A-E-C-B: NO MATCH |
| S10 delivery watch | pass |

Wall time 58s; model calls 38 (34 from cache); cost this run $0.0039.
S4 (disagreement), S5 (kill and resume) and S7 (fake citation) are checked by the test suite and a manual run.

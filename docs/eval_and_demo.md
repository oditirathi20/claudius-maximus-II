# Evaluation, demo and submission — spec (BOTH)

## 1. Why this matters
Judges score accuracy, customer value, trustworthiness and build quality. Most teams will show a pretty demo and no numbers. A measured eval is our main differentiator.

## 2. Evaluation harness (`eval/`)
- `run_eval.py` runs scenarios S1-S10 against answer keys and writes `eval/report.md`
- `metrics.py` computes the metrics below
- Use the cached LLM wrapper so runs are reproducible; also run once uncached for real cost/latency

### Metrics
| Metric | Definition |
|---|---|
| Trap recall | planted traps found / planted traps (per type and overall) |
| False positives per document | findings not in the key, judged by a human pass |
| Fabricated citations | evidence that fails the verifier but reaches the final output (target 0) |
| Verifier rejection rate | share of model-proposed quotes the verifier rejected (shows it is working) |
| Calibration | accuracy of high vs low confidence findings; are low-confidence ones the wrong ones? |
| Ranking correctness | ranking_after matches key |
| Conflict handling | S4/S7 pass/fail |
| Duplicate actions after restart | target 0 |
| Cost per full run | from `llm_calls` |
| Latency per full run | wall clock |
| Generalization | Project Beta recall vs Alpha |

### Report table (for README and deck)
Fill with real numbers only. Do not round up or hide misses; honest reporting of failures is part of "trustworthiness".

## 3. Human review pass
Two people independently review a sample of findings (correct / incorrect / not useful) to estimate false positives. Record disagreements.

## 4. Demo (max 5 minutes)
Order:
1. (0:00-0:30) User and pain: procurement manager, 3 bids, 400 pages, 2 hours
2. (0:30-1:00) Type the goal in plain English; show the plan
3. (1:00-2:00) S1: the Flip. Cheapest bid becomes most expensive after hidden scope priced. Show quotes and highlighted pages
4. (2:00-2:45) S4: specialists disagree; Conductor asks the human with evidence; human approves
5. (2:45-3:30) S3: clock fast-forwards; vendor silent; routine follow-up auto-queued; escalation; approval for anything costly
6. (3:30-4:00) S5: kill process, restart, no duplicate email
7. (4:00-4:30) Separate MCP client calls a specialist; show action log
8. (4:30-5:00) Eval table and closing line

**Record in segments**, keep the best take of each, edit together. Have a pre-seeded run in case something breaks. Use fixed seeds and cached model responses for a deterministic demo.

## 5. Pitch deck (8-10 slides)
1. Title, team, track and challenge
2. The user and the problem (their words from the brief)
3. What we built (one-sentence goal -> result)
4. Architecture (conductor + three MCP specialists + verifier + state)
5. The Flip (hidden exclusion changes the winner)
6. Trust by construction (verified citations, abstention, approvals)
7. Agentic behavior (planning, cross-checking, delay watchdog, restart recovery)
8. Eval results (table)
9. Fit with Amber and what comes next (backlog highlights)
10. Team and thanks

Map explicitly to the four judging criteria somewhere in slides 5-8.

## 6. README (`README.md`)
- What it is (3 sentences) and the track/challenge
- Setup in under 5 minutes (`make setup`), `.env.example`
- How to run: each MCP server, the Conductor, the demo, the eval
- Models used, cost and speed per run (from the eval)
- Data provenance and how traps were planted
- Known limitations (be honest)
- Architecture diagram
- Link to the demo video

## 7. Submission checklist (deadline Sunday Dec 6, 11:45pm IST)
- [ ] Track 01, challenge 1.2 named; division Student
- [ ] Repo with README; clean clone runs with the documented steps (test on a fresh machine or folder)
- [ ] Demo video, 5 minutes or less
- [ ] Deck, 8-10 slides
- [ ] Team members' names and affiliations
- [ ] Provenance and eval table included
- [ ] Re-read the rules page for IP and data terms
- [ ] Submit early evening, not at the deadline

## 8. Timeline checkpoints
| When | Must be true |
|---|---|
| Fri night | schemas frozen, Alpha data for S1, Bid Leveler works on S1, Conductor skeleton runs |
| Sat midday | Compliance and Watchdog working on S2 and S3 |
| Sat night | Conductor cross-check, approvals, resume (S4, S5) working; first full eval run |
| Sun noon | feature freeze; eval numbers final |
| Sun afternoon | video, deck, README |
| Sun evening | submit |

## 9. Cut rules
If at any checkpoint something is not solid, drop the lowest-value item: UI polish first, then S9, S10, S8 breadth, then Watchdog extras. Never cut: verifier, S1, S4, S5, the eval table.

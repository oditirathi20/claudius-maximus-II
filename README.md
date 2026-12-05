# Amber Award Desk

One plain-English procurement goal goes in; a sourced, logged, human-approved award position comes out.
A **Conductor** agent plans the work and calls three specialist **MCP servers**: a **Bid Leveler**, a
**Compliance Checker** and a **Delay Watchdog**.

Kaya AI Grand Challenge, Track 01, challenge 1.2 ("The conductor: orchestrating specialist agents").
Student division.

## How it works

```
human ──goal──▶ Conductor ──▶ Bid Leveler        (MCP)  scope checklist, exclusions, re-pricing
  ▲               │      ──▶ Compliance Checker  (MCP)  spec vs submittal, line by line
  └─approvals─────┤      ──▶ Delay Watchdog      (MCP)  simulated delivery monitoring
                  └── SQLite state, action log, idempotency ledger
shared: schemas · page-indexed document store · evidence verifier · model wrapper
```

- **Every quote is checked by code** against the cited page. A quote that is not there is discarded.
- **Code does the exact work**: prices, units (including kW vs kVA), dates, slack, ranking.
- **Doubt goes to a person**: unclear rows, substitutions, contradictions and conflicts are not guessed.
- **Nothing is ordered or sent.** Email goes to a mock outbox; commitments wait for approval.

## Setup

Needs Python 3.11 or later.

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

macOS or Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Then put your `OPENAI_API_KEY` in `.env`. Keep `KAYA_AS_OF=2027-01-20` for the sample data: it is the
assumed order date, and the sample bids are dated January 2027.

## Run

Commands below use `python` for the virtual environment's Python
(`.venv\Scripts\python` on Windows, `.venv/bin/python` elsewhere).

### The main demo

```
python -m conductor.main run "Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget 1200000"
python -m conductor.main approve <approval-id>
python -m conductor.main status
python -m conductor.main log
```

The first command stops at an approval request listing why. `reject <id> --reason "..."` replans.
`resume` continues an interrupted job. To start over, delete the `.state` folder.

### Web page

```
python -m ui.app        # http://127.0.0.1:8765
```

Delivery watch (scenarios, risks with evidence, outbox, approvals, timeline) and compliance reports
with both quotes and the cited page highlighted. After approving a Conductor request here, run
`python -m conductor.main resume`. There is no bid comparison screen yet.

### Specialists on their own

Each is an MCP server over stdio:

| Server | Command | Tools |
|---|---|---|
| Bid Leveler | `python -m agents.bid_leveler.server` | `build_checklist`, `map_bid`, `level_bids`, `draft_clarifications`, `explain_ranking` |
| Compliance Checker | `python -m agents.compliance.server` | `extract_requirements`, `check_submittal`, `get_blocking_deviations`, `check_single` |
| Delay Watchdog | `python -m agents.watchdog.server` | `load_schedule`, `load_scenario`, `ingest_event`, `advance_clock`, `evaluate_triggers`, `draft_action`, `list_risks`, `get_outbox` |

A separate MCP client calling a specialist directly (no API key needed):

```
python scripts/mcp_client_demo.py
```

### Evaluation and tests

```
python -m eval.run_compliance     # scenario S2, calls the model
python -m eval.run_watchdog -v    # scenarios S3 and S10, no model
python -m pytest -q
```

## Results

Measured on 2026-12-04 to 2026-12-06 with our own synthetic documents.

| Scenario | What is checked | Result |
|---|---|---|
| S1 bid traps | 8 planted traps in 3 bids | 8/8 found. The first scoring found 6/8; we then fixed a warranty bug and added a 45-day award window |
| S1 ranking flip | cheapest bid should fall after leveling | **Not reproduced.** With the current assumed adders the cheapest bid stays cheapest (1,056,413 quoted, 1,172,618 leveled) |
| S2 compliance | 6 planted traps in 2 submittals | 6/6 after tuning. **The first run found 3/6** |
| S3 silent vendor | order and dates of actions | pass (deterministic) |
| S10 slip chain | slack and milestone shifts | pass (deterministic) |
| S9 five bids | rule-only trap recall | misses 2 traps (T14, T16); one test fails because of this |
| Citations | quotes in the main demo that fail verification | 0 of 45 |
| Tests | `pytest` | 633 pass, 1 fails (S9 above) |

**These are not unseen-data scores.** We fixed the system after seeing S1 and S2 results, and we wrote
the documents. The held-out project (`data/project_beta`, a chiller package) has not been scored with the
current pipeline.

## Models

`gpt-4o-mini` through the OpenAI API (set `KAYA_MODEL` to change it). All calls go through
`common/llm.py`, which validates structured output and caches replies. The Delay Watchdog uses no model.

## Cost and speed

One uncached run of the main demo up to completion: about **2 minutes 40 seconds** and about
**US$0.011** of model calls. This is a single measurement. The dollar figure uses the per-token prices
in `common/costs.py`; check them against current pricing. Repeat runs use cached replies and take under
30 seconds. Results can differ slightly between uncached runs because the model's answers vary.

## Assumptions you can change

- Adder amounts for missing scope: `agents/bid_leveler/assumptions/`. They are our assumptions, never
  quoted facts, and every adder is labelled.
- `KAYA_AS_OF` (order date), `KAYA_AWARD_WINDOW_DAYS` (45), watchdog thresholds: `.env`.

## Provenance

All bids, specs, submittals, purchase orders, schedules and events are synthetic, written by us with
AI assistance. Companies and products are fictional. Details: `data/PROVENANCE.md`.

## Known limitations

- No OCR: scanned pages are reported as unreadable.
- The Bid Leveler's mapping depends on the model; many rows come back `unclear` and go to a person.
- Compliance contradiction detection covers numbers only.
- The watchdog does not interpret free-text vendor replies; a date change must arrive as an event.
- The Conductor compliance-checks only the two leading bids that have a submittal.
- Confidence weights are not calibrated.
- `conductor/` still contains an earlier watchdog implementation that the servers no longer use.

## Repository map

`conductor/` agent loop, planner, approvals, report · `agents/` the three specialists · `common/` shared,
trust-critical code · `ui/` local web page · `data/` sample projects · `eval/` answer keys and scoring ·
`docs/` specifications and decisions (`docs/decisions.md` lists every deviation)

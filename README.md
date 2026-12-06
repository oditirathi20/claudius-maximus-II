# Amber Award Desk

You give it the documents from a procurement job: a specification, up to five vendor bids and their
data sheets. It reads every page, finds what each vendor leaves out, checks the equipment against the
specification, and lays out the options so a person can decide. Every claim comes with a quote that
code has checked against the page. Nothing is ordered and nothing is sent without a click.

Kaya AI Grand Challenge, Track 01, challenge 1.2 ("The conductor: orchestrating specialist agents").
Student division.

## What it does

- **Projects and uploads.** Create a project, upload your own PDFs or text files. Two equipment types
  have built-in scope checklists: switchgear and chillers. A sample project is included.
- **Ask or speak.** One bar at the top. Type or speak a question ("Who excludes commissioning?") and
  get an answer that is shown only if a quote in your documents backs it. Or say "Award by 2027-03-15
  within budget 1200000" to run the full analysis, or "go to delivery" to move around.
- **Compare bids.** Quoted price, estimated cost of what each bid leaves out, a vendor-by-vendor table
  of what is included, and sliders to change the assumed percentages and watch the order change.
- **Review red flags one by one.** A guided walk through every flag, worst first, vendor by vendor.
  For each: acceptable, ask the vendor, or deal-breaker. Your choices carry into the decision and the
  vendor emails.
- **Check against the specification.** What the specification says beside what the data sheet says,
  with kW vs kVA and unit logic done by code, missing certificates, and contradictions inside a document.
- **Decide and email.** Choose a vendor. It writes an intent-to-award letter listing what must be
  resolved first, and draft questions for the other vendors.
- **Gmail.** Messages open as a Gmail draft. If you connect your Gmail (below), an "Approve and send"
  button sends from your account, only after you press it.
- **Track delivery.** A simulated calendar: report that a ship date moved or a vendor went quiet, and
  it works out the lost slack, then prepares a status request, reminder or escalation. Anything
  involving cost or a commitment waits for your approval.

## How it works

```
you ──▶ Conductor ──▶ Bid Leveler          (MCP server)  scope checklist, exclusions, pricing
         │      ──▶ Compliance Checker    (MCP server)  specification vs data sheet
         │      ──▶ Delay Watchdog        (MCP server)  delivery monitoring
         └── SQLite state · action log · idempotency ledger · approvals
shared: page-indexed document store · evidence verifier · model wrapper with cost tracking
```

- A quote the model returns is checked by code against the cited page. If it is not there, it is dropped.
- Prices, units, dates and rankings are computed by code, never by the model.
- Unclear, conflicting or unsupported items go to a person. The Conductor never averages a disagreement.
- Jobs survive a crash: steps are written before and after they run, and a ledger stops duplicates.

## Setup

Needs Python 3.11 or later and an OpenAI API key.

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

Put your `OPENAI_API_KEY` in `.env`. Never commit that file.

### Optional: send from your own Gmail

Without this, messages open as Gmail drafts and nothing is sent from the app.

1. In your Google account turn on 2-Step Verification, then create an **app password**
   (Security, 2-Step Verification, App passwords).
2. In `.env` set `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD`.
3. For a safe demo also set `KAYA_MAIL_REDIRECT=you@example.com`: every message then goes to that
   address, marked with who it was really meant for.

Each send needs a button press, is logged in `sent.jsonl` inside the project folder, and the same
message is never sent twice.

### Voice

The microphone button uses your browser's own speech recognition (Chrome or Edge); the browser may send
the audio to its speech service. "Read aloud" on an answer uses the browser's voice. Spoken or typed
commands can run an analysis, ask a question, move between tabs and skip simulated days. They can never
approve, choose a vendor or send mail: those need a button.

## Run

Open the web page (everything below can be done there):

```
python -m ui.app          # http://127.0.0.1:8765
```

`python` means the virtual environment's Python (`.venv\Scripts\python` on Windows, `.venv/bin/python`
elsewhere). Create a project, upload your documents on the left, enter the date you need the equipment
and your budget, and press Run analysis. The first run takes about three minutes.

Command line, for the sample goal:

```
python -m conductor.main run "Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget 1200000"
python -m conductor.main approve <approval-id>
python -m conductor.main watch --scenario events/s3_silent_vendor.json --days 13
python -m conductor.main status
```

Each specialist is an MCP server over stdio:

| Server | Command | Tools |
|---|---|---|
| Bid Leveler | `python -m agents.bid_leveler.server` | `build_checklist`, `map_bid`, `level_bids`, `draft_clarifications`, `explain_ranking` |
| Compliance Checker | `python -m agents.compliance.server` | `extract_requirements`, `check_submittal`, `get_blocking_deviations`, `check_single` |
| Delay Watchdog | `python -m agents.watchdog.server` | `load_schedule`, `load_scenario`, `ingest_event`, `advance_clock`, `evaluate_triggers`, `draft_action`, `list_risks`, `get_outbox` |

A separate MCP client calling a specialist directly (no API key needed): `python scripts/mcp_client_demo.py`

Evaluation and tests:

```
python -m eval.run_all      # scores every scenario, writes eval/report.md (calls the model)
python -m pytest -q
```

## Results

Measured on 6 December 2026 with documents we wrote. We changed the system after seeing the S1 and S2
results, so these are not unseen-data scores. Full table: `eval/report.md`.

| Scenario | Result |
|---|---|
| S1 bid red flags, 3 bids | 8 of 8 planted traps found (6 of 8 on the first scoring) |
| S1 ranking flip | **Not reproduced.** The cheapest quote stays cheapest after adding assumed costs |
| S2 specification check | 6 of 6 traps (3 of 6 on the first run) |
| S3 silent vendor, S10 slipping ship date | pass (no model involved) |
| S6 unclear bid | pass: vague wording is marked unclear and questions are drafted |
| S8 chiller project (different equipment) | 10 of 11 traps; ranking differs from our key |
| S9 five bids | 14 of 14 traps; ranking differs from our key |
| Citations in the main demo that fail checking | 0 of 45 |
| Tests | 654 pass |

The rankings after leveling depend on the assumed percentages for missing items
(`agents/bid_leveler/assumptions/`). They are our assumptions, not vendor prices, and every one is
labelled. We did not tune them to reproduce a planned ranking. The one missed chiller trap is a short
warranty that cannot be flagged because the chiller specification states no required period.

## Models

`gpt-4o-mini` through the OpenAI API (`KAYA_MODEL` changes it). Every call goes through
`common/llm.py`, which validates structured output, caches replies and records tokens, time and cost.
The Delay Watchdog uses no model.

## Cost and speed

One full analysis of the sample project without saved replies took about **2 minutes 55 seconds** and
cost about **US$0.012** in model calls (single measurement; prices in `common/costs.py` should be checked
against current pricing). With saved replies it takes under 30 seconds. Answers can vary slightly
between runs.

## Provenance

Every bid, specification, data sheet, purchase order, schedule and event in the repository is synthetic,
written by us with AI assistance; companies and products are fictional. Details: `data/PROVENANCE.md`.

## Known limitations

- Only switchgear and chiller checklists exist; scanned PDFs cannot be read (no OCR).
- Only the two leading bids that have a data sheet are checked against the specification.
- The mapping of bids to scope rows depends on the model; doubtful rows are marked unclear for a person.
- Delivery tracking is a simulation driven by events you report; free-text vendor replies are not interpreted.
- Voice needs Chrome or Edge. Sending needs your own Gmail app password.
- Confidence weights are uncalibrated.
- `conductor/` still contains an older watchdog implementation that the servers no longer use.

## Repository map

`conductor/` agent loop, planner, approvals, report · `agents/` the three specialists · `common/`
shared trust-critical code · `ui/` web workspace, Gmail and voice · `data/` sample projects · `eval/`
answer keys and scoring · `docs/` specifications and `docs/decisions.md` (every deviation from the plan)

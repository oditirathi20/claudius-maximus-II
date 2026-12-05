# Bid Leveler

A system for comparing vendor bids by mapping them onto a common scope checklist, finding hidden exclusions and commercial red flags with verbatim evidence, re-pricing all bids onto the same scope, and showing how the ranking changes.

## Setup

```bash
cd /home/denver/Projects/hackthon
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
# Bid leveling
python3 agents/bid_leveler/pipeline.py <bids> <assumptions>

# Watchdog simulation
python3 conductor/run_watchdog.py <scenario>

# Evaluation
python3 eval/run_eval.py <scenario> <key>
```

## Models

- LLM: `gpt-4o-mini` (default)
- Cost: $0.15/1M input tokens, $0.60/1M output tokens
- Latency: ~5s per call

## Cost/Speed

- Bid leveling: ~10s per bid
- Watchdog: ~1s per event
- Evaluation: ~2s per scenario

## Provenance

All data is created by us or from cited public sources. No confidential client data. Document how everything was made in `data/PROVENANCE.md`.

```
data/project_alpha/
  spec/            e.g. 26_13_00_switchgear.pdf
  bids/            bidA.pdf bidB.pdf bidC.pdf (+ bidD, bidE for the multi-bid scenario)
  submittals/      subA.pdf subB.pdf
  po_schedule/     pos.csv, schedule.csv
  events/          s3_silent_vendor.json, s5_crash_resume.json, ...
  answer_key.json  ground truth per scenario
data/project_beta/ same shape, DIFFERENT equipment (e.g. chiller or generator), different wording; held out for generalization tests
```

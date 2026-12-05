# Bid Leveler — Pre-Seeded Demo Run

## Setup

```bash
cd /home/denver/Projects/hackthon
source .venv/bin/activate
```

## Run Bid Leveling

```bash
python3 agents/bid_leveler/pipeline.py \
  --bids /home/denver/Projects/hackthon/data/bids/project_alpha_3_s1_bids.json \
  --assumptions /home/denver/Projects/hackthon/agents/bid_leveler/assumptions.yaml
```

## Run Watchdog

```bash
python3 conductor/run_watchdog.py \
  --scenario /home/denver/Projects/hackthon/scenarios/s3_silent_vendor.json
```

## Expected Output

### Bid Leveling
- **Before leveling:** B is cheapest ($1,100,000)
- **After leveling:** A is cheapest ($1,092,000)
- **Recommendation:** Bid A

### Watchdog
- **Status:** Running
- **Events:** 10 events replayed
- **Outcome:** Approval request sent

## Demo Notes

- All data is created by us or from cited public sources
- No confidential client data
- Document how everything was made in `data/PROVENANCE.md`

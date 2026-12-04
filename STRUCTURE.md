# STRUCTURE.md — Repo map and who owns what

Read order for a new teammate or coding agent:
1. `PROJECT.md` (master brief: goals, rules, V1 scope, backlog)
2. This file (where everything lives)
3. `docs/shared_infrastructure.md` (schemas and trust-critical code; everything depends on it)
4. The doc for the component you own
5. `docs/scenarios_and_data.md` and `docs/eval_and_demo.md`

## Full file structure

```
kaya-award-desk/
├── README.md                    # public README, written Sunday morning (setup, run, models, cost/speed, eval table)
├── PROJECT.md                   # master brief (source of truth)
├── STRUCTURE.md                 # this file
├── .env.example                 # API keys + config, no secrets committed
├── pyproject.toml               # dependencies
├── Makefile                     # make setup | make demo | make eval | make test
│
├── common/                      # shared library (trust-critical)
│   ├── schemas.py               # Pydantic: Finding, Evidence, Envelope, Job, Step, Action
│   ├── docstore.py              # ingest PDFs/text -> page-indexed text store
│   ├── verify.py                # EVIDENCE VERIFIER (quote must exist on cited page)
│   ├── confidence.py            # combine model confidence + verification + rule checks
│   ├── llm.py                   # single LLM wrapper: retries, JSON mode, caching, logging
│   ├── costs.py                 # token/latency/cost accounting per call and per run
│   ├── logging_utils.py         # JSONL action log + readable timeline
│   ├── store.py                 # SQLite access (jobs, steps, events, approvals, outbox, ledger)
│   └── idempotency.py           # deterministic keys + ledger checks
│
├── conductor/                   # the agent (Track 01 / 1.2)
│   ├── main.py                  # CLI: run | approve | resume | status | log
│   ├── goal_parser.py           # plain English -> structured Job
│   ├── planner.py               # plan generation + replanning
│   ├── executor.py              # the agent loop (step, persist, call, verify)
│   ├── mcp_client.py            # calls specialist MCP servers
│   ├── crosscheck.py            # detect disagreement between specialists
│   ├── approvals.py             # approval queue and policy (what auto-sends vs waits)
│   └── report.py                # final PM-facing report
│
├── agents/
│   ├── bid_leveler/
│   │   ├── server.py            # MCP server
│   │   ├── checklist_baseline/  # per-equipment-type baseline checklists (YAML)
│   │   ├── spec_extract.py      # project-specific checklist rows from spec
│   │   ├── mapper.py            # map each bid onto checklist rows
│   │   ├── redflags.py          # commercial and hidden-exclusion detection
│   │   ├── pricing.py           # deterministic common-scope re-pricing
│   │   ├── ranking.py           # before/after ranking + recommendation
│   │   └── clarifications.py    # vendor clarification questions
│   ├── compliance/
│   │   ├── server.py            # MCP server
│   │   ├── requirements.py      # spec -> atomic requirements
│   │   ├── matcher.py           # requirement <-> submittal value, with citations
│   │   ├── unit_rules.py        # kW/kVA, V/A/kA, tolerances (deterministic)
│   │   ├── certs.py             # required certifications present?
│   │   ├── contradictions.py    # internal contradictions in a submittal
│   │   └── report.py            # complies/deviates/missing summary
│   └── watchdog/
│       ├── server.py            # MCP server
│       ├── clock.py             # simulated clock
│       ├── events.py            # event ingestion from scenario files
│       ├── triggers.py          # silence, slip, stuck approval, shrinking slack
│       ├── impact.py            # schedule slack and impact math
│       ├── ladder.py            # response ladder + auto-send vs approval rules
│       ├── drafts.py            # email drafting grounded in records
│       └── outbox.py            # MOCK outbox (never sends real email)
│
├── data/
│   ├── PROVENANCE.md            # how every document was made or sourced
│   ├── project_alpha/           # main demo project (electrical package)
│   │   ├── spec/
│   │   ├── bids/
│   │   ├── submittals/
│   │   ├── po_schedule/         # purchase orders + schedule (CSV/JSON)
│   │   ├── events/              # scripted event streams for the watchdog
│   │   └── answer_key.json      # ground truth for planted traps
│   └── project_beta/            # HELD-OUT project, different wording and equipment
│
├── eval/
│   ├── run_eval.py
│   ├── metrics.py
│   ├── answer_keys/
│   └── report.md                # generated numbers for README/deck
│
├── ui/                          # minimal approval queue + timeline page
│
├── tests/
│   ├── test_verify.py           # evidence verifier
│   ├── test_pricing.py          # re-pricing math
│   ├── test_unit_rules.py       # kW/kVA etc.
│   ├── test_idempotency.py      # no duplicate actions
│   └── test_resume.py           # kill and restart recovery
│
└── docs/
    ├── conductor.md
    ├── bid_leveler.md
    ├── compliance_checker.md
    ├── delay_watchdog.md
    ├── shared_infrastructure.md
    ├── scenarios_and_data.md
    ├── eval_and_demo.md
    └── decisions.md             # create as you go: every deviation from the plan
```

## Ownership (2 people)

| Area | Owner | Notes |
|---|---|---|
| `common/schemas.py` | BOTH | Freeze together on Friday before anything else |
| `common/store.py`, `idempotency.py`, `logging_utils.py`, `costs.py` | Person A | Needed by the Conductor |
| `common/docstore.py`, `verify.py`, `confidence.py`, `llm.py` | Person B | Needed by every specialist |
| `conductor/` | Person A | |
| `ui/` | Person A | Keep it minimal |
| `agents/bid_leveler`, `agents/compliance`, `agents/watchdog` | Person B | If B is overloaded, A takes watchdog |
| `data/`, `eval/` | Person B (A reviews answer keys) | Answer key BEFORE running the system |
| `tests/` | Owner of the code under test | |
| README, video, deck | Both (Sunday) | Reserve the afternoon |

## Build order (dependencies)

1. `common/schemas.py` (frozen) -> 2. `docstore.py`, `verify.py`, `store.py` -> 3. Bid Leveler + Conductor skeleton in parallel -> 4. Compliance + Watchdog -> 5. Conductor cross-check, approvals, resume -> 6. Eval -> 7. Docs, video, deck.

## Naming and conventions
- Python 3.11, type hints everywhere, Pydantic for all cross-component data.
- IDs: `job-001`, `bl-0007` (bid leveler finding), `cc-0012` (compliance), `wd-0003` (watchdog), `step-005`.
- All timestamps UTC ISO-8601 except the simulated clock, which is a separate field `sim_time`.
- Never commit secrets. Never send real emails.

# decisions.md — every deviation from the plan

- 2026-12-04: Repo scaffolded per STRUCTURE.md. Component docs moved from
  repo root into `docs/`. `common/schemas.py` implemented from the
  shared_infrastructure §1 draft (frozen). `Impact` extended with optional
  `slack_days` for watchdog findings; `VerifyResult`, `Budget`, and
  `JobReport` added to schemas so all components import from one place.
- 2026-12-04: Root PROJECT.md replaced with the canonical master brief from
  kaya-project-docs.zip (the scaffold had a condensed substitute). STRUCTURE.md
  remains authoritative for repo layout.
- 2026-12-04: `.env`/`.env.example` standardized on `OPENAI_API_KEY` (matches the
  real key already in `.env`, mode 600); `KAYA_LLM_PROVIDER=openai` is the
  default with `fake` as an offline fallback; `openai` and `python-dotenv`
  added to dependencies. Tests that call the LLM use the real OpenAI API
  through the disk cache so re-runs are reproducible and free.
- 2026-12-04: Task board (~/AI/local_agents/tasks/tasks.json) seeded with
  T27-T47: the conductor (PROJECT.md section 6.1) broken into 21 build/test
  tasks for the headless runner; all work happens in this repo.
- 2026-12-04: `common/` implemented (verify, docstore, llm, confidence, costs,
  logging). Interface notes for callers:
  - `DocStore.ingest(path)` returns the file name as `doc_id`; `get_page` raises
    `KeyError` past the end; `page_count` and `empty_pages` added. No OCR.
  - `verify()` is exact after normalization (no fuzzy matching) and requires
    whole words/numbers. `verify_finding()` added for the Conductor.
  - `complete_json(prompt, PydanticModel, system=, agent=, job_id=)`.
  - Model calls are recorded in `.state/llm_calls.jsonl` (`KAYA_COSTS_PATH`),
    not the SQLite `llm_calls` table, which has no `job_id` column.
  - Confidence weights are uncalibrated starting values.
- 2026-12-05: Bid Leveler scope frozen (PROJECT.md §6.2,
  docs/bid_leveler.md). The server exposes exactly five MCP tools:
  `build_checklist`, `map_bid`, `level_bids`, `draft_clarifications`,
  `explain_ranking`. `detect_red_flags` is a pipeline stage folded into
  `findings`, not a sixth tool; `run_watchdog` is removed from this server
  (the Watchdog owns its own server). OpenAI via `OPENAI_API_KEY` remains the
  default backend; the local OpenAI-compatible backend is opt-in. The current
  pre-mapped `data/bids/*.json` shortcut is a placeholder to be removed by
  the T90-T149 plan in `agents/bid_leveler/BID_LEVELER_TASKS.md`.
- 2026-12-04: Compliance checker implemented. Differences from
  docs/compliance_checker.md: `check_single` also takes `report_id`; reports
  are saved as JSON in `.state/compliance/` (`KAYA_REPORTS_DIR`); document ids
  passed to the MCP tools are paths relative to `KAYA_PROJECT_DIR`;
  contradiction detection covers numeric attributes only; any offered
  substitute goes to a human even where the spec allows "approved equal".
  Sample data is generated from `data/sources/` by `data/build_documents.py`.
- 2026-12-04: Delay Watchdog implemented. Choices beyond docs/delay_watchdog.md:
  - No model calls: triggers, math and drafts are all code and templates. Free
    text in a vendor reply is quoted but not interpreted; a date change must
    arrive as a `ship_date_change` event.
  - "Vendor silent" applies when no reply has arrived since the schedule start,
    or none since a message we sent after their last reply.
  - One message per (job, PO, trigger, ladder step, occurrence window).
  - Ladder steps are spaced by `VENDOR_SILENCE_DAYS`; `slack_shrinking` raises
    the PM escalation and the expediting request (needs approval) together.
  - Extra tool `load_scenario`; `load_schedule` takes `start_date`;
    `advance_clock(days=0)` re-runs the current day after a restart.
  - Approvals are rows of kind `watchdog_message`; set their status to
    approved/rejected and the watchdog applies it to the mock outbox.
  - `Store.conn` property added so the watchdog can keep its own `wd_*` tables.
- 2026-12-04: Merged the `denver` branch into main. Two implementations of
  `common/` existed; kept the one already on main (the other accepted partial
  numbers as verified quotes, e.g. "500 kW" against "1500 kW", its fake model
  provider made up goal fields, and it recorded zero tokens and cost). Kept
  from `denver`: the goal parser (two unsupported arguments removed), and the
  extra `llm_calls` columns plus `Store.commit()`. Its test_costs, test_llm and
  test_logging tested the replaced code and were removed (see commit 854045e);
  test_goal_parser was rewritten to use `llm.set_fake`. Model calls are still
  recorded by `common.costs.CostTracker` (JSONL), not in `llm_calls`.
- 2026-12-04: First real-model run of S2 (gpt-4o-mini) caught 3/6 planted
  traps. Causes: the model relabelled kVA as kW; it matched a UL listing
  certificate to the seismic requirement; extraction skipped spec clauses; it
  omitted values and confidence. Changes: code reads value and unit from the
  quote; certification quotes must name the certificate; shall/must/should
  clauses no requirement covers are re-asked and then listed for a human; a
  second look for unmatched requirements; a "missing" verdict with a closely
  related line goes to a human. After these changes S2 scores 6/6. These fixes
  were made after seeing S2, so it is no longer an unseen test.
- 2026-12-06: Integrated the `denver` branch (conductor, bid leveler, bid data).
  Kept main's watchdog and compliance servers and data. The Bid Leveler server
  now exposes the five documented tools and maps bids from the PDFs; the
  hand-made rows in `data/bids/*.json` are no longer read. Only one pricing rule
  per row is applied (the smallest). An award window (45 days) and order date are
  configurable assumptions. `data/project_alpha/bids/package.txt` names the bids
  in the package. Duplicate text copies of the spec and submittals moved to
  `tests/fixtures/`. The submittal and purchase-order vendor names now match the
  bidders. Scores for S1 and S2 were obtained after fixing misses on those sets.

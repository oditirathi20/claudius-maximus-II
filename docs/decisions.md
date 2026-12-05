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

# Verification of completed tasks T27-T35 (archived `done`)

Date: 2026-12-04 (UTC). Scope: every task archived as `done` with id >= T27
(T27-T35; nothing above T35 is done yet). Method: each archived completion
criterion re-run in the current tree. Commands from the repo root with
`.venv/bin/python` unless noted.

## Result at a glance

| Task | Title | Verdict |
|---|---|---|
| T27 | Setup: one-command environment | **PASS with caveat** — criterion 3 (full suite exits 0) currently red |
| T28 | State store (common/store.py) | **VERIFIED** (implementation green; its "full suite" clause red for the same reason) |
| T29 | Idempotency (common/idempotency.py) | **VERIFIED** |
| T30 | Action log (common/logging_utils.py) | **NOT VERIFIED as-is** — 3/8 tests red (interface drift) |
| T31 | Cost/latency accounting (common/costs.py) | **NOT VERIFIED as-is** — 6/6 tests red (interface drift) |
| T32 | Document store (common/docstore.py) | **VERIFIED** |
| T33 | Evidence verifier (common/verify.py) | **VERIFIED** |
| T34 | LLM wrapper (common/llm.py) | **NOT VERIFIED as-is** — 5 tests red (interface drift) |
| T35 | Goal parser (conductor/goal_parser.py) | **NOT VERIFIED as-is** — 4/4 tests red, and the parser is broken at runtime (not just the tests) |

Suite state at verification time: `pytest -q` -> **18 failed, 69 passed, 3 skipped**
(skips = stubs: `test_pricing` x2, `test_resume` x1).

## Single root cause for every red test

`git 87ac9dd "Merge main into denver, preferring main on conflicts"` rewrote the
`common/` interfaces after the archived tasks' tests were written:

- `common/costs.py` — `CostTracker(store)` (SQLite `llm_calls`) became
  `CostTracker(path)` appending to a JSONL file (`KAYA_COSTS_PATH`, default
  `.state/llm_calls.jsonl`). This is a **documented deviation** in
  `docs/decisions.md` (the SQLite `llm_calls` table has no `job_id` column).
- `common/llm.py` — auto-fake provider + `Cache` class replaced by
  `set_fake(handler)` + file cache under `KAYA_CACHE_DIR`; logging goes to the
  JSONL via `CostTracker`.
- `common/logging_utils.py` — `ActionLog.log` now always writes the
  `sim_time` key (`null` when not given) and the timeline rendering changed
  (no header line; entries are `"<ts> [sim <sim>]? <actor>: <kind> k=v ..."`).
- `conductor/goal_parser.py` was **not ported**: it still calls
  `complete_json(..., max_retries=2)` -> `TypeError` at runtime:

  ```
  $ .venv/bin/python -c "from conductor.goal_parser import parse_goal; parse_goal('Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget 1200000.', 'data/project_alpha')"
  TypeError: complete_json() got an unexpected keyword argument 'max_retries'
  ```

- The merge added `tests/test_llm_costs_logging.py` (6 passed) covering the new
  llm/costs/logging interfaces, but the old test files
  (`test_logging.py`, `test_costs.py`, `test_llm.py`, `test_goal_parser.py`)
  were left unported and now fail.

No criterion text was changed by the merge; the implementations are the
canonical side (deviations are in `docs/decisions.md`), so the fix is to port
the tests and `goal_parser.py`, not to revert the implementation. Remediation
is queued on the task board as **T48-T52** (see notes on those tasks).

## Per-task evidence

### T27 — Setup: one-command environment (PASS with caveat)

1. `make setup` exits 0, creates/updates `.venv`, installs the project:
   **PASS** — re-run today: `rc=0`, `kaya-award-desk-0.1.0` (editable) installed,
   `.venv/bin/python -V` -> Python 3.14.9.
2. `import pydantic, fitz, yaml, mcp, rich, openai, dotenv`: **PASS**
   (rc=0; harmless `fitz` deprecation FutureWarning).
3. `pytest -q` exits 0: **FAIL today** — 18 failed / 69 passed / 3 skipped
   (root cause above; store/verifier/idempotency/docstore tests all pass).
4. `tests/conftest.py` loads the repo `.env`: **PASS** — file uses
   `load_dotenv(ROOT / ".env")`; `.env` contains `OPENAI_API_KEY` (len 164,
   mode 600, gitignored).

### T28 — State store (VERIFIED; suite clause red)

- `tests/test_store.py` -> **16 passed** (fresh DB creates all 8 tables with
  the §7 key columns; step write-ahead `pending -> running -> done|failed`
  with invalid jumps raising; `apply_effect` writes ledger + effect in one
  transaction and rolls back both on failure; temp DB).
- Criterion 4 also says "the full suite still passes" — that clause is red
  today for reasons unrelated to the store (root cause above). Implementation
  itself: verified.

### T29 — Idempotency (VERIFIED)

- `tests/test_idempotency.py` -> **13 passed**: `make_key` =
  sha256(`job_id|action_type|target|purpose|window`), 64-hex, deterministic
  across processes, changes with every input; `Ledger.try_acquire` True
  exactly once then False; `has()` agrees with the ledger table; same key
  twice -> one effect.

### T30 — Action log (NOT VERIFIED as-is)

`tests/test_logging.py` -> **3 failed, 5 passed**:

- `test_sim_time_absent_when_not_given` — implementation now always writes
  `"sim_time": null` (old contract: key absent).
- `test_timeline_is_chronologically_ordered`,
  `test_timeline_is_human_readable` — timeline rendering changed (no header;
  different entry-line format).

Behavioral intent (one JSON line per action, UTC ts, sim_time round-trip,
chronological readable timeline, job filtering) is still satisfiable; the
tests need porting to the current rendering. Queued as board task T48.

### T31 — Cost/latency accounting (NOT VERIFIED as-is)

`tests/test_costs.py` -> **6 failed, 0 passed**: every test constructs
`CostTracker(store)`; the current constructor is `CostTracker(path)` (JSONL
file). The original exact-sum coverage (per-job, per-agent, per-run, grand
total from hand-seeded rows) must be re-asserted against the JSONL tracker.
Queued as board task T49.

### T32 — Document store (VERIFIED)

`tests/test_docstore.py` -> **2 passed** (consolidated form of the original 22):
multi-page PDF generated in-test with PyMuPDF (page indexing, `page_count`,
`empty_pages`, search, `verify` integration, out-of-range KeyError) and
text/CSV ingest + persistence + project filtering. All three archived criteria
hold.

### T33 — Evidence verifier (VERIFIED)

`tests/test_verify.py` -> **14 passed**: all 7 spec verdict cases (exact
match, line-break hyphenation, smart quotes pass; wrong page, paraphrase,
empty quote, other-document quote fail) plus normalization cases and
`verify_finding`/`verify_all` helpers. No fuzzy matching (per spec: only when
documented).

### T34 — LLM wrapper (NOT VERIFIED as-is)

`tests/test_llm.py` -> **5 failed**:

- fake-provider tests: provider now requires a handler registered via
  `set_fake()` (old auto-empty-response behavior removed);
- `from common.llm import Cache` — `Cache` no longer exists (file cache under
  `KAYA_CACHE_DIR`);
- llm_calls row test — rows now go to the JSONL (`KAYA_COSTS_PATH`), not the
  SQLite table.

Coverage for the new interfaces exists in `tests/test_llm_costs_logging.py`
(**6 passed**: re-ask once then succeed, invalid twice -> LLMError, cache hit
is free, unknown-model price flagged, confidence combine, action log
sim_time). Porting the remaining cases (incl. real-OpenAI smoke) is queued as
board task T50.

### T35 — Goal parser (NOT VERIFIED as-is; runtime-broken)

`tests/test_goal_parser.py` -> **4 failed, 0 passed**:

- `test_complete_goal` — the implementation itself fails:
  `complete_json() got an unexpected keyword argument 'max_retries'`
  (reproduced above; `conductor/goal_parser.py:74-80`). This breaks the
  `conductor.main run '<goal>'` CLI path that board tasks T45/T47 exercise —
  both now list T51 as a dependency.
- 3 tests — `from common.llm import MockMissingLLM` (removed; replaced by
  `set_fake`).

Queued as board task T51 (port `goal_parser.py` + its tests).

## What was NOT re-verified (out of scope)

- T1-T26 (other projects' tasks) and E1-E8: not requested.
- The compliance checker work (git `8af49a8`) is real and its tests pass
  (`test_compliance.py` 4 passed, `test_unit_rules.py` 4 passed,
  `eval/run_compliance.py` + `eval/answer_keys/s2_compliance.json` present),
  but it is not part of the T27-T47 conductor track, so it is covered by new
  board tasks T61/T62 instead.

# Conductor — spec (Person A)

Track 01, challenge 1.2: "The conductor: orchestrating specialist agents." This is the agent that turns one plain-English goal into a finished, auditable piece of procurement work by delegating to specialists, checking them, and pausing for humans.

## 1. Purpose
Take a goal like *"Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget $X"*, plan the work, call specialists, verify and cross-check what comes back, ask a human when needed, persist every step, and produce a final recommendation. It must survive a crash without repeating side effects.

## 2. Responsibilities (checklist)
- [ ] Parse the goal into a structured `Job`
- [ ] Generate and store a step plan; replan when something fails or new info arrives
- [ ] Route steps to specialists by reading tool descriptions via the switchable decision model (cloud OpenAI or local OpenAI-compatible server at `http://127.0.0.1:10003/v1`; no hard-coded `if equipment == ...`)
- [ ] Call specialists over MCP with typed inputs constructed from `Job`, `project_dir`, and prior step outputs
- [ ] Verify specialist outputs (evidence check, schema check)
- [ ] Cross-check specialists against each other and handle disagreement
- [ ] Gate irreversible/commitment actions behind human approval
- [ ] Persist state before and after every step
- [ ] Enforce idempotency for side effects
- [ ] Log every action and specialist call
- [ ] Produce the final PM-facing report
- [ ] Handle errors: retry, back off, escalate

## 3. Inputs and outputs
**Input:** free text goal; a project folder (`--project-dir`, defaulting to `./data/project_<project>` with specs, bids, submittals, PO/schedule); list of specialist MCP servers and tool descriptions (from `.env` / config).
**Output:** `JobReport` = plan, per-step results, findings (all with evidence), conflicts and how they were resolved, recommendation, decisions needed, link to full log.

### Job (structured)
```json
{
  "job_id": "job-001",
  "goal_text": "Award the 480V switchgear package ...",
  "project": "alpha",
  "package": "switchgear_480v",
  "need_by": "2027-03-15",
  "budget": {"amount": 1200000, "currency": "USD"},
  "constraints": ["spec section 26 13 00"],
  "status": "planning | running | waiting_human | done | failed"
}
```
If the goal lacks a required field (`package`, `project`, `need-by`; `budget` is optional), the Conductor asks one clarifying question instead of guessing (prompts once interactively in CLI `run`, or exits non-zero if non-interactive).

## 4. Components
| File | Role |
|---|---|
| `main.py` | CLI: `run "<goal>" [--project-dir <path>]`, `approve <id>`, `reject <id> [--reason "<text>"]`, `resume <job>`, `status`, `log`. `approve`/`reject` update the approval record (and replan on reject); `resume <job>` continues execution. |
| `goal_parser.py` | LLM extracts fields into `Job`; deterministic validation |
| `planner.py` | Produces ordered steps with dependencies; stores plan; replans |
| `executor.py` | The loop: pick next ready step, persist, execute, verify, persist |
| `mcp_client.py` | Connects to specialist servers, lists tools, calls them |
| `crosscheck.py` | Compares findings across specialists, raises `conflict` findings |
| `approvals.py` | Approval policy and queue |
| `report.py` | Builds the final report |

## 5. The agent loop
```
load job + state from SQLite
while job not done:
    step = next_ready_step()          # dependencies satisfied
    if (step.requires_approval and not approved) or low_confidence or has_conflicts:
        create_approval_request(); pause -> waiting_human
    key = idempotency_key(step)
    if ledger.has(key): mark done from stored result; continue
    write step.status = running       # BEFORE doing anything
    result = call_specialist(step)    # MCP
    result = verify(result)           # schema + evidence verifier
    findings = crosscheck(all findings so far)
    persist(result, findings); ledger.record(key)
    write step.status = done          # AFTER
    maybe replan()
```
**Rule:** a crash anywhere in this loop must be recoverable. On `resume`, steps in `running` are re-checked against the ledger: if the side effect was recorded, mark done; otherwise retry safely.

## 6. Default plan for the main goal (illustrative, planner generates it)
1. Parse goal -> Job
2. Ingest documents (spec, bids, submittals) — built-in Conductor step loading `project_dir` into `common.docstore`
3. Bid Leveler: build checklist from spec, map all bids, re-price on common scope
4. Compliance Checker: check the leading one or two bids' submittals
5. Cross-check: ranking vs compliance vs lead time vs need-by date
6. If conflict or low confidence -> create approval request with evidence
7. After human decision -> produce award recommendation (no order placed automatically)
8. Hand over to Delay Watchdog for post-award monitoring (simulated)
9. Final report

## 7. Cross-checking rules
Deterministic where possible (using structured metadata on `Finding` / specialist results: `vendor`, `item_key`, `is_blocking`, `lead_time_days`, `rank`), LLM only for explaining.
- Cheapest/best-ranked bid has a blocking compliance deviation -> `conflict`
- Compliant bid whose lead time lands after need-by -> `conflict`
- Two specialists cite different values for the same item -> `conflict`
- Any finding with `status != verified` cannot be used as a basis for the recommendation
**Never average.** A conflict is surfaced with both sides, evidence, and a suggested option; a human decides.

## 8. Approval policy (`approvals.py`)
| Action | Policy |
|---|---|
| Read/analyze documents | automatic |
| Routine status-request email to vendor | automatic (to mock outbox), logged |
| Escalation email to project manager | automatic |
| Vendor clarification emails (missing/ambiguous offers) | controlled by `auto_send_clarifications` switch (default `false` -> requires approval; `true` -> automatic to mock outbox, logged) |
| Award recommendation, anything with cost/commitment/schedule change | requires approval |
| Any action tagged irreversible | requires approval |
Approval request shows: what, why, evidence side by side, options, confidence, and the default if the human does nothing (nothing happens).

## 9. State and recovery
Tables (see `docs/shared_infrastructure.md`): `jobs`, `steps`, `findings`, `approvals`, `outbox`, `ledger`, `events`. Every step transitions `pending -> running -> done|failed`. After a crash, `resume` reloads and continues. Test: kill mid-run (after email queued, before step marked done) and confirm zero duplicates.

## 10. Verification of specialist output
1. Pydantic schema validation (reject malformed)
2. Evidence verifier on every `evidence.quote` (always mark failed findings `status="unverified"`, keep in DB/logs, exclude from `crosscheck` and `recommendation`)
3. Sanity checks (dates in range, totals match line items)
4. If verification kills a finding, log it as `rejected_by_verifier`

## 11. Error handling
- Specialist timeout/exception: retry with backoff (max 3), then escalate to human with the error
- LLM invalid JSON: re-ask once with the validation error, then fail the step
- Missing documents: ask the human, do not proceed on assumptions

## 12. Edge cases to handle
- Goal missing need-by date or package
- Only one bid received -> run compliance, flag single-bidder warning, and pause for human approval
- Two bids tie after re-pricing -> break tie using secondary criteria (including vendor trust/history score), with fallback tie-breaker if identical
- Human rejects the recommendation -> replan with their `--reason` constraint
- A specialist returns `needs_human` for every row -> pause for human review / trigger vendor clarification emails rather than recommending
- Job resumed twice

## 13. Tests (write first)
- `test_resume.py`: kill/restart, no duplicate actions
- `test_idempotency.py`: same key twice -> one effect
- Cross-check unit tests with hand-built findings
- A "sabotaged specialist" test: fake citation must be caught and rejected

## 14. Definition of done (V1)
- One command runs the full main scenario from a plain-English goal
- Plan, steps, findings, approvals visible in the CLI and UI
- Conflict scenario produces an approval request, not an auto-decision
- Kill/restart scenario passes with zero duplicates
- Action log complete and readable
- Cost and latency per run recorded

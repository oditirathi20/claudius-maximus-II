# Shared infrastructure — spec (BOTH; schemas frozen jointly on Friday)

Everything in `common/` is trust-critical. Write tests for it first.

## 1. Schemas (`common/schemas.py`)
Pydantic models. Draft; freeze together before building anything else.

```python
class Evidence(BaseModel):
    doc_id: str
    page: int
    quote: str            # must appear verbatim (after normalization) on that page
    verified: bool = False

class Impact(BaseModel):
    cost_delta: float | None = None
    schedule_days: int | None = None
    currency: str = "USD"

class Finding(BaseModel):
    finding_id: str
    type: Literal["exclusion","deviation","risk","conflict","info"]
    summary: str
    status: Literal["verified","unverified","needs_human"]
    confidence: float     # 0..1
    evidence: list[Evidence]
    impact: Impact | None = None
    assumptions: list[str] = []
    recommended_action: str | None = None

class RunMeta(BaseModel):
    model: str; latency_s: float; cost_usd: float; tokens_in: int; tokens_out: int

class Envelope(BaseModel):
    agent: str; version: str; job_id: str
    findings: list[Finding]
    result: dict
    needs_human: bool
    run_meta: RunMeta
```
Also: `Job`, `Step`, `Action`, `Approval`, `OutboxMessage`, `Event`.

## 2. Document store (`docstore.py`)
- Ingest PDF/text/CSV, extract text per page (PyMuPDF; pdfplumber for tables if needed; OCR fallback only if required)
- Store: `doc_id`, `page`, `text`, normalized text, simple chunk index
- API: `get_page(doc_id, page)`, `search(doc_id, query)` (keyword; embeddings optional), `list_docs(project)`
- Keep original text AND normalized text (whitespace, hyphenation, smart quotes) so verification is robust

## 3. Evidence verifier (`verify.py`) — most important file
```python
def verify(evidence: Evidence, store) -> VerifyResult
```
- Normalize both quote and page text (case, whitespace, hyphenation at line breaks, unicode quotes/dashes)
- Pass if normalized quote is a substring of the cited page; allow a small fuzzy tolerance only when documented (e.g. OCR noise), and mark `fuzzy=True`
- On fail: finding is dropped or set to `unverified`, never shown as fact
- Returns match span for UI highlighting
- Tests: exact match, line-break hyphenation, smart quotes, wrong page, paraphrase (must fail), empty quote (must fail), quote from a different document (must fail)

## 4. Confidence (`confidence.py`)
Combine: model-reported confidence, verifier result (fail caps at low), rule-based checks (deterministic agreement raises, disagreement lowers). Threshold (default 0.6) below which status becomes `needs_human`. Calibrate on the eval set and report: are low-confidence items the wrong ones?

## 5. LLM wrapper (`llm.py`)
- Single entry point for all model calls
- JSON-mode/structured output with schema validation; re-ask once on invalid JSON
- Retries with backoff; timeouts
- Response cache (disk) keyed by prompt hash to speed up dev and make evals reproducible
- Logs model name, tokens, latency, cost to `llm_calls` table
- Model name configurable by env var; pluggable for a local model later (backlog)

## 6. Costs (`costs.py`)
Aggregate per call, per specialist, per job, per run. `eval/report.md` and the README quote these numbers.

## 7. State store (`store.py`, SQLite)
| Table | Key columns |
|---|---|
| `jobs` | job_id, goal_text, status, params_json, created_at |
| `steps` | step_id, job_id, name, deps, status (pending/running/done/failed), input_ref, output_ref, idempotency_key |
| `findings` | finding_id, job_id, agent, json, status |
| `events` | event_id, job_id, sim_time, type, payload |
| `approvals` | approval_id, job_id, kind, payload, status (pending/approved/rejected), decided_by, decided_at |
| `outbox` | msg_id, job_id, to, subject, body, status, idempotency_key, source_finding |
| `ledger` | idempotency_key (PK), action, result_ref, created_at |
| `llm_calls` | call_id, agent, model, tokens, latency, cost, prompt_hash |
Write-ahead discipline: mark `running` before acting, `done` after; transactions around ledger + effect where possible.

## 8. Idempotency (`idempotency.py`)
`key = sha256(job_id | action_type | target | purpose | window)`; `ledger.try_acquire(key)` returns False if present. All side effects (queue email, record approval, produce recommendation) go through it.

## 9. Logging (`logging_utils.py`)
- JSONL action log (every step, specialist call, approval, email, state save)
- Readable timeline renderer for the UI and demo
- Include `sim_time` for watchdog events

## 10. Configuration
`.env.example`: model API key, model name, DB path, thresholds (confidence, triggers), cache dir. Defaults safe; no real email integration exists.

## 11. MCP conventions
- One server per specialist; tool names are verbs; every tool has a clear description (the Conductor routes by description)
- Inputs/outputs are Pydantic-validated JSON
- Errors return structured error objects, not stack traces
- Document at least one example call per tool in the component doc
- Demo a separate MCP client calling a specialist directly

## 12. Testing priorities
1. `verify.py`
2. pricing math and unit rules
3. idempotency and resume
4. schema validation
5. everything else

## 13. Definition of done
- Schemas frozen and imported everywhere
- Verifier passes all adversarial tests
- Single LLM wrapper used by all components, costs recorded
- SQLite state survives kill/restart
- One-command setup works on a clean machine

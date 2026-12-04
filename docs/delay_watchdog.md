# Delay Watchdog — spec (Person B; Person A takes it if B is overloaded)

MCP server. Problem from Kaya's brief: one late switchboard on a data center can cost weeks and millions, and warning signs are scattered across schedules, POs and vendor emails. Today people chase vendors manually.

## 1. Purpose
After award, monitor simulated delivery events against the schedule, detect trouble early, compute schedule impact, and respond through a ladder of actions (status request, reminder, escalation, alternative), auto-sending only routine messages and asking a human for anything that commits money or changes the schedule.

## 2. Inputs and outputs
**Input:** awarded PO(s), schedule (milestones, need-by dates, dependencies), a **scripted event stream**, the simulated clock.
**Output:** risk findings, ranked at-risk items, drafted/queued actions with status, full event log.

### Event (from scenario files)
```json
{"event_id":"ev-014","sim_time":"2027-01-20","type":"vendor_reply|ship_date_change|document_received|milestone_missed|tool_failure|none",
 "po":"PO-1001","payload":{"new_ship_date":"2027-03-02","text":"Factory slot moved"}}
```

### Risk finding
```json
{"finding_id":"wd-0003","type":"risk","summary":"PO-1001 ship date moved; slack now 4 days",
 "confidence":0.92,"evidence":[{"doc_id":"events/ev-014","quote":"Factory slot moved"}],
 "impact":{"schedule_days":-9,"slack_days":4},"recommended_action":"escalate_to_pm"}
```

## 3. MCP tools
| Tool | Purpose |
|---|---|
| `load_schedule(job_id, po_schedule_path)` | read POs, milestones, need-by dates |
| `advance_clock(job_id, days)` | move simulated time and process due events |
| `ingest_event(job_id, event)` | add an event (used by scenario runner) |
| `evaluate_triggers(job_id)` | run all triggers, return findings |
| `draft_action(job_id, finding_id)` | produce a drafted email/escalation |
| `list_risks(job_id)` | ranked at-risk items |
| `get_outbox(job_id)` | what has been queued/sent (mock) |

## 4. Triggers (`triggers.py`, deterministic, thresholds configurable)
| Trigger | Default rule |
|---|---|
| Vendor silent | no reply for N days after a request (N=3) |
| Ship date moved | new date later than previous |
| Submittal approval stuck | in review longer than threshold |
| Factory milestone missed | milestone date passed with no confirmation |
| Slack shrinking | need-by minus forecast delivery < threshold (e.g. 14 days) |
| Document missing | required delivery document not received by date |

## 5. Schedule impact (`impact.py`)
Slack = need-by date minus forecast delivery date (including transit). Simple dependency walk over the sample schedule to show downstream milestones affected. All date math in code, never the LLM. Output: slack days before/after the event, which downstream milestones move.

## 6. Response ladder (`ladder.py`)
1. **Status request** to vendor (routine)
2. **Reminder** (routine)
3. **Escalation to project manager** with impact summary
4. **Propose alternative** (hook to backlog Alternatives agent; V1 just recommends considering one and asks the human)

### Policy
| Step | Auto-send? |
|---|---|
| Status request, reminder | yes, to mock outbox |
| Escalation to PM | yes |
| Anything mentioning price, expediting fees, order changes, schedule changes | NO, approval required |

## 7. Idempotency
Key = hash(job, po, trigger_type, window). One message per key. After a restart the ledger prevents re-sending. Test by killing the process right after queuing an email.

## 8. Email drafting (`drafts.py`)
Grounded in records: PO number, item, promised date, last communication, what is needed (confirmed date, document, tracking). The draft shows which records it used. Keep tone professional and short. **Never invent facts** (dates, quantities, names not in the records).

## 9. Simulated clock (`clock.py`)
Single source of time for the demo. `advance_clock(days)` processes events with `sim_time <= now`. Scenarios are replayable and deterministic (fixed seed).

## 10. Mock outbox (`outbox.py`)
Table of messages: id, to, subject, body, status (`queued|sent|awaiting_approval|rejected`), idempotency key, source finding. **No real email is ever sent.**

## 11. Edge cases
- Vendor replies after an escalation already went out
- Conflicting dates in two events
- Event for an unknown PO
- Several POs slip at once (rank by downstream impact)
- Tool failure when sending (retry, then escalate)
- Event arrives out of order

## 12. Tests
- Trigger unit tests with synthetic timelines
- Impact math tests
- Idempotency and kill/restart (`test_resume.py`)
- Draft grounding: every fact in a draft maps to a record

## 13. Definition of done
- Scripted scenario replays: silence -> status request -> reminder -> escalation -> approval request
- Routine emails auto-sent to the mock outbox; commitment-related ones wait for approval
- No duplicates after kill/restart
- Risks ranked by impact with evidence
- MCP server callable from the Conductor and a separate client

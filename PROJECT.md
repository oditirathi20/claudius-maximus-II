# Amber Award Desk — Kaya AI Grand Challenge (Edition 2, India)

> Working name. A multi-agent system that takes a plain-English procurement goal and carries it from bids to award to delivery watch, with every finding sourced, every action logged, and a human approving anything irreversible.

**Read this whole file before writing code.** Sections 1-3 are context, 4-9 are what to build now (V1), 10-13 are execution, and section 14 is the backlog (do NOT build until V1 is solid).

---

## 1. Context

- **Hackathon:** Kaya AI Grand Challenge, "The Dawn of Superintelligence", on Devpost. Page: https://kaya-ai-grand-challenge.devpost.com/
- **Deadline:** Sunday, Dec 6, 2026, 11:45pm IST. (Today is Friday Dec 4, so roughly 48 hours.)
- **Team:** 2 people, Students division (ranked separately from Professionals; $1,500 prize plus a concert trip for the winner).
- **Round 1 submission requires:**
  1. Track and challenge chosen, plus division (Student)
  2. Code repo link with a README (setup + how to run)
  3. Demo video, max 5 minutes, solving a realistic example start to finish
  4. Pitch deck, 8 to 10 slides
  5. Names and affiliations of all team members
- **Top 10 teams** go to Round 2 and demo live in Mumbai, closer to how Amber works.
- **Mentors** from Kaya hold office hours during Round 1. Questions can go to hackathon@usekaya.ai.

### The company
Kaya AI (San Francisco) sells AI procurement, equipment-tracking and delivery-coordination software to general contractors and data-center owners. Its agent, **Amber**, reads drawings, specs, submittals, RFIs, supplier quotes and schedules; chases vendors; levels bids; flags schedule risk; and runs a delivery calendar. In this hackathon we are building **an agent Amber could rely on**, not a standalone app, and not a feature: a product with a clear user, a clear job, and output a person on a job site would act on tomorrow.

### Judging criteria (design every decision against these)
| Criterion | What it means for us |
|---|---|
| Accuracy | Right answers on realistic examples it has not seen |
| Customer value | A procurement manager would use it tomorrow |
| Trustworthiness | Sources cited, sensible confidence scores, NOTHING made up |
| Build quality | Easy to run, cost and speed per run reported, clean code |

### Hard rules from the brief (violations are penalized heavily)
- Structured output (JSON), not only free text.
- Callable by another agent: each specialist runs as an **MCP server**.
- **Show sources for every answer** (document, page, row, clause).
- **Confidence score** on every answer; hand off to a human when unsure instead of guessing.
- **Never invent** vendors, products, model numbers or sources.
- **No built-in answers**: it must work on new inputs it has never seen.
- A README, simple setup, and the models used with rough cost and response time per run.
- Data: public sources or sample data WE create, with an explanation of how it was built. No confidential client data.
- Track 01 extra rules (we are in Track 01, see below): ask a human before anything that cannot be undone; log every action and every specialist called; keep its own record of where each job stands so it can resume after a restart without repeating itself.

---

## 2. Track decision

**Submit under Track 01 (Amber General Intelligence), challenge 1.2 "The conductor: orchestrating specialist agents".**

- Track 01 is broader and harder, so fewer teams will finish it well, and its brief explicitly rewards: catching specialist disagreements, logging, human approval, state across restarts.
- The brief for 1.2 allows "your own specialists" as the agents the conductor calls. So our specialists are essentially Track 03-style agents, built deep.
- Track 03's brief also asks for specialists to feed each other through shared formats. We do that too.

**Cut rule:** a polished, measured, smaller V1 beats a wide, shaky one. If a core piece is not solid by Saturday night, drop backlog items without guilt.

---

## 3. Product in one paragraph

A procurement manager types a goal such as: *"Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget $X."* The **Conductor** plans the work, calls the **Bid Leveler** (maps every bid onto a scope checklist and finds hidden exclusions), calls the **Compliance Checker** (checks the leading bid's submittal against the spec line by line), notices when specialists disagree, and asks a human to decide. After award, the **Delay Watchdog** monitors simulated delivery events and sends or escalates warnings under approval rules. Everything is logged, sourced, scored and resumable after a crash.

**Primary user:** a procurement manager at a general contractor on a data-center build, on a Monday morning with three bids, 400 pages and two hours.

---

## 4. Architecture

```
            Human (approval queue + chat/CLI/web UI)
                         |
                  +------+------+
                  |  CONDUCTOR   |   plan -> delegate -> verify -> combine
                  |  (agent loop)|   state store + action log + approvals
                  +--+---+---+---+
        MCP calls    |   |   |
        +------------+   |   +--------------+
        v                v                  v
  Bid Leveler     Compliance Checker   Delay Watchdog
  (MCP server)    (MCP server)         (MCP server)
        \                |                  /
         +---- shared schemas + evidence verifier ----+
                         |
              document store (PDF text + page index)
```

### Components
1. **Conductor** (the agent). Receives a plain-English goal, produces a plan, calls specialist tools through MCP, verifies and cross-checks results, handles disagreements, pauses for human approval, persists state after every step.
2. **Specialist MCP servers** (one per specialist). Each exposes typed tools, takes structured input, returns structured output with evidence and confidence. Each also works standalone so any other agent could call it.
3. **Shared library** (`common/`): Pydantic schemas, the **evidence verifier**, confidence helpers, logging, cost/latency tracking.
4. **State store** (SQLite): jobs, steps, events, approvals, outbox, emitted-actions ledger (for idempotency).
5. **Document store**: parsed PDFs with page and text-span indexes so quotes can be verified.
6. **Simulated clock + event feed**: fast-forwards "days" for the watchdog demo.
7. **Mock mailbox/outbox**: emails are written to an outbox table and shown in the UI. **Never send real email.**
8. **Eval harness**: runs the system on a planted-trap test set and prints an accuracy table.

### Design principles
- **Deterministic code for what must be exact** (unit conversion, price math, date math, quote verification, idempotency). **LLM only for reading messy documents and for judgment/explanation.**
- **Evidence-first:** every finding carries `{doc_id, page, quote}`; code verifies the quote appears verbatim on that page. Findings that fail verification are dropped or flagged `unverified`, never shown as fact.
- **Abstain by design:** low confidence or missing evidence yields `needs_human`.
- **Idempotent actions:** each side-effecting action gets a deterministic key (e.g. hash of job+vendor+purpose+date-window); the ledger prevents duplicates after restart.
- **One shared JSON vocabulary** so one specialist's output feeds the next.

---

## 5. Shared data contracts (draft; refine on Day 1)

```json
// Finding: the unit every specialist returns
{
  "finding_id": "bl-0007",
  "type": "exclusion | deviation | risk | conflict | info",
  "summary": "Vendor B excludes startup and commissioning",
  "status": "verified | unverified | needs_human",
  "confidence": 0.86,
  "evidence": [
    {"doc_id": "bidB.pdf", "page": 4, "quote": "Startup and commissioning by others."}
  ],
  "impact": {"cost_delta": 42000, "schedule_days": 0, "currency": "USD"},
  "assumptions": ["Commissioning estimated at 4% of equipment price"],
  "recommended_action": "Add adder or request clarification"
}
```

```json
// Specialist response envelope
{
  "agent": "bid_leveler",
  "version": "0.1",
  "job_id": "job-001",
  "findings": [ /* Finding[] */ ],
  "result": { /* agent-specific structured result */ },
  "needs_human": true,
  "run_meta": {"model": "<name>", "latency_s": 12.4, "cost_usd": 0.18}
}
```

```json
// Action log entry (Conductor)
{"ts": "...", "job_id": "job-001", "step": 5, "actor": "conductor|bid_leveler|human",
 "action": "call_specialist|approval_requested|email_queued|state_saved",
 "inputs_ref": "...", "outputs_ref": "...", "idempotency_key": "..."}
```

---

## 6. V1 features in depth

### 6.1 Conductor (Track 01 / 1.2)
**Input:** plain-English goal + access to the project folder (specs, bids, submittals, PO list, schedule) + specialist tool descriptions.
**Output:** the plan, which specialist handled each step, how outputs were checked and combined, final recommendation, and a complete action log.

Features:
- **Goal parsing** into a structured job: package, project, need-by date, budget, constraints.
- **Plan generation** as an ordered step list with dependencies; plan is stored and shown; replanning allowed when a step fails or new info arrives.
- **Specialist routing:** chooses which specialist(s) a step needs, based on tool descriptions (not hard-coded branches).
- **Cross-checking:** compares specialist outputs for contradiction. Example: Bid Leveler ranks Vendor B cheapest and compliant-looking, Compliance says B deviates on kVA, Watchdog-style lead-time check says B misses the need-by date. The Conductor must NOT average; it surfaces the conflict with reasons and asks for a decision.
- **Verification step:** re-checks that cited evidence exists (calls the evidence verifier) and rejects specialist outputs that fail.
- **Human-in-the-loop approvals:** an approval queue for irreversible or commitment-related actions (award recommendation, order placement, anything involving money). Routine status requests can auto-send.
- **State persistence:** every step written to SQLite before and after execution; on restart, resumes at the last incomplete step without repeating completed side effects.
- **Idempotency ledger:** deterministic keys for emails/orders; duplicates refused.
- **Action log:** every action and every specialist call, human-readable and machine-readable.
- **Final report:** short summary for a project manager: recommendation, why, what was flagged, what needs a decision, with links to evidence.
- **Failure handling:** specialist errors/timeouts retried with backoff, then escalated.

### 6.2 Bid Leveler (MCP server)
**Problem (from the brief):** procurement teams compare dozens of bids by hand; one missed exclusion costs weeks and millions. Bids for the same package rarely cover the same things.
**Input:** spec section(s) + 3 to 5 vendor bids (PDF/text) + optional budget and need-by date.
**Output:** scope matrix, red-flag findings, common-scope re-priced comparison, ranked recommendation with reasons.

Features:
- **Two-layer scope checklist**
  1. *Generic baseline per equipment type* (e.g. switchgear): freight terms, installation, startup and commissioning, factory acceptance testing, spare parts, training, documentation/O&M manuals, warranty length, taxes, price validity, payment terms, escalation clauses, partial shipment, lead time.
  2. *Project-specific layer extracted from the spec:* each spec requirement becomes a checklist row (ratings, standards, certifications, accessories).
- **Bid-to-checklist mapping:** every bid scored per row as `included | excluded | unclear | conflicting`, each with a verbatim quote and page.
- **Hidden exclusion detection:** "by others", "excluded", allowances, "subject to", clarification and assumption paragraphs, fine print, conflicting statements across sections.
- **Commercial red flags:** expiring prices, escalation/surcharge clauses, shorter warranty, non-standard payment terms, lead time later than need-by.
- **Common-scope re-pricing:** deterministic code adds estimated adders for each excluded item (using clearly labeled, user-editable assumptions) and recomputes totals so bids compare like for like.
- **Ranking before vs after leveling:** shows how the order changes (the demo's "flip").
- **Award recommendation** with reasons an estimator would trust, plus a list of clarification questions to send to each vendor.
- **Confidence + abstention:** unclear rows are marked `needs_human`, not guessed.
- **Evidence verifier** on every quote.
- **Supports 3 to 5 bids**, not just 2.

### 6.3 Spec and Submittal Compliance Checker (MCP server)
**Problem:** line-by-line checking of supplier documents against the spec is tedious and misses cause rework.
**Input:** spec section + supplier submittal/datasheet.
**Output:** per-requirement table of `complies | deviates | missing | unclear`, citing BOTH documents.

Features:
- **Requirement extraction** from the spec into atomic, checkable items (value, unit, tolerance, standard, mandatory vs preferred).
- **Matching** each requirement to the submittal's stated value with citations to both documents.
- **Deterministic checks** for numeric/unit logic: kW vs kVA, V/A/kA ratings, ranges and tolerances, unit conversion.
- **"Or equal" / substitution detection** and flagging for human review.
- **Contradiction detection** inside the submittal (value in one place, different elsewhere).
- **Missing-certification detection** (e.g. required seismic or listing certificates not present).
- **Per-row confidence and abstention.**
- **Summary:** count of complies/deviates/missing and which deviations are blocking.

### 6.4 Delay Watchdog (MCP server)
**Problem:** warning signs of late equipment are scattered across schedules, POs and vendor emails; chasing is manual.
**Input:** awarded PO(s), schedule milestones, need-by dates, and a **stream of simulated events** (vendor reply, ship-date change, missing document, silence).
**Output:** risk findings, ranked at-risk items, drafted actions (emails/escalations) and their status.

Features:
- **Simulated clock** that fast-forwards days; events injected from a scripted scenario file.
- **Triggers:** vendor silent N days; ship date moved; submittal approval stuck past threshold; factory milestone missed; slack to need-by date shrinking below threshold.
- **Schedule impact calculation** (deterministic): days of slack, critical-path-style impact using the sample schedule.
- **Response ladder:** (1) status request, (2) reminder, (3) escalation to project manager, (4) propose an alternative (hook for the backlog Alternatives agent).
- **Auto-send vs approval rules:** routine status requests go to the mock outbox automatically; anything involving cost, commitment or schedule changes waits for human approval.
- **Email drafting** grounded in the PO and last communication; shows the source records.
- **Idempotent** (never two emails to the same vendor for the same trigger window).
- **Risk ranking** of items by schedule impact and confidence.

### 6.5 Shared infrastructure (V1)
- **MCP servers** for all three specialists, with clear tool descriptions and schemas. Demonstrate a separate MCP client (e.g. Claude Desktop or a script) calling one directly.
- **Evidence verifier** (`common/verify.py`): normalizes whitespace/hyphenation, checks the quote is a substring of the cited page text, returns pass/fail and match location.
- **Confidence scoring:** combine model self-report, evidence-verification result, and rule-based checks; calibrate against the eval set.
- **Review queue / approvals UI:** simplest possible (CLI or small web page) listing items awaiting a human with evidence side by side.
- **Run metadata:** model name, latency and cost per run, aggregated for the README.
- **Logging:** structured JSONL plus a readable timeline view.
- **One-command setup** (`make setup` / `docker compose up` or a documented script).
- **README** with setup, how to run each specialist, how to run the demo, models used, cost and speed.

---

## 7. Data plan (we create it; no confidential data)

Build a realistic **mock project: "Project Alpha"** (a data-center electrical package), all documents created by us or from public sources, with provenance documented in `data/PROVENANCE.md`.

- **Spec section** for 480 V switchgear (modelled on public spec formats; cite any public source used).
- **3 to 5 vendor bids** (PDF) with planted traps.
- **Supplier submittals/datasheets** (one or two compliant, one with deviations). Prefer real public manufacturer datasheets where licensing allows, and cite them; otherwise write synthetic ones.
- **PO list + schedule** (CSV/JSON) with need-by dates and milestones.
- **Event scenario files** for the watchdog (vendor replies late, ship date slips, silence, tool failure).

### Planted traps (the test set; each has a ground-truth label)
Write the answer key BEFORE running the system.
1. Bid excludes startup and commissioning in a "clarifications" paragraph.
2. Bid prices freight FOB factory while others include delivery.
3. kW vs kVA mismatch in a submittal.
4. Required seismic certification missing.
5. "Or equal" substitution presented as compliant.
6. Price validity expires before the likely award date.
7. Lead time quoted ignores factory testing duration.
8. Warranty shorter than spec.
9. Spare parts listed as "allowance".
10. Contradiction: summary page and detail page give different ratings.
Aim for 20+ traps across documents; vary wording so the system cannot rely on keywords. Hold out some documents as an unseen test set.

**Rule: no built-in answers.** Prompts and code must never reference the specific mock project's facts. Verify by running on a second, differently-worded mock project.

---

## 8. Evaluation harness (this is our differentiator)

Report a table in the README and deck, for example:

| Metric | Target |
|---|---|
| Planted traps caught (recall) | report real number |
| False positives per document | report real number |
| Fabricated citations (verifier failures reaching output) | 0 |
| Low-confidence items that were actually wrong (calibration check) | report |
| Cost per full run | report |
| Latency per full run | report |
| Duplicate actions after kill/restart | 0 |

Also demonstrate: Conductor catches a **deliberately planted wrong specialist output** (e.g. a specialist citing a clause that does not exist).

---

## 9. Demo script (max 5 minutes)

1. State the user and the problem in two sentences.
2. Type the goal in plain English.
3. Conductor shows its plan; calls Bid Leveler on 3 bids. **Reveal the flip:** the cheapest bid becomes the most expensive after hidden scope is priced in.
4. Compliance flags the next-best bid (kW vs kVA). **Specialists disagree**; Conductor surfaces the conflict and asks the human, with evidence.
5. Human approves an award.
6. Clock fast-forwards 3 days; vendor goes silent. Watchdog drafts and auto-sends a routine follow-up; later escalates a schedule risk and asks for approval.
7. **Kill the process mid-job and restart.** It resumes with no duplicate email.
8. Show the action log, an MCP client calling a specialist directly, and the accuracy/cost table.

Pitch order: user and pain first, then demo, then architecture, then numbers. Map explicitly to the four judging criteria.

---

## 10. Tech stack (suggested; team may adjust)

- **Language:** Python 3.11+.
- **Schemas:** Pydantic.
- **MCP:** the official Python MCP SDK; one server per specialist.
- **State:** SQLite (jobs, steps, events, approvals, outbox, idempotency ledger).
- **PDF parsing:** PyMuPDF (or pdfplumber) with a page-level text index; OCR fallback only if needed.
- **LLM:** a frontier model via API for document understanding and judgment; record model name, tokens, latency, cost per call. Keep the model pluggable so a local open-weight model can be swapped in later (backlog).
- **Orchestration:** a plain explicit agent loop with tool calling (avoid heavy frameworks; we need clear control of state and logging).
- **UI:** minimal. A CLI plus a simple local web page for the approval queue and timeline is enough.
- **Packaging:** README, `.env.example`, one-command setup.

### Repo layout
```
/common/           schemas.py, verify.py, confidence.py, logging.py, costs.py
/conductor/        agent loop, planner, state store, approvals, idempotency
/agents/
  bid_leveler/     server.py (MCP), checklist/, pricing.py
  compliance/      server.py (MCP), extract.py, rules.py
  watchdog/        server.py (MCP), triggers.py, clock.py, outbox.py
/data/             project_alpha/, project_beta/ (held-out), PROVENANCE.md
/eval/             answer_keys/, run_eval.py, report.md
/ui/               approval queue + timeline
/docs/             README.md, architecture.md, demo_script.md
```

---

## 11. Timeline and split (2 people)

Suggested split: **Person A** = Conductor, state/idempotency, approvals, UI, demo flow. **Person B** = specialists (Bid Leveler, Compliance, Watchdog), data and eval set. Both: shared schemas on Day 1 (agree these first, together).

**Friday (Dec 4)**
- Agree and freeze v0 schemas (Finding, envelope, log entry).
- Build mock Project Alpha + planted-trap answer key.
- Bid Leveler working end to end on the bids; evidence verifier done.
- Conductor skeleton: goal parsing, plan, one specialist call, SQLite state.

**Saturday (Dec 5)**
- Compliance Checker; Delay Watchdog with simulated clock and outbox.
- Conductor: cross-checking, disagreement handling, approval queue, idempotency, restart recovery.
- Run eval on the first test set; fix the biggest misses.
- Hold-out project run to check no built-in answers.

**Sunday (Dec 6), deadline 11:45pm IST**
- Morning: final eval numbers, README, `.env.example`, one-command setup test on a clean machine.
- Afternoon: record demo video (budget at least 2 hours including retakes), build the 8-10 slide deck.
- **Submit by early evening**, leaving a buffer. Do not submit at 11:30pm.

**Freeze rule:** no new features after Sunday noon.

---

## 12. Submission checklist
- [ ] Track + challenge named (Track 01, challenge 1.2), division = Student
- [ ] Repo link with README (setup, run, models, cost and speed per run)
- [ ] Demo video, 5 minutes or less
- [ ] Pitch deck, 8 to 10 slides
- [ ] Team names and affiliations
- [ ] Data provenance explained
- [ ] MCP servers demonstrably callable by another client
- [ ] Eval table included

---

## 13. Risks and mitigations
| Risk | Mitigation |
|---|---|
| Over-scoping | V1 is fixed; backlog is off-limits until V1 passes eval |
| Hallucinated citations | Evidence verifier drops unverified quotes; test it explicitly |
| Duplicate actions after restart | Idempotency ledger; test by killing mid-run |
| Demo breaks live | Pre-recorded video as primary; scripted scenario files; seed fixed |
| Overfitting to our own mock docs | Held-out second project with different wording |
| Running out of time for submission assets | Reserve Sunday afternoon for video and deck |
| Unsure what Kaya cares about most | Email/office hours (see section 15) |

---

## 14. Backlog (NOT building now; only if V1 passes eval and time remains)

Priority order:

1. **Alternative Products agent (first add-on; design the schema now so it slots in).** When the Watchdog finds an item too late, the Conductor calls this specialist to compare true equivalents.
   - **Closed catalog** of 5 to 10 real, public manufacturer datasheets (cited with links, collection method documented). The agent compares ONLY catalog items and quotes the datasheet for each claim. "Not enough information to compare" is a valid answer. **Never generate model numbers from memory.**
   - Ranked comparison on spec match (reuses Compliance Checker), price, lead time; explains why each matches or falls short; human approves any swap.
2. **Human-correction learning loop:** reviewer corrections saved as rules/examples (honestly described as stored rules, not model training); show before/after accuracy on similar cases.
3. **Cost-of-delay comparison lens (uses the team's construction economics and finance background):** compare options when equipment is late: expedite, swap to alternative, bridge with temporary/rented equipment, or accept delay. Plain-code formulas (total cost, break-even, cost per week of delay), every input labelled "cited" or "assumption". Ask Kaya mentors whether this matters to them first; it is our idea, not a stated Kaya need. Rent-vs-buy with salvage values is likely out of scope for Kaya's focus (permanent installed equipment), and salvage data needs real sources.
4. **Lead-time range estimates:** stage-based (approval, fabrication, testing, shipping) P50/P80 ranges with visible assumptions; only train on real or cited data, never on invented data.
5. **Walk-and-Talk (Track 02-style):** synthetic-voice site walk turned into structured change records linked to drawings and POs, flagging conflicts. No recording of real people.
6. **Vendor discovery and pre-qualification agents:** public-source supplier lists and evidence-backed scorecards (pass/flag/fail), real companies only, with sources.
7. **Private deployment mode:** run everything with local open-weight models, fully offline, one-command deploy, report accuracy vs cloud, latency and hardware used.
8. **Schedule/delivery risk ranking across many items** (beyond one package).
9. **Better UI:** timeline, side-by-side evidence viewer, dashboard.
10. **More equipment types** (chillers, generators) with their own baseline checklists.
11. **Integration stubs** for common project tools (read-only, mocked).

---

## 15. Questions to ask Kaya (office hours / hackathon@usekaya.ai)
1. Which pain point matters most right now: bid leveling, spec compliance, or delivery risk?
2. For bid leveling, is there a standard scope checklist they use per equipment type, or is it project-specific?
3. Is a temporary/bridging equipment option or cost-of-delay comparison something their users actually need?
4. Are public datasheets acceptable as the catalog for alternative-product comparison?
5. Is there anything about IP, data ownership or reuse of submissions in the rules we should know about? (Read https://kaya-ai-grand-challenge.devpost.com/rules too.)
6. Any preferred MCP conventions Amber uses for specialist tools?

---

## 16. Working agreements for the coding agent
- Follow this file as the source of truth; if you must deviate, note it in `docs/decisions.md`.
- Build V1 only (sections 6-9). Do not start backlog items.
- Every finding must carry verified evidence; never output an unverified citation as fact.
- Never hardcode facts from the mock project into prompts or logic.
- Never send real email; use the outbox.
- Side-effecting actions must be idempotent and logged.
- Keep functions small and typed; add tests for the evidence verifier, price math, unit checks and idempotency first (these are the trust-critical parts).
- Record model name, latency and cost for every LLM call.
- Prefer explicit, readable code over frameworks.

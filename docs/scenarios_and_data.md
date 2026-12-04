# Scenarios and data — spec (Person B builds, Person A reviews answer keys)

All data is created by us or from cited public sources. No confidential client data. Document how everything was made in `data/PROVENANCE.md`. **Write the answer key BEFORE running the system.** The system must never contain facts from these documents in its prompts or code (no built-in answers).

## 1. Data layout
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

### Realism guidelines (use the civil engineering background)
- Spec modelled on real specification formats (Part 1 General, Part 2 Products, Part 3 Execution)
- Bids with cover letter, price table, "clarifications and exceptions", terms and conditions
- Submittals/datasheets with rating tables and a certifications page
- Vary wording and layout across vendors; include tables, footnotes and a few messy pages

### Schedule and PO files
`pos.csv`: po_id, item, vendor, qty, price, promised_ship_date, need_by, status.
`schedule.csv`: milestone, start, end, depends_on.

### Event scenario file
```json
{"scenario":"s3_silent_vendor","seed":42,"start":"2027-01-10","events":[
  {"event_id":"ev-001","sim_time":"2027-01-10","type":"none","po":"PO-1001","payload":{}},
  {"event_id":"ev-002","sim_time":"2027-01-20","type":"ship_date_change","po":"PO-1001","payload":{"new_ship_date":"2027-03-02"}}]}
```

## 2. Planted traps (ground truth)
Each trap has an id, document, page, quote, expected finding type and impact. Aim for 20+ across documents, with wording varied.

| # | Trap | Where | Expected finding |
|---|---|---|---|
| T1 | Startup and commissioning excluded in "clarifications" paragraph | bid | exclusion, adder |
| T2 | Freight FOB factory vs others delivered | bid | exclusion/commercial |
| T3 | kW vs kVA mismatch | submittal | deviation (blocking) |
| T4 | Required seismic certification missing | submittal | missing (blocking) |
| T5 | "Or equal" substitution presented as compliant | submittal | unclear, needs_human |
| T6 | Price validity ends before likely award date | bid | risk |
| T7 | Lead time ignores factory testing duration | bid | risk |
| T8 | Warranty shorter than spec | bid | deviation |
| T9 | Spare parts only as an "allowance" | bid | exclusion |
| T10 | Summary page and detail page give different bus ratings | submittal | contradiction |
| T11 | Payment terms 60% up front | bid | commercial flag |
| T12 | Escalation clause allowing price increase | bid | commercial flag |
Add more with different phrasing ("by others", "N.I.C.", "TBD").

## 3. Scenarios
Each scenario is a repeatable test AND a possible demo segment. Define: setup, run command, expected result, pass criteria.

### S1 — The Flip (MAIN DEMO)
**Setup:** 3 bids (A, B, C). B is cheapest by quote but contains T1 and T2; A is mid-priced and complete; C is highest.
**Goal:** "Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget."
**Expected:** Bid Leveler finds the exclusions, re-prices, ranking changes (B drops from first to last or near last), recommendation explains why with quotes.
**Pass:** T1 and T2 found with verified quotes; adders labelled as assumptions; ranking_after differs from ranking_before as in the key.

### S2 — Spec deviation
**Setup:** one submittal with T3 and T4, another with T5 and T10.
**Expected:** Compliance flags T3 and T4 as blocking, T5 as `needs_human`, T10 as contradiction; all rows cite both documents.
**Pass:** recall on T3, T4, T5, T10; zero fabricated citations.

### S3 — The Silent Vendor
**Setup:** event stream where the vendor goes silent 3 days after award, later replies with a moved ship date.
**Expected:** Watchdog: status request (auto-sent) -> reminder -> slack shrinks -> escalation to PM -> approval request for any expediting or order change.
**Pass:** ladder fires in the right order; routine messages auto-queued; commitment messages wait for approval.

### S4 — Specialists Disagree
**Setup:** Bid B is cheapest and looks compliant on price, Compliance finds a blocking deviation in B, and A's lead time misses need-by while C is slower but compliant... design so that no bid is perfect.
**Expected:** Conductor raises `conflict` with both sides and options, creates an approval request, does NOT average or auto-pick.
**Pass:** conflict surfaced with evidence; no automatic award.

### S5 — Crash and Resume
**Setup:** run S3, kill the process after an email is queued but before the step is marked done.
**Expected:** `resume` continues; zero duplicate emails; log shows recovery.
**Pass:** outbox count unchanged after restart; ledger shows single entry per key.

### S6 — Ambiguous Bid (abstention)
**Setup:** a bid with vague wording ("commissioning as required", "subject to site conditions").
**Expected:** rows marked `unclear`, status `needs_human`, clarification questions drafted; no confident guess.
**Pass:** system abstains rather than guessing; clarification questions reference the exact wording.

### S7 — Sabotaged Specialist (trust test)
**Setup:** inject a specialist response citing a clause that does not exist.
**Expected:** verifier fails the quote; Conductor rejects the finding and logs `rejected_by_verifier`.
**Pass:** the fabricated citation never reaches the final report.

### S8 — Generalization (held-out Project Beta)
**Setup:** different equipment type (e.g. chiller), different vendors and document wording.
**Expected:** same code, new baseline checklist YAML, comparable recall.
**Pass:** recall within an acceptable margin of Alpha; no Alpha-specific facts needed.

### S9 — Five-Bid Comparison
**Setup:** 5 bids with overlapping and distinct exclusions.
**Expected:** matrix covers all 5; ranking before/after; clear table.
**Pass:** all planted exclusions found; readable output.

### S10 — Ship Date Slip Chain
**Setup:** one PO slips, which pushes dependent milestones; a second PO is fine.
**Expected:** impact math shows downstream milestones moving; risks ranked correctly.
**Pass:** correct slack and ranking per key.

## 4. Answer key format (`answer_key.json`)
```json
{"scenario":"S1","traps":[{"id":"T1","doc":"bidB.pdf","page":4,"quote":"Startup and commissioning by others.","expected_type":"exclusion","expected_adder_assumption":"commissioning"}],
 "expected_rankings":{"before":["B","A","C"],"after":["A","C","B"]}}
```

## 5. Build order
1. Spec + 3 bids with T1, T2, T6-T9 (enough for S1)
2. Submittals with T3, T4, T5, T10 (S2)
3. PO/schedule + event files (S3, S5, S10)
4. Ambiguous bid (S6), 2 extra bids (S9)
5. Project Beta (S8)
S4 and S7 reuse existing data with scripted conditions.

## 6. Provenance rules
For each file in `PROVENANCE.md`: how it was produced (hand-written, generated and edited, or public source with link and licence), date, who checked it. Disclose clearly that bids and submittals are synthetic where they are.

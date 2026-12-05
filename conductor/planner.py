"""Plan generation and replanning.

Produces ordered steps with dependencies; stored in SQLite; replans when a
step fails or new information arrives. See docs/conductor.md §4, §6.
"""
from __future__ import annotations

from common.schemas import Job, Step

# Steps that sit after the cross-check and must be re-run when the plan is
# revised (e.g. the human rejects the recommendation).
_DOWNSTREAM = (
    "step-5-approval-request",
    "step-6-award-recommendation",
    "step-7-watchdog",
    "step-8-report",
)


def plan(job: Job) -> list[Step]:
    """Generate the initial step plan for a job.

    Produces ordered steps with dependencies following the default plan:
    1. Parse goal -> Job (already done)
    2. Ingest documents (spec, bids, submittals)
    3. Bid Leveler: build checklist from spec, map all bids, re-price on common scope
    4. Compliance Checker: check the leading one or two bids' submittals
    5. Cross-check: ranking vs compliance vs lead time vs need-by date
    6. If conflict or low confidence -> create approval request with evidence
    7. After human decision -> produce award recommendation (no order placed automatically)
    8. Hand over to Delay Watchdog for post-award monitoring (simulated)
    9. Final report
    """
    return [
        # Built-in Conductor step: load project_dir into common.docstore.
        Step(
            step_id="step-1-ingest",
            job_id=job.job_id,
            name="Ingest documents (spec, bids, submittals)",
            depends_on=[],
            status="pending",
            agent="ingester",
            tool="ingest_documents",
            idempotency_key=f"ingest-{job.job_id}",
        ),
        # Bid Leveler
        Step(
            step_id="step-2-bid-leveler",
            job_id=job.job_id,
            name="Bid Leveler: build checklist from spec, map all bids, re-price on common scope",
            depends_on=["step-1-ingest"],
            status="pending",
            agent="bid_leveler",
            tool="level_bids",
            idempotency_key=f"bid-leveler-{job.job_id}",
        ),
        # Compliance Checker
        Step(
            step_id="step-3-compliance",
            job_id=job.job_id,
            name="Compliance Checker: check the leading one or two bids' submittals",
            depends_on=["step-2-bid-leveler"],
            status="pending",
            agent="compliance",
            tool="check_submittal",
            idempotency_key=f"compliance-{job.job_id}",
        ),
        # Cross-check (deterministic, built into the Conductor)
        Step(
            step_id="step-4-crosscheck",
            job_id=job.job_id,
            name="Cross-check: ranking vs compliance vs lead time vs need-by date",
            depends_on=["step-3-compliance"],
            status="pending",
            agent="crosschecker",
            tool="crosscheck_findings",
            idempotency_key=f"crosscheck-{job.job_id}",
        ),
        # Approval request: create a request with evidence only when needed.
        Step(
            step_id="step-5-approval-request",
            job_id=job.job_id,
            name="Approval request: create request with evidence if conflict or low confidence",
            depends_on=["step-4-crosscheck"],
            status="pending",
            requires_approval=False,
            agent="approvals",
            tool="create_approval_request",
            idempotency_key=f"approval-{job.job_id}",
        ),
        # Award recommendation (after human decision) — commitment action.
        Step(
            step_id="step-6-award-recommendation",
            job_id=job.job_id,
            name="Award recommendation: produce final recommendation (no order placed automatically)",
            depends_on=["step-5-approval-request"],
            status="pending",
            requires_approval=True,
            agent="reporter",
            tool="produce_recommendation",
            idempotency_key=f"award-rec-{job.job_id}",
        ),
        # Delay Watchdog handover (post-award monitoring)
        Step(
            step_id="step-7-watchdog",
            job_id=job.job_id,
            name="Delay Watchdog: hand over to post-award monitoring",
            depends_on=["step-6-award-recommendation"],
            status="pending",
            agent="watchdog",
            tool="load_schedule",
            idempotency_key=f"watchdog-{job.job_id}",
        ),
        # Final report
        Step(
            step_id="step-8-report",
            job_id=job.job_id,
            name="Final report: produce PM-facing report with all findings and decisions",
            depends_on=["step-7-watchdog"],
            status="pending",
            agent="reporter",
            tool="generate_report",
            idempotency_key=f"report-{job.job_id}",
        ),
    ]


def replan(
    job: Job, reason: str, existing: list[Step] | None = None
) -> list[Step]:
    """Replan after a failure or new information (e.g. human rejection).

    Returns the full revised plan. Steps that must be re-run come back with
    ``status="pending"``; when ``existing`` is supplied, unaffected completed
    steps keep their status so the caller can persist the result without
    redoing finished work. The caller persists with reset allowed.
    """
    steps = plan(job)
    lowered = reason.lower()
    reset_ids: set[str] = set()

    if "reject" in lowered or "rejection" in lowered:
        rejection_step = Step(
            step_id="step-handle-rejection",
            job_id=job.job_id,
            name=f"Handle rejection: address constraint ({reason})",
            depends_on=["step-4-crosscheck"],
            status="pending",
            agent="bid_leveler",
            tool="draft_clarifications",
            idempotency_key=f"handle-rejection-{job.job_id}",
        )
        for i, step in enumerate(steps):
            if step.step_id == "step-5-approval-request":
                steps.insert(i, rejection_step)
                break
        # Downstream starts after the rejection handling and re-runs.
        for step in steps:
            if step.step_id == "step-5-approval-request":
                step.depends_on = ["step-handle-rejection"]
            if step.step_id in _DOWNSTREAM:
                step.status = "pending"
                reset_ids.add(step.step_id)
        reset_ids.add("step-handle-rejection")
        return _preserve_statuses(steps, existing, reset_ids)

    if "new document" in lowered or "new info" in lowered:
        new_ingest = Step(
            step_id="step-1-ingest-new",
            job_id=job.job_id,
            name=f"Ingest new document(s) ({reason})",
            # Runs first: it cannot depend on the step it is inserted before.
            depends_on=[],
            status="pending",
            agent="ingester",
            tool="ingest_documents",
            idempotency_key=f"ingest-new-{job.job_id}",
        )
        for i, step in enumerate(steps):
            if step.step_id == "step-2-bid-leveler":
                steps.insert(i, new_ingest)
                break
        # Re-run the analysis chain on the refreshed document set.
        for step in steps:
            if step.step_id == "step-2-bid-leveler":
                step.depends_on = ["step-1-ingest-new"]
                step.status = "pending"
            if step.step_id in ("step-3-compliance", "step-4-crosscheck", *_DOWNSTREAM):
                step.status = "pending"
        reset_ids.update(
            {
                "step-1-ingest-new",
                "step-2-bid-leveler",
                "step-3-compliance",
                "step-4-crosscheck",
                *_DOWNSTREAM,
            }
        )
        return _preserve_statuses(steps, existing, reset_ids)

    # A failed step is retried/escalated by the executor; replanning still
    # returns a valid plan so the caller can persist any future adjustments.
    return steps


def _preserve_statuses(
    steps: list[Step], existing: list[Step] | None, reset_ids: set[str]
) -> list[Step]:
    """Keep done/failed/waiting statuses for steps the replan does not reset."""
    if not existing:
        return steps
    by_id = {step.step_id: step for step in existing}
    for step in steps:
        old = by_id.get(step.step_id)
        if old is None:
            continue
        if step.step_id in reset_ids:
            # A re-run is new work: give it a new idempotency key, otherwise the
            # ledger would treat it as already done.
            base, _, number = (old.idempotency_key or step.idempotency_key or "").partition("#r")
            if base:
                step.idempotency_key = f"{base}#r{int(number or 0) + 1}"
            continue
        step.status = old.status
        step.idempotency_key = old.idempotency_key or step.idempotency_key
    return steps

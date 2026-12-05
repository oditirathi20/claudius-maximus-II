"""Final PM-facing report: plan, per-step results, findings (all with
evidence), conflicts and how they were resolved, recommendation, decisions
needed, link to full log. See docs/conductor.md §3.

Only verified findings ground the recommendation; a conflict always blocks it
until a human decides (never average).
"""
from __future__ import annotations

import json
import os
from typing import Any

from common.schemas import Finding, JobReport, Step
from common.store import Store


def _as_finding(row: Any) -> Finding | None:
    if isinstance(row, Finding):
        return row
    if row is None:
        return None
    data = row
    if isinstance(row, dict) and "json" in row:
        data = row["json"]
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                return None
    if not isinstance(data, dict):
        return None
    try:
        return Finding(**{k: v for k, v in data.items() if k in Finding.model_fields})
    except Exception:
        return None


def _as_step(row: Any) -> Step | None:
    if isinstance(row, Step):
        return row
    if not isinstance(row, dict):
        return None
    data = {k: v for k, v in row.items() if k in Step.model_fields}
    deps = row.get("deps")
    if deps is not None:
        data["depends_on"] = deps
    if data.get("requires_approval") is not None:
        data["requires_approval"] = bool(data["requires_approval"])
    try:
        return Step(**data)
    except Exception:
        return None


def build(job_id: str, db_path: str | None = None) -> JobReport:
    """Assemble the final report from SQLite state."""
    db_path = db_path or os.environ.get(
        "CONDUCTOR_DB", os.environ.get("KAYA_DB_PATH", ".state/kaya.db")
    )
    store = Store(db_path)

    # Plan + per-step outputs
    raw_steps = store.get_steps_by_job(job_id)
    steps = [s for s in (_as_step(row) for row in raw_steps) if s is not None]
    step_results: dict[str, Any] = {}
    for step in steps:
        getter = getattr(store, "get_step_output", None)
        if getter is None:
            continue
        try:
            output = getter(step.output_ref or step.step_id)
        except Exception:
            output = None
        if output:
            step_results[step.step_id] = output

    # Findings (all, with evidence) and conflicts
    raw_findings = store.get_findings_by_job(job_id)
    findings = [f for f in (_as_finding(row) for row in raw_findings) if f is not None]
    verified = [f for f in findings if f.status == "verified"]
    conflicts = [f for f in findings if f.type == "conflict"]

    # Recommendation: verified-only, and never with an open conflict.
    decided = (step_results.get("step-6-award-recommendation") or {}).get("recommendation")
    recommendation = decided or _generate_recommendation(
        [f for f in verified if f.type != "conflict"], conflicts
    )

    # Decisions + how earlier conflicts were resolved
    approvals = store.get_approvals_by_job(job_id)
    decisions_needed: list[str] = []
    resolutions: list[str] = []
    for approval in approvals:
        payload = approval.get("payload") or {}
        what = payload.get("what") or approval.get("kind") or "decision"
        status = approval.get("status")
        if status == "pending":
            decisions_needed.append(
                f"{approval.get('approval_id')}: {what}"
                + (f" — {payload.get('why')}" if payload.get("why") else "")
            )
        elif status in ("approved", "rejected"):
            resolutions.append(
                f"{status.upper()}: {what}"
                + (f" ({payload.get('reason')})" if payload.get("reason") else "")
            )

    return JobReport(
        job_id=job_id,
        plan=steps,
        findings=findings,
        conflicts=conflicts,
        recommendation=recommendation,
        decisions_needed=decisions_needed,
        log_ref=job_id,
        step_results=step_results,
        resolutions=resolutions,
    )


def _generate_recommendation(
    findings: list[Finding], conflicts: list[Finding]
) -> str | None:
    """Generate a recommendation from verified findings.

    Returns None when a conflict exists or nothing is verified: a human must
    decide (docs/conductor.md §7).
    """
    if conflicts:
        return None
    if not findings:
        return None
    summary = [f.summary for f in findings]
    return f"Based on analysis: {'; '.join(summary)}"

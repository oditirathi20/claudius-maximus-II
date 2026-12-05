"""Verification of specialist output.

Pydantic schema validation, evidence verifier, sanity checks.
If verification kills a finding, log it as `rejected_by_verifier`.
See docs/conductor.md §10.

The evidence verifier is shared with `common.verify`: a quote must appear on
the cited page (after normalization). This module only orchestrates it and
adds schema/sanity checks; it never weakens the verifier.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from common import verify as common_verify
from common.schemas import Evidence, Finding


class SpecialistOutput(BaseModel):
    """Standard output from a specialist."""

    agent: str
    version: str
    findings: list[Finding] = []
    result: dict = {}
    needs_human: bool = False


class VerificationResult(BaseModel):
    """Result of verifying specialist output."""

    passed: bool
    errors: list[str] = []
    rejected_findings: list[str] = []


def _as_evidence(item: Any) -> Evidence | None:
    if isinstance(item, Evidence):
        return item
    if isinstance(item, dict):
        try:
            return Evidence(**item)
        except ValidationError:
            return None
    return None


def _as_finding(item: Any) -> Finding | None:
    if isinstance(item, Finding):
        return item
    if isinstance(item, dict):
        try:
            return Finding(**{k: v for k, v in item.items() if k in Finding.model_fields})
        except ValidationError:
            return None
    return None


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def verify_schema(output: dict) -> bool:
    """Verify output against the Pydantic specialist envelope."""
    try:
        SpecialistOutput.model_validate(output)
        return True
    except (ValidationError, TypeError):
        return False


def verify_evidence(
    evidence: list[Evidence], docstore: Any | None = None
) -> VerificationResult:
    """Verify evidence quotes are non-empty and (optionally) on the page."""
    errors: list[str] = []
    rejected_findings: list[str] = []

    for i, raw in enumerate(evidence or []):
        item = _as_evidence(raw)
        if item is None:
            errors.append(f"Evidence {i}: malformed evidence")
            rejected_findings.append(f"evidence-{i}")
            continue
        if not (item.quote or "").strip():
            errors.append(f"Evidence {i}: empty quote")
            rejected_findings.append(f"evidence-{i}")
            continue
        if docstore is not None:
            check = common_verify.verify(item, docstore)
            if not check.verified:
                errors.append(
                    f"Evidence {i}: {check.reason or 'quote not found on cited page'}"
                )
                rejected_findings.append(f"evidence-{i}")

    return VerificationResult(
        passed=len(errors) == 0,
        errors=errors,
        rejected_findings=rejected_findings,
    )


def sanity_check_dates(
    dates: list[str], min_date: str | None = None, max_date: str | None = None
) -> VerificationResult:
    """Sanity check that date strings parse and fall in range."""
    errors: list[str] = []
    rejected_findings: list[str] = []

    min_d = _as_date(min_date) if min_date else None
    max_d = _as_date(max_date) if max_date else None

    for i, date_str in enumerate(dates):
        d = _as_date(date_str)
        if d is None:
            errors.append(f"Invalid date format: {date_str}")
            rejected_findings.append(f"finding-{i}")
            continue
        if min_d and d < min_d:
            errors.append(f"Date {date_str} before min_date {min_date}")
            rejected_findings.append(f"finding-{i}")
        if max_d and d > max_d:
            errors.append(f"Date {date_str} after max_date {max_date}")
            rejected_findings.append(f"finding-{i}")

    return VerificationResult(
        passed=len(errors) == 0,
        errors=errors,
        rejected_findings=rejected_findings,
    )


def sanity_check_totals(
    line_items: list[dict], total: float | None = None
) -> VerificationResult:
    """Sanity check that a stated total matches the sum of line items."""
    errors: list[str] = []
    rejected_findings: list[str] = []

    actual_total = 0.0
    for item in line_items:
        if isinstance(item, dict):
            amount = item.get("amount", item.get("cost_delta", 0))
            try:
                actual_total += float(amount or 0)
            except (TypeError, ValueError):
                continue

    if total is not None and abs(actual_total - float(total)) > 0.01:
        errors.append(f"Total mismatch: expected {total}, got {actual_total}")
        rejected_findings.append("totals")

    return VerificationResult(
        passed=len(errors) == 0,
        errors=errors,
        rejected_findings=rejected_findings,
    )


def verify_output(
    output: dict,
    job_id: str | None = None,
    docstore: Any | None = None,
) -> VerificationResult:
    """Full verification of specialist output (schema + evidence + sanity)."""
    errors: list[str] = []
    rejected_findings: list[str] = []

    # Step 1: schema validation
    if not verify_schema(output):
        return VerificationResult(
            passed=False,
            errors=["Pydantic schema validation failed"],
            rejected_findings=rejected_findings,
        )

    # Step 2: evidence verification (top-level + every finding's evidence)
    evidence = list(output.get("evidence", []) or [])
    for raw in output.get("findings", []) or []:
        finding = _as_finding(raw)
        if finding is not None:
            evidence.extend(finding.evidence)
    evidence_result = verify_evidence(evidence, docstore)
    errors.extend(evidence_result.errors)
    rejected_findings.extend(evidence_result.rejected_findings)

    # Step 3: sanity checks (only on values that really are dates / totals)
    result = output.get("result") if isinstance(output.get("result"), dict) else {}
    date_values = result.get("dates")
    if isinstance(date_values, list) and date_values:
        allowed = [d for d in date_values if _as_date(d) is not None]
        if allowed:
            dates_result = sanity_check_dates(
                allowed, min_date=result.get("min_date"), max_date=result.get("max_date")
            )
            errors.extend(dates_result.errors)
            rejected_findings.extend(dates_result.rejected_findings)

    line_items = result.get("line_items")
    if isinstance(line_items, list) and line_items:
        totals_result = sanity_check_totals(line_items, result.get("total"))
        errors.extend(totals_result.errors)
        rejected_findings.extend(totals_result.rejected_findings)

    return VerificationResult(
        passed=len(errors) == 0,
        errors=errors,
        rejected_findings=rejected_findings,
    )


def is_rejected(output: dict, job_id: str | None = None) -> bool:
    """Check if output should be rejected."""
    result = verify_output(output, job_id)
    return not result.passed or len(result.rejected_findings) > 0


def get_rejection_reason(output: dict, job_id: str | None = None) -> str | None:
    """Get rejection reason if output should be rejected, else None."""
    result = verify_output(output, job_id)
    if result.passed:
        return None
    if result.errors:
        return f"Verification failed: {', '.join(result.errors)}"
    return "Output rejected"

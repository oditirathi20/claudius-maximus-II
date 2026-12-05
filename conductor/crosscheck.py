"""Cross-check specialist findings; raise `conflict` findings on disagreement.

Deterministic where possible (using structured metadata on `Finding`: vendor,
item_key, is_blocking, lead_time_days, rank), LLM only for explaining. Never
average — a conflict is surfaced with both sides, evidence, and a suggested
option; a human decides. Rules (docs/conductor.md §7):

- best-ranked bid has a blocking compliance deviation -> conflict
- compliant bid whose lead time lands after need-by -> conflict
- two specialists cite different values for the same item -> conflict
- findings with status != verified cannot ground the recommendation
"""
from __future__ import annotations

import hashlib
from datetime import date

from common.schemas import Evidence, Finding

# A value conflict needs at least this many distinct comparable values.
_VALUE_KEYS = ("cost_delta", "schedule_days", "lead_time_days")


def _conflict_id(parts: list[str]) -> str:
    digest = hashlib.sha256("|".join(sorted(parts)).encode()).hexdigest()[:12]
    return f"conflict-{digest}"


def _numeric_values(finding: Finding) -> tuple:
    values = []
    if finding.impact is not None:
        if finding.impact.cost_delta is not None:
            values.append(("cost_delta", float(finding.impact.cost_delta)))
        if finding.impact.schedule_days is not None:
            values.append(("schedule_days", int(finding.impact.schedule_days)))
    if finding.lead_time_days is not None:
        values.append(("lead_time_days", int(finding.lead_time_days)))
    return tuple(values)


def _item_key(finding: Finding) -> str:
    if finding.item_key:
        return finding.item_key.strip().lower()
    summary = (finding.summary or finding.finding_id).strip().lower()
    return " ".join(summary.split())[:50]


def _days_until(need_by: str, today: date | None = None) -> int | None:
    try:
        target = date.fromisoformat(need_by)
    except (TypeError, ValueError):
        return None
    base = today or date.today()
    return (target - base).days


def _conflict(
    sources: list[Finding],
    summary: str,
    action: str,
    *,
    impact=None,
    meta: dict | None = None,
) -> Finding:
    evidence: list[Evidence] = []
    for finding in sources:
        evidence.extend(finding.evidence)
    return Finding(
        finding_id=_conflict_id([f.finding_id for f in sources] + [summary]),
        type="conflict",
        summary=summary,
        status="unverified",
        confidence=1.0,
        evidence=evidence,
        impact=impact,
        assumptions=[a for f in sources for a in f.assumptions],
        recommended_action=action,
        specialist="conductor",
        vendor=(sources[0].vendor if sources else None),
        item_key=(sources[0].item_key if sources else None),
        is_blocking=(sources[0].is_blocking if sources else None),
        rank=(sources[0].rank if sources else None),
        **(meta or {}),
    )


def crosscheck(
    findings: list[Finding],
    *,
    need_by: str | None = None,
    today: date | None = None,
    budget: float | None = None,
) -> list[Finding]:
    """Return existing findings plus any new `conflict` findings.

    Only `verified` findings participate. The `need_by` date (ISO) enables the
    lead-time rule; without it that rule is skipped (it cannot be evaluated).
    """
    verified = [f for f in findings if f.status == "verified" and f.type != "conflict"]
    new_findings: list[Finding] = []
    existing_ids = {f.finding_id for f in findings}

    def add(finding: Finding) -> None:
        if finding.finding_id not in existing_ids:
            existing_ids.add(finding.finding_id)
            new_findings.append(finding)

    # --- Rule 1: best-ranked/cheapest bid has a blocking deviation ---------
    for finding in verified:
        if finding.type not in ("deviation", "exclusion"):
            continue
        blocking = (
            bool(finding.is_blocking)
            or "blocking" in (finding.summary or "").lower()
            or (finding.impact is not None and bool(finding.impact.cost_delta))
        )
        if not blocking:
            continue
        who = finding.vendor or "cheapest bid"
        add(
            _conflict(
                [finding],
                f"{who} has a blocking deviation: {finding.summary}",
                "Review the blocking deviation and decide whether to accept, "
                "request clarification, or reject the bid.",
                impact=finding.impact,
            )
        )

    # --- Rule 2: compliant bid's lead time lands after need-by -------------
    available = _days_until(need_by, today) if need_by else None
    if available is not None:
        for finding in verified:
            lead = finding.lead_time_days
            if lead is None and finding.impact is not None:
                lead = finding.impact.schedule_days
            if lead is None or int(lead) <= available:
                continue
            who = finding.vendor or "compliant bid"
            add(
                _conflict(
                    [finding],
                    f"{who} lead time ({lead} days) lands after need-by "
                    f"({need_by}, {available} days available)",
                    "Confirm an accelerated delivery or move the need-by date.",
                    impact=finding.impact,
                )
            )

    # --- Budget: a leveled total above the job's budget -------------------
    if budget:
        for finding in findings:
            total = finding.impact.cost_delta if finding.impact else None
            if finding.type == "conflict" or finding.rank is None or total is None or total <= budget:
                continue
            add(
                _conflict(
                    [finding],
                    f"{finding.vendor} leveled total {total:,.0f} exceeds the budget "
                    f"{budget:,.0f} by {total - budget:,.0f}",
                    "Negotiate, change scope, or approve a higher budget.",
                    impact=finding.impact,
                )
            )

    # --- Rule 3: two specialists cite different values for the same item ---
    groups: dict[str, list[Finding]] = {}
    for finding in verified:
        if not _numeric_values(finding) and finding.item_key is None:
            continue
        groups.setdefault(_item_key(finding), []).append(finding)

    for key, group in groups.items():
        if len(group) < 2:
            continue
        # Compare per-value-key so unrelated numbers do not collide.
        by_key: dict[str, dict[tuple, list[Finding]]] = {}
        for finding in group:
            for name, value in _numeric_values(finding):
                by_key.setdefault(name, {}).setdefault(value, []).append(finding)
        for name, values in by_key.items():
            if len(values) < 2:
                continue
            sources = [f for bucket in values.values() for f in bucket]
            rendered = ", ".join(
                f"{f.vendor or f.specialist or f.finding_id}={value:g}"
                for value, bucket in sorted(values.items())
                for f in bucket[:1]
            )
            add(
                _conflict(
                    sources,
                    f"Different values for same item ({key} / {name}): {rendered}",
                    "Human must decide which value is correct; do not average.",
                    impact=sources[0].impact,
                )
            )

    return list(findings) + new_findings


def has_conflicts(findings: list[Finding]) -> bool:
    """Check if any findings indicate a conflict."""
    for f in findings:
        if f.type == "conflict":
            return True
    return False


def get_conflicts(findings: list[Finding]) -> list[Finding]:
    """Get all conflict findings."""
    return [f for f in findings if f.type == "conflict"]


def get_unverified_findings(findings: list[Finding]) -> list[Finding]:
    """Get all findings with status != verified."""
    return [f for f in findings if f.status != "verified"]


def all_needs_human(findings: list[Finding]) -> bool:
    """True when every finding is explicitly waiting for a human."""
    return bool(findings) and all(f.status == "needs_human" for f in findings)


def single_bid_warning(findings: list[Finding]) -> Finding | None:
    """Flag a single-bidder situation (docs/conductor.md §12)."""
    vendors = {f.vendor for f in findings if f.vendor}
    if len(vendors) != 1:
        return None
    vendor = next(iter(vendors))
    return Finding(
        finding_id=f"cc-single-bid-{_conflict_id([vendor])}",
        type="risk",
        summary=f"Only one bid received ({vendor}); single-bidder warning",
        status="needs_human",
        confidence=1.0,
        specialist="conductor",
        vendor=vendor,
        recommended_action="Pause for human approval before recommending an award.",
    )


def resolve_bid_tie(
    candidates: list[Finding],
    all_findings: list[Finding] | None = None,
    trust_scores: dict[str, float] | None = None,
) -> tuple[Finding, str]:
    """Break a tie among equally ranked bids (docs/conductor.md §12).

    Secondary criteria in priority order:
      1. Higher vendor trust/history score (`trust_scores[vendor]`).
      2. Fewer verified risk/deviation/exclusion findings for that vendor.
      3. Shorter `lead_time_days` (more schedule margin).
      4. Deterministic fallback tie-breaker when all criteria are identical.
    """
    if not candidates:
        raise ValueError("candidates must be non-empty")
    if len(candidates) == 1:
        return candidates[0], "single top-ranked candidate"

    trust = trust_scores or {}
    findings = all_findings if all_findings is not None else candidates

    def _score(cand: Finding) -> tuple[float, int, int, str]:
        vendor = cand.vendor or ""
        t_score = float(trust.get(vendor, 0.0))
        issues = sum(
            1
            for f in findings
            if f.vendor == vendor
            and f.status == "verified"
            and f.type in ("risk", "deviation", "exclusion")
        )
        lead = cand.lead_time_days if cand.lead_time_days is not None else 10**9
        # Higher tuple wins; invert issue count and lead time; stable vendor fallback.
        return (t_score, -issues, -lead, vendor)

    ranked = sorted(candidates, key=_score, reverse=True)
    winner = ranked[0]
    runner_up = ranked[1]
    w_vendor = winner.vendor or winner.finding_id

    if trust.get(winner.vendor or "", 0.0) != trust.get(runner_up.vendor or "", 0.0):
        reason = f"tie broken by vendor trust/history score ({w_vendor})"
    elif _score(winner)[1] != _score(runner_up)[1]:
        reason = f"tie broken by fewer verified risks/deviations ({w_vendor})"
    elif _score(winner)[2] != _score(runner_up)[2]:
        reason = f"tie broken by shorter lead time ({w_vendor})"
    else:
        reason = f"tie broken by deterministic fallback ({w_vendor})"
    return winner, reason

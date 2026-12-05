"""Build the external BidLevelerResult and aggregate needs_human.

The public contract is docs/bid_leveler.md section 2. This module is pure code:
it validates cross-object consistency and never trusts a model to compute
status counts, rankings or the human-review flag.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from common.schemas import Finding

from agents.bid_leveler.models import (
    BidLevelerResult,
    BidMap,
    Checklist,
    ChecklistRow,
    Clarification,
    ClarificationSet,
    Ranking,
    Recommendation,
    RepricedBid,
)

STATUSES = ("included", "excluded", "unclear", "conflicting")


class ResultError(ValueError):
    """The stage outputs cannot form a consistent BidLevelerResult."""


def _checklist_rows(checklist: Checklist | Iterable[ChecklistRow]) -> list[ChecklistRow]:
    if isinstance(checklist, Checklist):
        return list(checklist.rows)
    return list(checklist)


def _bid_maps(maps: Mapping[str, BidMap] | Iterable[BidMap]) -> dict[str, BidMap]:
    if isinstance(maps, Mapping):
        out = dict(maps)
    else:
        out = {bid_map.bid_id: bid_map for bid_map in maps}
    for bid_id, bid_map in out.items():
        if bid_id != bid_map.bid_id:
            raise ResultError(f"matrix key {bid_id!r} != BidMap.bid_id {bid_map.bid_id!r}")
    return out


def _rankings(rankings: Ranking | tuple[list[str], list[str]]) -> tuple[list[str], list[str]]:
    if isinstance(rankings, Ranking):
        return list(rankings.before), list(rankings.after)
    before, after = rankings
    return list(before), list(after)


def _validate_rankings(bids: set[str], before: list[str], after: list[str]) -> None:
    for name, ranking in (("ranking_before", before), ("ranking_after", after)):
        if len(ranking) != len(set(ranking)):
            raise ResultError(f"{name} contains duplicate bid ids: {ranking}")
        if set(ranking) != bids:
            missing = sorted(bids - set(ranking))
            extra = sorted(set(ranking) - bids)
            raise ResultError(
                f"{name} does not match matrix bids (missing={missing}, extra={extra})"
            )


def _clarification_questions(
    clarifications: Mapping[str, list[Clarification] | list[str]]
    | Iterable[ClarificationSet]
    | None,
) -> dict[str, list[str]]:
    if clarifications is None:
        return {}
    if isinstance(clarifications, Mapping):
        out: dict[str, list[str]] = {}
        for bid_id, questions in clarifications.items():
            out[bid_id] = [
                question.question if isinstance(question, Clarification) else str(question)
                for question in questions
            ]
        return out
    return {
        item.bid_id: [question.question for question in item.questions]
        for item in clarifications
    }


def needs_human(
    checklist: Checklist | Iterable[ChecklistRow],
    maps: Mapping[str, BidMap] | Iterable[BidMap],
    findings: Iterable[Finding] = (),
    repriced: Iterable[RepricedBid] = (),
    recommendation: Recommendation | None = None,
) -> bool:
    """True when the comparison is not safe to present as settled.

    Triggers: a required row is missing/unclear/conflicting, a row or finding
    asks for a human, any finding is unverified, a repriced bid is blocked, or
    the lowest leveled total is tied.
    """
    rows = _checklist_rows(checklist)
    required = {row.row_id for row in rows if row.required}
    for bid_map in _bid_maps(maps).values():
        for row_id in required:
            result = bid_map.rows.get(row_id)
            if result is None or result.status in {"unclear", "conflicting"}:
                return True
            if result.needs_human:
                return True
    if any(finding.status == "unverified" for finding in findings):
        return True
    totals = list(repriced)
    if any(item.needs_human or item.unpriced_rows for item in totals):
        return True
    if totals:
        lowest = min(item.leveled_total for item in totals)
        tied = [item for item in totals if abs(item.leveled_total - lowest) <= 0.005]
        if len(tied) > 1:
            return True
    if recommendation is not None and recommendation.needs_human:
        return True
    return False


def status_counts(
    checklist: Checklist | Iterable[ChecklistRow],
    maps: Mapping[str, BidMap] | Iterable[BidMap],
) -> dict[str, dict[str, int]]:
    """Per-bid counts plus an `all` row, computed from the matrix only."""
    rows = _checklist_rows(checklist)
    required = [row.row_id for row in rows if row.required]
    by_bid: dict[str, dict[str, int]] = {}
    overall = {status: 0 for status in STATUSES}
    overall["missing"] = 0
    for bid_id, bid_map in _bid_maps(maps).items():
        counts = {status: 0 for status in STATUSES}
        counts["missing"] = 0
        for row_id in required:
            result = bid_map.rows.get(row_id)
            if result is None:
                counts["missing"] += 1
            else:
                counts[result.status] += 1
        by_bid[bid_id] = counts
        for key, value in counts.items():
            overall[key] += value
    by_bid["all"] = overall
    return by_bid


def build_result(
    *,
    checklist: Checklist | Iterable[ChecklistRow],
    maps: Mapping[str, BidMap] | Iterable[BidMap],
    findings: Iterable[Finding] = (),
    repriced: Iterable[RepricedBid] = (),
    rankings: Ranking | tuple[list[str], list[str]],
    recommendation: Recommendation,
    clarifications: Mapping[str, list[Clarification] | list[str]]
    | Iterable[ClarificationSet]
    | None = None,
) -> BidLevelerResult:
    """Validate cross-stage consistency and return the public result."""
    rows = _checklist_rows(checklist)
    bid_maps = _bid_maps(maps)
    before, after = _rankings(rankings)
    findings_list = list(findings)
    repriced_list = list(repriced)
    _validate_rankings(set(bid_maps), before, after)

    repriced_ids = {item.bid for item in repriced_list}
    if repriced_ids != set(bid_maps):
        raise ResultError(
            "repriced bids do not match matrix bids "
            f"(missing={sorted(set(bid_maps) - repriced_ids)}, "
            f"extra={sorted(repriced_ids - set(bid_maps))})"
        )

    review = needs_human(rows, bid_maps, findings_list, repriced_list, recommendation)
    if review and not recommendation.needs_human:
        recommendation = recommendation.model_copy(update={"needs_human": True})

    return BidLevelerResult(
        checklist=rows,
        matrix={
            bid_id: {row_id: result for row_id, result in bid_map.rows.items()}
            for bid_id, bid_map in bid_maps.items()
        },
        findings=findings_list,
        repriced=repriced_list,
        ranking_before=before,
        ranking_after=after,
        recommendation=recommendation,
        clarification_questions=_clarification_questions(clarifications),
    )

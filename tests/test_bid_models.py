"""Bid Leveler model contract tests."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from agents.bid_leveler.models import (
    Adder,
    BidLevelerResult,
    BidMap,
    BidRowResult,
    Checklist,
    ChecklistRow,
    Clarification,
    Recommendation,
    RepricedBid,
    RowEvidence,
)
from agents.bid_leveler.result import (
    ResultError,
    build_result,
    needs_human,
    status_counts,
)
from common.schemas import Finding


def _result(**overrides) -> BidLevelerResult:
    data = {
        "checklist": [],
        "matrix": {},
        "repriced": [],
        "ranking_before": ["bidA"],
        "ranking_after": ["bidA"],
        "recommendation": Recommendation(bid="bidA", reasons=["only bid"]),
        "clarification_questions": {},
    }
    data.update(overrides)
    return BidLevelerResult(**data)


def test_result_keys_are_exactly_the_contract():
    dumped = _result().model_dump()
    assert set(dumped) == {
        "checklist",
        "matrix",
        "findings",
        "repriced",
        "ranking_before",
        "ranking_after",
        "recommendation",
        "clarification_questions",
    }


def test_result_rejects_extra_keys():
    with pytest.raises(ValidationError):
        _result(unexpected="nope")


def test_status_literal_is_enforced():
    assert BidRowResult(status="included", confidence=0.9).status == "included"
    with pytest.raises(ValidationError):
        BidRowResult(status="maybe", confidence=0.9)


def test_confidence_is_bounded():
    with pytest.raises(ValidationError):
        BidRowResult(status="unclear", confidence=1.1)
    with pytest.raises(ValidationError):
        BidRowResult(status="unclear", confidence=-0.1)


def test_silent_evidence_requires_a_page_range_and_no_quote():
    silent = RowEvidence(
        doc_id="bidA.pdf",
        page=4,
        kind="silent_search",
        pages_searched=[1, 4],
        rationale="searched pages 1-4, no mention",
    )
    assert silent.quote == ""
    with pytest.raises(ValidationError):
        RowEvidence(doc_id="bidA.pdf", page=1, kind="silent_search")
    with pytest.raises(ValidationError):
        RowEvidence(
            doc_id="bidA.pdf",
            page=1,
            kind="silent_search",
            pages_searched=[1, 4],
            quote="invented",
        )


def test_adder_source_and_amount_type_are_literals():
    adder = Adder(
        row_id="r-001",
        amount=42000,
        amount_type="percent_of_quoted",
        assumption="4% of quoted price",
        source="assumption",
    )
    assert adder.currency == "USD"
    with pytest.raises(ValidationError):
        Adder(
            row_id="r-001",
            amount=1,
            amount_type="percent_of_equipment",
            assumption="x",
            source="assumption",
        )
    with pytest.raises(ValidationError):
        Adder(
            row_id="r-001",
            amount=1,
            amount_type="lump_sum",
            assumption="x",
            source="guess",
        )


def test_checklist_required_rows_and_bidmap_counts():
    checklist = Checklist(
        checklist_id="cl-1",
        job_id="job-1",
        equipment_type="switchgear",
        rows=[
            ChecklistRow(row_id="r-001", label="Freight"),
            ChecklistRow(row_id="r-002", label="Training", required=False),
        ],
    )
    assert [row.row_id for row in checklist.required_rows()] == ["r-001"]
    bidmap = BidMap(
        job_id="job-1",
        bid_id="bidA",
        doc_id="bidA.pdf",
        checklist_id="cl-1",
        rows={
            "r-001": BidRowResult(status="included", confidence=0.9),
            "r-002": BidRowResult(status="excluded", confidence=0.8),
        },
    )
    assert bidmap.counts() == {
        "included": 1,
        "excluded": 1,
        "unclear": 0,
        "conflicting": 0,
    }


def _checklist() -> Checklist:
    return Checklist(
        checklist_id="cl-1",
        job_id="job-1",
        equipment_type="switchgear",
        rows=[
            ChecklistRow(row_id="r-001", label="Freight"),
            ChecklistRow(row_id="r-002", label="Training"),
        ],
    )


def _bidmap(bid: str, status: str = "included", confidence: float = 0.9) -> BidMap:
    return BidMap(
        job_id="job-1",
        bid_id=bid,
        doc_id=f"{bid}.pdf",
        checklist_id="cl-1",
        rows={
            "r-001": BidRowResult(status=status, confidence=confidence),
            "r-002": BidRowResult(status=status, confidence=confidence),
        },
    )


def _repriced(bid: str, total: float, *, unpriced: list[str] | None = None) -> RepricedBid:
    return RepricedBid(
        bid=bid,
        quoted=total,
        leveled_total=total,
        unpriced_rows=unpriced or [],
    )


def test_needs_human_clean_result():
    assert not needs_human(
        _checklist(),
        {"bidA": _bidmap("bidA"), "bidB": _bidmap("bidB")},
        repriced=[_repriced("bidA", 100), _repriced("bidB", 120)],
        recommendation=Recommendation(bid="bidA", reasons=["lowest"]),
    )


@pytest.mark.parametrize("status", ["unclear", "conflicting"])
def test_needs_human_required_row_unresolved(status):
    assert needs_human(
        _checklist(),
        {"bidA": _bidmap("bidA", status=status)},
        repriced=[_repriced("bidA", 100)],
    )


def test_needs_human_missing_required_row():
    bidmap = _bidmap("bidA")
    bidmap.rows.pop("r-002")
    assert needs_human(_checklist(), {"bidA": bidmap}, repriced=[_repriced("bidA", 100)])


def test_needs_human_unverified_finding():
    finding = Finding(
        finding_id="f-1",
        type="risk",
        summary="unverified quote",
        status="unverified",
        confidence=0.2,
    )
    assert needs_human(
        _checklist(),
        {"bidA": _bidmap("bidA")},
        findings=[finding],
        repriced=[_repriced("bidA", 100)],
    )


def test_needs_human_tied_lowest_total():
    assert needs_human(
        _checklist(),
        {"bidA": _bidmap("bidA"), "bidB": _bidmap("bidB")},
        repriced=[_repriced("bidA", 100), _repriced("bidB", 100)],
    )


def test_needs_human_unpriced_row():
    assert needs_human(
        _checklist(),
        {"bidA": _bidmap("bidA")},
        repriced=[_repriced("bidA", 100, unpriced=["r-002"])],
    )


def test_build_result_validates_rankings():
    with pytest.raises(ResultError, match="ranking_before"):
        build_result(
            checklist=_checklist(),
            maps={"bidA": _bidmap("bidA"), "bidB": _bidmap("bidB")},
            rankings=(["bidA"], ["bidA", "bidB"]),
            recommendation=Recommendation(bid="bidA"),
            repriced=[_repriced("bidA", 100), _repriced("bidB", 120)],
        )
    with pytest.raises(ResultError, match="duplicate"):
        build_result(
            checklist=_checklist(),
            maps={"bidA": _bidmap("bidA")},
            rankings=(["bidA", "bidA"], ["bidA"]),
            recommendation=Recommendation(bid="bidA"),
            repriced=[_repriced("bidA", 100)],
        )


def test_build_result_forces_needs_human_and_converts_clarifications():
    result = build_result(
        checklist=_checklist(),
        maps={"bidA": _bidmap("bidA", status="unclear")},
        rankings=(["bidA"], ["bidA"]),
        recommendation=Recommendation(bid="bidA", reasons=["looks cheap"]),
        repriced=[_repriced("bidA", 100)],
        clarifications={
            "bidA": [
                Clarification(
                    row_id="r-001",
                    question="Is freight included?",
                    status="unclear",
                )
            ]
        },
    )
    assert result.recommendation.needs_human is True
    assert result.clarification_questions == {"bidA": ["Is freight included?"]}


def test_status_counts_per_bid_and_all():
    counts = status_counts(
        _checklist(),
        {"bidA": _bidmap("bidA", status="included"), "bidB": _bidmap("bidB", status="excluded")},
    )
    assert counts["bidA"]["included"] == 2
    assert counts["bidB"]["excluded"] == 2
    assert counts["all"]["included"] == 2
    assert counts["all"]["excluded"] == 2
    assert counts["all"]["missing"] == 0


def test_json_round_trip():
    result = _result(
        checklist=[ChecklistRow(row_id="r-001", label="Freight")],
        repriced=[
            RepricedBid(
                bid="bidA",
                quoted=100.0,
                leveled_total=104.0,
                adders=[
                    Adder(
                        row_id="r-001",
                        amount=4.0,
                        amount_type="percent_of_quoted",
                        assumption="4% freight",
                        source="assumption",
                    )
                ],
            )
        ],
    )
    again = BidLevelerResult.model_validate_json(result.model_dump_json())
    assert again == result

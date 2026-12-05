"""Bid Leveler domain models.

The public result shape follows docs/bid_leveler.md section 2 exactly. Internal
models (Checklist, BidMap, Ranking, ...) make the pipeline type-safe and keep
evidence/assumption provenance explicit.

Nothing here reads data or calls a model.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from common.schemas import Finding


class BidModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class ChecklistRow(BidModel):
    row_id: str
    label: str
    source: Literal["baseline", "spec"] = "baseline"
    required: bool = True
    aliases: list[str] = Field(default_factory=list)
    requirement_type: str | None = None
    category: str | None = None
    evidence: list["RowEvidence"] = Field(default_factory=list)


class Checklist(BidModel):
    checklist_id: str
    job_id: str
    equipment_type: str
    rows: list[ChecklistRow]
    spec_doc_ids: list[str] = Field(default_factory=list)

    def required_rows(self) -> list[ChecklistRow]:
        return [row for row in self.rows if row.required]


class RowEvidence(BidModel):
    """A quote, or an explicit statement that pages were searched and silent."""

    doc_id: str
    page: int = Field(ge=1)
    quote: str = ""
    verified: bool = False
    kind: Literal["verbatim", "silent_search"] = "verbatim"
    pages_searched: list[int] | None = None
    rationale: str | None = None

    @model_validator(mode="after")
    def _silent_has_range(self) -> "RowEvidence":
        if self.kind == "silent_search":
            if not self.pages_searched or len(self.pages_searched) != 2:
                raise ValueError("silent_search evidence needs pages_searched=[start,end]")
            start, end = self.pages_searched
            if start < 1 or end < start:
                raise ValueError("pages_searched must be a valid 1-based range")
            if self.quote:
                raise ValueError("silent_search evidence must not carry a quote")
        return self


class BidRowResult(BidModel):
    status: Literal["included", "excluded", "unclear", "conflicting"]
    evidence: list[RowEvidence] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str | None = None
    needs_human: bool = False


class BidMap(BidModel):
    job_id: str
    bid_id: str
    doc_id: str
    checklist_id: str
    rows: dict[str, BidRowResult] = Field(default_factory=dict)
    needs_human: bool = False

    def counts(self) -> dict[str, int]:
        counts = {"included": 0, "excluded": 0, "unclear": 0, "conflicting": 0}
        for result in self.rows.values():
            counts[result.status] += 1
        return counts


class Adder(BidModel):
    row_id: str
    amount: float
    amount_type: Literal["percent_of_quoted", "lump_sum", "per_unit"]
    assumption: str
    source: Literal["assumption", "citation"]
    citation: str | None = None
    currency: str = "USD"


class RepricedBid(BidModel):
    bid: str
    quoted: float
    adders: list[Adder] = Field(default_factory=list)
    leveled_total: float
    currency: str = "USD"
    quoted_currency: str | None = None
    schedule_impact_days: int | None = None
    excluded_rows: list[str] = Field(default_factory=list)
    unclear_rows: list[str] = Field(default_factory=list)
    unpriced_rows: list[str] = Field(default_factory=list)
    needs_human: bool = False


class RankingFlip(BidModel):
    bid: str
    rank_before: int = Field(ge=1)
    rank_after: int = Field(ge=1)


class Ranking(BidModel):
    before: list[str]
    after: list[str]
    flips: list[RankingFlip] = Field(default_factory=list)


class Recommendation(BidModel):
    bid: str | None = None
    reasons: list[str] = Field(default_factory=list)
    needs_human: bool = False


class Clarification(BidModel):
    row_id: str
    question: str
    evidence: list[RowEvidence] = Field(default_factory=list)
    status: Literal["unclear", "excluded", "conflicting"] | None = None


class ClarificationSet(BidModel):
    job_id: str
    bid_id: str
    questions: list[Clarification] = Field(default_factory=list)


class BidLevelerResult(BidModel):
    """Exactly the keys in docs/bid_leveler.md section 2."""

    checklist: list[ChecklistRow]
    matrix: dict[str, dict[str, BidRowResult]]
    findings: list[Finding] = Field(default_factory=list)
    repriced: list[RepricedBid]
    ranking_before: list[str]
    ranking_after: list[str]
    recommendation: Recommendation
    clarification_questions: dict[str, list[str]] = Field(default_factory=dict)


# Resolve the forward reference in ChecklistRow.evidence.
ChecklistRow.model_rebuild()

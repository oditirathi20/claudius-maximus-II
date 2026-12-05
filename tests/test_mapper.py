"""Evidence-construction tests (T98) and later mapper tests.

T98 covers the evidence rules shared by every mapper: a non-silent claim must
carry a verbatim, verified quote; silence must be explicit; assumptions are
labels and never evidence.
"""
from __future__ import annotations

import pytest

from agents.bid_leveler.evidence import (
    assume_label,
    has_verified_quote,
    is_silent,
    silent_evidence,
    verbatim_evidence,
)
from agents.bid_leveler.models import RowEvidence


class FakeStore:
    """Minimal page store matching common.verify's `get_page` contract."""

    def __init__(self, pages: dict[tuple[str, int], str]) -> None:
        self._pages = pages

    def get_page(self, doc_id: str, page: int) -> str:
        try:
            return self._pages[(doc_id, page)]
        except KeyError as exc:
            raise LookupError(f"{doc_id} p{page}") from exc


@pytest.fixture
def store() -> FakeStore:
    return FakeStore(
        {
            ("bidA.pdf", 1): "All equipment is delivered DDP to site.\n",
            ("bidA.pdf", 2): "Freight included in the quoted price.\n",
        }
    )


# ------------------------------------------------------------------ verbatim


def test_verbatim_quote_that_exists_is_verified(store):
    row = verbatim_evidence("bidA.pdf", 1, "All equipment is delivered DDP to site.", store)
    assert row.kind == "verbatim"
    assert row.verified is True
    assert row.quote == "All equipment is delivered DDP to site."
    assert row.doc_id == "bidA.pdf" and row.page == 1
    assert row.rationale is None
    assert has_verified_quote(row) is True


def test_verbatim_quote_that_does_not_exist_is_unverified(store):
    row = verbatim_evidence("bidA.pdf", 1, "Freight is excluded from the price.", store)
    assert row.verified is False
    assert row.kind == "verbatim"
    assert row.quote == "Freight is excluded from the price."
    assert row.rationale  # the failure reason is preserved for review
    assert has_verified_quote(row) is False


def test_verbatim_quote_on_wrong_page_is_unverified(store):
    row = verbatim_evidence("bidA.pdf", 2, "All equipment is delivered DDP to site.", store)
    assert row.verified is False
    assert has_verified_quote(row) is False


def test_verbatim_rejects_empty_quote(store):
    with pytest.raises(ValueError, match="non-empty quote"):
        verbatim_evidence("bidA.pdf", 1, "   ", store)


def test_verbatim_rejects_non_positive_page(store):
    with pytest.raises(ValueError, match="1-based page"):
        verbatim_evidence("bidA.pdf", 0, "Freight included", store)


def test_verbatim_quote_is_stripped(store):
    row = verbatim_evidence("bidA.pdf", 2, "  Freight included in the quoted price.  ", store)
    assert row.quote == "Freight included in the quoted price."
    assert row.verified is True


# -------------------------------------------------------------------- silent


def test_silent_evidence_shape(store):
    row = silent_evidence("bidA.pdf", [1, 2])
    assert is_silent(row) is True
    assert row.kind == "silent_search"
    assert row.verified is False
    assert row.quote == ""
    assert row.pages_searched == [1, 2]
    assert row.page == 1
    assert "searched pages 1-2" in (row.rationale or "")
    assert has_verified_quote(row) is False


def test_silent_evidence_accepts_tuple_and_custom_rationale(store):
    row = silent_evidence("bidA.pdf", (3, 7), "no freight language anywhere")
    assert row.pages_searched == [3, 7]
    assert row.page == 3
    assert row.rationale == "no freight language anywhere"


@pytest.mark.parametrize(
    "pages",
    [[1], [1, 2, 3], [0, 4], [5, 2]],
)
def test_silent_evidence_rejects_invalid_range(store, pages):
    with pytest.raises(ValueError):
        silent_evidence("bidA.pdf", pages)


# --------------------------------------------------------------- assumptions


def test_assumption_label_marks_text_as_assumption():
    label = assume_label("4% freight adder over quoted price")
    assert label == "Assumption: 4% freight adder over quoted price"
    assert not isinstance(label, RowEvidence)


def test_assumption_label_rejects_empty_text():
    with pytest.raises(ValueError, match="requires text"):
        assume_label("  ")


def test_assumption_label_is_not_evidence(store):
    label = assume_label("training assumed three days")
    # A label is a plain string: it can never be serialized as evidence or
    # accidentally satisfy the quote requirement.
    assert isinstance(label, str)
    assert not isinstance(label, RowEvidence)
    row = verbatim_evidence("bidA.pdf", 1, "All equipment is delivered DDP to site.", store)
    assert label not in row.quote


# ------------------------------------------------------- confidence (T119)


from agents.bid_leveler.confidence import (
    apply_finding_confidence,
    apply_row_confidence,
    assess_confidence,
)


@pytest.mark.parametrize(
    "model_conf,verified,rules_agree,expected_gate,expected_human",
    [
        (0.9, True, True, "verified", False),
        (0.85, True, None, "verified", False),
        (0.4, True, None, "needs_human", True),
        (0.95, False, True, "unverified", True),
        (0.7, True, False, "needs_human", True),
        (0.9, True, False, "needs_human", True),
    ],
)
def test_confidence_table_high_low_verifier_and_disagreement(
    model_conf, verified, rules_agree, expected_gate, expected_human
):
    score, gate_status, needs_human = assess_confidence(
        model_conf, verified, rules_agree=rules_agree, threshold=0.6
    )
    assert gate_status == expected_gate
    assert needs_human is expected_human
    if not verified:
        assert score < 0.6


def test_required_unclear_row_sets_needs_human_and_never_upgrades():
    status, score, needs_human = apply_row_confidence(
        "unclear", 0.95, verified=True, required=True, rules_agree=True
    )
    assert status == "unclear"
    assert needs_human is True
    assert score >= 0.6


def test_verified_included_row_does_not_set_needs_human():
    status, score, needs_human = apply_row_confidence(
        "included", 0.85, verified=True, required=True, rules_agree=True
    )
    assert status == "included"
    assert needs_human is False
    assert score >= 0.85


def test_unverified_included_row_downgrades_to_unclear_needs_human():
    status, score, needs_human = apply_row_confidence(
        "included", 0.99, verified=False, required=True
    )
    assert status == "unclear"
    assert needs_human is True
    assert score <= 0.3


def test_finding_confidence_caps_unverified_below_threshold():
    score, gate_status, needs_human = apply_finding_confidence(0.92, verified=False)
    assert gate_status == "unverified"
    assert needs_human is True
    assert score < 0.6

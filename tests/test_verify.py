"""Verification tests: reject unverified output (sabotage test)."""
from __future__ import annotations

import pytest
from common.schemas import Finding, Evidence, Impact
from conductor.verify import (
    verify_schema,
    verify_evidence,
    sanity_check_dates,
    sanity_check_totals,
    verify_output,
    is_rejected,
    get_rejection_reason,
)


def test_verify_schema_valid():
    """verify_schema returns True for valid output."""
    output = {
        "agent": "test_agent",
        "version": "1.0",
        "findings": [],
        "result": {},
    }
    assert verify_schema(output) == True


def test_verify_schema_invalid():
    """verify_schema returns False for invalid output."""
    output = {
        "agent": 123,  # Wrong type
        "version": "1.0",
        "findings": [],
        "result": {},
    }
    assert verify_schema(output) == False


def test_verify_evidence_valid():
    """verify_evidence returns passed=True for valid evidence."""
    evidence = [
        Evidence(doc_id="doc1", page=1, quote="Quote text", verified=True),
    ]
    result = verify_evidence(evidence)
    assert result.passed == True
    assert len(result.errors) == 0


def test_verify_evidence_empty_quote():
    """verify_evidence detects empty quote."""
    evidence = [
        Evidence(doc_id="doc1", page=1, quote="", verified=False),
    ]
    result = verify_evidence(evidence)
    assert result.passed == False
    assert "empty quote" in result.errors[0]


def test_sanity_check_dates_valid():
    """sanity_check_dates passes for dates in range."""
    dates = ["2024-01-15", "2024-02-15"]
    result = sanity_check_dates(dates, min_date="2024-01-01", max_date="2024-12-31")
    assert result.passed == True


def test_sanity_check_dates_out_of_range():
    """sanity_check_dates fails for dates out of range."""
    dates = ["2020-01-01"]  # Before min_date
    result = sanity_check_dates(dates, min_date="2024-01-01", max_date="2024-12-31")
    assert result.passed == False
    assert "before min_date" in result.errors[0]


def test_sanity_check_totals_valid():
    """sanity_check_totals passes when total matches."""
    line_items = [{"amount": 100}, {"amount": 200}]
    result = sanity_check_totals(line_items, total=300)
    assert result.passed == True


def test_sanity_check_totals_mismatch():
    """sanity_check_totals fails when total doesn't match."""
    line_items = [{"amount": 100}, {"amount": 200}]
    result = sanity_check_totals(line_items, total=500)  # Expected 500, got 300
    assert result.passed == False
    assert "Total mismatch" in result.errors[0]


def test_verify_output_valid():
    """verify_output passes for valid output."""
    output = {
        "agent": "test_agent",
        "version": "1.0",
        "findings": [],
        "result": {},
    }
    result = verify_output(output)
    assert result.passed == True


def test_verify_output_invalid_schema():
    """verify_output fails for invalid schema."""
    output = {
        "agent": 123,  # Wrong type
        "version": "1.0",
        "findings": [],
        "result": {},
    }
    result = verify_output(output)
    assert result.passed == False


def test_verify_output_with_evidence_errors():
    """verify_output fails when evidence has errors."""
    output = {
        "agent": "test_agent",
        "version": "1.0",
        "findings": [],
        "result": {},
        "evidence": [
            Evidence(doc_id="doc1", page=1, quote="", verified=False),
        ],
    }
    result = verify_output(output)
    assert result.passed == False
    assert "empty quote" in result.errors[0]


def test_is_rejected():
    """is_rejected returns True for rejected output."""
    output = {
        "agent": "test_agent",
        "version": "1.0",
        "findings": [],
        "result": {},
        "evidence": [
            Evidence(doc_id="doc1", page=1, quote="", verified=False),
        ],
    }
    assert is_rejected(output) == True


def test_is_rejected_valid():
    """is_rejected returns False for valid output."""
    output = {
        "agent": "test_agent",
        "version": "1.0",
        "findings": [],
        "result": {},
    }
    assert is_rejected(output) == False


def test_get_rejection_reason():
    """get_rejection_reason returns reason for rejection."""
    output = {
        "agent": "test_agent",
        "version": "1.0",
        "findings": [],
        "result": {},
        "evidence": [
            Evidence(doc_id="doc1", page=1, quote="", verified=False),
        ],
    }
    reason = get_rejection_reason(output)
    assert reason is not None
    assert "Verification failed" in reason


def test_get_rejection_reason_valid():
    """get_rejection_reason returns None for valid output."""
    output = {
        "agent": "test_agent",
        "version": "1.0",
        "findings": [],
        "result": {},
    }
    reason = get_rejection_reason(output)
    assert reason is None

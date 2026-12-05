"""Red flag tests: hidden exclusions, incomplete pricing, commercial flags.

Tests that redflags.py correctly detects red flags.
"""
from __future__ import annotations

import pytest

from agents.bid_leveler.redflags import detect_red_flags, summarize_red_flags


def test_detect_hidden_exclusions():
    """detect_red_flags detects hidden exclusions."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
            "r-002": {"status": "excluded", "evidence": "page 2, line 5"},
        },
    }
    pricing = [{"bid": "bidA", "quoted": 1000000.0, "adders": [], "leveled_total": 1000000.0}]
    red_flags = detect_red_flags(matrix, pricing)
    assert len(red_flags["hidden_exclusions"]) == 1
    assert red_flags["hidden_exclusions"][0]["bid_id"] == "bidA"
    assert red_flags["hidden_exclusions"][0]["row_id"] == "r-002"


def test_detect_no_hidden_exclusions():
    """detect_red_flags does not report hidden exclusions when none exist."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
            "r-002": {"status": "included", "evidence": "page 2, line 5"},
        },
    }
    pricing = [{"bid": "bidA", "quoted": 1000000.0, "adders": [], "leveled_total": 1000000.0}]
    red_flags = detect_red_flags(matrix, pricing)
    assert len(red_flags["hidden_exclusions"]) == 0


def test_detect_incomplete_pricing():
    """detect_red_flags detects incomplete pricing."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
        },
    }
    pricing = [{"bid": "bidA", "quoted": 1000000.0, "adders": [], "leveled_total": 1000000.0}]
    red_flags = detect_red_flags(matrix, pricing)
    assert len(red_flags["incomplete_pricing"]) == 1
    assert red_flags["incomplete_pricing"][0]["bid_id"] == "bidA"


def test_detect_no_incomplete_pricing():
    """detect_red_flags does not report incomplete pricing when adders exist."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
        },
    }
    pricing = [{"bid": "bidA", "quoted": 1000000.0, "adders": [{"row_id": "r-002", "amount": 5000.0}], "leveled_total": 1005000.0}]
    red_flags = detect_red_flags(matrix, pricing)
    assert len(red_flags["incomplete_pricing"]) == 0


def test_detect_high_margin():
    """detect_red_flags detects high margin."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
        },
    }
    # 60% margin: (1600000 - 1000000) / 1000000 = 0.6 = 60%
    pricing = [{"bid": "bidA", "quoted": 1000000.0, "adders": [{"row_id": "r-002", "amount": 600000.0}], "leveled_total": 1600000.0}]
    red_flags = detect_red_flags(matrix, pricing)
    assert len(red_flags["commercial"]) == 1
    assert red_flags["commercial"][0]["bid_id"] == "bidA"
    assert red_flags["commercial"][0]["margin"] == 60.0


def test_summarize_red_flags():
    """summarize_red_flags generates a summary."""
    red_flags = {
        "hidden_exclusions": [{"bid_id": "bidA", "row_id": "r-002", "evidence": "page 2, line 5"}],
        "incomplete_pricing": [{"bid_id": "bidA", "message": "No adders applied to bid bidA"}],
        "commercial": [{"bid_id": "bidA", "margin": 50.0, "message": "High margin: bidA has 50.0% margin"}],
    }
    summary = summarize_red_flags(red_flags)
    assert "Hidden exclusions: 1" in summary
    assert "Incomplete pricing: 1" in summary
    assert "Commercial flags: 1" in summary


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

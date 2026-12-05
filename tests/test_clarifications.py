"""Clarification tests: draft clarification questions for bid leveling.

Tests that clarifications.py correctly drafts questions for unclear/excluded rows.
"""
from __future__ import annotations

import pytest

from agents.bid_leveler.clarifications import draft_clarifications


def test_draft_clarifications_included():
    """draft_clarifications does not ask questions for included rows."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
            "r-002": {"status": "included", "evidence": "page 2, line 5"},
        },
    }
    clarifications = draft_clarifications(["bidA"], matrix)
    assert clarifications == {}


def test_draft_clarifications_excluded():
    """draft_clarifications asks questions for excluded rows."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
            "r-002": {"status": "excluded", "evidence": "page 2, line 5"},
        },
    }
    clarifications = draft_clarifications(["bidA"], matrix)
    assert "bidA" in clarifications
    assert len(clarifications["bidA"]) == 1
    assert "r-002" in clarifications["bidA"][0]


def test_draft_clarifications_unclear():
    """draft_clarifications asks questions for unclear rows."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
            "r-002": {"status": "unclear", "evidence": "page 2, line 5"},
        },
    }
    clarifications = draft_clarifications(["bidA"], matrix)
    assert "bidA" in clarifications
    assert len(clarifications["bidA"]) == 1
    assert "r-002" in clarifications["bidA"][0]


def test_draft_clarifications_multiple_bids():
    """draft_clarifications handles multiple bids."""
    matrix = {
        "bidA": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
            "r-002": {"status": "excluded", "evidence": "page 2, line 5"},
        },
        "bidB": {
            "r-001": {"status": "included", "evidence": "page 1, line 10"},
            "r-002": {"status": "unclear", "evidence": "page 2, line 5"},
        },
    }
    clarifications = draft_clarifications(["bidA", "bidB"], matrix)
    assert "bidA" in clarifications
    assert "bidB" in clarifications
    assert len(clarifications["bidA"]) == 1
    assert len(clarifications["bidB"]) == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

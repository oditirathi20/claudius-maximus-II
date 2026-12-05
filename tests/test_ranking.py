"""Ranking tests: before/after ranking, recommendation.

Tests that ranking.py correctly ranks bids and detects flips.
"""
from __future__ import annotations

import pytest

from agents.bid_leveler.ranking import rank_bids, detect_flip, recommend


def test_rank_bids():
    """rank_bids sorts bids by leveled_total."""
    bids = [
        {"bid_id": "bidA", "leveled_total": 1092000.0},
        {"bid_id": "bidB", "leveled_total": 1144000.0},
        {"bid_id": "bidC", "leveled_total": 1080000.0},
    ]
    ranked = rank_bids(bids)
    # Should return list of bid_ids sorted by leveled_total
    assert ranked[0] == "bidC"  # lowest
    assert ranked[1] == "bidA"
    assert ranked[2] == "bidB"  # highest


def test_detect_flip():
    """detect_flip detects which bids changed rank."""
    ranking_before = ["bidA", "bidB", "bidC"]
    ranking_after = ["bidC", "bidA", "bidB"]
    flips = detect_flip(ranking_before, ranking_after)
    assert len(flips) == 3
    # bidA improved from rank 0 to rank 1
    # bidB improved from rank 1 to rank 2
    # bidC improved from rank 2 to rank 0
    assert flips[0][0] == "bidA"
    assert flips[1][0] == "bidB"
    assert flips[2][0] == "bidC"


def test_recommend_no_flip():
    """recommend generates a recommendation when no flip."""
    bids = [
        {"bid_id": "bidA", "leveled_total": 1092000.0},
        {"bid_id": "bidB", "leveled_total": 1144000.0},
    ]
    ranking_before = ["bidA", "bidB"]
    ranking_after = ["bidA", "bidB"]
    rec = recommend(bids, ranking_before, ranking_after)
    assert rec["bid"] == "bidA"
    assert len(rec["reasons"]) > 0
    assert not rec["needs_human"]


def test_recommend_tie():
    """recommend returns needs_human=True when there's a tie."""
    bids = [
        {"bid_id": "bidA", "leveled_total": 1092000.0},
        {"bid_id": "bidB", "leveled_total": 1092000.0},
    ]
    ranking_before = ["bidA", "bidB"]
    ranking_after = ["bidA", "bidB"]
    rec = recommend(bids, ranking_before, ranking_after)
    assert rec["bid"] is None
    assert rec["needs_human"]
    # Check that "Tie for lowest" is in the reasons list
    assert any("Tie for lowest" in reason for reason in rec["reasons"])


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

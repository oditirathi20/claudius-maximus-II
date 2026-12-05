"""Pricing tests: deterministic common-scope re-pricing.

Tests that pricing.py correctly adds assumptions to quoted prices.
"""
from __future__ import annotations

import pytest

from agents.bid_leveler.pricing import calculate_adder, level_bids


def test_calculate_adder_percent():
    """calculate_adder adds percent of equipment price correctly."""
    quoted = 1000000.0
    assumption = {"amount": 4.0, "amount_type": "percent_of_equipment", "source": "assumption"}
    adder = calculate_adder(quoted, assumption)
    assert adder == 40000.0


def test_calculate_adder_lump_sum():
    """calculate_adder adds lump sum correctly."""
    quoted = 1000000.0
    assumption = {"amount": 5000.0, "amount_type": "lump_sum", "source": "assumption"}
    adder = calculate_adder(quoted, assumption)
    assert adder == 5000.0


def test_level_bids_single_bid():
    """level_bids re-prices a single bid correctly."""
    bids = [{"bid_id": "bidA", "quoted_price": 1050000.0}]
    assumptions = [
        {"row_id": "r-003", "amount": 4.0, "amount_type": "percent_of_equipment", "source": "assumption"},
        {"row_id": "r-006", "amount": 2.0, "amount_type": "percent_of_equipment", "source": "assumption"},
    ]
    result = level_bids(bids, assumptions)
    assert len(result) == 1
    assert result[0]["bid"] == "bidA"
    # r-003: 4% of 1050000 = 42000
    # r-006: 2% of 1050000 = 21000
    # leveled_total = 1050000 + 42000 + 21000 = 1113000
    assert result[0]["leveled_total"] == 1113000.0
    assert len(result[0]["adders"]) == 2


def test_level_bids_multiple_bids():
    """level_bids re-prices multiple bids correctly."""
    bids = [
        {"bid_id": "bidA", "quoted_price": 1050000.0},
        {"bid_id": "bidB", "quoted_price": 1100000.0},
    ]
    assumptions = [
        {"row_id": "r-003", "amount": 4.0, "amount_type": "percent_of_equipment", "source": "assumption"},
    ]
    result = level_bids(bids, assumptions)
    assert len(result) == 2
    # bidA: 1050000 + 42000 = 1092000
    # bidB: 1100000 + 44000 = 1144000
    assert result[0]["leveled_total"] == 1092000.0
    assert result[1]["leveled_total"] == 1144000.0


def test_level_bids_ties_keep_order():
    """level_bids keeps ties in the original order."""
    bids = [
        {"bid_id": "bidA", "quoted_price": 1050000.0},
        {"bid_id": "bidB", "quoted_price": 1050000.0},
    ]
    assumptions = []
    result = level_bids(bids, assumptions)
    assert len(result) == 2
    # Ties should keep the original order
    assert result[0]["bid"] == "bidA"
    assert result[1]["bid"] == "bidB"


def test_level_bids_adder_labels_present():
    """level_bids includes assumption labels in adders."""
    bids = [{"bid_id": "bidA", "quoted_price": 1050000.0}]
    assumptions = [
        {"row_id": "r-003", "amount": 4.0, "amount_type": "percent_of_equipment", "source": "assumption"},
    ]
    result = level_bids(bids, assumptions)
    assert len(result) == 1
    # Check that adder label is present
    adder = result[0]["adders"][0]
    assert "assumption" in adder
    assert adder["assumption"] == "assumption"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

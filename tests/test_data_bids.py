"""Data tests: Project Alpha 3 bids.

Tests that the bids data is correctly structured.
"""
from __future__ import annotations

import json

from pathlib import Path


def test_project_alpha_3_s1_bids():
    """test_project_alpha_3_s1_bids loads the bids data."""
    with Path("/home/denver/Projects/hackthon/data/bids/project_alpha_3_s1_bids.json").open() as f:
        data = json.load(f)
    assert "bids" in data
    assert len(data["bids"]) == 3
    assert data["bids"][0]["bid_id"] == "bidA"
    assert data["bids"][1]["bid_id"] == "bidB"
    assert data["bids"][2]["bid_id"] == "bidC"


def test_project_alpha_3_s1_answer_key():
    """test_project_alpha_3_s1_answer_key loads the answer key data."""
    with Path("/home/denver/Projects/hackthon/data/bids/project_alpha_3_s1_answer_key.json").open() as f:
        data = json.load(f)
    assert "assumptions" in data
    assert "expected_leveled" in data
    assert len(data["assumptions"]) == 3
    assert len(data["expected_leveled"]) == 3
    assert data["expected_leveled"][0]["bid_id"] == "bidA"
    assert data["expected_leveled"][0]["leveled_total"] == 1092000.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

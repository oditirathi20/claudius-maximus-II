"""Approval queue tests: minimal UI.

Tests that approval_queue.py correctly renders the approval queue.
"""
from __future__ import annotations

import pytest

from ui.approval_queue import render_approval_queue, render_review_item


def test_render_approval_queue():
    """test_render_approval_queue renders approval queue page."""
    pending_reviews = {
        "bidA": [
            {"finding_id": "T1", "status": "pending"},
            {"finding_id": "T2", "status": "pending"},
        ],
        "bidB": [
            {"finding_id": "T3", "status": "pending"},
        ],
    }
    page = render_approval_queue(pending_reviews)
    assert page["title"] == "Approval Queue"
    assert "bidA" in page["pending_reviews"]
    assert "bidB" in page["pending_reviews"]


def test_render_review_item():
    """test_render_review_item renders review item."""
    finding = {
        "finding_id": "T1",
        "label": "Startup and commissioning",
        "status": "included",
    }
    item = render_review_item("bidA", "T1", finding, "pending")
    assert item["bid_id"] == "bidA"
    assert item["finding_id"] == "T1"
    assert item["finding"] == finding
    assert item["review_status"] == "pending"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

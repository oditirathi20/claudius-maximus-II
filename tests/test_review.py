"""Human review pass tests: false-positive estimate.

Tests that review.py correctly estimates false positives.
"""
from __future__ import annotations

import pytest

from eval.review import estimate_false_positives, review_findings


def test_estimate_false_positives_perfect():
    """test_estimate_false_positives_perfect estimates zero false positives."""
    predictions = {"bidA": ["T1", "T2"], "bidB": ["T3"]}
    ground_truth = ["T1", "T2", "T3"]
    false_positives = estimate_false_positives(predictions, ground_truth)
    assert false_positives == 0.0


def test_estimate_false_positives_partial():
    """test_estimate_false_positives_partial estimates partial false positives."""
    predictions = {"bidA": ["T1", "T2", "T4"], "bidB": ["T3"]}
    ground_truth = ["T1", "T2", "T3"]
    false_positives = estimate_false_positives(predictions, ground_truth)
    assert false_positives == 0.25


def test_estimate_false_positives_empty():
    """test_estimate_false_positives_empty handles empty predictions."""
    predictions = {}
    ground_truth = ["T1", "T2"]
    false_positives = estimate_false_positives(predictions, ground_truth)
    assert false_positives == 0.0


def test_review_findings_accepted():
    """test_review_findings_accepted reviews accepted findings."""
    findings = {"bidA": {"T1": "included", "T2": "included"}}
    human_review = {"bidA": {"T1": "accepted", "T2": "accepted"}}
    reviewed = review_findings(findings, human_review)
    assert reviewed["bidA"]["T1"] == "accepted"
    assert reviewed["bidA"]["T2"] == "accepted"


def test_review_findings_rejected():
    """test_review_findings_rejected reviews rejected findings."""
    findings = {"bidA": {"T1": "included", "T2": "included"}}
    human_review = {"bidA": {"T1": "rejected", "T2": "accepted"}}
    reviewed = review_findings(findings, human_review)
    assert reviewed["bidA"]["T1"] == "rejected"
    assert reviewed["bidA"]["T2"] == "accepted"


def test_review_findings_missing():
    """test_review_findings_missing handles missing human review."""
    findings = {"bidA": {"T1": "included", "T2": "included"}}
    human_review = {"bidA": {"T1": "accepted"}}
    reviewed = review_findings(findings, human_review)
    assert reviewed["bidA"]["T1"] == "accepted"
    assert reviewed["bidA"]["T2"] == "accepted"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

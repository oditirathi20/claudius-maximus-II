"""Metrics tests: implement all metrics.

Tests that metrics.py correctly calculates all metrics.
"""
from __future__ import annotations

import pytest

from eval.metrics import (
    calculate_recall,
    calculate_precision,
    calculate_f1,
    calculate_coverage,
    calculate_accuracy,
    calculate_trap_recall,
)


def test_calculate_recall_perfect():
    """test_calculate_recall_perfect calculates perfect recall."""
    predictions = {"bidA": ["T1", "T2", "T3"], "bidB": ["T4", "T5"]}
    ground_truth = ["T1", "T2", "T3", "T4", "T5"]
    recall = calculate_recall(predictions, ground_truth)
    assert recall == 1.0


def test_calculate_recall_partial():
    """test_calculate_recall_partial calculates partial recall."""
    predictions = {"bidA": ["T1", "T2"], "bidB": ["T4"]}
    ground_truth = ["T1", "T2", "T3", "T4", "T5"]
    recall = calculate_recall(predictions, ground_truth)
    assert recall == 0.6


def test_calculate_recall_empty():
    """test_calculate_recall_empty handles empty ground truth."""
    predictions = {"bidA": ["T1", "T2"]}
    ground_truth = []
    recall = calculate_recall(predictions, ground_truth)
    assert recall == 1.0


def test_calculate_precision_perfect():
    """test_calculate_precision_perfect calculates perfect precision."""
    predictions = {"bidA": ["T1", "T2"], "bidB": ["T3"]}
    ground_truth = ["T1", "T2", "T3"]
    precision = calculate_precision(predictions, ground_truth)
    assert precision == 1.0


def test_calculate_precision_partial():
    """test_calculate_precision_partial calculates partial precision."""
    predictions = {"bidA": ["T1", "T2", "T6"], "bidB": ["T4"]}
    ground_truth = ["T1", "T2", "T3"]
    precision = calculate_precision(predictions, ground_truth)
    assert precision == 0.5


def test_calculate_precision_empty():
    """test_calculate_precision_empty handles empty predictions."""
    predictions = {}
    ground_truth = ["T1", "T2"]
    precision = calculate_precision(predictions, ground_truth)
    assert precision == 1.0


def test_calculate_f1():
    """test_calculate_f1 calculates F1 score."""
    precision = 0.8
    recall = 0.6
    f1 = calculate_f1(precision, recall)
    assert f1 == 0.6857142857142857


def test_calculate_coverage_perfect():
    """test_calculate_coverage_perfect calculates perfect coverage."""
    predictions = {"bidA": ["T1", "T2"], "bidB": ["T3"]}
    ground_truth = {"bidA": "T1", "bidB": "T3"}
    coverage = calculate_coverage(predictions, ground_truth)
    assert coverage == 1.0


def test_calculate_accuracy_perfect():
    """test_calculate_accuracy_perfect calculates perfect accuracy."""
    predictions = {"bidA": {"T1": "included", "T2": "included"}}
    ground_truth = {"bidA": {"T1": "included", "T2": "included"}}
    accuracy = calculate_accuracy(predictions, ground_truth)
    assert accuracy == 1.0


def test_calculate_trap_recall():
    """test_calculate_trap_recall calculates per-trap recall."""
    predictions = {"bidA": ["T1", "T2"], "bidB": ["T3"]}
    ground_truth = ["T1", "T2", "T3", "T4"]
    trap_recall = calculate_trap_recall(predictions, ground_truth)
    assert trap_recall["T1"] == 0.25
    assert trap_recall["T3"] == 0.25
    assert trap_recall["T4"] == 0.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

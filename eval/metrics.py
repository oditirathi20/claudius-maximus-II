"""Metrics for eval.

Provides evaluation metrics for bid leveling.
"""
from __future__ import annotations
from typing import Any

import json


def calculate_recall(
    predictions: dict[str, list[str]],
    ground_truth: list[str],
) -> float:
    """Calculate recall metric.

    Args:
        predictions: Predicted trap IDs by bid
        ground_truth: Ground truth trap IDs

    Returns:
        Recall metric
    """
    if not ground_truth:
        return 1.0
    predicted_traps = set()
    for bid, traps in predictions.items():
        predicted_traps.update(traps)
    return len(predicted_traps.intersection(set(ground_truth))) / len(ground_truth)


def calculate_precision(
    predictions: dict[str, list[str]],
    ground_truth: list[str],
) -> float:
    """Calculate precision metric.

    Args:
        predictions: Predicted trap IDs by bid
        ground_truth: Ground truth trap IDs

    Returns:
        Precision metric
    """
    if not predictions:
        return 1.0
    predicted_traps = set()
    for bid, traps in predictions.items():
        predicted_traps.update(traps)
    return len(predicted_traps.intersection(set(ground_truth))) / len(predicted_traps)


def calculate_f1(
    precision: float,
    recall: float,
) -> float:
    """Calculate F1 score.

    Args:
        precision: Precision metric
        recall: Recall metric

    Returns:
        F1 score
    """
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def calculate_coverage(
    predictions: dict[str, list[str]],
    ground_truth: dict[str, str],
) -> float:
    """Calculate coverage metric.

    Args:
        predictions: Predicted trap IDs by bid
        ground_truth: Ground truth trap IDs by bid

    Returns:
        Coverage metric
    """
    if not ground_truth:
        return 1.0
    covered = 0
    total = len(ground_truth)
    for bid, trap_id in ground_truth.items():
        if trap_id in predictions.get(bid, []):
            covered += 1
    return covered / total


def calculate_accuracy(
    predictions: dict[str, dict[str, str]],
    ground_truth: dict[str, dict[str, str]],
) -> float:
    """Calculate accuracy metric.

    Args:
        predictions: Predicted findings by bid
        ground_truth: Ground truth findings by bid

    Returns:
        Accuracy metric
    """
    if not ground_truth:
        return 1.0
    correct = 0
    total = 0
    for bid in ground_truth:
        if bid in predictions:
            pred = predictions[bid]
            truth = ground_truth[bid]
            for finding_id, finding in truth.items():
                total += 1
                if finding_id in pred:
                    correct += 1
    return correct / total if total > 0 else 1.0


def calculate_trap_recall(
    predictions: dict[str, list[str]],
    ground_truth: list[str],
) -> dict[str, float]:
    """Calculate per-trap recall.

    Args:
        predictions: Predicted trap IDs by bid
        ground_truth: Ground truth trap IDs

    Returns:
        Per-trap recall dictionary
    """
    trap_recall = {}
    for trap_id in ground_truth:
        predicted_traps = set()
        for bid, traps in predictions.items():
            predicted_traps.update(traps)
        trap_recall[trap_id] = len(predicted_traps.intersection({trap_id})) / len(ground_truth)
    return trap_recall


if __name__ == "__main__":
    # Example usage
    print("metrics.py - evaluation metrics for bid leveling")
    print("Usage: python -m eval.metrics")

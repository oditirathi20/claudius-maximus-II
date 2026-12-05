"""Human review pass for eval.

Provides false-positive estimation for human review.
"""
from __future__ import annotations
from typing import Any


def estimate_false_positives(
    predictions: dict[str, list[str]],
    ground_truth: list[str],
) -> float:
    """Estimate false positive rate.

    Args:
        predictions: Predicted trap IDs by bid
        ground_truth: Ground truth trap IDs

    Returns:
        False positive rate estimate
    """
    if not predictions:
        return 0.0
    predicted_traps = set()
    for bid, traps in predictions.items():
        predicted_traps.update(traps)
    if not predicted_traps:
        return 0.0
    return len(predicted_traps - set(ground_truth)) / len(predicted_traps)


def review_findings(
    findings: dict[str, dict[str, str]],
    human_review: dict[str, str],
) -> dict[str, dict[str, str]]:
    """Review findings with human review.

    Args:
        findings: Findings by bid
        human_review: Human review by bid

    Returns:
        Reviewed findings by bid
    """
    reviewed = {}
    for bid, findings_data in findings.items():
        reviewed[bid] = {}
        for finding_id, finding in findings_data.items():
            review = human_review.get(bid, {}).get(finding_id, "accepted")
            reviewed[bid][finding_id] = review
    return reviewed


if __name__ == "__main__":
    # Example usage
    print("review.py - human review pass for eval")
    print("Usage: python -m eval.review")

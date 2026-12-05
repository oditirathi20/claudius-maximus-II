"""Clarification question drafting for bid leveling.

Generates questions for vendors about unclear/excluded rows.
"""
from __future__ import annotations
from typing import Any


def draft_clarifications(
    bids: list[dict],
    matrix: dict[str, dict],
) -> dict[str, list[str]]:
    """Draft clarification questions for vendors.

    Args:
        bids: List of bids with bid_id
        matrix: Matrix mapping bid_id -> row_id -> {status, evidence}

    Returns:
        Dict mapping bid_id -> list of clarification questions
    """
    clarifications = {}

    for bid_id, row_matrix in matrix.items():
        questions = []
        for row_id, info in row_matrix.items():
            status = info.get("status", "")
            evidence = info.get("evidence", "")

            if status in ("unclear", "excluded"):
                if status == "unclear":
                    question = f"Can you clarify whether '{row_id}' is included in your bid?"
                else:
                    question = f"Your bid appears to exclude '{row_id}'. Is this intentional?"

                # Reference the exact wording from evidence
                if evidence:
                    question += f" (from your document: {evidence[:50]}...)"

                questions.append(question)

        if questions:
            clarifications[bid_id] = questions

    return clarifications


if __name__ == "__main__":
    # Example usage
    print("clarifications.py - clarification question drafting for bid leveling")
    print("Usage: python -m agents.bid_leveler.clarifications <bids_json>")

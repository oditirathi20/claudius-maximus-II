"""Red flag detection for bid leveling.

Detects hidden exclusions, incomplete pricing, and commercial red flags.
"""
from __future__ import annotations
from typing import Any


def detect_red_flags(
    matrix: dict[str, dict],
    pricing: list[dict],
) -> dict[str, list[dict]]:
    """Detect red flags in the bid leveling data.

    Args:
        matrix: Matrix mapping bid_id -> row_id -> {status, evidence}
        pricing: List of leveled bids with adders

    Returns:
        Dict mapping red_flag_type -> list of red flag descriptions
    """
    red_flags = {
        "hidden_exclusions": [],
        "incomplete_pricing": [],
        "commercial": [],
    }

    # Check for hidden exclusions
    for bid_id, row_matrix in matrix.items():
        for row_id, info in row_matrix.items():
            if info.get("status") == "excluded":
                evidence = info.get("evidence", "")
                red_flags["hidden_exclusions"].append({
                    "bid_id": bid_id,
                    "row_id": row_id,
                    "evidence": evidence,
                })

    # Check for incomplete pricing - adders list is empty but matrix has rows
    for bid in pricing:
        bid_id = bid["bid"]
        adders = bid.get("adders", [])
        if not adders and bid_id in matrix:
            red_flags["incomplete_pricing"].append({
                "bid_id": bid_id,
                "message": f"No adders applied to bid {bid_id}",
            })

    # Check for commercial red flags
    for bid in pricing:
        leveled = bid["leveled_total"]
        quoted = bid["quoted"]
        if quoted > 0:
            margin = ((leveled - quoted) / quoted) * 100
            if margin > 50:
                red_flags["commercial"].append({
                    "bid_id": bid["bid"],
                    "margin": round(margin, 2),
                    "message": f"High margin: {bid['bid']} has {round(margin, 2)}% margin",
                })

    return red_flags


def summarize_red_flags(red_flags: dict[str, list[dict]]) -> str:
    """Generate a summary of red flags.

    Args:
        red_flags: Dict mapping red_flag_type -> list of red flag descriptions

    Returns:
        Summary string
    """
    summary = []
    summary.append("Red Flag Summary:")
    summary.append(f"  Hidden exclusions: {len(red_flags['hidden_exclusions'])}")
    summary.append(f"  Incomplete pricing: {len(red_flags['incomplete_pricing'])}")
    summary.append(f"  Commercial flags: {len(red_flags['commercial'])}")
    return "\n".join(summary)


if __name__ == "__main__":
    # Example usage
    print("redflags.py - red flag detection for bid leveling")
    print("Usage: python -m agents.bid_leveler.redflags <bids_json>")

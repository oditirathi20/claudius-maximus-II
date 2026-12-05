"""Ranking and recommendation for bid leveling.

Compares ranking before vs after leveling, detects flips, and generates recommendations.
"""
from __future__ import annotations
from typing import Any


def rank_bids(bids: list[dict], key: str = "leveled_total") -> list[str]:
    """Sort bids by the given key in ascending order.

    Args:
        bids: List of bids with a "leveled_total" key
        key: The key to sort by (default: "leveled_total")

    Returns:
        List of bid_ids sorted by the key
    """
    return [b["bid_id"] for b in sorted(bids, key=lambda b: b.get(key, float("inf")), reverse=False)]


def detect_flip(
    ranking_before: list[str],
    ranking_after: list[str],
) -> list[tuple[str, int, int, int]]:
    """Detect which bids changed rank and by how much.

    Args:
        ranking_before: List of bid_ids ranked before leveling
        ranking_after: List of bid_ids ranked after leveling

    Returns:
        List of (bid_id, rank_before, rank_after, amount_of_change)
    """
    flip = []
    before_map = {bid: rank for rank, bid in enumerate(ranking_before)}
    after_map = {bid: rank for rank, bid in enumerate(ranking_after)}

    all_bids = set(ranking_before) | set(ranking_after)
    for bid in all_bids:
        rank_before = before_map.get(bid, -1)
        rank_after = after_map.get(bid, -1)
        if rank_before != rank_after:
            amount = rank_before - rank_after  # Positive means improved
            flip.append((bid, rank_before, rank_after, amount))

    return sorted(flip, key=lambda x: x[1])  # Sort by rank_before


def recommend(
    bids: list[dict],
    ranking_before: list[str],
    ranking_after: list[str],
) -> dict[str, Any]:
    """Generate a recommendation based on leveled ranking.

    Args:
        bids: List of leveled bids
        ranking_before: List of bid_ids ranked before leveling
        ranking_after: List of bid_ids ranked after leveling

    Returns:
        Recommendation dict with bid, reasons, needs_human
    """
    ranked = rank_bids(bids, "leveled_total")
    if not ranked:
        return {
            "bid": None,
            "reasons": ["No bids to rank"],
            "needs_human": True,
        }

    best_bid = ranked[0]
    reasons = [f"{best_bid} has the lowest leveled total"]

    # Check for flip
    flips = detect_flip(ranking_before, ranking_after)
    if flips:
        reasons.append(
            "Ranking flipped: "
            + "; ".join(f"{f[0]} (rank {f[1] + 1} -> {f[2] + 1})" for f in flips)
        )

    # Check for ties - look for multiple bids with the same minimum total
    leveled_totals = {b["bid_id"]: b["leveled_total"] for b in bids}
    min_total = min(leveled_totals.values())
    tied_bids = [bid_id for bid_id, total in leveled_totals.items() if total == min_total]
    if len(tied_bids) > 1:
        reasons.append(f"Tie for lowest: {', '.join(tied_bids)}")
        return {
            "bid": None,
            "reasons": reasons,
            "needs_human": True,
        }

    return {
        "bid": best_bid,
        "reasons": reasons,
        "needs_human": False,
    }


if __name__ == "__main__":
    # Example usage
    print("ranking.py - ranking and recommendation for bid leveling")
    print("Usage: python -m agents.bid_leveler.ranking <bids_json>")

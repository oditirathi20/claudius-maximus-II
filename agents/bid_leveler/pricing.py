"""Deterministic common-scope re-pricing.

For each excluded/unclear required row, add an adder from assumptions.yaml.
Leveled totals are exact to the cent.
"""
from __future__ import annotations

from pathlib import Path
import yaml


def load_assumptions(assumptions_path: str | Path) -> list[dict]:
    """Load assumptions from YAML file."""
    with Path(assumptions_path).open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def calculate_adder(
    quoted_price: float,
    assumption: dict,
) -> float:
    """Calculate the adder amount from an assumption.

    Args:
        quoted_price: The quoted price for the bid
        assumption: The assumption from assumptions.yaml

    Returns:
        The adder amount (not the total price)
    """
    amount_type = assumption.get("amount_type", "percent_of_equipment")
    amount = assumption["amount"]

    if amount_type == "percent_of_equipment":
        return quoted_price * (amount / 100.0)
    elif amount_type == "lump_sum":
        return amount
    elif amount_type == "days":
        # Days-based assumptions are not applicable for pricing
        return 0.0
    else:
        return 0.0


def _row_status(rows: dict | None, row_id: str) -> str:
    """Row status for a bid; unmapped rows are treated as unclear."""
    if rows is None:
        return "unclear"
    info = rows.get(row_id)
    if info is None:
        return "unclear"
    return info.get("status", "unclear")


def level_bids(
    bids: list[dict],
    assumptions: list[dict],
) -> list[dict]:
    """Re-price all bids onto the same scope.

    An assumption adder is applied when the bid does NOT include the row:
    status `excluded`, `unclear`, or unmapped. Bids without mapping rows
    (no `rows` field) get every assumption added (conservative common
    scope).

    Args:
        bids: List of bids with quoted prices (and optional `rows` mapping)
        assumptions: Assumptions from assumptions.yaml

    Returns:
        List of repriced bids with adders and leveled totals
    """
    # Group assumptions by row_id
    assumptions_by_row = {}
    for a in assumptions:
        row_id = a["row_id"]
        if row_id not in assumptions_by_row:
            assumptions_by_row[row_id] = []
        assumptions_by_row[row_id].append(a)

    result = []
    for bid in bids:
        quoted = bid["quoted_price"]
        rows = bid.get("rows")
        adders = []
        adder_total = 0.0

        # Apply assumptions to this bid
        for row_id, assumps in assumptions_by_row.items():
            if _row_status(rows, row_id) == "included":
                continue
            # Several rules for one row are alternatives (e.g. weight classes)
            # that cannot be told apart here, so only the smallest is applied.
            priced = [(calculate_adder(quoted, a), a) for a in assumps]
            priced = [p for p in priced if p[0] > 0]
            if priced:
                adder, assumption = min(priced, key=lambda p: p[0])
                adder_total += adder
                kind = assumption.get("amount_type", "percent_of_equipment")
                basis = f"{assumption['amount']}% of quoted price" if kind.startswith("percent") else "lump sum"
                adders.append({
                    "row_id": row_id,
                    "amount": round(adder, 2),
                    "assumption": assumption.get("source", "assumption"),
                    "basis": basis,
                })

        leveled_total = quoted + adder_total
        result.append({
            "bid": bid["bid_id"],
            "bid_id": bid["bid_id"],
            "quoted": bid["quoted_price"],
            "adders": adders,
            "leveled_total": round(leveled_total, 2),
        })

    return result


if __name__ == "__main__":
    # Example usage
    print("pricing.py - deterministic common-scope re-pricing")
    print("Usage: python -m agents.bid_leveler.pricing <bids_json> <assumptions_yaml>")

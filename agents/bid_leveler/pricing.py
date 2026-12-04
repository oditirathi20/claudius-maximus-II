"""Deterministic common-scope re-pricing.

For each excluded/unclear required row, add an adder from assumptions.yaml;
recompute totals. Every adder is labelled with its assumption and is never
presented as a quoted fact; assumptions are user-editable.
See docs/bid_leveler.md §8. Tests: tests/test_pricing.py.
"""
from __future__ import annotations


def reprice(bids: dict, assumptions: dict) -> list[dict]:
    """Returns [{"bid", "quoted", "adders": [{"row_id", "amount", "assumption"}],
    "leveled_total"}]."""
    raise NotImplementedError

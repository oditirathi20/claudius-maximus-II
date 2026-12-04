"""Before/after ranking + recommendation with reasons. See docs/bid_leveler.md §4."""
from __future__ import annotations


def rank(repriced: list[dict]) -> dict:
    """Returns {"ranking_before": [...], "ranking_after": [...],
    "recommendation": {"bid", "reasons", "needs_human"}}."""
    raise NotImplementedError

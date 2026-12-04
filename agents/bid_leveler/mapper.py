"""Map each bid onto each checklist row: included / excluded / unclear /
conflicting, with verbatim evidence verified by common.verify.

For `unclear`-because-silent rows, evidence is "searched pages X-Y, no
mention", marked clearly. Confidence blends model score, verifier result,
and rule hits; below threshold -> needs_human. See docs/bid_leveler.md §4.
"""
from __future__ import annotations


def map_bid(bid_doc_id: str, checklist: list[dict]) -> dict:
    """Returns {row_id: {"status": ..., "evidence": [...], "confidence": ...}}."""
    raise NotImplementedError

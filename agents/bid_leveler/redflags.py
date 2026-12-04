"""Commercial red flags + hidden-exclusion detection (LLM + rules).

Flags: "by others" / N.I.C. / allowance / TBD / "subject to"; exclusions
hidden in clarifications/assumptions/exceptions paragraphs; FOB factory vs
delivered freight; validity shorter than award window; escalation clauses
and surcharges; warranty shorter than spec; lead time ignoring testing
duration; front-loaded payment terms; contradictions between summary and
detail pages. See docs/bid_leveler.md §6.
"""
from __future__ import annotations


def scan(bid_doc_id: str) -> list[dict]:
    """Return red-flag findings (each with evidence)."""
    raise NotImplementedError

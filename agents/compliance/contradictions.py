"""Internal contradictions in a submittal: the same attribute stated
differently in two places (e.g. summary vs detail page). Each contradiction
is a Finding with evidence from both locations.
See docs/compliance_checker.md §4 (step 7).
"""
from __future__ import annotations


def scan(submittal_doc_id: str) -> list[dict]:
    raise NotImplementedError

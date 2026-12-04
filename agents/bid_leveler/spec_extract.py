"""Project-specific checklist rows extracted from the spec: ratings,
standards, accessories, certifications, testing, documentation.
See docs/bid_leveler.md §4 (step 3).
"""
from __future__ import annotations


def extract_rows(spec_doc_ids: list[str], equipment_type: str) -> list[dict]:
    """Return spec-derived checklist rows (source="spec")."""
    raise NotImplementedError

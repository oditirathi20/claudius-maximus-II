"""Required certifications present? (seismic, UL/IEC, listings).
See docs/compliance_checker.md §4 (step 5).
"""
from __future__ import annotations


def check(submittal_doc_id: str, required: list[dict]) -> list[dict]:
    """Returns [{"name", "required", "present", "evidence"}]."""
    raise NotImplementedError

"""Requirement <-> submittal matching, with citations from both documents.

The LLM reads candidate pages and returns value + quote + page; code then
decides pass/fail. See docs/compliance_checker.md §4 (step 3).
"""
from __future__ import annotations


def match(req_id: str, submittal_doc_id: str) -> dict:
    """Returns {"submittal_value", "unit", "submittal_evidence": {...}}."""
    raise NotImplementedError

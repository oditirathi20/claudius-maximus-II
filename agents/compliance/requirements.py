"""Spec -> atomic, checkable requirements.

Tag each with type (numeric/standard/certification/feature/testing/
documentation), unit, tolerance, and mandatory vs preferred (shall/must vs
should/may). See docs/compliance_checker.md §4 (step 2).
"""
from __future__ import annotations


def extract(spec_doc_id: str, section: str | None = None) -> list[dict]:
    raise NotImplementedError

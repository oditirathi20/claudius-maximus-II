"""Complies / deviates / missing summary, blocking deviations first.
Verdict rules and blocking logic: docs/compliance_checker.md §5.
"""
from __future__ import annotations


def summarize(requirements: list[dict], results: list[dict], certs: list[dict]) -> dict:
    """Returns {"complies", "deviates", "missing", "unclear", "blocking"}."""
    raise NotImplementedError

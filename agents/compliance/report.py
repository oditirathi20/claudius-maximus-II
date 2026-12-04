"""Complies / deviates / missing summary, blocking deviations first.
Verdict rules and blocking logic: docs/compliance_checker.md §5.
"""
from __future__ import annotations

_ORDER = {"deviates": 0, "missing": 1, "unclear": 2, "complies": 3}


def sort_results(results: list[dict]) -> list[dict]:
    return sorted(results, key=lambda r: (not r["blocking"], _ORDER[r["verdict"]], r["req_id"]))


def summarize(results: list[dict], certs: list[dict], contradictions: list) -> dict:
    counts = {v: sum(1 for r in results if r["verdict"] == v) for v in _ORDER}
    counts["blocking"] = sum(1 for r in results if r["blocking"])
    counts["certs_not_shown"] = sum(1 for c in certs if c["required"] and c["present"] is not True)
    counts["contradictions"] = len(contradictions)
    return counts

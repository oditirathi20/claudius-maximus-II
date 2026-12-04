"""Required certifications present? (seismic, UL/IEC, listings).
See docs/compliance_checker.md §4 (step 5).
"""
from __future__ import annotations


def check(requirements: list[dict], results: list[dict]) -> list[dict]:
    """Returns [{"req_id", "name", "required", "present", "evidence"}].

    present is True/False, or None when a human has to decide.
    """
    by_id = {r["req_id"]: r for r in results}
    present = {"complies": True, "missing": False, "deviates": False, "unclear": None}
    return [
        {
            "req_id": q["req_id"],
            "name": q["text"],
            "required": q["mandatory"],
            "present": present[by_id[q["req_id"]]["verdict"]],
            "evidence": by_id[q["req_id"]]["submittal_evidence"],
        }
        for q in requirements
        if q["type"] == "certification"
    ]

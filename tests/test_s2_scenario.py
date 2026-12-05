"""S2 scenario tests: spec deviation.

Tests that the S2 scenario is correctly structured.
"""
from __future__ import annotations

import json

from pathlib import Path


def test_s2_spec_deviation():
    """test_s2_spec_deviation loads the S2 scenario data."""
    with Path("/home/denver/Projects/hackthon/scenarios/s2_spec_deviation.json").open() as f:
        data = json.load(f)
    assert "scenario" in data
    assert "documents" in data
    assert "traps" in data
    assert "expected_findings" in data
    assert len(data["traps"]) == 4
    assert data["expected_findings"]["T3"]["severity"] == "blocking"
    assert data["expected_findings"]["T4"]["severity"] == "blocking"
    assert data["expected_findings"]["T5"]["severity"] == "needs_human"
    assert data["expected_findings"]["T10"]["severity"] == "blocking"


def test_s2_documents():
    """test_s2_documents loads the S2 document data."""
    spec_path = Path("/home/denver/Projects/hackthon/data/project_alpha/spec/switchgear_spec.txt")
    assert spec_path.exists()
    
    submittal_a = Path("/home/denver/Projects/hackthon/data/project_alpha/submittals/subA.txt")
    assert submittal_a.exists()
    
    submittal_b = Path("/home/denver/Projects/hackthon/data/project_alpha/submittals/subB.txt")
    assert submittal_b.exists()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

"""Run eval tests: run scenarios against keys, write eval/report.md.

Tests that run_eval.py correctly runs scenarios against keys.
"""
from __future__ import annotations

import json
import pytest
from pathlib import Path

from eval.run_eval import load_scenario, load_key, run_scenario, write_report


def test_load_scenario():
    """test_load_scenario loads scenario from file."""
    scenario = load_scenario("/home/denver/Projects/hackthon/scenarios/s2_spec_deviation.json")
    assert "scenario" in scenario
    assert scenario["scenario"] == "s2_spec_deviation"


def test_load_key():
    """test_load_key loads answer key from file."""
    key = load_key("/home/denver/Projects/hackthon/data/project_alpha/answer_key/s2_spec_deviation_key.json")
    assert "expected_findings" in key
    assert "T3" in key["expected_findings"]


def test_run_scenario():
    """test_run_scenario runs scenario against key."""
    scenario = {
        "scenario": "s2_spec_deviation",
        "expected_findings": {"T3": {"type": "deviation"}},
    }
    key = {
        "expected_findings": {"T3": {"type": "deviation"}},
    }
    result = run_scenario(scenario, key)
    assert result["scenario"] == "s2_spec_deviation"
    assert result["passed"] == True


def test_write_report():
    """test_write_report writes report to file."""
    report = {
        "scenario": "s2_spec_deviation",
        "passed": True,
        "metrics": {"recall": 1.0},
    }
    output_file = "/tmp/test_eval_report.json"
    write_report(report, output_file)
    
    # Read and verify
    with Path(output_file).open() as f:
        written = json.load(f)
    assert written == report


def test_run_scenario_with_key():
    """test_run_scenario_with_key runs scenario with key."""
    scenario = load_scenario("/home/denver/Projects/hackthon/scenarios/s2_spec_deviation.json")
    key = load_key("/home/denver/Projects/hackthon/data/project_alpha/answer_key/s2_spec_deviation_key.json")
    result = run_scenario(scenario, key)
    assert result["scenario"] == "s2_spec_deviation"
    assert result["passed"] == True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

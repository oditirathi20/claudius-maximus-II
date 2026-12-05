"""MCP server tools tests: 7 tools.

Tests that the MCP server tools correctly process bid leveling operations.
"""
from __future__ import annotations

import pytest

from agents.bid_leveler.mcp_server import (
    build_checklist,
    map_bid,
    level_bids,
    draft_clarifications,
    explain_ranking,
    detect_red_flags,
    run_watchdog,
)


def test_build_checklist():
    """test_build_checklist returns a checklist with job_id."""
    result = build_checklist("job-001", ["spec-001.txt"], "switchgear")
    assert result["job_id"] == "job-001"
    assert "checklist" in result


def test_map_bid():
    """test_map_bid returns a mapping with job_id and bid_id."""
    result = map_bid("job-001", "bidA.pdf", "checklist-001")
    assert result["job_id"] == "job-001"
    assert result["bid_id"] == "bidA.pdf"
    assert "matrix" in result


def test_level_bids():
    """test_level_bids returns leveled bids with ranking."""
    result = level_bids("job-001", ["bidA", "bidB", "bidC"])
    assert result["job_id"] == "job-001"
    assert "repriced" in result
    assert "ranking_before" in result
    assert "ranking_after" in result


def test_draft_clarifications():
    """test_draft_clarifications returns clarification questions."""
    result = draft_clarifications("job-001", "bidB")
    assert result["job_id"] == "job-001"
    assert result["bid_id"] == "bidB"
    assert "questions" in result


def test_explain_ranking():
    """test_explain_ranking returns an explanation."""
    result = explain_ranking("job-001")
    assert result["job_id"] == "job-001"
    assert "explanation" in result


def test_detect_red_flags():
    """test_detect_red_flags returns red flags."""
    result = detect_red_flags("job-001", {}, [])
    assert result["job_id"] == "job-001"
    assert "red_flags" in result


def test_run_watchdog():
    """test_run_watchdog returns watchdog status."""
    result = run_watchdog("job-001", [])
    assert result["job_id"] == "job-001"
    assert "events" in result
    assert result["status"] == "pending"


def test_mcp_server_seven_tools():
    """test_mcp_server_seven_tools checks all seven tools exist."""
    assert callable(build_checklist)
    assert callable(map_bid)
    assert callable(level_bids)
    assert callable(draft_clarifications)
    assert callable(explain_ranking)
    assert callable(detect_red_flags)
    assert callable(run_watchdog)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

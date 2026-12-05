"""Bid Leveler MCP server (real FastMCP entry point).

Exposes the seven Bid Leveler tools over MCP:
    python -m agents.bid_leveler.server
"""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from agents.bid_leveler.mcp_server import (
    build_checklist,
    map_bid,
    level_bids,
    detect_red_flags,
    draft_clarifications,
    explain_ranking,
    run_watchdog,
)

mcp = FastMCP("bid_leveler")


@mcp.tool()
def build_checklist_tool(job_id: str, spec_doc_ids: list[str], equipment_type: str) -> dict:
    """Build the baseline checklist for an equipment type."""
    return build_checklist(job_id, spec_doc_ids, equipment_type)


@mcp.tool()
def map_bid_tool(job_id: str, bid_doc_id: str, checklist_id: str) -> dict:
    """Map a bid onto the checklist rows."""
    return map_bid(job_id, bid_doc_id, checklist_id)


@mcp.tool()
def level_bids_tool(job_id: str, bid_ids: list[str], assumptions: list[dict] | None = None) -> dict:
    """Level bids to a common scope and rank before/after."""
    return level_bids(job_id, bid_ids, assumptions)


@mcp.tool()
def detect_red_flags_tool(job_id: str, matrix: dict[str, dict], pricing_rows: list[dict]) -> dict:
    """Detect red flags from a bid mapping matrix and leveled pricing."""
    return detect_red_flags(job_id, matrix, pricing_rows)


@mcp.tool()
def draft_clarifications_tool(job_id: str, bid_id: str) -> dict:
    """Draft vendor clarification questions for one bid."""
    return draft_clarifications(job_id, bid_id)


@mcp.tool()
def explain_ranking_tool(job_id: str) -> dict:
    """Explain the leveled ranking in plain language."""
    return explain_ranking(job_id)


@mcp.tool()
def run_watchdog_tool(job_id: str, events: list[dict]) -> dict:
    """Hand off events to the Watchdog specialist."""
    return run_watchdog(job_id, events)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

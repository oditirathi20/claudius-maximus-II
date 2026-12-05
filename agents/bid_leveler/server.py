"""Bid Leveler MCP server (docs/bid_leveler.md §3).

Run: python -m agents.bid_leveler.server   (stdio transport)
Document paths are relative to KAYA_PROJECT_DIR. Errors come back as
{"error": {"type", "message"}}.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

if __package__ in (None, ""):  # started as a script path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from agents.bid_leveler import mcp_server as tools

load_dotenv()
mcp = FastMCP("bid_leveler")


def _safe(fn: Callable[[], dict]) -> dict:
    try:
        return fn()
    except Exception as exc:  # the caller gets a structured error, not a trace
        return {"error": {"type": type(exc).__name__, "message": str(exc)}}


@mcp.tool()
def build_checklist(job_id: str, spec_doc_ids: list[str], equipment_type: str) -> dict:
    """Build the scope checklist for a bid comparison: baseline rows for the equipment type plus requirements quoted from the spec. Example: job_id="job-001", spec_doc_ids=["spec/26_13_00_switchgear.pdf"], equipment_type="switchgear"."""
    return _safe(lambda: tools.build_checklist(job_id, spec_doc_ids, equipment_type))


@mcp.tool()
def map_bid(job_id: str, bid_doc_id: str, checklist_id: str) -> dict:
    """Map one vendor bid onto a checklist (included, excluded, unclear, conflicting) with quotes. Example: bid_doc_id="bids/bidB.pdf"."""
    return _safe(lambda: tools.map_bid(job_id, bid_doc_id, checklist_id))


@mcp.tool()
def level_bids(job_id: str, bid_ids: list[str], spec_doc_ids: list[str] | None = None, equipment_type: str = "switchgear", need_by: str | None = None, assumptions: list[dict] | None = None) -> dict:
    """Level 1 to 5 vendor bids: find hidden exclusions and commercial red flags, re-price on common scope with labelled assumptions, rank before and after. Example: bid_ids=["bids/bidA.pdf","bids/bidB.pdf"], spec_doc_ids=["spec/26_13_00_switchgear.pdf"], need_by="2027-03-15"."""
    return _safe(lambda: tools.level_bids(job_id, bid_ids, spec_doc_ids, equipment_type, need_by, assumptions))


@mcp.tool()
def draft_clarifications(job_id: str, bid_id: str) -> dict:
    """Clarification questions for one vendor, quoting the bid, after level_bids. Example: bid_id="bidB"."""
    return _safe(lambda: tools.draft_clarifications(job_id, bid_id))


@mcp.tool()
def explain_ranking(job_id: str) -> dict:
    """Explain the leveled ranking and list every assumed adder, after level_bids."""
    return _safe(lambda: tools.explain_ranking(job_id))


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

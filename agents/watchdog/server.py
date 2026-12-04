"""Delay Watchdog MCP server (docs/delay_watchdog.md §3).

Run: python -m agents.watchdog.server   (stdio transport)
Paths are relative to the project folder (KAYA_PROJECT_DIR).
Errors come back as {"error": {"type", "message"}}. No real email is sent.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable

if __package__ in (None, ""):  # started as a script path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from agents.watchdog.service import Watchdog

load_dotenv()
mcp = FastMCP("delay_watchdog")


def _call(fn: Callable[[Watchdog], dict]) -> dict:
    try:
        return fn(Watchdog(os.getenv("KAYA_PROJECT_DIR", "data/project_alpha")))
    except Exception as exc:  # the caller gets a structured error, not a trace
        return {"error": {"type": type(exc).__name__, "message": str(exc)}}


@mcp.tool()
def load_schedule(job_id: str, po_schedule_path: str, start_date: str) -> dict:
    """Load purchase orders and schedule milestones for delivery monitoring and set the simulated start date. Example: job_id="job-001", po_schedule_path="po_schedule", start_date="2027-01-10"."""
    return _call(lambda w: w.load_schedule(job_id, po_schedule_path, start_date))


@mcp.tool()
def load_scenario(job_id: str, scenario_path: str, po_schedule_path: str = "po_schedule") -> dict:
    """Load a scripted event scenario (and the schedule) for a job. Example: job_id="job-001", scenario_path="events/s3_silent_vendor.json"."""
    return _call(lambda w: w.load_scenario(job_id, scenario_path, po_schedule_path))


@mcp.tool()
def ingest_event(job_id: str, event: dict) -> dict:
    """Add one delivery event (vendor_reply, ship_date_change, document_received, milestone_missed, tool_failure). Example event: {"event_id":"ev-9","sim_time":"2027-01-20","type":"ship_date_change","po":"PO-1001","payload":{"new_ship_date":"2027-03-02","text":"Factory slot moved"}}."""
    return _call(lambda w: {"added": w.ingest_event(job_id, event)})


@mcp.tool()
def advance_clock(job_id: str, days: int) -> dict:
    """Move simulated time forward, processing due events and taking ladder actions each day; days=0 re-runs today. Example: job_id="job-001", days=3."""
    return _call(lambda w: {"new_actions": w.advance_clock(job_id, days), "state": w.envelope(job_id).model_dump()})


@mcp.tool()
def evaluate_triggers(job_id: str) -> dict:
    """Run all delivery-risk triggers for today and return findings with evidence; sends nothing. Example: job_id="job-001"."""
    return _call(lambda w: w.envelope(job_id).model_dump())


@mcp.tool()
def draft_action(job_id: str, finding_id: str) -> dict:
    """Preview the next email or escalation for a finding, grounded in the records; sends nothing. Example: job_id="job-001", finding_id="wd-0001"."""
    return _call(lambda w: w.draft_action(job_id, finding_id))


@mcp.tool()
def list_risks(job_id: str) -> dict:
    """At-risk purchase orders ranked by schedule impact. Example: job_id="job-001"."""
    return _call(lambda w: {"risks": w.envelope(job_id).result["risks"]})


@mcp.tool()
def get_outbox(job_id: str) -> dict:
    """Messages in the mock outbox with status (sent, queued, awaiting_approval, rejected). Example: job_id="job-001"."""
    return _call(lambda w: {"outbox": w.get_outbox(job_id)})


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

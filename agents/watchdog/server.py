"""Delay Watchdog MCP server.

Tools (docs/delay_watchdog.md §3):
  load_schedule(job_id, po_schedule_path)
  advance_clock(job_id, days)
  ingest_event(job_id, event)
  evaluate_triggers(job_id)
  draft_action(job_id, finding_id)
  list_risks(job_id)
  get_outbox(job_id)
"""
from __future__ import annotations


def main() -> None:
    """TODO(server): serve the MCP server with the tools above."""
    raise NotImplementedError


if __name__ == "__main__":
    main()

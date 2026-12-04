"""Event ingestion from scenario files (JSON) into the events table.

Event shape and scenario file format: docs/delay_watchdog.md §2 and
docs/scenarios_and_data.md §1. Handles out-of-order events and events
for unknown POs.
"""
from __future__ import annotations


def load_scenario(path: str) -> dict:
    """Load {scenario, seed, start, events} from a JSON file."""
    raise NotImplementedError


def ingest(job_id: str, event: dict) -> None:
    raise NotImplementedError

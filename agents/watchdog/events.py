"""Event shape and scenario files (docs/delay_watchdog.md §2,
docs/scenarios_and_data.md §1), plus the evidence text of each record.
"""
from __future__ import annotations

import json
from pathlib import Path

from common.schemas import Event

from .clock import day


def parse(event: dict) -> Event:
    """Validate one event, including its dates."""
    parsed = Event.model_validate(event)
    day(parsed.sim_time)
    if parsed.type == "ship_date_change":
        if "new_ship_date" not in parsed.payload:
            raise ValueError(f"{parsed.event_id}: ship_date_change needs payload.new_ship_date")
        day(parsed.payload["new_ship_date"])
    return parsed


def load_scenario(path: str) -> dict:
    """Load {scenario, seed, start, events} from a JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    day(data["start"])
    data["events"] = [parse(e).model_dump() for e in data["events"]]
    ids = [e["event_id"] for e in data["events"]]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate event_id in scenario")
    return data


def record_text(event: dict) -> str:
    """The citable page for an event: one line per field."""
    lines = [f"type: {event['type']}", f"po: {event['po']}", f"sim_time: {event['sim_time']}"]
    lines += [f"{k}: {v}" for k, v in event["payload"].items()]
    return "\n".join(lines)


def quote_of(event: dict) -> str:
    text = str(event["payload"].get("text") or "").strip()
    return text if len(text) >= 3 else record_text(event).split("\n")[0]

"""Deterministic triggers (thresholds configurable in .env). See
docs/delay_watchdog.md §4 and §11.

Pure functions over records, visible events and sent messages, so the same
inputs always give the same risks. Each risk has a `window` that identifies
the occurrence, used for idempotency.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date

from common.schemas import Evidence

from . import events as ev
from . import impact
from .clock import day

PO_DOC = "po_schedule/pos.csv"


@dataclass
class Thresholds:
    silence_days: int = 3
    slack_days: int = 14
    review_days: int = 14

    @classmethod
    def from_env(cls) -> "Thresholds":
        return cls(
            int(os.getenv("VENDOR_SILENCE_DAYS", "3")),
            int(os.getenv("SLACK_THRESHOLD_DAYS", "14")),
            int(os.getenv("SUBMITTAL_REVIEW_DAYS", "14")),
        )


@dataclass
class Risk:
    po: str
    trigger: str
    window: str
    summary: str
    evidence: list[Evidence]
    confidence: float
    slack_days: int | None = None
    schedule_days: int | None = None
    moves: list[dict] = field(default_factory=list)
    facts: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.po}|{self.trigger}|{self.window}"


def _event_ev(event: dict) -> Evidence:
    return Evidence(doc_id=f"events/{event['event_id']}", page=1, quote=ev.quote_of(event))


def _evaluate_po(po: dict, history: list[dict], messages: list[dict], schedule: dict, now: date, start: date, t: Thresholds) -> list[Risk]:
    if po.get("status", "").lower() in ("delivered", "cancelled"):
        return []
    po_id = po["po_id"]
    record = Evidence(doc_id=PO_DOC, page=1, quote=po["line"])
    risks: list[Risk] = []

    ship, ship_event, moved = po["promised_ship_date"], None, None
    changes = [e for e in history if e["type"] == "ship_date_change"]
    for e in changes:
        new = day(e["payload"]["new_ship_date"]).isoformat()
        if day(new) > day(ship):
            moved = (e, ship, new)
        elif day(new) < day(ship):
            moved = None
        ship, ship_event = new, e
    delivery = impact.delivery_date(ship, po["transit_days"])
    spare = impact.slack(po_id, delivery, po["need_by"])
    moves = impact.shifted(po.get("milestone", ""), delivery, schedule) if spare < 0 else []
    base = [record] + ([_event_ev(ship_event)] if ship_event else [])
    facts = {"ship_date": ship, "delivery": delivery}

    def add(trigger, window, summary, evidence, confidence, **extra):
        risks.append(Risk(po_id, trigger, window, f"{po_id} {summary}", evidence, confidence, spare, moves=moves, facts={**facts, **extra}))

    if moved:
        e, old, new = moved
        add("ship_date_moved", new, f"ship date moved from {old} to {new}; slack now {spare} days", [record, _event_ev(e)], 0.95, old_ship_date=old)
        risks[-1].schedule_days = -(day(new) - day(old)).days

    if spare < t.slack_days:
        add("slack_shrinking", ship, f"has {spare} days of slack against need-by {po['need_by']} (threshold {t.slack_days})", base, 0.95)

    # Silence: we are still owed an answer, either since award or since our message.
    replies = [e for e in history if e["type"] in ("vendor_reply", "ship_date_change")]
    if replies:
        last = max(day(e["sim_time"]) for e in replies)
        asked = [day(m["sim_date"]) for m in messages if day(m["sim_date"]) > last and m["to"] == po["vendor"] and m["status"] == "sent" and m["trigger"] != "vendor_silent"]
        anchor = min(asked) if asked else None
    else:
        anchor = start
    if anchor and (now - anchor).days >= t.silence_days:
        add("vendor_silent", anchor.isoformat(), f"vendor has not replied since {anchor.isoformat()} ({(now - anchor).days} days)", [record], 0.85, silent_since=anchor.isoformat())

    if po.get("submittal_status", "").lower() == "in_review" and po.get("submittal_submitted"):
        age = (now - day(po["submittal_submitted"])).days
        if age > t.review_days:
            add("submittal_stuck", po["submittal_submitted"], f"submittal in review for {age} days", [record], 0.9, review_days=age)

    received = {str(e["payload"].get("document", "")).lower() for e in history if e["type"] == "document_received"}
    document, due = po.get("required_document", ""), po.get("document_due", "")
    if document and due and now > day(due) and document.lower() not in received:
        add("document_missing", due, f"required document '{document}' not received by {due}", [record], 0.85, document=document, due=due)

    for e in history:
        if e["type"] == "milestone_missed":
            name = str(e["payload"].get("milestone", "factory milestone"))
            add("milestone_missed", e["event_id"], f"missed milestone '{name}'", [record, _event_ev(e)], 0.9, milestone=name)

    by_day: dict[str, list[dict]] = {}
    for e in changes:
        by_day.setdefault(e["sim_time"][:10], []).append(e)
    for when, group in by_day.items():
        if len({e["payload"]["new_ship_date"] for e in group}) > 1:
            add("conflicting_dates", when, f"received different ship dates on {when}", [_event_ev(e) for e in group], 0.4)
    return risks


def evaluate(pos: dict, schedule: dict, visible: list[dict], messages: list[dict], now: date, start: date, thresholds: Thresholds) -> list[Risk]:
    """Run all triggers. `visible` events must already be due and in time order."""
    risks: list[Risk] = []
    for po_id, po in pos.items():
        history = [e for e in visible if e["po"] == po_id]
        mine = [m for m in messages if m["po"] == po_id]
        risks += _evaluate_po(po, history, mine, schedule, now, start, thresholds)
    for e in visible:
        unknown = e["po"] is not None and e["po"] not in pos
        if unknown or e["type"] == "tool_failure":
            trigger = "unknown_po" if unknown else "tool_failure"
            summary = f"event {e['event_id']} refers to unknown PO {e['po']}" if unknown else f"a sending tool failed ({e['event_id']})"
            risks.append(Risk(e["po"] or "-", trigger, e["event_id"], summary, [_event_ev(e)], 0.4 if unknown else 0.9))
    return risks

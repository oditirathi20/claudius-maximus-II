"""Email drafting grounded in records: PO number, item, dates, last
communication, what is needed. Fixed templates filled only from records, so
nothing can be invented. Each draft lists the records it used.
See docs/delay_watchdog.md §8.
"""
from __future__ import annotations

from .triggers import Risk

PM = "project-manager"
_NEEDED = {
    "document_missing": "Please send the {document}, which was due on {due}.",
    "milestone_missed": "Please confirm the status of '{milestone}' and a recovery date.",
    "ship_date_moved": "Please confirm the revised ship date of {ship_date} in writing and state the reason for the change.",
}
_DEFAULT_NEEDED = "Please confirm the current ship date and send tracking or production status."


def draft(step: str, risk: Risk, po: dict | None) -> dict:
    """Returns {"to", "subject", "body", "records_used"}."""
    records = [f"{e.doc_id}: {e.quote}" for e in risk.evidence]
    facts = risk.facts
    ref = f"{risk.po} ({po['item']})" if po else risk.po
    lines: list[str]
    if step in ("status_request", "reminder"):
        needed = _NEEDED.get(risk.trigger, _DEFAULT_NEEDED).format_map(facts)
        opening = "This is a reminder about our earlier request. " if step == "reminder" else ""
        lines = [
            f"Hello {po['vendor']},",
            f"{opening}Regarding {ref}: our records show a ship date of {facts['ship_date']} and a need-by date of {po['need_by']}.",
            needed,
            "Thank you.",
        ]
        to, subject = po["vendor"], f"{'Reminder: ' if step == 'reminder' else ''}Status request for {risk.po}"
    elif step == "expedite_request":
        lines = [
            f"Hello {po['vendor']},",
            f"Regarding {ref}: forecast delivery is {facts['delivery']} against a need-by date of {po['need_by']}.",
            "Please set out your options to expedite, with any fee and the ship date each option would give.",
            "This request does not authorize any cost or change to the order.",
        ]
        to, subject = po["vendor"], f"Expediting options for {risk.po}"
    else:
        lines = [f"Risk: {risk.summary}."]
        if po:
            lines.append(f"Item: {po['item']}; vendor: {po['vendor']}; need-by: {po['need_by']}; forecast delivery: {facts.get('delivery', 'unknown')}.")
        lines += [f"Milestone {m['milestone']} would move {m['shift_days']} days (end {m['old_end']} to {m['new_end']})." for m in risk.moves]
        if step == "alternative":
            lines.append("The vendor has still not answered. Decide whether to start looking at an alternative source. Nothing happens without your approval.")
        to = PM
        subject = f"{'Decision needed' if step == 'alternative' else 'Escalation'}: {risk.po} {risk.trigger.replace('_', ' ')}"
    body = "\n".join(lines + ["", "Records used:"] + [f"- {r}" for r in records])
    return {"to": to, "subject": subject, "body": body, "records_used": records}

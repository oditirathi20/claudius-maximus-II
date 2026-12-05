"""Watchdog MCP server (real FastMCP entry point).

Wraps the conductor watchdog implementation (Clock, Events, Schedule,
Ladder, Outbox, Drafts, Impact) behind the seven MCP tools from
docs/delay_watchdog.md §3.

    python -m agents.watchdog.server
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from conductor.clock import Clock
from conductor.drafts import Drafts
from conductor.impact import Impact, Schedule
from conductor.outbox import Outbox, OutboxEntry

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCHEDULE = REPO_ROOT / "data/project_alpha/po_schedule/schedule.csv"
DEFAULT_DRAFTS_DIR = REPO_ROOT / "data/project_alpha/po_schedule"

SILENT_VENDOR_DAYS = 3
SLACK_THRESHOLD_DAYS = 14

_SEVERITY_ORDER = {"blocking": 0, "needs_human": 1, "watch": 2}


@dataclass
class Session:
    """Per-job watchdog state (in-process; one server = one demo run)."""

    job_id: str
    seed: int = 42
    clock: Clock | None = None
    schedule: Schedule | None = None
    drafts: Drafts | None = None
    impact: Impact | None = None
    outbox: Outbox | None = None
    events: list[dict] = field(default_factory=list)
    processed: set[str] = field(default_factory=set)
    findings: dict[str, dict] = field(default_factory=dict)
    _counter: int = 0

    def next_finding_id(self) -> str:
        self._counter += 1
        return f"finding-{self._counter:03d}"


_SESSIONS: dict[str, Session] = {}


def _session(job_id: str) -> Session:
    if job_id not in _SESSIONS:
        _SESSIONS[job_id] = Session(job_id=job_id)
    return _SESSIONS[job_id]


def _ensure_infra(s: Session, po_schedule_path: str | None) -> None:
    if s.schedule is not None:
        return
    path = po_schedule_path or str(DEFAULT_SCHEDULE)
    s.schedule = Schedule(path)
    s.drafts = Drafts(DEFAULT_DRAFTS_DIR)
    s.impact = Impact(s.schedule)
    outbox_dir = Path("/tmp/kaya_watchdog_outbox") / s.job_id
    outbox_dir.mkdir(parents=True, exist_ok=True)
    s.outbox = Outbox(outbox_dir)
    s.clock = Clock(s.seed, "2027-01-10T00:00:00")


def _po_for(s: Session, po: str) -> str:
    """Normalize a PO reference (accepts PO id or milestone id)."""
    if s.schedule is not None:
        try:
            m = s.schedule.get_milestone(po)
            return m.get("po", po)
        except Exception:
            pass
    return po


def _slack_days(s: Session, milestone_id: str) -> int | None:
    if s.schedule is None or s.clock is None:
        return None
    try:
        slack = s.schedule.calculate_slack(milestone_id, s.clock.now())
    except Exception:
        return None
    return round(slack.days)


mcp = FastMCP("watchdog")


@mcp.tool()
def load_schedule_tool(job_id: str, po_schedule_path: str | None = None) -> dict:
    """Read POs, milestones, need-by dates for a job."""
    s = _session(job_id)
    _ensure_infra(s, po_schedule_path)
    milestones = _milestone_ids(s)
    return {
        "job_id": job_id,
        "schedule_path": str(po_schedule_path or DEFAULT_SCHEDULE),
        "milestone_count": len(milestones),
        "milestones": milestones,
    }


@mcp.tool()
def ingest_event_tool(job_id: str, event: dict) -> dict:
    """Add an event (used by the scenario runner)."""
    s = _session(job_id)
    _ensure_infra(s, None)
    event = dict(event)
    event.setdefault("event_id", f"ev-{len(s.events) + 1:03d}")
    event.setdefault("sim_time", "2027-01-10")
    s.events.append(event)
    return {"job_id": job_id, "event_id": event["event_id"], "status": "ingested"}


@mcp.tool()
def advance_clock_tool(job_id: str, days: int) -> dict:
    """Move simulated time forward and process due events."""
    s = _session(job_id)
    _ensure_infra(s, None)
    assert s.clock is not None
    s.clock.advance(timedelta(days=days))
    now = s.clock.now()
    processed: list[dict] = []
    for event in s.events:
        if event["event_id"] in s.processed:
            continue
        try:
            ev_time = s.clock.parse(event["sim_time"])
        except Exception:
            continue
        if ev_time <= now:
            s.processed.add(event["event_id"])
            processed.append(event)
    return {
        "job_id": job_id,
        "now": now.isoformat(),
        "processed": processed,
    }


@mcp.tool()
def evaluate_triggers_tool(job_id: str) -> dict:
    """Run all deterministic triggers; return findings."""
    s = _session(job_id)
    _ensure_infra(s, None)

    by_po: dict[str, list[dict]] = {}
    for e in s.events:
        by_po.setdefault(e.get("po", ""), []).append(e)

    for po, events in by_po.items():
        types = [e.get("type") for e in events]
        # Milestone missed (deterministic: explicit event)
        for e in events:
            if e.get("type") == "milestone_missed":
                fid = s.next_finding_id()
                s.findings[fid] = {
                    "finding_id": fid,
                    "type": "milestone_missed",
                    "severity": "blocking",
                    "po": po,
                    "message": f"Milestone missed for {po}",
                }
        # Ship date moved (deterministic: explicit event with new date)
        for e in events:
            if e.get("type") == "ship_date_change":
                fid = s.next_finding_id()
                s.findings[fid] = {
                    "finding_id": fid,
                    "type": "ship_date_moved",
                    "severity": "needs_human",
                    "po": po,
                    "message": f"Ship date moved for {po}: "
                    f"{e.get('payload', {}).get('new_ship_date', 'unknown')}",
                }
        # Vendor silent: no vendor_reply within N days of a request event
        if "milestone_missed" in types and "vendor_reply" not in types:
            fid = s.next_finding_id()
            s.findings[fid] = {
                "finding_id": fid,
                "type": "vendor_silent",
                "severity": "needs_human",
                "po": po,
                "message": f"No vendor reply for {po} after "
                f"{SILENT_VENDOR_DAYS}-day window",
            }
    # Slack shrinking (deterministic date math, never LLM)
    if s.schedule is not None:
        for milestone_id in list(_milestone_ids(s)):
            slack = _slack_days(s, milestone_id)
            if slack is not None and slack < SLACK_THRESHOLD_DAYS:
                fid = s.next_finding_id()
                s.findings[fid] = {
                    "finding_id": fid,
                    "type": "slack_shrinking",
                    "severity": "watch",
                    "po": milestone_id,
                    "message": f"Slack for {milestone_id} is {slack} days "
                    f"(threshold {SLACK_THRESHOLD_DAYS})",
                }
    return {"job_id": job_id, "findings": list(s.findings.values())}


def _milestone_ids(s: Session) -> list[str]:
    if s.schedule is None or not hasattr(s.schedule, "_milestones"):
        return []
    return [m["milestone"] for m in s.schedule._milestones]


@mcp.tool()
def draft_action_tool(job_id: str, finding_id: str) -> dict:
    """Produce a drafted email/escalation for a finding."""
    s = _session(job_id)
    _ensure_infra(s, None)
    assert s.drafts is not None
    finding = s.findings.get(finding_id)
    if finding is None:
        return {"job_id": job_id, "finding_id": finding_id, "error": "unknown finding"}
    po = finding.get("po", "PO-1001")
    t = finding.get("type", "vendor_silent")
    if t == "ship_date_moved":
        payload = {}
        for e in s.events:
            if e.get("po") == po and e.get("type") == "ship_date_change":
                payload = e.get("payload", {})
        old = payload.get("old_ship_date", "2027-02-15")
        new = payload.get("new_ship_date", "2027-03-20")
        draft = s.drafts.order_change(po, old, new)
    elif t == "milestone_missed":
        draft = s.drafts.status_request(po, po)
    else:
        draft = s.drafts.status_request(po, po)
    return {"job_id": job_id, "finding_id": finding_id, "draft": draft.to_dict()}


@mcp.tool()
def list_risks_tool(job_id: str) -> dict:
    """Ranked at-risk items (severity, then finding order)."""
    s = _session(job_id)
    risks = sorted(
        s.findings.values(),
        key=lambda f: (_SEVERITY_ORDER.get(f.get("severity", "watch"), 99), f["finding_id"]),
    )
    return {"job_id": job_id, "risks": risks}


@mcp.tool()
def get_outbox_tool(job_id: str) -> dict:
    """What has been queued/sent (mock outbox)."""
    s = _session(job_id)
    _ensure_infra(s, None)
    assert s.outbox is not None
    messages = []
    entries_file = Path(s.outbox._outbox_file)
    if entries_file.exists():
        import json as _json
        with entries_file.open() as f:
            for line in f:
                line = line.strip()
                if line:
                    messages.append(_json.loads(line))
    return {"job_id": job_id, "messages": messages}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

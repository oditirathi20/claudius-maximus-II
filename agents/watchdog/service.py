"""The watchdog itself: persisted jobs, the daily tick, and its outputs."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from common.confidence import combine
from common.logging_utils import ActionLog
from common.schemas import Envelope, Finding, Impact, RunMeta
from common.verify import verify

from . import drafts, events, ladder, records, triggers
from .clock import SimClock, day
from .outbox import Outbox

AGENT, VERSION = "delay_watchdog", "0.1"
_ACTIONS = {"vendor_silent": "chase_vendor", "slack_shrinking": "escalate_to_pm", "ship_date_moved": "confirm_revised_date"}


class Records:
    """Citable pages for the verifier: the PO file and each event."""

    def __init__(self, pos: dict, header: str, visible: list[dict]) -> None:
        self.pages = {triggers.PO_DOC: "\n".join([header] + [p["line"] for p in pos.values()])}
        self.pages.update({f"events/{e['event_id']}": events.record_text(e) for e in visible})

    def get_page(self, doc_id: str, page: int) -> str:
        if page != 1:
            raise KeyError(f"{doc_id} page {page}")
        return self.pages[doc_id]


class Watchdog:
    def __init__(self, project_dir: str, db_path: str | None = None, log_path: str | None = None) -> None:
        self.project_dir = Path(project_dir).resolve()
        self.box = Outbox(db_path or os.getenv("KAYA_DB_PATH", ".state/kaya.db"))
        self.log = ActionLog(log_path or os.getenv("KAYA_LOG_PATH", ".state/actions.jsonl"))

    def _inside(self, path: str) -> Path:
        target = (self.project_dir / path).resolve()
        if not target.is_relative_to(self.project_dir):
            raise ValueError(f"path is outside the project folder: {path}")
        return target

    def _job(self, job_id: str) -> dict:
        row = self.box.conn.execute("SELECT * FROM wd_jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(f"no schedule loaded for job {job_id}")
        return {**dict(row), "data": json.loads(row["data"])}

    # ------------------------------------------------------------- inputs

    def load_schedule(self, job_id: str, po_schedule_path: str, start_date: str) -> dict:
        """Load POs and milestones. Loading the same job again changes nothing."""
        path = self._inside(po_schedule_path)
        pos_file = path / "pos.csv" if path.is_dir() else path
        pos = records.load_pos(pos_file)
        data = {
            "pos": pos,
            "header": pos_file.read_text(encoding="utf-8-sig").splitlines()[0],
            "schedule": records.load_milestones(pos_file.with_name("schedule.csv")),
        }
        start = day(start_date).isoformat()
        with self.box.conn:
            added = self.box.conn.execute(
                "INSERT OR IGNORE INTO wd_jobs VALUES (?,?,?,?,?)",
                (job_id, str(self.project_dir), json.dumps(data), start, start),
            ).rowcount
        if added:
            self.log.log("schedule_loaded", job_id, {"actor": AGENT, "pos": ",".join(pos)}, sim_time=start)
        job = self._job(job_id)
        return {"job_id": job_id, "already_loaded": not added, "pos": sorted(job["data"]["pos"]), "now": job["now"]}

    def ingest_event(self, job_id: str, event: dict) -> bool:
        """Add an event; returns False if that event_id is already known."""
        self._job(job_id)
        parsed = events.parse(event).model_dump()
        parsed["job_id"] = job_id
        with self.box.conn:
            return bool(
                self.box.conn.execute(
                    "INSERT OR IGNORE INTO wd_events VALUES (?,?,?,?)",
                    (job_id, parsed["event_id"], parsed["sim_time"], json.dumps(parsed)),
                ).rowcount
            )

    def load_scenario(self, job_id: str, scenario_path: str, po_schedule_path: str = "po_schedule") -> dict:
        scenario = events.load_scenario(str(self._inside(scenario_path)))
        state = self.load_schedule(job_id, po_schedule_path, scenario["start"])
        added = sum(self.ingest_event(job_id, e) for e in scenario["events"])
        return {**state, "events_added": added}

    def _visible(self, job_id: str, now: str) -> list[dict]:
        """Events that are due, in time order even if they arrived out of order."""
        rows = self.box.conn.execute("SELECT data FROM wd_events WHERE job_id=? ORDER BY sim_time, event_id", (job_id,))
        return [e for e in (json.loads(r[0]) for r in rows) if day(e["sim_time"]) <= day(now)]

    # ----------------------------------------------------------- evaluate

    def _evaluate(self, job_id: str) -> tuple[dict, list[tuple[triggers.Risk, Finding]]]:
        job = self._job(job_id)
        data, visible = job["data"], self._visible(job_id, job["now"])
        thresholds = triggers.Thresholds.from_env()
        risks = triggers.evaluate(data["pos"], data["schedule"], visible, self.box.messages(job_id), day(job["now"]), day(job["start"]), thresholds)
        store = Records(data["pos"], data["header"], visible)
        return job, [(r, self._finding(job_id, r, store)) for r in risks]

    def _finding(self, job_id: str, risk: triggers.Risk, store: Records) -> Finding:
        checked = [e.model_copy(update={"verified": verify(e, store).verified}) for e in risk.evidence]
        confidence, status = combine(risk.confidence, verified=all(e.verified for e in checked))
        with self.box.conn:
            row = self.box.conn.execute("SELECT number FROM wd_findings WHERE job_id=? AND key=?", (job_id, risk.key)).fetchone()
            number = row[0] if row else self.box.conn.execute("SELECT COUNT(*) + 1 FROM wd_findings WHERE job_id=?", (job_id,)).fetchone()[0]
            finding = Finding(
                finding_id=f"wd-{number:04d}", type="risk", summary=risk.summary, status=status,
                confidence=confidence, evidence=checked,
                impact=Impact(slack_days=risk.slack_days, schedule_days=risk.schedule_days),
                assumptions=[f"milestone {m['milestone']} moves {m['shift_days']} days if durations are unchanged" for m in risk.moves],
                recommended_action=_ACTIONS.get(risk.trigger, "escalate_to_pm"),
            )
            self.box.conn.execute("INSERT OR REPLACE INTO wd_findings VALUES (?,?,?,?)", (job_id, risk.key, number, finding.model_dump_json()))
        return finding

    # --------------------------------------------------------------- tick

    def tick(self, job_id: str) -> list[dict]:
        """Evaluate today and take due ladder steps. Safe to repeat."""
        job = self._job(job_id)
        now = job["now"]
        # A tool failure dated today means sending is down; messages stay queued.
        send_ok = not any(e["type"] == "tool_failure" and e["sim_time"][:10] == now for e in self._visible(job_id, now))
        self.box.sync(job_id, send_ok)
        _, evaluated = self._evaluate(job_id)
        wait = triggers.Thresholds.from_env().silence_days
        new = []
        for risk, finding in evaluated:
            if finding.status == "unverified":
                continue  # never act on evidence that failed verification
            mine = [m for m in self.box.messages(job_id) if (m["po"], m["trigger"], m["window"]) == (risk.po, risk.trigger, risk.window)]
            since = (day(now) - max(day(m["sim_date"]) for m in mine)).days if mine else None
            po = job["data"]["pos"].get(risk.po)
            # Doubtful findings go to the project manager only, never to a vendor.
            steps = ladder.next_steps(risk.trigger, {m["step"]: m["sim_date"] for m in mine}, since, wait)
            if finding.status == "needs_human":
                steps = [] if mine else ["escalation"]
            for step in steps:
                message = drafts.draft(step, risk, po)
                approval = ladder.requires_approval(step, message)
                msg_id = self.box.queue(job_id, risk.po, risk.trigger, risk.window, step, now, message, approval, finding.finding_id, send_ok)
                if msg_id:
                    sent = next(m for m in self.box.messages(job_id) if m["msg_id"] == msg_id)
                    new.append(sent)
                    self.log.log("approval_requested" if approval else "email_queued", job_id, {"actor": AGENT, "po": risk.po, "step": step, "msg_id": msg_id, "status": sent["status"]}, sim_time=now)
        return new

    def advance_clock(self, job_id: str, days: int) -> list[dict]:
        """Move forward one day at a time; days=0 re-runs today (used after a restart)."""
        job = self._job(job_id)
        clock = SimClock(day(job["now"]))
        if days < 0:
            raise ValueError("the clock cannot go backwards")
        new = self.tick(job_id)
        for _ in range(days):
            clock.advance(1)
            with self.box.conn:
                self.box.conn.execute("UPDATE wd_jobs SET now=? WHERE job_id=?", (clock.now().isoformat(), job_id))
            new += self.tick(job_id)
        return new

    # ------------------------------------------------------------ outputs

    def envelope(self, job_id: str, started: float | None = None) -> Envelope:
        """Current risks, worst first, in the standard specialist envelope."""
        started = started or time.monotonic()
        job, evaluated = self._evaluate(job_id)
        evaluated.sort(key=lambda p: (p[0].slack_days if p[0].slack_days is not None else 10**6, -len(p[0].moves), -p[1].confidence))
        ranked = [
            {"rank": n, "finding_id": f.finding_id, "po": r.po, "trigger": r.trigger, "slack_days": r.slack_days, "milestones_moved": r.moves, "summary": r.summary}
            for n, (r, f) in enumerate(evaluated, 1)
        ]
        messages = self.box.messages(job_id)
        return Envelope(
            agent=AGENT, version=VERSION, job_id=job_id, findings=[f for _, f in evaluated],
            result={"sim_time": job["now"], "risks": ranked, "outbox": messages},
            needs_human=any(m["status"] == "awaiting_approval" for m in messages) or any(f.status != "verified" for _, f in evaluated),
            run_meta=RunMeta(model="none (deterministic)", latency_s=round(time.monotonic() - started, 3), cost_usd=0.0, tokens_in=0, tokens_out=0),
        )

    def draft_action(self, job_id: str, finding_id: str) -> dict:
        """Preview the next message for a current finding. Nothing is queued."""
        job, evaluated = self._evaluate(job_id)
        for risk, finding in evaluated:
            if finding.finding_id != finding_id:
                continue
            done = {m["step"]: m["sim_date"] for m in self.box.messages(job_id) if (m["po"], m["trigger"], m["window"]) == (risk.po, risk.trigger, risk.window)}
            remaining = [s for s in ladder.plan(risk.trigger) if s not in done]
            if finding.status == "needs_human":
                remaining = [] if done else ["escalation"]
            if not remaining:
                return {"finding_id": finding_id, "step": None, "note": "all steps already taken"}
            message = drafts.draft(remaining[0], risk, job["data"]["pos"].get(risk.po))
            return {"finding_id": finding_id, "step": remaining[0], "requires_approval": ladder.requires_approval(remaining[0], message), **message}
        raise KeyError(f"no current finding {finding_id}")

    def get_outbox(self, job_id: str) -> list[dict]:
        self._job(job_id)
        self.box.sync(job_id)
        return self.box.messages(job_id)

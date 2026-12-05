"""Conductor CLI: run | approve | reject | resume | status | log.

`run "<goal>" [--project-dir <path>]` parses the goal, plans, and executes.
`approve <id>` / `reject <id> [--reason "<text>"]` decide a gate (rejection
replans). `resume <job>` recovers a crashed run without duplicating effects.
See docs/conductor.md §4.
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

from conductor import planner
from conductor.approvals import ApprovalQueue
from conductor.executor import Executor
from conductor.report import build as build_report
from common.schemas import Job, Step
from common.store import Store

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stderr)],
)
logger = logging.getLogger(__name__)


def load_mcp_servers() -> dict[str, str]:
    """Specialist MCP server commands (from .env / environment)."""
    return {
        "bid_leveler": os.getenv("MCP_BID_LEVELER", "agents/bid_leveler/server.py"),
        "compliance": os.getenv("MCP_COMPLIANCE", "agents/compliance/server.py"),
        "watchdog": os.getenv("MCP_WATCHDOG", "agents/watchdog/server.py"),
    }


def _step_from_row(row) -> Step | None:
    if row is None:
        return None
    if isinstance(row, Step):
        return row
    data = {k: v for k, v in dict(row).items() if k in Step.model_fields}
    if "deps" in row and data.get("depends_on") is None:
        data["depends_on"] = row["deps"] or []
    if data.get("requires_approval") is not None:
        data["requires_approval"] = bool(data["requires_approval"])
    return Step(**data)


class ConductorCLI:
    """CLI interface for the Conductor."""

    def __init__(self, db_path: str, project_dir: str | None = None) -> None:
        """Initialize CLI with database path and optional project folder."""
        self.db = Store(db_path)
        self.project_dir = project_dir
        self.executor = Executor(
            db_path,
            load_mcp_servers(),
            project_dir=project_dir,
            mcp_env={"KAYA_PROJECT_DIR": project_dir} if project_dir else None,
        )
        self.approval_queue = ApprovalQueue(db_path)

    # ------------------------------------------------------------- execution

    def _configure_project(self, job: Job | None, project_dir: str | None = None) -> str:
        """Resolve and propagate the project folder to executor + servers."""
        resolved = project_dir or self.project_dir or os.environ.get("KAYA_PROJECT_DIR")
        if not resolved and job is not None:
            resolved = os.path.join("data", f"project_{job.project or 'alpha'}")
        if resolved:
            self.project_dir = resolved
            self.executor.project_dir = resolved
            mcp_client = getattr(self.executor, "mcp_client", None)
            env = getattr(mcp_client, "env", None)
            if isinstance(env, dict):
                env["KAYA_PROJECT_DIR"] = resolved
            os.environ["KAYA_PROJECT_DIR"] = resolved
        return resolved or "data/project_alpha"

    def run_goal(self, goal_text: str, project_dir: str | None = None) -> None:
        """Parse a plain-English goal, plan, and run it."""
        parsed = self._parse_goal(goal_text)
        if parsed is None:
            logger.error("Failed to parse goal, missing required fields")
            return

        job = Job(**{k: v for k, v in parsed.items() if k in Job.model_fields})
        self._configure_project(job, project_dir)
        job.status = "planning"
        self.db.save_job(job)

        # Generate and store the plan; never reset an existing step.
        existing = {row["step_id"] for row in self.db.get_steps_by_job(job.job_id)}
        for step in planner.plan(job):
            if step.step_id not in existing:
                self.db.save_step(step)

        job.status = "running"
        self.db.save_job(job)
        self.executor.job_id = job.job_id
        self.executor.run_job()
        self._finish(job.job_id)

    def _finish(self, job_id: str) -> None:
        """Show final status; surface pending approvals or the report."""
        job_row = self.db.get_job(job_id)
        if job_row is None:
            return
        status = job_row["status"]
        logger.info(f"Job {job_id} completed with status: {status}")
        if status == "waiting_human":
            for approval in self.db.get_approvals_by_job(job_id):
                if approval["status"] != "pending":
                    continue
                payload = approval.get("payload") or {}
                print(
                    f"[awaiting human] {approval['approval_id']}: "
                    f"{payload.get('what', approval['kind'])}"
                )
                if payload.get("why"):
                    print(f"    why: {payload['why']}")
                print(f"    approve: conductor approve {approval['approval_id']}")
                print(
                    f"    reject:  conductor reject {approval['approval_id']} "
                    f'--reason "<constraint>"'
                )
        elif status == "done":
            self._print_report(job_id)

    def _print_report(self, job_id: str) -> None:
        try:
            report = build_report(job_id, self.db.db_path)
        except Exception as exc:  # report must never break the run
            logger.warning(f"Could not build report: {exc}")
            return
        print(f"Report for {job_id}:")
        print(f"  recommendation: {report.recommendation}")
        print(f"  findings: {len(report.findings)}, conflicts: {len(report.conflicts)}")
        for conflict in report.conflicts:
            print(f"  conflict: {conflict.summary}")
        for resolution in report.resolutions:
            print(f"  resolved: {resolution}")
        for decision in report.decisions_needed:
            print(f"  decision needed: {decision}")

    # ------------------------------------------------------------- decisions

    def approve(self, approval_id: str) -> None:
        """Approve a pending request and continue the job from the gate."""
        approval = self.approval_queue.get_approval(approval_id)
        if approval is None:
            logger.error(f"Approval {approval_id} not found")
            return

        self.approval_queue.approve(approval_id)
        logger.info(f"Approved approval {approval_id}")

        job_id = approval.get("job_id")
        job_row = self.db.get_job(job_id) if job_id else None
        if job_row is None:
            return
        job = Job(**{k: v for k, v in job_row.items() if k in Job.model_fields})
        payload = approval.get("payload") or {}
        self._configure_project(job)
        self.executor.job_id = job_id

        # A waiting step becomes runnable again; already-done steps stay done.
        step = _step_from_row(self.db.get_step(payload.get("step_id") or ""))
        if step is not None and step.status == "waiting_human":
            step.status = "pending"
            self.db.save_step(step)
        self.db.save_job({**dict(job_row), "status": "running"})

        self.executor.run_job()
        self._finish(job_id)

    def reject(self, approval_id: str, reason: str | None = None) -> None:
        """Reject a pending request and replan with the human's constraint."""
        approval = self.approval_queue.get_approval(approval_id)
        if approval is None:
            logger.error(f"Approval {approval_id} not found")
            return

        self.approval_queue.reject(approval_id)
        # Detach this decision so replanning can open a fresh revision.
        stored = self.db.get_approval(approval_id)
        if stored is not None:
            payload = stored.get("payload") or {}
            payload["superseded"] = True
            stored["payload"] = payload
            self.db.save_approval(stored)
        logger.info(f"Rejected approval {approval_id}")

        job_id = approval.get("job_id")
        job_row = self.db.get_job(job_id) if job_id else None
        if job_row is None:
            return
        job = Job(**{k: v for k, v in job_row.items() if k in Job.model_fields})
        stored_job = job_row.get("params_json") or {}
        job.constraints = list(stored_job.get("constraints") or job.constraints)
        job.need_by = job.need_by or stored_job.get("need_by")
        self._configure_project(job)

        payload = approval.get("payload") or {}
        constraint = reason or f"human rejected {payload.get('what', 'the recommendation')}"
        if payload.get("step_id") is None:  # a vendor message, not a job decision
            return
        job.constraints.append(constraint)
        self.db.save_job({**stored_job, **dict(job_row), "constraints": job.constraints})
        existing_steps = [
            s for s in (_step_from_row(r) for r in self.db.get_steps_by_job(job_id))
            if s is not None
        ]
        new_steps = planner.replan(
            job, f"human rejected recommendation: {constraint}", existing=existing_steps
        )
        for step in new_steps:
            self.db.save_step(step, allow_reset=True)

        self.db.save_job({**stored_job, **dict(job_row), "constraints": job.constraints, "status": "running"})
        self.executor.job_id = job_id
        self.executor.run_job()
        self._finish(job_id)

    def resume(self, job_id: str | None = None) -> None:
        """Resume a job from a crash (running steps re-checked against ledger)."""
        if job_id is None:
            jobs = self.db.get_jobs()
            if jobs:
                job_id = jobs[-1]["job_id"]
        if job_id is None:
            logger.info("Resume: no jobs in database")
            return

        job_row = self.db.get_job(job_id)
        if job_row is None:
            logger.error(f"Job {job_id} not found")
            return
        job = Job(**{k: v for k, v in job_row.items() if k in Job.model_fields})
        self._configure_project(job)
        self.executor.job_id = job_id
        self.executor.resume()
        if job_row["status"] in ("done", "failed"):
            self.db.save_job({**dict(job_row), "status": "running"})
        self.executor.run_job()
        logger.info(f"Resumed job {job_id}")
        self._finish(job_id)

    # ------------------------------------------------------------- monitoring

    def watch(self, job_id: str | None, days: int, scenario: str | None = None) -> None:
        """Advance the simulated clock for a job and show risks and actions."""
        jobs = self.db.get_jobs()
        job_id = job_id or (jobs[-1]["job_id"] if jobs else None)
        row = self.db.get_job(job_id) if job_id else None
        if row is None:
            logger.error("Watch: no such job")
            return
        self._configure_project(Job(**{k: v for k, v in row.items() if k in Job.model_fields}))
        client = self.executor.mcp_client
        calls = []
        if scenario:
            calls.append(("load_scenario", {"job_id": job_id, "scenario_path": scenario}))
        calls.append(("advance_clock", {"job_id": job_id, "days": days}))
        reply: dict = {}
        for tool, args in calls:
            response = client.call("watchdog", tool, args, max_retries=1, timeout=60.0)
            reply = self.executor._unwrap(response) or {}
            error = response.get("error") or reply.get("error")
            if error:
                print(f"watchdog error: {error}")
                return
        state = reply.get("state", {})
        print(f"Delivery watch for {job_id} on {state.get('result', {}).get('sim_time')}")
        for risk in state.get("result", {}).get("risks", []):
            print(f"  risk {risk['rank']}: {risk['summary']}")
        for message in reply.get("new_actions", []):
            print(f"  {message['sim_date']} {message['step']} to {message['to']}: {message['status']}")

    # ------------------------------------------------------------- inspection

    def status(self) -> None:
        """Show jobs, step statuses, and pending approvals."""
        jobs = self.db.get_jobs()
        if not jobs:
            logger.info("Status: no jobs in database")
            return
        for job in jobs:
            print(f"job {job['job_id']}: {job['status']}")
            for row in self.db.get_steps_by_job(job["job_id"]):
                print(f"  {row['step_id']}: {row['status']}")
            for approval in self.db.get_approvals_by_job(job["job_id"]):
                if approval["status"] == "pending":
                    payload = approval.get("payload") or {}
                    print(
                        f"  approval pending: {approval['approval_id']} "
                        f"({payload.get('what', approval['kind'])})"
                    )

    def log(self) -> None:
        """Show the action log (readable timeline)."""
        jobs = self.db.get_jobs()
        if not jobs:
            logger.info("Log: no events in database")
            return
        for job in jobs:
            print(f"== {job['job_id']} ==")
            for event in self.db.get_events(job["job_id"]):
                payload = event.get("payload") or {}
                ts = event.get("sim_time") or ""
                actor = payload.get("actor") or ""
                action = event.get("type") or payload.get("action") or ""
                step = payload.get("step") or ""
                detail = f" {step}" if step else ""
                print(f"{ts} [{actor}] {action}{detail}".rstrip())

    # ------------------------------------------------------------ goal parser

    def _extract_goal(self, goal_text: str) -> tuple[dict | None, list[str]]:
        """Deterministic extraction used before (and as fallback to) the LLM."""
        job_id = "job-" + hashlib.sha256(goal_text.encode()).hexdigest()[:8]

        project = None
        match = re.search(r"project\s+([A-Za-z0-9_-]+)", goal_text, re.IGNORECASE)
        if match:
            project = match.group(1)

        package = None
        match = re.search(r"\bthe\s+(.+?)\s+for\s+(?:project\s+)?[A-Za-z0-9_-]+", goal_text, re.IGNORECASE)
        if match:
            package = match.group(1).strip()

        need_by = None
        match = re.search(r"\bby\s+(\d{4}-\d{2}-\d{2})", goal_text, re.IGNORECASE)
        if match:
            need_by = match.group(1)

        budget = None
        match = re.search(r"budget\s+\$?([0-9][0-9,\.]*)", goal_text, re.IGNORECASE)
        if match:
            try:
                budget = {
                    "amount": float(match.group(1).replace(",", "")),
                    "currency": "USD",
                }
            except ValueError:
                budget = None

        missing = []
        if not package:
            missing.append("package")
        if not project:
            missing.append("project")
        if not need_by:
            missing.append("need-by date")
        if missing:
            return None, missing

        # Normalise an integer-valued budget back to int for display/equality.
        if budget is not None and budget["amount"].is_integer():
            budget["amount"] = int(budget["amount"])

        return (
            {
                "job_id": job_id,
                "goal_text": goal_text,
                "package": package,
                "project": project,
                "need_by": need_by,
                "budget": budget,
                "constraints": [],
                "status": "planning",
            },
            [],
        )

    def _parse_goal(self, goal_text: str) -> dict | None:
        """Parse a goal; ask ONE clarifying question if a required field is missing."""
        parsed, missing = self._extract_goal(goal_text)
        if parsed is not None:
            return parsed

        question = (
            "Your goal is missing " + ", ".join(missing) + ". Please provide the "
            "missing value(s), e.g. \"package 480V switchgear, project alpha, "
            "by 2027-03-15\"."
        )
        print(f"Question: {question}")

        if sys.stdin.isatty():
            try:
                answer = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer:
                parsed, missing = self._extract_goal(f"{goal_text} {answer}")
                if parsed is not None:
                    return parsed

        logger.error(f"Missing required fields in goal: {', '.join(missing)}")
        return None


def main() -> None:
    """Main entry point."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv()
    parser = argparse.ArgumentParser(description="Conductor CLI")
    subparsers = parser.add_subparsers(dest="command", help="Commands")

    run_parser = subparsers.add_parser("run", help="Run executor with a goal")
    run_parser.add_argument("goal", help="Plain English goal")
    run_parser.add_argument(
        "--project-dir",
        default=None,
        help="Project folder (default: ./data/project_<project>)",
    )

    approve_parser = subparsers.add_parser("approve", help="Approve a pending approval")
    approve_parser.add_argument("id", help="Approval ID")

    reject_parser = subparsers.add_parser("reject", help="Reject a pending approval")
    reject_parser.add_argument("id", help="Approval ID")
    reject_parser.add_argument("--reason", default=None, help="Constraint for replanning")

    resume_parser = subparsers.add_parser("resume", help="Resume a job")
    resume_parser.add_argument("job_id", nargs="?", help="Job ID (default: last job)")

    watch_parser = subparsers.add_parser("watch", help="Advance delivery monitoring for a job")
    watch_parser.add_argument("job_id", nargs="?", help="Job ID (default: last job)")
    watch_parser.add_argument("--days", type=int, default=3, help="Simulated days to advance")
    watch_parser.add_argument("--scenario", default=None, help="Event file, e.g. events/s3_silent_vendor.json")

    subparsers.add_parser("status", help="Show job status")
    subparsers.add_parser("log", help="Show action log")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    db_path = (
        os.environ.get("CONDUCTOR_DB")
        or os.environ.get("KAYA_DB_PATH")
        or ".state/kaya.db"
    )

    cli = ConductorCLI(db_path, project_dir=getattr(args, "project_dir", None))

    if args.command == "run":
        cli.run_goal(args.goal, project_dir=args.project_dir)
    elif args.command == "approve":
        cli.approve(args.id)
    elif args.command == "reject":
        cli.reject(args.id, reason=args.reason)
    elif args.command == "resume":
        cli.resume(args.job_id)
    elif args.command == "watch":
        cli.watch(args.job_id, args.days, args.scenario)
    elif args.command == "status":
        cli.status()
    elif args.command == "log":
        cli.log()


if __name__ == "__main__":
    main()

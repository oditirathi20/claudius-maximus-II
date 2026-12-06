"""The agent loop: pick next ready step, persist, execute, verify, persist.

Rule: a crash anywhere in this loop must be recoverable. On `resume`,
steps in `running` are re-checked against the ledger: if the side effect was
recorded, mark done; otherwise retry safely. See docs/conductor.md §5, §9.

Routing is done by reading MCP tool descriptions through the switchable
decision model (`common.llm`), with deterministic shortcuts for exact
agent/tool matches and a deterministic keyword fallback. See §2.
"""
from __future__ import annotations

import hashlib
import os
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from common import verify as verify_mod
from common.costs import CostTracker
from common.schemas import Finding, Impact, Job, Step
from common.store import Store
from conductor import crosscheck as crosscheck_mod
from conductor.mcp_client import McpClient, StructuredError

# Tools implemented inside the Conductor (no specialist server).
BUILTIN_TOOLS = {
    "ingest_documents",
    "crosscheck_findings",
    "create_approval_request",
    "produce_recommendation",
    "generate_report",
}


class ToolChoice(BaseModel):
    """Decision-model response for routing."""

    server: str
    tool_name: str
    reason: str = ""


class Executor:
    """Conductor executor: runs steps, routes by tool description."""

    def __init__(
        self,
        db_path: str,
        mcp_servers: dict[str, str],
        project_dir: str | None = None,
        mcp_env: dict[str, str] | None = None,
    ) -> None:
        """
        Initialize the executor.

        Args:
            db_path: Path to SQLite database
            mcp_servers: dict mapping agent name to server command/path
            project_dir: project folder for documents / schedules
            mcp_env: extra environment for specialist subprocesses
        """
        self.db_path = db_path
        self.db = Store(db_path)
        self.project_dir = project_dir
        env = dict(mcp_env or {})
        if project_dir:
            env.setdefault("KAYA_PROJECT_DIR", str(project_dir))
        self.mcp_client = McpClient(mcp_servers, env=env)
        self.job_id: str | None = None
        self.costs = CostTracker()
        # Document store for the evidence verifier (get_page(doc_id, page)).
        # Set by the ingest step; None means "skip evidence check".
        self.docstore = None
        self._route_cache: dict[str, tuple[str, str]] = {}

    # ------------------------------------------------------------- job model

    def _get_job(self) -> Job | None:
        """Get current job (pydantic) from the store."""
        if not self.job_id:
            return None
        job = self.db.get_job(self.job_id)
        if job is None:
            raise ValueError(f"Job not found: {self.job_id}")
        if isinstance(job, Job):
            return job
        data = dict(job)
        params = data.get("params_json")
        if isinstance(params, dict):
            data = {**params, **data}
        return Job(**{k: v for k, v in data.items() if k in Job.model_fields})

    def _project_dir(self, job: Job | None = None) -> str:
        pd = getattr(self, "project_dir", None) or os.getenv("KAYA_PROJECT_DIR")
        if pd:
            return str(pd)
        project = (job.project if job else None) or "alpha"
        return str(Path("data") / f"project_{project}")

    # ------------------------------------------------- store compatibility
    #
    # The executor talks to a state store. The production store is
    # common.store.Store (rows are dicts); tests use a mock (rows are
    # Step objects, `set_step` present). The helpers below normalize both.

    @staticmethod
    def _is_mock_store(db) -> bool:
        return hasattr(db, "set_step")

    @staticmethod
    def _as_step(row) -> Step:
        """Normalize a stored step row (dict from Store, Step from mock)."""
        if isinstance(row, Step):
            return row
        data = {k: v for k, v in dict(row).items() if k in Step.model_fields}
        if "deps" in row and data.get("depends_on") is None:
            data["depends_on"] = row["deps"] or []
        if data.get("requires_approval") is not None:
            data["requires_approval"] = bool(data["requires_approval"])
        return Step(**data)

    def _step_status(self, step_or_row) -> str:
        if isinstance(step_or_row, Step):
            return step_or_row.status
        return step_or_row["status"]

    def _save_step_status(self, step: Step, status: str) -> None:
        """Persist a step status on either store flavour."""
        if self._is_mock_store(self.db):
            self.db.save_step(step_id=step.step_id, status=status)
        else:
            step.status = status
            self.db.save_step(step)

    def _requeue(self, step: Step) -> None:
        """Recovery only: put an interrupted step back to pending."""
        if self._is_mock_store(self.db):
            self.db.save_step(step_id=step.step_id, status="pending")
        else:
            step.status = "pending"
            self.db.save_step(step, allow_reset=True)

    def _save_job_status(self, status: str) -> None:
        if not self.job_id:
            return
        if self._is_mock_store(self.db):
            self.db.save_job(self.job_id, status)
        else:
            job = self.db.get_job(self.job_id)
            if job is not None:
                self.db.save_job({**dict(job), "status": status})

    def _idempotency_key(self, step: Step) -> str:
        return step.idempotency_key or hashlib.sha256(
            f"{step.job_id}:{step.step_id}".encode()
        ).hexdigest()

    def _ledger_has(self, key: str) -> bool:
        if hasattr(self.db, "has_ledger_entry"):
            return self.db.has_ledger_entry(key)
        return self.db.ledger_has(key)

    def _ledger_entry(self, key: str) -> dict | None:
        getter = getattr(self.db, "get_ledger_entry", None)
        if getter is None:
            return None
        try:
            return getter(key)
        except Exception:
            return None

    def _record_ledger(self, key: str, action: str, result_ref: str) -> None:
        if hasattr(self.db, "record_ledger"):
            self.db.record_ledger(key, action, result_ref)
        else:
            # Real Store: ledger write goes through apply_effect (atomic).
            self.db.apply_effect(key, action, result_ref, lambda conn: None)

    def _persist_output(self, step: Step, output: dict) -> None:
        save = getattr(self.db, "save_step_output", None)
        if save is None:
            return
        save(step_id=step.step_id, output=output)

    def _output_for_step(self, step_id: str) -> dict:
        getter = getattr(self.db, "get_step_output", None)
        row = self.db.get_step(step_id)
        if getter is None or row is None:
            return {}
        step = self._as_step(row)
        ref = step.output_ref or step.step_id
        try:
            return getter(ref) or {}
        except Exception:
            return {}

    def _outputs(self) -> dict[str, dict]:
        """All persisted step outputs, keyed by step_id."""
        job = self._get_job()
        if job is None:
            return {}
        result: dict[str, dict] = {}
        for row in self.db.get_steps_by_job(job_id=job.job_id):
            step = self._as_step(row)
            result[step.step_id] = self._output_for_step(step.step_id)
        return result

    def _findings(self) -> list[Finding]:
        """Load persisted findings, normalizing Store rows / Finding objects."""
        getter = getattr(self.db, "get_findings_by_job", None)
        if getter is None or not self.job_id:
            return []
        out: list[Finding] = []
        for row in getter(self.job_id):
            out.append(self._as_finding(row))
        return [f for f in out if f is not None]

    @staticmethod
    def _as_finding(row) -> Finding | None:
        if isinstance(row, Finding):
            return row
        if row is None:
            return None
        if isinstance(row, dict) and "json" in row:
            data = row["json"]
            if isinstance(data, str):
                import json

                try:
                    data = json.loads(data)
                except ValueError:
                    return None
        else:
            data = row
        if not isinstance(data, dict):
            return None
        try:
            return Finding(**{k: v for k, v in data.items() if k in Finding.model_fields})
        except ValidationError:
            return None

    def _finish_job_if_complete(self) -> None:
        """Mark the job done when every step is done/terminal."""
        if not self.job_id:
            return
        job = self.db.get_job(self.job_id)
        if job is None:
            return
        open_statuses = ("pending", "running", "waiting_human")
        for row in self.db.get_steps_by_job(job_id=self.job_id):
            if self._step_status(row) in open_statuses:
                return
        status = job["status"] if isinstance(job, dict) else job.status
        if status != "done":
            self._save_job_status("done")

    def _next_ready_step(self) -> Step | None:
        """Get next step with dependencies satisfied."""
        job = self._get_job()
        if job is None:
            return None
        if job.status in ("done", "failed"):
            return None

        # Production Store resolves dependencies itself.
        if hasattr(self.db, "next_ready_step"):
            row = self.db.next_ready_step(job.job_id)
            return self._as_step(row) if row is not None else None

        for row in self.db.get_steps_by_job(job_id=job.job_id):
            step = self._as_step(row)
            if step.status != "pending":
                continue
            deps_ok = all(
                self._step_status(self.db.get_step(dep_id)) == "done"
                for dep_id in step.depends_on
            )
            if deps_ok:
                return step
        return None

    # ------------------------------------------------------------- approvals

    def _approvals_for_job(self) -> list[dict]:
        getter = getattr(self.db, "get_approvals_by_job", None)
        if getter is None or not self.job_id:
            return []
        try:
            return getter(self.job_id)
        except Exception:
            return []

    def _has_pending_approval(self) -> bool:
        return any(
            a.get("status") == "pending" and not self._is_superseded(a)
            # A vendor question waiting to be sent does not hold up the job.
            and a.get("kind") != "clarification_email"
            for a in self._approvals_for_job()
        )

    @staticmethod
    def _is_superseded(approval: dict) -> bool:
        return bool((approval.get("payload") or {}).get("superseded"))

    def _step_approval_status(self, step: Step) -> str | None:
        """Latest approval tied to this step ('approved'/'rejected'/'pending')."""
        approvals = [
            a for a in self._approvals_for_job() if not self._is_superseded(a)
        ]
        relevant: list[dict] = []
        for approval in approvals:
            payload = approval.get("payload") or {}
            if payload.get("step_id") == step.step_id:
                relevant.append(approval)
        if not relevant and step.step_id == "step-6-award-recommendation":
            # A decision approval taken at the gate also authorizes producing
            # the recommendation (nothing is ordered automatically).
            relevant = [
                a
                for a in approvals
                if a.get("kind") in ("decision", "award_recommendation")
            ]
        if not relevant:
            return None
        # Orders are returned by approval_id; a newer pending decision wins
        # over an older rejected revision.
        for status in ("approved", "pending", "rejected"):
            if any(a.get("status") == status for a in relevant):
                return status
        return None

    def _create_approval_request(self, step: Step | None = None) -> str | None:
        """Create the approval request when pausing at a gate (docs §8)."""
        if not self.job_id:
            return None
        db_path = getattr(self, "db_path", None)
        if not db_path:
            return None
        from conductor.approvals import ApprovalQueue

        queue = ApprovalQueue(db_path)
        if step is not None:
            for approval in queue.db.get_approvals_by_job(self.job_id):
                if self._is_superseded(approval):
                    continue
                payload = approval.get("payload") or {}
                if (
                    payload.get("step_id") == step.step_id
                    and approval.get("status") in ("pending", "approved")
                ):
                    return approval["approval_id"]
        findings = self._findings()
        existing = 0
        if step is not None:
            existing = sum(
                1
                for a in queue.db.get_approvals_by_job(self.job_id)
                if (a.get("payload") or {}).get("step_id") == step.step_id
            )
        payload = {
            "step_id": step.step_id if step is not None else None,
            "what": step.name if step is not None else "human decision required",
            "why": "Irreversible or commitment-related action (docs/conductor.md §8)",
            "options": ["approve", "reject"],
            "confidence": max((f.confidence for f in findings), default=0.0),
            # A new revision after a rejection gets a fresh approval id.
            "revision": existing + 1,
        }
        approval_id = queue.request(
            self.job_id, "step_approval", payload, findings or None
        )
        self._log_event(step, "conductor", "approval_requested", approval_id=approval_id)
        return approval_id

    def _escalate_failure(self, step: Step, reason: str) -> str | None:
        """Escalate a repeatedly failing step to a human (§11)."""
        db_path = getattr(self, "db_path", None)
        if not self.job_id or not db_path:
            return None
        from conductor.approvals import ApprovalQueue

        queue = ApprovalQueue(db_path)
        payload = {
            "step_id": step.step_id,
            "what": f"Specialist failure on {step.name}",
            "why": reason,
            "options": ["approve", "reject"],
            "confidence": 0.0,
        }
        approval_id = queue.request(self.job_id, "step_failure", payload)
        self._log_event(step, "conductor", "escalated_to_human", approval_id=approval_id)
        return approval_id

    # ----------------------------------------------------------- step output

    def _unwrap(self, result: Any) -> Any:
        """Strip the McpClient envelope {"result", "error", "retry_count"}."""
        if (
            isinstance(result, dict)
            and "result" in result
            and ("error" in result or "retry_count" in result)
        ):
            return result.get("result")
        return result

    # --------------------------------------------------------------- routing

    def _verification(self, step: Step) -> str:
        return (step.name or "").lower()

    def _deterministic_route(self, step: Step, tools: list[dict]) -> tuple[str, str] | None:
        """Keyword/agent scoring, used when the decision model is unavailable."""
        if not tools:
            return None

        def score(tool: dict) -> float:
            value = 0.0
            if tool.get("server") == step.agent:
                value += 100
            if step.tool and tool.get("tool_name") == step.tool:
                value += 50
            text = self._verification(step)
            desc = (tool.get("description") or "").lower()
            for keyword in (
                "ingest",
                "bid",
                "compliance",
                "cross",
                "watchdog",
                "report",
                "approval",
                "ranking",
                "schedule",
            ):
                if keyword in text and keyword in desc:
                    value += 10
            return value

        best = max(tools, key=score)
        if score(best) > 0:
            server = best["server"]
            tool = best["tool_name"]
            return server, tool
        if step.agent and step.tool:
            return step.agent, step.tool
        return None

    def _route_with_decision_model(
        self, step: Step, tools: list[dict]
    ) -> tuple[str, str] | None:
        """Ask the configured model to pick a tool from the live catalog."""
        from common.llm import complete_json

        catalog = "\n".join(
            f"- server={t['server']} tool={t['tool_name']}: {t.get('description', '')[:300]}"
            for t in tools
        )
        prompt = (
            f"Choose the single specialist tool that best performs this step.\n"
            f"Step name: {step.name}\n"
            f"Step agent hint: {step.agent or 'none'}\n"
            f"Step tool hint: {step.tool or 'none'}\n\n"
            f"Available tools:\n{catalog}\n\n"
            "Return the server and tool_name exactly as listed."
        )
        try:
            choice = complete_json(
                prompt,
                ToolChoice,
                agent="conductor",
                job_id=self.job_id or "",
                timeout=30.0,
                max_retries=1,
                backoff=0.2,
            )
        except Exception:
            return None
        if choice.server in {t["server"] for t in tools} and choice.tool_name in {
            t["tool_name"] for t in tools if t["server"] == choice.server
        }:
            return choice.server, choice.tool_name
        return None

    def _route_to_tool(self, step: Step) -> tuple[str, str]:
        """Route a step to (server, tool), using descriptions not hard-coded
        equipment branches (docs/conductor.md §2)."""
        cache = getattr(self, "_route_cache", None)
        if cache is None:
            cache = {}
            self._route_cache = cache
        if step.step_id in cache:
            return cache[step.step_id]

        servers = getattr(getattr(self, "mcp_client", None), "servers", {}) or {}

        # Deterministic shortcut 1: the step already names a server + tool.
        if step.agent in servers and step.tool:
            self._route_cache[step.step_id] = (step.agent, step.tool)
            return step.agent, step.tool

        tools = self.mcp_client.list_tools()

        # Deterministic shortcut 2: only one tool exists for this agent.
        if step.agent in servers:
            agent_tools = [t for t in tools if t.get("server") == step.agent]
            if len(agent_tools) == 1:
                choice = (agent_tools[0]["server"], agent_tools[0]["tool_name"])
                self._route_cache[step.step_id] = choice
                return choice

        # Deterministic shortcut 3: an exact tool-name match anywhere.
        if step.tool:
            matches = [t for t in tools if t.get("tool_name") == step.tool]
            if len(matches) == 1:
                choice = (matches[0]["server"], matches[0]["tool_name"])
                self._route_cache[step.step_id] = choice
                return choice

        # Switchable decision model (cloud OpenAI or local server).
        if tools:
            choice = self._route_with_decision_model(step, tools)
            if choice is not None:
                self._route_cache[step.step_id] = choice
                return choice

        # Deterministic fallback: keyword/agent score, then literal hints.
        choice = self._deterministic_route(step, tools)
        if choice is not None:
            self._route_cache[step.step_id] = choice
            return choice
        choice = (step.agent or "", step.tool or "default_tool")
        self._route_cache[step.step_id] = choice
        return choice

    # --------------------------------------------------------------- calls

    @staticmethod
    def _equipment_type(package: str | None) -> str:
        text = (package or "").lower()
        if "chiller" in text or "hvac" in text:
            return "chiller"
        return "switchgear"

    def _mcp_call(self, server: str, tool: str, args: dict) -> dict:
        return self.mcp_client.call(server, tool, args, max_retries=1, timeout=300.0)

    def _run_ingest(self, step: Step) -> dict:
        """Built-in step: load project documents into common.docstore."""
        from common.docstore import DocStore, SUPPORTED

        job = self._get_job()
        project_dir = self._project_dir(job)
        path = Path(project_dir)
        result: dict[str, Any] = {
            "project_dir": project_dir,
            "documents": [],
            "spec_doc_ids": [],
            "bid_doc_ids": [],
            "submittal_doc_ids": [],
            "empty_pages": {},
            "needs_human": False,
            "findings": [],
        }
        if not path.is_dir():
            result["needs_human"] = True
            result["missing"] = f"project folder not found: {project_dir}"
            self._log_event(step, "conductor", "documents_missing", reason=result["missing"])
            return result

        store = DocStore(project_dir)
        self.docstore = store
        # Specialist servers resolve relative paths against KAYA_PROJECT_DIR.
        env = getattr(getattr(self, "mcp_client", None), "env", None)
        if isinstance(env, dict):
            env["KAYA_PROJECT_DIR"] = project_dir

        result.update(spec_paths=[], bid_paths=[], submittal_paths=[], bid_ids=[])
        # A package list names the bids under comparison; otherwise every bid file.
        listing = path / "bids" / "package.txt"
        wanted = (
            [n.strip() for n in listing.read_text(encoding="utf-8").splitlines() if n.strip()]
            if listing.is_file()
            else None
        )
        for folder in ("spec", "bids", "submittals", "po_schedule"):
            directory = path / folder
            if not directory.is_dir():
                continue
            for file in sorted(directory.glob("*")):
                if not file.is_file() or file.suffix.lower() not in SUPPORTED:
                    continue
                if folder == "bids" and (file.name == "package.txt" or (wanted is not None and file.name not in wanted)):
                    continue
                try:
                    doc_id = store.ingest(str(file))
                except Exception as exc:
                    self._log_event(
                        step, "conductor", "document_rejected",
                        document=str(file), reason=str(exc),
                    )
                    continue
                relative = f"{folder}/{file.name}"
                result["documents"].append(doc_id)
                if folder == "spec":
                    result["spec_doc_ids"].append(doc_id)
                    result["spec_paths"].append(relative)
                elif folder == "bids":
                    result["bid_doc_ids"].append(doc_id)
                    result["bid_paths"].append(relative)
                    result["bid_ids"].append(file.stem)
                elif folder == "submittals":
                    result["submittal_doc_ids"].append(doc_id)
                    result["submittal_paths"].append(relative)
                empty = store.empty_pages(doc_id)
                if empty:
                    result["empty_pages"][doc_id] = empty

        if not result["spec_doc_ids"] or not result["bid_ids"]:
            result["needs_human"] = True
            missing = []
            if not result["spec_doc_ids"]:
                missing.append("specification")
            if not result["bid_ids"]:
                missing.append("bids")
            result["missing"] = "missing " + ", ".join(missing)
            self._log_event(step, "conductor", "documents_missing", reason=result["missing"])

        self._log_event(
            step, "conductor", "documents_ingested",
            documents=len(result["documents"]),
        )
        return result

    def _run_bid_leveler(self, step: Step) -> dict:
        """Level every bid in the package with the Bid Leveler specialist."""
        job = self._get_job()
        ingest = self._output_for_step("step-1-ingest") or {}
        args = {
            "job_id": self.job_id,
            "bid_ids": list(ingest.get("bid_paths") or ingest.get("bid_ids") or []),
            "spec_doc_ids": list(ingest.get("spec_paths") or [])[:1],
            "equipment_type": self._equipment_type(job.package if job else None),
            "need_by": job.need_by if job else None,
        }
        try:
            response = self._mcp_call("bid_leveler", "level_bids", args)
        except StructuredError as exc:
            return {"findings": [], "error": str(exc)}
        payload = self._unwrap(response) or {}
        error = (response or {}).get("error") if isinstance(response, dict) else None
        error = error or (payload.get("error") if isinstance(payload, dict) else "unreadable reply")
        if error:
            return {"findings": [], "error": error}

        repriced = payload.get("repriced", [])
        ranking = payload.get("ranking_after", [])
        advice = payload.get("recommendation", {})
        findings = [dict(f) for f in payload.get("findings", [])]
        for rank, bid_id in enumerate(ranking, 1):
            row = next(r for r in repriced if r["bid"] == bid_id)
            findings.append(
                Finding(
                    finding_id=f"bl-rank-{bid_id}",
                    type="info",
                    summary=(
                        f"Rank {rank} after leveling: {bid_id} quoted {row['quoted']:,.0f}, "
                        f"leveled {row['leveled_total']:,.0f}"
                    ),
                    status="needs_human" if row.get("needs_human") else "verified",
                    confidence=0.5 if row.get("needs_human") else 0.9,
                    impact=Impact(cost_delta=float(row["leveled_total"])),
                    assumptions=[f"{a['assumption']}: +{a['amount']:,.0f}" for a in row.get("adders", [])],
                    specialist="bid_leveler",
                    vendor=bid_id,
                    item_key=f"leveled_total_{bid_id}",
                    rank=rank,
                ).model_dump()
            )
        for item in payload.get("skipped", []):
            findings.append(
                Finding(
                    finding_id=f"bl-skipped-{item['bid']}",
                    type="info",
                    summary=f"{item['bid']}: left out of the comparison. {item['reason']}",
                    status="needs_human",
                    confidence=1.0,
                    specialist="bid_leveler",
                    vendor=item["bid"],
                ).model_dump()
            )
        return {
            "skipped": payload.get("skipped", []),
            "checklist": payload.get("checklist", []),
            "bid_ids": ranking,
            "repriced": repriced,
            "matrix": payload.get("matrix", {}),
            "ranking_before": payload.get("ranking_before", []),
            "ranking_after": ranking,
            "recommendation": advice,
            "clarification_questions": payload.get("clarification_questions", {}),
            "findings": findings,
            "needs_human": bool(advice.get("needs_human")),
        }

    @staticmethod
    def _unchecked(vendor: str, reason: str) -> dict:
        """A finding for a data sheet that could not be checked (never a stopped job)."""
        message = reason.split("\n")[0][:240]
        return Finding(
            finding_id=f"{vendor}-unchecked",
            type="info",
            summary=f"{vendor}: the data sheet could not be checked against the specification. {message}",
            status="needs_human",
            confidence=1.0,
            specialist="compliance",
            vendor=vendor,
        ).model_dump()

    def _run_compliance(self, step: Step) -> dict:
        """Compliance pipeline over the leading one or two submittals."""
        ingest = self._output_for_step("step-1-ingest") or {}
        spec_ids = list(ingest.get("spec_doc_ids") or [])
        available = list(ingest.get("submittal_paths") or ingest.get("submittal_doc_ids") or [])
        ranking = (self._output_for_step("step-2-bid-leveler") or {}).get("ranking_after") or []
        # bid<X> pairs with sub<X>; leading bids first.
        leading = [
            (bid, path) for bid in ranking for path in available
            if Path(path).stem.lower().replace("sub", "", 1) == bid.lower().replace("bid", "", 1)
        ][:2]
        if not leading:
            leading = [(None, path) for path in available[:2]]
        submittals = [path for _, path in leading]
        vendors = {path: bid for bid, path in leading}
        spec_ids = list(ingest.get("spec_paths") or spec_ids)
        server, tool = self._route_to_tool(step)
        findings: list[dict] = []
        reports: list[dict] = []

        if not spec_ids or not submittals:
            return {
                "findings": findings,
                "reports": reports,
                "needs_human": True,
                "missing": "specification or submittal documents",
            }

        for submittal in submittals:
            args = {
                "spec_doc_id": spec_ids[0],
                "submittal_doc_id": submittal,
                "section": None,
                "job_id": self.job_id,
            }
            try:
                response = self._mcp_call(server, tool, args)
            except StructuredError as exc:
                findings.append(self._unchecked(vendors.get(submittal) or Path(submittal).stem, str(exc)))
                continue
            payload = self._unwrap(response) or {}
            if isinstance(response, dict) and response.get("error"):
                findings.append(self._unchecked(vendors.get(submittal) or Path(submittal).stem, str(response["error"])))
                continue
            if not isinstance(payload, dict):
                continue
            if payload.get("error"):
                findings.append(self._unchecked(vendors.get(submittal) or Path(submittal).stem, str(payload["error"])))
                continue
            reports.append(payload)
            vendor = vendors.get(submittal) or Path(submittal).stem
            for item in payload.get("findings", []) or []:
                if not isinstance(item, dict):
                    continue
                item = dict(item)
                item["finding_id"] = f"{vendor}-{item.get('finding_id')}"
                item["summary"] = f"{vendor}: {item.get('summary')}"
                item["specialist"] = item.get("specialist") or "compliance"
                if item.get("vendor") is None:
                    item["vendor"] = vendor
                if item.get("is_blocking") is None:
                    item["is_blocking"] = "blocking" in str(item.get("summary", "")).lower()
                findings.append(item)

        needs_human = any(r.get("needs_human") for r in reports if isinstance(r, dict))
        return {"findings": findings, "reports": reports, "needs_human": needs_human}

    def _run_watchdog(self, step: Step) -> dict:
        """Hand over to the Delay Watchdog: load the schedule and run today's checks."""
        args = self._build_args(step, "load_schedule")
        job = self._get_job()
        if not (Path(self._project_dir(job)) / "po_schedule" / "pos.csv").is_file():
            self._log_event(step, "conductor", "tracking_skipped", reason="no purchase order yet")
            return {"findings": [], "risks": [], "skipped": "no purchase order yet"}
        calls = [("load_schedule", args), ("advance_clock", {"job_id": self.job_id, "days": 0})]
        reply: dict = {}
        for tool, arguments in calls:
            try:
                response = self._mcp_call("watchdog", tool, arguments)
            except StructuredError as exc:
                return {"findings": [], "error": str(exc)}
            reply = self._unwrap(response) or {}
            error = (response or {}).get("error") or reply.get("error")
            if error:
                return {"findings": [], "error": error}
        state = reply.get("state", {})
        findings = [
            {**f, "finding_id": f"{self.job_id}-{f['finding_id']}", "specialist": "watchdog"}
            for f in state.get("findings", [])
        ]
        return {
            "findings": findings,
            "risks": state.get("result", {}).get("risks", []),
            "actions": reply.get("new_actions", []),
            "sim_time": state.get("result", {}).get("sim_time"),
        }

    def _run_crosscheck_step(self, step: Step) -> dict:
        conflicts = self._crosscheck()
        findings = self._findings()
        all_human = bool(findings) and all(f.status == "needs_human" for f in findings)
        return {
            "findings": [f.model_dump() for f in findings],
            "conflicts": [c.model_dump() for c in conflicts],
            "needs_human": bool(conflicts) or all_human,
        }

    def _run_approval_request(self, step: Step) -> dict:
        """Decide whether a human gate is needed and open the request."""
        findings = self._findings()
        conflicts = [f for f in findings if f.type == "conflict"]
        verified = [f for f in findings if f.status == "verified" and f.type != "conflict"]
        threshold = float(os.getenv("CONFIDENCE_THRESHOLD", "0.6"))

        reasons: list[str] = []
        if conflicts:
            reasons.append(f"{len(conflicts)} cross-check conflict(s)")
        if not verified:
            reasons.append("no verified findings")
        elif max(f.confidence for f in verified) < threshold:
            reasons.append("low confidence")
        if findings and all(f.status == "needs_human" for f in findings):
            reasons.append("every finding needs a human")

        advice = (self._output_for_step("step-2-bid-leveler") or {}).get("recommendation") or {}
        if advice.get("needs_human"):
            reasons.extend(advice.get("reasons", [])[-1:])

        ingest = self._output_for_step("step-1-ingest") or {}
        if ingest.get("needs_human"):
            reasons.append(ingest.get("missing") or "missing documents")

        # Single-bidder warning (docs §12): one distinct vendor is a gate.
        vendors = {
            f.vendor
            for f in findings
            if f.vendor
        }
        bid_leveler = self._output_for_step("step-2-bid-leveler") or {}
        ranking = bid_leveler.get("ranking_after") or []
        if len(vendors) == 1 or len(ranking) == 1:
            reasons.append("only one bid received")

        # Reuse a decision that already exists for this job.
        revisions = 0
        for approval in self._approvals_for_job():
            if self._is_superseded(approval):
                revisions += approval.get("kind") == "decision"
                continue
            payload = approval.get("payload") or {}
            if approval.get("kind") == "decision" and payload.get("step_id") == step.step_id:
                if approval.get("status") == "approved":
                    return {"needs_human": False, "approval_id": approval["approval_id"]}
                if approval.get("status") == "pending":
                    return {"needs_human": True, "approval_id": approval["approval_id"]}
                if approval.get("status") == "rejected":
                    revisions += 1

        if not reasons:
            return {"needs_human": False, "approval_id": None}

        approval_id = None
        db_path = getattr(self, "db_path", None)
        if db_path and self.job_id:
            from conductor.approvals import ApprovalQueue, auto_send_clarifications

            queue = ApprovalQueue(db_path)
            payload = {
                "step_id": step.step_id,
                "what": "Award decision requires human approval",
                "why": "; ".join(reasons),
                "options": ["approve", "reject"],
                "confidence": max((f.confidence for f in verified), default=0.0),
                # A rejected request must not be reopened; a new revision is
                # created for the replanned decision.
                "revision": revisions + 1,
            }
            approval_id = queue.request(self.job_id, "decision", payload, findings or None)

            # Vendor clarifications for unclear offers (§8, §12).
            questions: dict[str, list[str]] = {}
            for f in findings:
                if f.status == "needs_human" and f.rank is None:
                    vendor = f.vendor or "vendor"
                    questions.setdefault(vendor, []).append(f.summary)
            for vendor, items in questions.items():
                queue.request_clarification(
                    self.job_id,
                    vendor,
                    items,
                    findings or None,
                    auto_send=auto_send_clarifications(),
                )
            self._log_event(
                step, "conductor", "approval_requested",
                approval_id=approval_id, reasons=reasons,
            )
        return {"needs_human": True, "approval_id": approval_id, "reasons": reasons}

    def _run_recommendation(self, step: Step) -> dict:
        findings = self._findings()
        conflicts = [f for f in findings if f.type == "conflict"]
        verified = [f for f in findings if f.status == "verified" and f.type != "conflict"]
        if conflicts:
            recommendation = self._open_issues(findings)
        elif verified:
            ranked = sorted(
                (f for f in verified if f.rank is not None),
                key=lambda f: f.rank or 10**9,
            )
            if ranked:
                best_rank = ranked[0].rank or 10**9
                tied = [f for f in ranked if (f.rank or 10**9) == best_rank]
                if len(tied) > 1:
                    best, tie_reason = crosscheck_mod.resolve_bid_tie(tied, verified)
                    recommendation = (
                        f"Recommend {best.vendor or best.summary} "
                        f"(rank {best_rank}; {tie_reason})."
                    )
                else:
                    best = ranked[0]
                    recommendation = f"Recommend {best.vendor or best.summary} (rank 1)."
            else:
                recommendation = "Based on analysis: " + "; ".join(
                    f.summary for f in verified
                )
        else:
            recommendation = None
        return {
            "recommendation": recommendation,
            "order_placed": False,
            "findings": [],
        }

    def _job_params(self) -> dict:
        getter = getattr(self.db, "get_job", None)
        row = getter(self.job_id) if getter and self.job_id else None
        params = row.get("params_json") if isinstance(row, dict) else None
        return params if isinstance(params, dict) else {}

    def _constraints(self) -> list[str]:
        return list(self._job_params().get("constraints") or [])

    def _open_issues(self, findings: list[Finding]) -> str:
        """With unresolved conflicts, state each bid's position; pick no winner."""
        bids = self._output_for_step("step-2-bid-leveler") or {}
        checked = (self._output_for_step("step-3-compliance") or {}).get("reports") or []
        checked_ids = {str(r.get("result", {}).get("submittal_doc_id", "")).lower().replace("sub", "").split(".")[0] for r in checked}
        totals = {r["bid"]: r["leveled_total"] for r in bids.get("repriced", [])}
        lines = ["No automatic award: conflicts are unresolved."]
        constraints = self._constraints()
        lines += [f"Your constraint: {c}." for c in constraints]
        for rank, bid in enumerate(bids.get("ranking_after", []), 1):
            blocking = sum(
                1 for f in findings
                if f.vendor == bid and f.specialist == "compliance" and "blocking" in f.summary.lower()
            )
            seen = bid.lower().replace("bid", "") in checked_ids
            note = f"{blocking} blocking compliance item(s)" if seen else "submittal not checked"
            named = any(bid.lower() in c.lower() for c in constraints)
            note += "; named in your constraint" if named else ""
            lines.append(f"{rank}. {bid}: leveled {totals.get(bid, 0):,.0f}; {note}.")
        return " ".join(lines)

    def _run_report(self, step: Step) -> dict:
        db_path = getattr(self, "db_path", None)
        if db_path and self.job_id:
            from conductor.report import build

            try:
                return build(self.job_id, db_path).model_dump()
            except Exception as exc:
                self._log_event(step, "conductor", "report_failed", reason=str(exc))
        return {
            "job_id": self.job_id,
            "findings": [f.model_dump() for f in self._findings()],
        }

    def _build_args(self, step: Step, tool: str) -> dict:
        """Construct typed tool arguments from Job, project_dir, prior outputs."""
        job = self._get_job()
        ingest = self._output_for_step("step-1-ingest") or {}
        bid_leveler = self._output_for_step("step-2-bid-leveler") or {}
        project_dir = self._project_dir(job)
        args: dict[str, Any] = {"job_id": self.job_id}

        if tool == "draft_clarifications":
            args["bid_id"] = ((bid_leveler.get("ranking_after") or [None])[0])
        elif tool == "build_checklist":
            args.update(
                spec_doc_ids=ingest.get("spec_doc_ids", []),
                equipment_type=self._equipment_type(job.package if job else None),
            )
        elif tool == "level_bids_tool":
            args.update(bid_ids=ingest.get("bid_ids", []))
        elif tool == "map_bid_tool":
            args.update(
                bid_doc_id=(ingest.get("bid_ids") or [None])[0],
                checklist_id="baseline",
            )
        elif tool == "detect_red_flags_tool":
            args.update(
                matrix={},
                pricing_rows=bid_leveler.get("repriced", []),
            )
        elif tool == "draft_clarifications_tool":
            args.update(
                bid_id=(ingest.get("bid_ids") or [None])[0],
                matrix={},
            )
        elif tool == "explain_ranking_tool":
            args.update(
                repriced=bid_leveler.get("repriced", []),
                ranking_before=bid_leveler.get("ranking_before", []),
                ranking_after=bid_leveler.get("ranking_after", []),
            )
        elif tool == "run_watchdog_tool":
            args.update(events=[])
        elif tool in ("check_submittal",):
            args.update(
                spec_doc_id=(ingest.get("spec_doc_ids") or [None])[0],
                submittal_doc_id=(ingest.get("submittal_doc_ids") or [None])[0],
                section=None,
            )
        elif tool == "extract_requirements":
            args.update(
                spec_doc_id=(ingest.get("spec_doc_ids") or [None])[0],
                section=None,
            )
        elif tool == "get_blocking_deviations":
            reports = (self._output_for_step(step.step_id) or {}).get("reports") or []
            args = {"report_id": (reports[0] or {}).get("report_id") if reports else None}
        elif tool == "load_schedule":
            args.update(
                po_schedule_path="po_schedule",
                start_date=os.getenv("KAYA_AS_OF") or datetime.now(timezone.utc).date().isoformat(),
            )
        elif tool in ("ingest_event_tool", "advance_clock_tool",
                      "evaluate_triggers_tool", "list_risks_tool", "get_outbox_tool"):
            args = {"job_id": self.job_id}
        elif step.input_ref:
            prev = self._output_for_step(step.input_ref)
            if isinstance(prev, dict):
                args.update(prev)
        return args

    def _call_step(self, step: Step) -> Any:
        """Execute one step: built-in Conductor step or a specialist MCP tool."""
        tool = step.tool or ""

        if step.agent == "ingester" or tool == "ingest_documents":
            return self._run_ingest(step)
        if tool == "crosscheck_findings":
            return self._run_crosscheck_step(step)
        if tool == "create_approval_request":
            return self._run_approval_request(step)
        if tool == "produce_recommendation":
            return self._run_recommendation(step)
        if tool == "generate_report":
            return self._run_report(step)
        if step.step_id == "step-2-bid-leveler" or tool == "level_bids":
            return self._run_bid_leveler(step)
        if tool == "check_submittal":
            return self._run_compliance(step)

        if tool == "load_schedule":
            return self._run_watchdog(step)

        server, tool_name = self._route_to_tool(step)
        args = self._build_args(step, tool_name)
        return self._mcp_call(server, tool_name, args)

    # ------------------------------------------------- verification & logging

    def _log_event(self, step: Step | None, actor: str, action: str, **extra) -> None:
        """Append one action-log event (docs/conductor.md §2, §14)."""
        save_event = getattr(self.db, "save_event", None)
        if save_event is None:
            return
        save_event(
            {
                "event_id": uuid.uuid4().hex,
                "job_id": self.job_id,
                "sim_time": datetime.now(timezone.utc).isoformat(),
                "type": action,
                "payload": {
                    "actor": actor,
                    "action": action,
                    "step": step.step_id if step is not None else None,
                    **extra,
                },
            }
        )

    def _collect_findings(self, payload: dict, step: Step) -> list[Finding]:
        """Validate, verify, and persist specialist findings (docs §10).

        1. Pydantic schema validation (reject malformed)
        2. Evidence verifier on every quote (needs self.docstore)
        3. Findings killed by verification are logged as `rejected_by_verifier`
        """
        if not isinstance(payload, dict):
            return []
        raw = payload.get("findings", [])
        if not isinstance(raw, list):
            return []
        collected: list[Finding] = []
        save_finding = getattr(self.db, "save_finding", None)
        for i, item in enumerate(raw):
            if isinstance(item, Finding):
                finding = item
            elif isinstance(item, dict):
                try:
                    finding = Finding(**item)
                except ValidationError:
                    finding = Finding(
                        finding_id=f"malformed-{step.step_id}-{i}",
                        type="risk",
                        summary=f"Malformed finding from {step.name}: schema validation failed",
                        status="unverified",
                        confidence=0.0,
                    )
                    self._log_event(
                        step, "verifier", "rejected_by_verifier",
                        finding=finding.finding_id, reason="schema validation failed",
                    )
            else:
                continue

            docstore = getattr(self, "docstore", None)
            if docstore is not None and finding.evidence:
                finding = verify_mod.verify_finding(finding, docstore)
                if finding.status == "unverified":
                    self._log_event(
                        step, "verifier", "rejected_by_verifier",
                        finding=finding.finding_id, reason="evidence quote not found",
                    )
            if save_finding is not None:
                save_finding(self.job_id, finding, agent=step.agent)
            collected.append(finding)
        return collected

    def _crosscheck(self) -> list[Finding]:
        """Cross-check findings across specialists, persist new conflicts (§7)."""
        findings = self._findings()
        if not findings:
            return []
        job = self._get_job()
        need_by = job.need_by if job else None
        before = {f.finding_id for f in findings}
        ordered = os.getenv("KAYA_AS_OF")
        budget = (self._job_params().get("budget") or {}).get("amount")
        results = crosscheck_mod.crosscheck(
            findings, need_by=need_by, today=date.fromisoformat(ordered) if ordered else None,
            budget=budget,
        )
        conflicts = [f for f in results if f.finding_id not in before]
        saver = getattr(self.db, "save_finding", None)
        if saver is not None:
            for finding in conflicts:
                saver(self.job_id, finding, agent="conductor")
        return conflicts

    def _verify_result(self, result: Any, step: Step) -> Finding | None:
        """Verify the result is a usable dict and carries no error envelope."""
        if not isinstance(result, dict):
            return Finding(
                finding_id=f"verify-fail-{step.step_id}",
                type="risk",
                summary=f"Unexpected result type for {step.name}",
                status="unverified",
                confidence=1.0,
            )
        if result.get("error") is not None:
            return Finding(
                finding_id=f"verify-fail-{step.step_id}",
                type="risk",
                summary=f"Error calling {step.name}",
                status="unverified",
                confidence=1.0,
                evidence=[
                    {
                        "doc_id": "step-output",
                        "page": 1,
                        "quote": str(result.get("error"))[:500],
                    }
                ],
            )
        return None

    def _is_failure(self, result: Any) -> bool:
        return isinstance(result, Finding) and result.finding_id.startswith(
            ("verify-fail-", "retry-fail-")
        )

    def run_step(self, step: Step) -> Any:
        """
        Run a single step: idempotency check, execute, verify, persist.

        Returns the specialist result dict, or a failure Finding.
        """
        # Ensure the step exists (planner normally stores the plan first).
        if not self._is_mock_store(self.db) and self.db.get_step(step.step_id) is None:
            self.db.save_step(step)

        key = self._idempotency_key(step)

        # Idempotency: a recorded side effect is never repeated.
        if self._ledger_has(key):
            stored = self._output_for_step(step.step_id)
            if self._step_status(step) != "done":
                self._save_step_status(step, "done")
            self._log_event(step, step.agent or "conductor", "step_skipped_idempotent")
            if stored:
                return stored
            entry = self._ledger_entry(key) or {}
            return {"recovered": True, "result_ref": entry.get("result_ref")}

        # Write-ahead: running BEFORE doing anything.
        self._save_step_status(step, "running")
        self._log_event(step, step.agent or "conductor", "step_running")

        max_retries = 3
        backoff = 1.0
        last_error: Exception | None = None

        for attempt in range(max_retries):
            try:
                started = time.monotonic()
                result = self._call_step(step)
                latency_s = time.monotonic() - started

                finding = self._verify_result(result, step)
                if finding is not None:
                    self._save_step_status(step, "failed")
                    self._log_event(
                        step, step.agent or "conductor", "step_failed",
                        reason=finding.summary,
                    )
                    return finding

                payload = self._unwrap(result)
                if isinstance(payload, dict):
                    self._collect_findings(payload, step)
                    self._crosscheck()

                persist = result if isinstance(result, dict) else {"result": result}
                self._persist_output(step, persist)
                self._record_ledger(key, "step", step.output_ref or step.step_id)
                self._save_step_status(step, "done")

                costs = getattr(self, "costs", None)
                if costs is not None and not self._is_mock_store(self.db):
                    try:
                        costs.record(
                            agent=step.agent or "executor",
                            job_id=self.job_id or "",
                            latency_s=latency_s,
                        )
                    except Exception:
                        pass

                self._log_event(step, step.agent or "conductor", "step_done")
                return result

            except Exception as exc:  # noqa: BLE001 - escalate as structured error
                last_error = exc
                self._log_event(
                    step, step.agent or "conductor", "step_retry",
                    attempt=attempt + 1, error=str(exc),
                )
                if attempt < max_retries - 1:
                    time.sleep(backoff * (2 ** attempt))
                    continue
                break

        self._save_step_status(step, "failed")
        self._log_event(
            step, step.agent or "conductor", "step_failed",
            reason=str(last_error),
        )
        return Finding(
            finding_id=f"retry-fail-{step.step_id}",
            type="risk",
            summary=f"Max retries ({max_retries}) exceeded for {step.name}",
            status="unverified",
            confidence=1.0,
            evidence=[
                {
                    "doc_id": "step-output",
                    "page": 1,
                    "quote": str(last_error)[:500],
                }
            ],
        )

    def run_job(self) -> None:
        """Run until done, waiting_human, or failed (docs/conductor.md §5)."""
        if not self.job_id:
            return
        job = self.db.get_job(self.job_id)
        if job is None:
            return

        while True:
            step = self._next_ready_step()
            if step is None:
                break

            # A pending decision pauses the whole job before the next step.
            if self._has_pending_approval() and step.tool != "create_approval_request":
                self._save_job_status("waiting_human")
                return

            # Irreversible / commitment gates.
            if step.requires_approval:
                status = self._step_approval_status(step)
                if status == "rejected":
                    self._save_job_status("waiting_human")
                    return
                if status != "approved":
                    self._save_step_status(step, "waiting_human")
                    self._save_job_status("waiting_human")
                    self._create_approval_request(step)
                    return

            result = self.run_step(step)

            if self._is_failure(result):
                self._save_job_status("waiting_human")
                detail = ""
                evidence = getattr(result, "evidence", None) or []
                if evidence:
                    detail = ": " + str(getattr(evidence[0], "quote", ""))[:400]
                self._escalate_failure(step, getattr(result, "summary", "step failed") + detail)
                return

            # A specialist asking for review is carried to the approval gate; only
            # missing documents or the gate itself stop the run here.
            if step.tool in ("ingest_documents", "create_approval_request") and isinstance(result, dict) and result.get("needs_human"):
                self._save_job_status("waiting_human")
                return

            # The approval-request step itself may have opened a request.
            if step.tool == "create_approval_request" and self._has_pending_approval():
                self._save_job_status("waiting_human")
                return

        self._finish_job_if_complete()

    def resume(self) -> None:
        """Recover state from SQLite without repeating side effects.

        Steps left in `running` are re-checked against the ledger: if the
        side effect was recorded, mark done; otherwise back to `pending`
        (safe to retry). No step is executed here: the caller (CLI/demo) runs
        `run_job()` afterwards, so recovery itself never has side effects.
        """
        if not self.job_id:
            return

        for row in self.db.get_steps_by_job(job_id=self.job_id):
            step = self._as_step(row)
            if step.status == "running":
                key = self._idempotency_key(step)
                if self._ledger_has(key):
                    self._save_step_status(step, "done")
                else:
                    self._requeue(step)
                    self._log_event(step, "conductor", "step_recovered")

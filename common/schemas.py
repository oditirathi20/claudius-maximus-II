"""Shared Pydantic schemas. FROZEN — imported by every component.

Source: docs/shared_infrastructure.md §1.
ID conventions: job-001, bl-0007 (bid leveler), cc-0012 (compliance),
wd-0003 (watchdog), step-005. Timestamps UTC ISO-8601; simulated time is
the separate field `sim_time`.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------- evidence


class Evidence(BaseModel):
    doc_id: str
    page: int
    quote: str  # must appear verbatim (after normalization) on that page
    verified: bool = False


class VerifyResult(BaseModel):
    """Outcome of common.verify.verify()."""

    verified: bool
    fuzzy: bool = False
    span: tuple[int, int] | None = None  # (start, end) within the page text
    reason: str | None = None


class Impact(BaseModel):
    cost_delta: float | None = None
    schedule_days: int | None = None
    currency: str = "USD"
    slack_days: int | None = None


class Finding(BaseModel):
    finding_id: str
    type: Literal["exclusion", "deviation", "risk", "conflict", "info"]
    summary: str
    status: Literal["verified", "unverified", "needs_human"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[Evidence] = []
    impact: Impact | None = None
    assumptions: list[str] = []
    recommended_action: str | None = None
    # Structured cross-check metadata (docs/conductor.md §7). Optional so all
    # existing specialist payloads stay valid.
    specialist: str | None = None
    vendor: str | None = None
    item_key: str | None = None
    is_blocking: bool | None = None
    lead_time_days: int | None = None
    rank: int | None = None


class RunMeta(BaseModel):
    model: str
    latency_s: float
    cost_usd: float
    tokens_in: int
    tokens_out: int


class Envelope(BaseModel):
    """Standard specialist -> conductor payload."""

    agent: str
    version: str
    job_id: str
    findings: list[Finding] = []
    result: dict[str, Any] = {}
    needs_human: bool = False
    run_meta: RunMeta


# ------------------------------------------------------------------ job/plan


class Budget(BaseModel):
    amount: float
    currency: str = "USD"


JobStatus = Literal["planning", "running", "waiting_human", "done", "failed"]


class Job(BaseModel):
    job_id: str
    goal_text: str
    project: str | None = None
    package: str | None = None
    need_by: str | None = None  # ISO date
    budget: Budget | None = None
    constraints: list[str] = []
    status: JobStatus = "planning"


# waiting_human: paused at an approval gate (human decides; see conductor.md §5)
StepStatus = Literal["pending", "running", "done", "failed", "waiting_human"]


class Step(BaseModel):
    step_id: str
    job_id: str
    name: str
    depends_on: list[str] = []
    status: StepStatus = "pending"
    input_ref: str | None = None
    output_ref: str | None = None
    idempotency_key: str | None = None
    requires_approval: bool = False
    agent: str | None = None  # target specialist (bid_leveler/compliance/watchdog)
    tool: str | None = None  # MCP tool to call


class JobReport(BaseModel):
    """Final PM-facing report (conductor output)."""

    job_id: str
    plan: list[Step] = []
    findings: list[Finding] = []
    conflicts: list[Finding] = []
    recommendation: str | None = None
    decisions_needed: list[str] = []
    log_ref: str | None = None
    # Per-step persisted outputs and how each conflict was resolved.
    step_results: dict[str, Any] = {}
    resolutions: list[str] = []


# ---------------------------------------------------------- actions/approvals


class Action(BaseModel):
    """A side-effecting action, always through the idempotency ledger."""

    action_id: str
    job_id: str
    type: str  # e.g. queue_email, record_approval, produce_recommendation
    target: str
    purpose: str
    payload: dict[str, Any] = {}
    status: Literal["pending", "done", "rejected"] = "pending"


class Approval(BaseModel):
    approval_id: str
    job_id: str
    kind: str
    payload: dict[str, Any] = {}
    status: Literal["pending", "approved", "rejected"] = "pending"
    decided_by: str | None = None
    decided_at: str | None = None


class OutboxMessage(BaseModel):
    """MOCK outbox entry. No real email is ever sent."""

    msg_id: str
    job_id: str
    to: str
    subject: str
    body: str
    status: Literal["queued", "sent", "awaiting_approval", "rejected"] = "queued"
    idempotency_key: str | None = None
    source_finding: str | None = None


# ------------------------------------------------------------------- events


class Event(BaseModel):
    """Simulated delivery event from scenario files."""

    event_id: str
    job_id: str | None = None
    sim_time: str  # ISO date/datetime, simulated clock
    type: Literal[
        "vendor_reply",
        "ship_date_change",
        "document_received",
        "milestone_missed",
        "tool_failure",
        "none",
    ] = "none"
    po: str | None = None
    payload: dict[str, Any] = {}

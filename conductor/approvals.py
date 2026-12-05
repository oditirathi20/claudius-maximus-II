"""Approval queue and policy.

Automatic: read/analyze documents, routine vendor status emails (mock
outbox, logged), PM escalations.
Requires approval: award recommendation, anything with cost/commitment/
schedule change, anything tagged irreversible, and vendor clarification
emails unless ``AUTO_SEND_CLARIFICATIONS`` is enabled.
An approval request shows: what, why, evidence side by side, options,
confidence, and the default if the human does nothing (nothing happens).
See docs/conductor.md §8.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone

from common.idempotency import make_key
from common.schemas import Approval, Finding
from common.store import Store

_TRUE = {"1", "true", "yes", "on"}


def auto_send_clarifications() -> bool:
    """Whether vendor clarification emails go straight to the mock outbox."""
    return os.getenv("AUTO_SEND_CLARIFICATIONS", "false").strip().lower() in _TRUE


def _finding_payload(finding: Finding) -> dict:
    """Full evidence, never just a summary (docs/conductor.md §8)."""
    return {
        "finding_id": finding.finding_id,
        "type": finding.type,
        "summary": finding.summary,
        "status": finding.status,
        "confidence": finding.confidence,
        "evidence": [
            {
                "doc_id": e.doc_id,
                "page": e.page,
                "quote": e.quote,
                "verified": e.verified,
            }
            for e in finding.evidence
        ],
        "impact": finding.impact.model_dump() if finding.impact else None,
        "assumptions": list(finding.assumptions),
        "recommended_action": finding.recommended_action,
        "vendor": finding.vendor,
        "item_key": finding.item_key,
        "is_blocking": finding.is_blocking,
        "lead_time_days": finding.lead_time_days,
        "rank": finding.rank,
        "specialist": finding.specialist,
    }


class ApprovalQueue:
    """Manages approval requests for the Conductor."""

    def __init__(self, db_path: str) -> None:
        """Initialize approval queue with database path."""
        self.db = Store(db_path)

    def get_approval(self, approval_id: str) -> dict | None:
        """Get an approval by ID (dict row, or None)."""
        return self.db.get_approval(approval_id)

    def _set_status(self, approval_id: str, status: str) -> None:
        approval = self.db.get_approval(approval_id)
        if approval is None:
            return
        approval["status"] = status
        approval["decided_by"] = "human"
        approval["decided_at"] = datetime.now(timezone.utc).isoformat()
        self.db.save_approval(approval)

    def approve(self, approval_id: str) -> None:
        """Mark an approval as approved."""
        self._set_status(approval_id, "approved")

    def reject(self, approval_id: str) -> None:
        """Mark an approval as rejected."""
        self._set_status(approval_id, "rejected")

    def list_pending(self) -> list[dict]:
        """List all pending approvals across jobs."""
        pending = []
        for job in self.db.get_jobs():
            for approval in self.db.get_approvals_by_job(job["job_id"]):
                if approval["status"] == "pending":
                    pending.append(approval)
        return pending

    def request(
        self,
        job_id: str,
        kind: str,
        payload: dict,
        findings: list[Finding] | None = None,
    ) -> str:
        """
        Create (or reuse) a pending approval; returns approval_id.

        The request shows: what, why, evidence side by side, options,
        confidence, and the default if the human does nothing
        (nothing happens). See docs/conductor.md §8.
        """
        # Deterministic, idempotent approval id.
        key = f"{job_id}:{kind}:{hashlib.sha256(str(payload).encode()).hexdigest()[:16]}"
        approval_id = f"approval-{hashlib.sha256(key.encode()).hexdigest()[:12]}"

        # Re-requesting an already-decided approval must not reopen it.
        existing = self.db.get_approval(approval_id)
        if existing is not None:
            return approval_id

        approval_payload = dict(payload)
        approval_payload.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
        approval_payload.setdefault("options", ["approve", "reject"])
        approval_payload.setdefault(
            "default_if_nothing", "nothing happens (no action is taken)"
        )
        # What / why / confidence are always present.
        approval_payload.setdefault("what", kind)
        approval_payload.setdefault("why", "human decision required")

        if findings:
            approval_payload["findings"] = [_finding_payload(f) for f in findings]
            approval_payload["evidence"] = [
                ev for f in findings for ev in _finding_payload(f)["evidence"]
            ]
            approval_payload.setdefault(
                "confidence", max((f.confidence for f in findings), default=0.0)
            )

        self.db.save_approval(
            {
                "approval_id": approval_id,
                "job_id": job_id,
                "kind": kind,
                "payload": approval_payload,
                "status": "pending",
            }
        )
        return approval_id

    # ---------------------------------------------------- clarification emails

    def request_clarification(
        self,
        job_id: str,
        vendor: str,
        questions: list[str],
        findings: list[Finding] | None = None,
        *,
        auto_send: bool | None = None,
    ) -> dict:
        """Draft a vendor clarification email.

        With ``auto_send_clarifications`` enabled the draft goes to the mock
        outbox and is logged; otherwise it becomes a pending approval. Both
        paths are idempotent (one email per job/vendor/questions).
        """
        send = auto_send_clarifications() if auto_send is None else auto_send
        questions = [q for q in questions if str(q).strip()]
        body = "\n".join(f"- {q}" for q in questions) or "Please clarify your offer."
        subject = f"Clarification requested: {vendor or 'vendor offer'}"
        purpose = "vendor clarification: " + " | ".join(questions)
        key = make_key(job_id, "clarification_email", vendor or "", purpose)

        if not send:
            payload = {
                "what": f"Clarification email to {vendor or 'vendor'}",
                "why": "Missing or ambiguous bid offer (docs/conductor.md §8)",
                "vendor": vendor,
                "questions": questions,
                "draft_subject": subject,
                "draft_body": body,
                "irreversible": False,
            }
            approval_id = self.request(job_id, "clarification_email", payload, findings)
            return {"mode": "approval", "approval_id": approval_id, "key": key}

        msg_id = f"msg-{hashlib.sha256(key.encode()).hexdigest()[:12]}"

        def effect(conn) -> None:
            conn.execute(
                'INSERT INTO outbox (msg_id, job_id, "to", subject, body, status, '
                "idempotency_key, source_finding) VALUES (?,?,?,?,?,?,?,?) "
                'ON CONFLICT(msg_id) DO UPDATE SET "to"=excluded."to", '
                "subject=excluded.subject, body=excluded.body, status=excluded.status",
                (
                    msg_id,
                    job_id,
                    vendor or "",
                    subject,
                    body,
                    "queued",
                    key,
                    findings[0].finding_id if findings else None,
                ),
            )

        self.db.apply_effect(key, "clarification_email", msg_id, effect)
        return {"mode": "outbox", "msg_id": msg_id, "key": key}


def request(
    job_id: str,
    kind: str,
    payload: dict,
    findings: list[Finding] | None = None,
    db_path: str | None = None,
) -> str:
    """Create an approval without building a queue explicitly.

    Convenience wrapper kept for callers/tests that used the old module-level
    helper. Uses ``KAYA_DB_PATH`` when set, otherwise an isolated in-memory
    database. Production code should use :class:`ApprovalQueue`.
    """
    path = db_path or os.environ.get("KAYA_DB_PATH") or ":memory:"
    return ApprovalQueue(path).request(job_id, kind, payload, findings)


def requires_approval(action_kind: str, payload: dict) -> bool:
    """Policy check before any side effect."""
    if action_kind in ("clarification_email", "email_vendor_clarification"):
        return not auto_send_clarifications()

    requires_approvals = [
        "award_recommendation",
        "record_cost_commitment",
        "record_schedule_change",
        "irreversible_action",
        "place_order",
        "sign_contract",
    ]
    if action_kind in requires_approvals:
        return True
    if payload.get("irreversible", False):
        return True
    if "cost_delta" in payload or "schedule_days" in payload:
        return True
    return False


def get_approval_policy(action_kind: str) -> str:
    """Get the approval policy for an action kind."""
    policies = {
        "read_documents": "automatic",
        "analyze_documents": "automatic",
        "email_vendor_status": "automatic",
        "escalate_to_pm": "automatic",
        "clarification_email": (
            "automatic" if auto_send_clarifications() else "requires_approval"
        ),
        "award_recommendation": "requires_approval",
        "record_cost_commitment": "requires_approval",
        "record_schedule_change": "requires_approval",
        "irreversible_action": "requires_approval",
        "place_order": "requires_approval",
        "sign_contract": "requires_approval",
    }
    return policies.get(action_kind, "automatic")


def should_approve_default(action_kind: str) -> bool:
    """Irreversible actions default to nothing happening; routine ones approve."""
    irreversible_actions = [
        "award_recommendation",
        "place_order",
        "sign_contract",
        "record_cost_commitment",
        "record_schedule_change",
    ]
    return action_kind not in irreversible_actions

"""MOCK outbox and watchdog state. No real email is ever sent: "sent" only
means the row is marked sent. See docs/delay_watchdog.md §7 and §10.

Every message is written together with its ledger key in one transaction, so a
killed process can never leave or repeat half an action.
"""
from __future__ import annotations

import json
from pathlib import Path

from common.idempotency import Ledger, make_key
from common.store import Store

_TABLES = """
CREATE TABLE IF NOT EXISTS wd_jobs (job_id TEXT PRIMARY KEY, project_dir TEXT, data TEXT, start TEXT, now TEXT);
CREATE TABLE IF NOT EXISTS wd_events (job_id TEXT, event_id TEXT, sim_time TEXT, data TEXT, PRIMARY KEY (job_id, event_id));
CREATE TABLE IF NOT EXISTS wd_findings (job_id TEXT, key TEXT, number INTEGER, data TEXT, PRIMARY KEY (job_id, key));
CREATE TABLE IF NOT EXISTS wd_actions (key TEXT PRIMARY KEY, job_id TEXT, po TEXT, trigger TEXT, window TEXT, step TEXT, sim_date TEXT, msg_id TEXT, approval_id TEXT);
"""


class Outbox:
    def __init__(self, db_path: str) -> None:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.store = Store(db_path)
        self.conn = self.store.conn
        self.conn.executescript(_TABLES)
        self.ledger = Ledger(self.store)

    def queue(self, job_id: str, po: str, trigger: str, window: str, step: str, sim_date: str, message: dict, needs_approval: bool, finding_id: str, send_ok: bool = True) -> str | None:
        """Record one message exactly once; returns msg_id, or None if already done."""
        key = make_key(job_id, "queue_email", po, f"{trigger}:{step}", window)
        msg_id = f"msg-{key[:12]}"
        approval_id = f"ap-{key[:12]}" if needs_approval else None
        status = "awaiting_approval" if needs_approval else ("sent" if send_ok else "queued")

        def effect(conn) -> None:
            conn.execute(
                'INSERT INTO outbox (msg_id, job_id, "to", subject, body, status, idempotency_key, source_finding) VALUES (?,?,?,?,?,?,?,?)',
                (msg_id, job_id, message["to"], message["subject"], message["body"], status, key, finding_id),
            )
            conn.execute("INSERT INTO wd_actions VALUES (?,?,?,?,?,?,?,?,?)", (key, job_id, po, trigger, window, step, sim_date, msg_id, approval_id))
            if approval_id:
                payload = {"msg_id": msg_id, "step": step, "po": po, "finding_id": finding_id, "to": message["to"], "subject": message["subject"], "body": message["body"], "default": "nothing is sent"}
                conn.execute("INSERT INTO approvals (approval_id, job_id, kind, payload, status) VALUES (?,?,?,?,'pending')", (approval_id, job_id, "watchdog_message", json.dumps(payload)))

        return msg_id if self.ledger.try_acquire(key, "queue_email", msg_id, effect) else None

    def sync(self, job_id: str, send_ok: bool = True) -> None:
        """Apply human decisions, and retry messages left queued by a failure."""
        with self.conn:
            for m in self.messages(job_id):
                new = None
                if m["status"] == "awaiting_approval":
                    approval = self.store.get_approval(m["approval_id"])
                    new = {"approved": "sent", "rejected": "rejected"}.get(approval["status"])
                    if new == "sent" and not send_ok:
                        new = "queued"
                elif m["status"] == "queued" and send_ok:
                    new = "sent"
                if new:
                    self.conn.execute("UPDATE outbox SET status=? WHERE msg_id=?", (new, m["msg_id"]))

    def messages(self, job_id: str) -> list[dict]:
        rows = self.conn.execute(
            'SELECT a.po, a.trigger, a.window, a.step, a.sim_date, a.approval_id, o.msg_id, o."to", o.subject, o.body, o.status, o.source_finding, o.idempotency_key '
            "FROM wd_actions a JOIN outbox o ON o.msg_id = a.msg_id WHERE a.job_id=? ORDER BY a.sim_date, a.rowid",
            (job_id,),
        )
        return [dict(r) for r in rows]

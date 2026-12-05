"""SQLite state store: jobs, steps, findings, events, approvals, outbox,
ledger, llm_calls.

Write-ahead discipline: mark a step `running` before acting, `done`/`failed`
after; `apply_effect` wraps the idempotency-ledger row + the effect row in a
single transaction so a kill-restart never duplicates an effect. Table
layout: docs/shared_infrastructure.md section 7.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable

# ------------------------------------------------------------------ helpers


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(obj: Any) -> str:
    """Serialize a pydantic model / dict to JSON text for a column."""
    if hasattr(obj, "model_dump_json"):
        return obj.model_dump_json()
    return json.dumps(obj, sort_keys=False)


def _load(text: Any) -> Any:
    if text is None:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


# Allowed step status transitions (write-ahead). Terminal states have no
# successors. A brand-new step must be created `pending`.
# `waiting_human`: step paused for a human decision (approval gate); the
# step resumes as running once the human decides (see conductor.md §5/§9).
_ALLOWED: dict[str, frozenset[str]] = {
    "pending": frozenset({"pending", "running", "waiting_human"}),
    "running": frozenset({"running", "done", "failed", "waiting_human"}),
    "waiting_human": frozenset({"pending", "running", "done", "failed"}),
    "done": frozenset(),
    "failed": frozenset(),
}


class StepTransitionError(Exception):
    """Raised on an invalid step status jump (e.g. pending -> done)."""


class Store:
    """SQLite-backed state store with write-ahead + transactional effects."""

    def __init__(self, db_path: str) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            from pathlib import Path as _Path
            parent = _Path(self.db_path).parent
            if str(parent) not in ("", "."):
                parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._create_tables()

    # ------------------------------------------------------------ schema

    def _create_tables(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id      TEXT PRIMARY KEY,
                goal_text   TEXT NOT NULL,
                status      TEXT NOT NULL,
                params_json TEXT NOT NULL DEFAULT '{}',
                created_at  TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS steps (
                step_id          TEXT PRIMARY KEY,
                job_id           TEXT NOT NULL,
                name             TEXT NOT NULL,
                deps             TEXT NOT NULL DEFAULT '[]',
                status           TEXT NOT NULL,
                input_ref        TEXT,
                output_ref       TEXT,
                idempotency_key  TEXT,
                agent            TEXT,
                tool             TEXT,
                requires_approval INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS findings (
                finding_id TEXT PRIMARY KEY,
                job_id     TEXT NOT NULL,
                agent      TEXT,
                json       TEXT NOT NULL,
                status     TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                job_id   TEXT,
                sim_time TEXT NOT NULL,
                type     TEXT NOT NULL,
                payload  TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS approvals (
                approval_id TEXT PRIMARY KEY,
                job_id      TEXT NOT NULL,
                kind        TEXT NOT NULL,
                payload     TEXT NOT NULL DEFAULT '{}',
                status      TEXT NOT NULL DEFAULT 'pending',
                decided_by  TEXT,
                decided_at  TEXT
            );
            CREATE TABLE IF NOT EXISTS outbox (
                msg_id           TEXT PRIMARY KEY,
                job_id           TEXT NOT NULL,
                "to"             TEXT NOT NULL,
                subject          TEXT NOT NULL,
                body             TEXT NOT NULL,
                status           TEXT NOT NULL DEFAULT 'queued',
                idempotency_key  TEXT,
                source_finding   TEXT
            );
            CREATE TABLE IF NOT EXISTS ledger (
                idempotency_key TEXT PRIMARY KEY,
                action          TEXT NOT NULL DEFAULT '',
                result_ref      TEXT NOT NULL DEFAULT '',
                created_at      TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS step_outputs (
                output_ref TEXT PRIMARY KEY,
                json       TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS llm_calls (
                call_id     TEXT PRIMARY KEY,
                agent       TEXT,
                model       TEXT NOT NULL,
                tokens      INTEGER NOT NULL DEFAULT 0,
                tokens_in   INTEGER NOT NULL DEFAULT 0,
                tokens_out  INTEGER NOT NULL DEFAULT 0,
                latency     REAL NOT NULL DEFAULT 0,
                cost        REAL NOT NULL DEFAULT 0,
                job_id      TEXT,
                run_id      TEXT,
                prompt_hash TEXT
            );
            """
        )
        # Migration for databases created before agent/tool/requires_approval.
        for col, decl in (
            ("agent", "TEXT"),
            ("tool", "TEXT"),
            ("requires_approval", "INTEGER NOT NULL DEFAULT 0"),
        ):
            try:
                self._conn.execute(f"ALTER TABLE steps ADD COLUMN {col} {decl}")
            except sqlite3.OperationalError:
                pass  # column already exists
        self._conn.commit()

    @property
    def conn(self) -> sqlite3.Connection:
        """Shared connection, for components that add their own tables."""
        return self._conn

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ---------------------------------------------------------------- jobs

    @staticmethod
    def _flat_job(data: dict) -> dict:
        """Merge a stored row's `params_json` back into one flat job dict, so a
        row can be saved again without burying budget and need-by inside it."""
        params = data.get("params_json")
        if params is None:
            return data
        if isinstance(params, str):
            params = json.loads(params)
        rest = {k: v for k, v in data.items() if k != "params_json"}
        return {**Store._flat_job(dict(params)), **rest}

    def save_job(self, job: Any) -> None:
        data = job.model_dump() if hasattr(job, "model_dump") else dict(job)
        data = self._flat_job(data)
        self._conn.execute(
            "INSERT INTO jobs (job_id, goal_text, status, params_json, created_at) "
            "VALUES (?,?,?,?,?) "
            "ON CONFLICT(job_id) DO UPDATE SET "
            "goal_text=excluded.goal_text, status=excluded.status, "
            "params_json=excluded.params_json",
            (
                data["job_id"],
                data.get("goal_text", ""),
                data.get("status", "planning"),
                _dump(data),
                data.get("created_at") or _utcnow(),
            ),
        )
        self._conn.commit()

    def get_job(self, job_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM jobs WHERE job_id=?", (job_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["params_json"] = _load(d["params_json"])
        for key, value in (d["params_json"] or {}).items():
            d.setdefault(key, value)
        return d

    # --------------------------------------------------------------- steps
    def get_jobs(self) -> list[dict]:
        """Get all jobs from database."""
        rows = self._conn.execute("SELECT * FROM jobs").fetchall()
        return [{**(self.get_job(r["job_id"]) or {}), "params_json": r["params_json"]} for r in rows]

    def save_step(self, step: Any, *, allow_reset: bool = False) -> None:
        """Persist a step.

        ``allow_reset`` lets replanning reopen already-terminal steps
        (done/failed -> pending); normal execution keeps the write-ahead
        transition table strict.
        """
        data = step.model_dump() if hasattr(step, "model_dump") else dict(step)
        step_id = data["step_id"]
        new_status = data.get("status", "pending")
        if new_status not in _ALLOWED:
            raise StepTransitionError(f"unknown step status: {new_status!r}")

        old = self._conn.execute(
            "SELECT status FROM steps WHERE step_id=?", (step_id,)
        ).fetchone()

        if old is None:
            # New step must be created pending (write-ahead start state).
            if new_status != "pending":
                raise StepTransitionError(
                    f"new step {step_id!r} must start 'pending', got {new_status!r}"
                )
        elif not allow_reset:
            old_status = old["status"]
            if new_status not in _ALLOWED[old_status]:
                raise StepTransitionError(
                    f"invalid step transition {old_status!r} -> {new_status!r} "
                    f"for {step_id!r}"
                )

        deps = data.get("depends_on", data.get("deps", []))
        self._conn.execute(
            "INSERT INTO steps "
            "(step_id, job_id, name, deps, status, input_ref, output_ref, idempotency_key, "
            " agent, tool, requires_approval) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(step_id) DO UPDATE SET "
            "job_id=excluded.job_id, name=excluded.name, deps=excluded.deps, "
            "status=excluded.status, input_ref=excluded.input_ref, "
            "output_ref=excluded.output_ref, idempotency_key=excluded.idempotency_key, "
            "agent=excluded.agent, tool=excluded.tool, "
            "requires_approval=excluded.requires_approval",
            (
                step_id,
                data.get("job_id", ""),
                data.get("name", ""),
                json.dumps(deps),
                new_status,
                data.get("input_ref"),
                data.get("output_ref"),
                data.get("idempotency_key"),
                data.get("agent"),
                data.get("tool"),
                1 if data.get("requires_approval") else 0,
            ),
        )
        self._conn.commit()

    @staticmethod
    def _step_row_to_dict(row) -> dict:
        d = dict(row)
        d["deps"] = _load(d["deps"])
        if "requires_approval" in d:
            d["requires_approval"] = bool(d["requires_approval"])
        return d

    def get_step(self, step_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM steps WHERE step_id=?", (step_id,)
        ).fetchone()
        if row is None:
            return None
        return self._step_row_to_dict(row)

    def get_steps_by_job(self, job_id: str) -> list[dict]:
        """Get all steps for a job."""
        rows = self._conn.execute("SELECT * FROM steps WHERE job_id=? ORDER BY step_id", (job_id,)).fetchall()
        return [self._step_row_to_dict(r) for r in rows]

    # ------------------------------------------------------- step outputs
    def save_step_output(self, step_id: str, output: dict) -> None:
        """Persist a step's structured output, keyed by the step's output_ref
        (falls back to step_id when the step has no output_ref)."""
        row = self._conn.execute(
            "SELECT output_ref FROM steps WHERE step_id=?", (step_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown step: {step_id}")
        ref = row["output_ref"] or step_id
        self._conn.execute(
            "INSERT INTO step_outputs (output_ref, json, created_at) VALUES (?,?,?) "
            "ON CONFLICT(output_ref) DO UPDATE SET json=excluded.json, "
            "created_at=excluded.created_at",
            (ref, json.dumps(output), _utcnow()),
        )
        self._conn.commit()

    def get_step_output(self, output_ref: str) -> dict:
        """Fetch a persisted step output ({} when absent)."""
        row = self._conn.execute(
            "SELECT json FROM step_outputs WHERE output_ref=?", (output_ref,)
        ).fetchone()
        return _load(row["json"]) if row is not None else {}
    def get_findings_by_job(self, job_id: str) -> list[dict]:
        """Get all findings for a job."""
        rows = self._conn.execute("SELECT * FROM findings WHERE job_id=? ORDER BY finding_id", (job_id,)).fetchall()
        return [dict(r) for r in rows]
    def get_approvals_by_job(self, job_id: str) -> list[dict]:
        """Get all approvals for a job."""
        rows = self._conn.execute("SELECT * FROM approvals WHERE job_id=? ORDER BY approval_id", (job_id,)).fetchall()
        return [{**dict(r), "payload": _load(r["payload"])} for r in rows]
    def next_ready_step(self, job_id: str) -> dict | None:
        """First pending step whose dependencies are all done (else None)."""
        rows = self._conn.execute(
            "SELECT * FROM steps WHERE job_id=? ORDER BY rowid", (job_id,)
        ).fetchall()
        status = {r["step_id"]: r["status"] for r in rows}
        for r in rows:
            if r["status"] != "pending":
                continue
            deps = _load(r["deps"]) or []
            if all(status.get(dep) == "done" for dep in deps):
                d = dict(r)
                d["deps"] = _load(d["deps"])
                return d
        return None

    # ------------------------------------------------------------ findings

    def save_finding(self, job_id: str, finding: Any, agent: str | None = None) -> None:
        data = finding.model_dump() if hasattr(finding, "model_dump") else dict(finding)
        if agent is None:
            # Derive from the finding_id prefix (cc-0012 -> cc, bl-0007 -> bl).
            agent = str(data.get("finding_id", "")).split("-", 1)[0] or None
        self._conn.execute(
            "INSERT INTO findings (finding_id, job_id, agent, json, status) "
            "VALUES (?,?,?,?,?) "
            "ON CONFLICT(finding_id) DO UPDATE SET "
            "job_id=excluded.job_id, agent=excluded.agent, json=excluded.json, "
            "status=excluded.status",
            (
                data["finding_id"],
                job_id,
                agent,
                _dump(data),
                data.get("status", "unverified"),
            ),
        )
        self._conn.commit()

    def get_finding(self, finding_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM findings WHERE finding_id=?", (finding_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["json"] = _load(d["json"])
        return d

    # -------------------------------------------------------------- events

    def save_event(self, event: Any) -> None:
        data = event.model_dump() if hasattr(event, "model_dump") else dict(event)
        self._conn.execute(
            "INSERT INTO events (event_id, job_id, sim_time, type, payload) "
            "VALUES (?,?,?,?,?) "
            "ON CONFLICT(event_id) DO UPDATE SET "
            "job_id=excluded.job_id, sim_time=excluded.sim_time, "
            "type=excluded.type, payload=excluded.payload",
            (
                data["event_id"],
                data.get("job_id"),
                data.get("sim_time", ""),
                data.get("type", "none"),
                _dump(data),
            ),
        )
        self._conn.commit()

    def get_events(self, job_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM events WHERE job_id=? ORDER BY rowid", (job_id,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = _load(d["payload"])
            out.append(d)
        return out

    # ----------------------------------------------------------- approvals

    def save_approval(self, approval: Any) -> None:
        data = approval.model_dump() if hasattr(approval, "model_dump") else dict(approval)
        self._conn.execute(
            "INSERT INTO approvals "
            "(approval_id, job_id, kind, payload, status, decided_by, decided_at) "
            "VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(approval_id) DO UPDATE SET "
            "kind=excluded.kind, payload=excluded.payload, status=excluded.status, "
            "decided_by=excluded.decided_by, decided_at=excluded.decided_at",
            (
                data["approval_id"],
                data["job_id"],
                data.get("kind", ""),
                _dump(data.get("payload", {})),
                data.get("status", "pending"),
                data.get("decided_by"),
                data.get("decided_at"),
            ),
        )
        self._conn.commit()

    def get_approval(self, approval_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["payload"] = _load(d["payload"])
        return d

    # --------------------------------------------------------------- outbox

    def save_outbox(self, message: Any) -> None:
        data = message.model_dump() if hasattr(message, "model_dump") else dict(message)
        self._conn.execute(
            "INSERT INTO outbox "
            '(msg_id, job_id, "to", subject, body, status, idempotency_key, source_finding) '
            "VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(msg_id) DO UPDATE SET "
            'job_id=excluded.job_id, "to"=excluded."to", subject=excluded.subject, '
            "body=excluded.body, status=excluded.status, "
            "idempotency_key=excluded.idempotency_key, "
            "source_finding=excluded.source_finding",
            (
                data["msg_id"],
                data["job_id"],
                data.get("to", ""),
                data.get("subject", ""),
                data.get("body", ""),
                data.get("status", "queued"),
                data.get("idempotency_key"),
                data.get("source_finding"),
            ),
        )
        self._conn.commit()

    def get_outbox(self, msg_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM outbox WHERE msg_id=?", (msg_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_outbox_by_job(self, job_id: str) -> list[dict]:
        """All mock-outbox messages for a job (queued/sent/awaiting)."""
        rows = self._conn.execute(
            "SELECT * FROM outbox WHERE job_id=? ORDER BY msg_id", (job_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    # --------------------------------------------------------------- ledger

    def get_ledger_entry(self, key: str) -> dict | None:
        """Ledger row for an idempotency key (None when not yet applied)."""
        row = self._conn.execute(
            "SELECT * FROM ledger WHERE idempotency_key=?", (key,)
        ).fetchone()
        return dict(row) if row else None

    def ledger_has(self, key: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM ledger WHERE idempotency_key=?", (key,)
        ).fetchone()
        return row is not None

    def apply_effect(
        self,
        key: str,
        action: str,
        result_ref: str,
        effect_fn: Callable[[sqlite3.Connection], None],
    ) -> bool:
        """Atomically acquire `key` in the ledger and run `effect_fn`.

        `effect_fn(conn)` writes the effect row (outbox/finding) using the
        SAME connection. The ledger row + the effect row commit or roll back
        together: if `effect_fn` raises, nothing is written. Returns True if
        this call acquired the key, False if the key was already in the
        ledger (no-op, idempotent).
        """
        with self._conn:  # commits on success, rolls back on exception
            if self._conn.execute(
                "SELECT 1 FROM ledger WHERE idempotency_key=?", (key,)
            ).fetchone():
                return False
            effect_fn(self._conn)
            self._conn.execute(
                "INSERT INTO ledger (idempotency_key, action, result_ref, created_at) "
                "VALUES (?,?,?,?)",
                (key, action, result_ref, _utcnow()),
            )
        return True

    # --------------------------------------------------------- llm_calls

    def record_llm_call(self, **kwargs: Any) -> None:
        tokens = kwargs.get("tokens")
        tokens_in = kwargs.get("tokens_in")
        tokens_out = kwargs.get("tokens_out")
        if tokens is None:
            tokens = int(tokens_in or 0) + int(tokens_out or 0)
        if tokens_in is None:
            tokens_in = max(int(tokens) - int(tokens_out or 0), 0)
        if tokens_out is None:
            tokens_out = max(int(tokens) - int(tokens_in), 0)
        self._conn.execute(
            "INSERT INTO llm_calls "
            "(call_id, agent, model, tokens, tokens_in, tokens_out, latency, cost, "
            "job_id, run_id, prompt_hash) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(call_id) DO UPDATE SET "
            "agent=excluded.agent, model=excluded.model, tokens=excluded.tokens, "
            "tokens_in=excluded.tokens_in, tokens_out=excluded.tokens_out, "
            "latency=excluded.latency, cost=excluded.cost, job_id=excluded.job_id, "
            "run_id=excluded.run_id, prompt_hash=excluded.prompt_hash",
            (
                kwargs.get("call_id"),
                kwargs.get("agent"),
                kwargs.get("model", ""),
                int(tokens),
                int(tokens_in),
                int(tokens_out),
                float(kwargs.get("latency", 0)),
                float(kwargs.get("cost", 0)),
                kwargs.get("job_id"),
                kwargs.get("run_id"),
                kwargs.get("prompt_hash"),
            ),
        )
        self._conn.commit()

    def get_llm_calls(self) -> list[dict]:
        rows = self._conn.execute("SELECT * FROM llm_calls ORDER BY rowid").fetchall()
        return [dict(r) for r in rows]

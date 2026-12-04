"""Cost/latency accounting per call, per specialist, per job, per run.

`eval/report.md` and the README quote these numbers.
See docs/shared_infrastructure.md §6.
"""
from __future__ import annotations


def _agg(rows: list[dict]) -> dict:
    return {
        "calls": len(rows),
        "tokens_in": sum(r["tokens_in"] for r in rows),
        "tokens_out": sum(r["tokens_out"] for r in rows),
        "latency_s": sum(r["latency_s"] for r in rows),
        "cost_usd": sum(r["cost_usd"] for r in rows),
    }


class CostTracker:
    """Reads llm_calls from the store and aggregates cost/tokens/latency.

    Per-call rows carry model, tokens_in, tokens_out, latency_s, cost_usd
    (from the llm_calls table); aggregations per agent, per job, per run
    (and the grand total) are computed on demand.
    """

    def __init__(self, store) -> None:
        self._store = store

    # ------------------------------------------------------------- record

    def record(self, agent: str, job_id: str, call_id: str, **fields) -> None:
        """Record one LLM call into llm_calls (delegates to the store).

        `fields` may include model, tokens, tokens_in, tokens_out, latency,
        cost, run_id, prompt_hash.
        """
        self._store.record_llm_call(agent=agent, job_id=job_id, call_id=call_id, **fields)

    # -------------------------------------------------------------- read

    def calls(self, job_id: str | None = None) -> list[dict]:
        """Per-call rows: model/tokens_in/tokens_out/latency_s/cost_usd."""
        out: list[dict] = []
        for row in self._store.get_llm_calls():
            if job_id is not None and row.get("job_id") != job_id:
                continue
            out.append(
                {
                    "call_id": row["call_id"],
                    "agent": row.get("agent"),
                    "job_id": row.get("job_id"),
                    "run_id": row.get("run_id"),
                    "model": row["model"],
                    "tokens": row["tokens"],
                    "tokens_in": row["tokens_in"],
                    "tokens_out": row["tokens_out"],
                    "latency_s": row["latency"],
                    "cost_usd": row["cost"],
                }
            )
        return out

    def total(self, job_id: str | None = None) -> dict:
        return _agg(self.calls(job_id))

    def per_agent(self, job_id: str | None = None) -> dict:
        groups: dict[str, list[dict]] = {}
        for r in self.calls(job_id):
            groups.setdefault(r.get("agent"), []).append(r)
        return {agent: _agg(rows) for agent, rows in groups.items()}

    def per_job(self) -> dict:
        groups: dict = {}
        for r in self.calls():
            groups.setdefault(r.get("job_id"), []).append(r)
        return {job: _agg(rows) for job, rows in groups.items()}

    def per_run(self, job_id: str | None = None) -> dict:
        groups: dict = {}
        for r in self.calls(job_id):
            groups.setdefault(r.get("run_id"), []).append(r)
        return {run: _agg(rows) for run, rows in groups.items()}

    def totals(self, job_id: str | None = None) -> dict:
        """Per-agent/per-job/per-run cost, tokens, and latency + grand total."""
        return {
            "per_call": self.calls(job_id),
            "per_agent": self.per_agent(job_id),
            "per_job": self.per_job(),
            "per_run": self.per_run(job_id),
            "total": self.total(job_id),
        }

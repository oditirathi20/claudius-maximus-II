"""Cost/latency accounting per call, per specialist, per job, per run.

`eval/report.md` and the README quote these numbers.
See docs/shared_infrastructure.md §6.

Calls are appended to a JSONL file (KAYA_COSTS_PATH) so totals survive
restarts and include calls from every server process.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .schemas import RunMeta

# USD per 1M tokens (input, output). Check against the provider's price page
# before quoting; override with KAYA_PRICE_IN / KAYA_PRICE_OUT.
PRICES: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}
DEFAULT_PATH = ".state/llm_calls.jsonl"


def price(model: str, tokens_in: int, tokens_out: int) -> float | None:
    """Cost in USD, or None if no price is known for the model."""
    env_in, env_out = os.getenv("KAYA_PRICE_IN"), os.getenv("KAYA_PRICE_OUT")
    if env_in and env_out:
        rates = (float(env_in), float(env_out))
    else:
        # Longest prefix, so dated snapshots ("gpt-4o-mini-2024-07-18") match.
        names = [m for m in PRICES if model == m or model.startswith(m + "-20")]
        if not names:
            return None
        rates = PRICES[max(names, key=len)]
    return (tokens_in * rates[0] + tokens_out * rates[1]) / 1_000_000


class CostTracker:
    def __init__(self, path: str | None = None) -> None:
        self.path = Path(path or os.getenv("KAYA_COSTS_PATH", DEFAULT_PATH))

    def record(
        self,
        agent: str,
        job_id: str,
        call_id: str | None = None,
        *,
        model: str = "",
        tokens_in: int = 0,
        tokens_out: int = 0,
        latency_s: float = 0.0,
        cached: bool = False,
        prompt_hash: str | None = None,
        run_id: str | None = None,
        cost_usd: float | None = None,
    ) -> dict:
        """Record one model call. A cache hit costs nothing."""
        cost = 0.0 if cached else price(model, tokens_in, tokens_out)
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "call_id": call_id or uuid.uuid4().hex,
            "agent": agent,
            "job_id": job_id,
            "model": model,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "latency_s": round(latency_s, 3),
            "cost_usd": cost if cost_usd is None else cost_usd,
            "cached": cached,
            "prompt_hash": prompt_hash,
            "run_id": run_id,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        return entry

    def entries(self, job_id: str | None = None, agent: str | None = None) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue  # torn line from a killed process
            if job_id is not None and e.get("job_id") != job_id:
                continue
            if agent is not None and e.get("agent") != agent:
                continue
            out.append(e)
        return out

    @staticmethod
    def _sum(entries: list[dict]) -> dict:
        return {
            "calls": len(entries),
            "cached_calls": sum(1 for e in entries if e.get("cached")),
            "unpriced_calls": sum(1 for e in entries if e.get("cost_usd") is None),
            "tokens_in": sum(e.get("tokens_in", 0) for e in entries),
            "tokens_out": sum(e.get("tokens_out", 0) for e in entries),
            "latency_s": round(sum(e.get("latency_s", 0.0) for e in entries), 3),
            "cost_usd": round(sum(e.get("cost_usd") or 0.0 for e in entries), 6),
        }

    def totals(self, job_id: str | None = None) -> dict:
        """Run totals plus a breakdown by agent, job, and run."""
        entries = self.entries(job_id)
        result = self._sum(entries)
        for key, name in (("agent", "by_agent"), ("job_id", "by_job"), ("run_id", "by_run")):
            groups: dict[str, list[dict]] = {}
            for e in entries:
                groups.setdefault(str(e[key]), []).append(e)
            result[name] = {k: self._sum(v) for k, v in groups.items()}
        result["total"] = self._sum(entries)
        return result

    def run_meta(self, entries: list[dict], latency_s: float | None = None) -> RunMeta:
        """RunMeta for a specialist envelope, from the calls it made."""
        total = self._sum(entries)
        models = sorted({e["model"] for e in entries})
        return RunMeta(
            model=", ".join(models) or "none",
            latency_s=total["latency_s"] if latency_s is None else round(latency_s, 3),
            cost_usd=total["cost_usd"],
            tokens_in=total["tokens_in"],
            tokens_out=total["tokens_out"],
        )

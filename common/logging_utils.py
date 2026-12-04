"""Action log: JSONL of every step, specialist call, approval, email, state save.

Includes `sim_time` for watchdog events. Readable timeline renderer for the
UI and demo. See docs/shared_infrastructure.md §9.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone


class ActionLog:
    """Append-only JSONL action log + human-readable timeline renderer.

    Each `log()` call appends exactly one JSON line:
        {"ts": <UTC ISO-8601>, "kind": ..., "job_id": ..., "detail": {...}}
    plus `"sim_time": ...` when given (watchdog events).
    """

    def __init__(self, path: str) -> None:
        self.path = str(path)

    # ------------------------------------------------------------ writing

    def log(
        self,
        kind: str,
        job_id: str,
        detail: dict,
        sim_time: str | None = None,
    ) -> None:
        entry: dict = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "kind": kind,
            "job_id": job_id,
            "detail": detail,
        }
        if sim_time is not None:
            entry["sim_time"] = sim_time
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # ------------------------------------------------------------- reading

    def entries(self, job_id: str | None = None) -> list[dict]:
        """All entries (optionally filtered by job_id), in chronological
        order (stable: write order breaks timestamp ties)."""
        out: list[tuple[int, dict]] = []
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue  # never let a torn line break the timeline
                if job_id is not None and entry.get("job_id") != job_id:
                    continue
                out.append((len(out), entry))
        out.sort(key=lambda pair: (pair[1].get("ts", ""), pair[0]))
        return [entry for _, entry in out]

    def timeline(self, job_id: str) -> str:
        """Readable, chronologically ordered timeline for CLI/UI."""
        entries = self.entries(job_id)
        unit = "entry" if len(entries) == 1 else "entries"
        lines = [f"Timeline for {job_id} ({len(entries)} {unit}):"]
        for e in entries:
            line = f"  [{e.get('ts', '?')}] {e.get('kind', '?')}"
            if e.get("sim_time") is not None:
                line += f" (sim {e['sim_time']})"
            line += " " + json.dumps(e.get("detail", {}), ensure_ascii=False)
            lines.append(line)
        return "\n".join(lines)

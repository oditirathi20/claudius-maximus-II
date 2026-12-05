"""Action log: JSONL of every step, specialist call, approval, email, state save.

Includes `sim_time` for watchdog events. Readable timeline renderer for the
UI and demo. See docs/shared_infrastructure.md §9.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class ActionLog:
    """Append-only JSONL log. Safe to reopen after a killed process."""

    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _ends_torn(self) -> bool:
        if not self.path.exists() or self.path.stat().st_size == 0:
            return False
        with self.path.open("rb") as fh:
            fh.seek(-1, 2)
            return fh.read(1) != b"\n"

    def log(self, kind: str, job_id: str, detail: dict, sim_time: str | None = None) -> None:
        """Append one entry. `detail["actor"]`, `["step"]` show in the timeline."""
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "job_id": job_id,
            "kind": kind,
            "detail": detail,
        }
        if sim_time is not None:
            entry["sim_time"] = sim_time
        line = json.dumps(entry, ensure_ascii=False, default=str) + "\n"
        if self._ends_torn():
            line = "\n" + line
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)

    def entries(self, job_id: str | None = None) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for raw in self.path.read_text(encoding="utf-8", errors="replace").split("\n"):
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            if job_id is None or entry.get("job_id") == job_id:
                out.append(entry)
        return out

    def timeline(self, job_id: str) -> str:
        """Readable timeline for CLI/UI."""
        entries = self.entries(job_id)
        if not entries:
            return f"Timeline for {job_id} (0 entries):"
        n = len(entries)
        header = f"Timeline for {job_id} (1 entry):" if n == 1 else f"Timeline for {job_id} ({n} entries):"
        # Sort chronologically by ts
        entries_sorted = sorted(entries, key=lambda e: e.get("ts", ""))
        lines = [header]
        for e in entries_sorted:
            detail = dict(e.get("detail") or {})
            actor = detail.pop("actor", None)
            parts = ["  [" + e["ts"][:19].replace("T", " ")]
            if e.get("sim_time"):
                parts.append(f"[sim {e['sim_time']}]")
            if actor:
                parts.append(f"{actor}:")
            parts.append(f"] {e['kind']}")
            if e.get("sim_time"):
                parts.append(f"[sim {e['sim_time']}]")
            if actor:
                parts.append(f"{actor}:")
            parts.append(f"] {e['kind']}")
            if detail:
                parts.append(", ".join(f"{k}={v}" for k, v in detail.items()))
            lines.append(" ".join(parts))
        return "\n".join(lines)

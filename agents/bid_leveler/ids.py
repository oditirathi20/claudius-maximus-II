"""Stable ids for checklists and extracted spec rows.

Baseline rows keep the ids in their YAML. Spec rows are numbered by the order
they were extracted (document, page, item). A checklist id is a deterministic
short hash of the job, equipment type and the full row set, so a re-run with
the same inputs is idempotent and any row change is visible.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence

from agents.bid_leveler.models import ChecklistRow


def spec_row_id(index: int) -> str:
    """1-based spec row number -> s-001, s-002, ..."""
    if index < 1:
        raise ValueError("spec row index is 1-based")
    return f"s-{index:03d}"


def assign_spec_ids(labels: Sequence[str]) -> list[str]:
    """Assign s-NNN ids in the given (deterministic extraction) order."""
    return [spec_row_id(i) for i in range(1, len(labels) + 1)]


def checklist_id(
    job_id: str,
    equipment_type: str,
    rows: Iterable[ChecklistRow],
) -> str:
    """Short deterministic id for a checklist's exact contents."""
    canonical = [
        {
            "row_id": row.row_id,
            "label": row.label,
            "source": row.source,
            "required": row.required,
        }
        for row in sorted(rows, key=lambda item: item.row_id)
    ]
    payload = {
        "job_id": job_id,
        "equipment_type": equipment_type,
        "rows": canonical,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return f"cl-{digest[:16]}"

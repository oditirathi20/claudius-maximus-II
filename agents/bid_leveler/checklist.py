"""build_checklist orchestration and persistence (T104).

Pipeline:
  1. Load the baseline YAML for the equipment type (strict loader, T99).
  2. Extract project-specific atomic requirements from every spec document
     (one verified LLM pass per page window; T102/T103).
  3. De-duplicate: repeated spec requirements are merged; a spec row that
     matches a baseline row (label/alias, same category) is not added as a
     new row -- the baseline row gains a verified spec citation instead.
  4. Assign stable ids: baseline rows keep their YAML ids, spec rows get
     s-NNN in deterministic extraction order.
  5. Persist the Checklist atomically under .state/bid_leveler/<job_id>/ and
     return it.

Trust rules (BID_LEVELER_TASKS.md §5): every spec quote was verified with
``common.verify`` before it entered the checklist; unverified quotes are
dropped and counted, never returned as facts. Empty/scanned pages are
reported in ``run_meta`` and never treated as "not required".
"""
from __future__ import annotations

from typing import Any

from agents.bid_leveler import ids, state
from agents.bid_leveler.checklist_baseline import load_rows
from agents.bid_leveler.models import Checklist, ChecklistRow, RowEvidence
from agents.bid_leveler.spec_extract import extract_spec_rows, merge_spec_rows


class BuildChecklistError(ValueError):
    """The build_checklist inputs are invalid (job id, spec documents)."""


def _norm_doc_ids(spec_doc_ids: str | list[str]) -> list[str]:
    raw = [spec_doc_ids] if isinstance(spec_doc_ids, str) else list(spec_doc_ids)
    doc_ids: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise BuildChecklistError(
                f"spec_doc_ids must be non-empty strings, got: {item!r}"
            )
        doc_ids.append(item.strip())
    if len(set(doc_ids)) != len(doc_ids):
        raise BuildChecklistError(f"duplicate spec doc_id(s): {doc_ids!r}")
    return doc_ids


def _spec_row_to_checklist_row(
    row: Any, row_id: str
) -> ChecklistRow:
    """One merged (verified) spec requirement -> a persisted ChecklistRow.

    Every source citation is verified verbatim evidence; the first source is
    the row's canonical quote.
    """
    evidence = [
        RowEvidence(
            doc_id=src.doc_id,
            page=src.page,
            quote=src.quote,
            verified=True,
            kind="verbatim",
        )
        for src in row.source_pages
    ]
    return ChecklistRow(
        row_id=row_id,
        label=row.label,
        source="spec",
        required=row.required,
        category=row.category,
        evidence=evidence,
    )


def build_checklist(
    job_id: str,
    spec_doc_ids: str | list[str],
    equipment_type: str,
    *,
    store: Any,
    window_pages: int = 2,
    tracker: Any = None,
) -> dict:
    """Build, persist and return the checklist for one job.

    Args:
        job_id: stable job identifier (required).
        spec_doc_ids: doc_id(s) of ingested spec document(s); ``[]`` gives a
            baseline-only checklist with no model calls.
        equipment_type: selects ``checklist_baseline/<type>.yaml``.
        store: a ``common.docstore.DocStore`` that already contains every
            spec document (doc_id -> ingested).
        window_pages: spec pages per extraction window (>= 1).
        tracker: optional cost tracker for the LLM wrapper.

    Returns:
        ``{"job_id", "checklist_id": "cl-<hash>", "checklist": [row dicts],
        "run_meta": {...}}`` where each row dict is a full ``ChecklistRow``
        dump. The persisted ``Checklist`` carries the same rows plus
        ``spec_doc_ids``.

    Raises:
        BuildChecklistError: invalid job_id / spec_doc_ids.
        ChecklistConfigError: unknown or invalid equipment type / baseline.
        KeyError: a spec doc_id is not present in ``store``.
    """
    if not job_id or not job_id.strip():
        raise BuildChecklistError("job_id is required")
    doc_ids = _norm_doc_ids(spec_doc_ids)
    job_id = job_id.strip()

    # 1. Baseline rows (strict loader; unknown type is a ChecklistConfigError).
    baseline = load_rows(equipment_type)

    # 2./3. Extract verified spec rows and de-duplicate against the baseline.
    if doc_ids:
        extraction = extract_spec_rows(
            store, doc_ids, job_id=job_id, window_pages=window_pages, tracker=tracker
        )
    else:
        extraction = None
    merged = merge_spec_rows(
        extraction.rows if extraction is not None else [],
        baseline,
    )
    dropped = (
        extraction.dropped_unverified if extraction is not None else 0
    )
    pages_seen = extraction.pages_seen if extraction is not None else 0
    empty_pages = list(extraction.empty_pages) if extraction is not None else []
    windows = extraction.windows if extraction is not None else 0

    # 4. Stable ids: baseline keeps YAML ids; spec rows get s-NNN in order.
    rows: list[ChecklistRow] = list(merged.baseline_rows)
    for row, row_id in zip(merged.spec_rows, ids.assign_spec_ids([r.label for r in merged.spec_rows])):
        rows.append(_spec_row_to_checklist_row(row, row_id))

    # 5. Persist (atomic, idempotent: same inputs -> same id -> same file).
    checklist = Checklist(
        checklist_id=ids.checklist_id(job_id, equipment_type, rows),
        job_id=job_id,
        equipment_type=equipment_type,
        rows=rows,
        spec_doc_ids=doc_ids,
    )
    state.save_checklist(checklist)

    return {
        "job_id": job_id,
        "checklist_id": checklist.checklist_id,
        "checklist": [row.model_dump(mode="json") for row in rows],
        "run_meta": {
            "rows": len(rows),
            "spec_rows": len(merged.spec_rows),
            "baseline_collisions": merged.baseline_collisions,
            "duplicates_merged": merged.duplicates_merged,
            "dropped_unverified": dropped,
            "pages_seen": pages_seen,
            "windows": windows,
            "empty_pages": empty_pages,
        },
    }

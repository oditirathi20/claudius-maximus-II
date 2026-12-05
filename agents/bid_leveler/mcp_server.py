"""Bid Leveler MCP server tools (real implementations).

Seven tools (docs/bid_leveler.md §3). The deterministic logic lives in this
package (pricing, ranking, redflags, clarifications, checklist_baseline,
assumptions); these tools are the MCP-facing layer.

Data sources:
- Baseline checklists: agents/bid_leveler/checklist_baseline/{switchgear,chiller}
- Assumptions: agents/bid_leveler/assumptions/assumptions.yaml
- Bids: data/bids/*.json  ({"bids": [...]}, matched by bid_id)
"""
from __future__ import annotations
import json
from pathlib import Path

from agents.bid_leveler import pricing
from agents.bid_leveler import redflags
from agents.bid_leveler import clarifications
from agents.bid_leveler import ranking as ranking_mod
from agents.bid_leveler.checklist_baseline import switchgear, chiller


def _bids_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "bids"


def _bid_files() -> list[Path]:
    d = _bids_dir()
    if not d.exists():
        return []
    return [
        p for p in sorted(d.glob("*.json"))
        if not p.name.endswith(("_key.json", "_bids_key.json"))
    ]


def _find_bids(bid_ids: list[str]) -> list[dict]:
    """Load bid dicts for the given ids from the shipped scenario data.

    Prefers the file containing every requested id; falls back to the file
    with the largest overlap. Deterministic (sorted file order).
    """
    if not bid_ids:
        return []
    wanted = set(bid_ids)
    fallback: tuple[Path, set[str]] | None = None
    fallback_overlap: set[str] = set()
    for path in _bid_files():
        try:
            with path.open(encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        bids = data.get("bids", [])
        ids = {b.get("bid_id") for b in bids}
        overlap = wanted & ids
        if overlap and (fallback is None or len(overlap) > len(fallback_overlap)):
            if wanted <= ids:
                return [b for b in bids if b.get("bid_id") in wanted]
            fallback, fallback_overlap = path, overlap
    if fallback is not None:
        path, overlap = fallback
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        return [b for b in data.get("bids", []) if b.get("bid_id") in overlap]
    return []


def _default_assumptions() -> list[dict]:
    path = Path(__file__).resolve().parent / "assumptions" / "assumptions.yaml"
    if path.exists():
        return pricing.load_assumptions(path)
    return []


def build_checklist(job_id: str, spec_doc_ids: list[str], equipment_type: str) -> dict:
    """Build the baseline checklist for an equipment type.

    Returns {"job_id", "checklist": [{id, label, required}, ...]}
    """
    base = {"switchgear": switchgear.data, "chiller": chiller.data}.get(
        equipment_type
    )
    checklist = list(base) if base else []
    return {"job_id": job_id, "checklist": checklist}


def map_bid(job_id: str, bid_doc_id: str, checklist_id: str) -> dict:
    """Map a bid onto the checklist rows.

    If the bid document is a shipped scenario bid (by bid_id), its
    pre-mapped rows are used (demo shortcut for the LLM mapping layer);
    otherwise the matrix is empty (nothing mapped).
    Returns {"job_id", "bid_id", "matrix": {row_id: {status, evidence, confidence}}}
    """
    bids = _find_bids([bid_doc_id])
    matrix: dict[str, dict] = {}
    if bids:
        rows = bids[0].get("rows", {})
        for row_id, info in rows.items():
            status = info.get("status", "unclear")
            matrix[row_id] = {
                "status": status,
                "evidence": info.get("evidence", ""),
                "confidence": 1.0 if status in ("included", "excluded") else 0.0,
            }
    return {"job_id": job_id, "bid_id": bid_doc_id, "matrix": matrix}


def level_bids(
    job_id: str,
    bid_ids: list[str],
    assumptions: list[dict] | None = None,
    bids: list[dict] | None = None,
) -> dict:
    """Level bids to a common scope and rank before/after.

    Returns {"job_id", "repriced", "ranking_before", "ranking_after"}.
    """
    if bids is None:
        bids = _find_bids(bid_ids)
    if assumptions is None:
        assumptions = _default_assumptions()
    repriced = pricing.level_bids(bids, assumptions)
    ranking_before = ranking_mod.rank_bids(bids, "quoted_price")
    ranking_after = ranking_mod.rank_bids(repriced, "leveled_total")
    return {
        "job_id": job_id,
        "repriced": repriced,
        "ranking_before": ranking_before,
        "ranking_after": ranking_after,
    }


def detect_red_flags(job_id: str, matrix: dict[str, dict], pricing_rows: list[dict]) -> dict:
    """Legacy placeholder tool, kept only until the five-tool server lands.

    Red-flag detection is now a pipeline stage folded into findings, not a
    tool: the deterministic rules live in :mod:`agents.bid_leveler.redflags`
    (``run_red_flags``), which works over ingested documents via
    ``common.docstore`` and returns ``common.schemas.Finding`` objects.
    The matrix/pricing inputs here carry no verifiable quotes, so no
    findings can be produced from them.
    Returns {"job_id", "red_flags": {}}
    """
    return {"job_id": job_id, "red_flags": {}}


def draft_clarifications(
    job_id: str,
    bid_id: str,
    matrix: dict[str, dict] | None = None,
    bids: list[dict] | None = None,
) -> dict:
    """Draft vendor clarification questions for one bid.

    Returns {"job_id", "bid_id", "questions": [...]}.
    """
    if bids is None:
        bids = _find_bids([bid_id])
    if not bids:
        return {"job_id": job_id, "bid_id": bid_id, "questions": []}
    if matrix is None:
        matrix = {
            b["bid_id"]: b.get("rows", {})
            for b in bids
            if b.get("bid_id") == bid_id
        }
    result = clarifications.draft_clarifications(bids, matrix)
    return {
        "job_id": job_id,
        "bid_id": bid_id,
        "questions": result.get(bid_id, []),
    }


def explain_ranking(
    job_id: str,
    repriced: list[dict] | None = None,
    ranking_before: list[str] | None = None,
    ranking_after: list[str] | None = None,
) -> dict:
    """Explain the leveled ranking in plain language.

    Accepts the output of level_bids() (repriced + rankings). Without data
    the explanation is empty.
    Returns {"job_id", "explanation"}.
    """
    if repriced is None or ranking_before is None or ranking_after is None:
        return {"job_id": job_id, "explanation": ""}
    adapted = [
        {"bid_id": r["bid"], "leveled_total": r["leveled_total"]}
        for r in repriced
    ]
    rec = ranking_mod.recommend(adapted, ranking_before, ranking_after)
    parts = list(rec.get("reasons", []))
    if rec.get("bid"):
        parts.append(f"Recommended: {rec['bid']} (lowest leveled total).")
    elif rec.get("needs_human"):
        parts.append("Human decision required.")
    return {"job_id": job_id, "explanation": " ".join(parts)}


def run_watchdog(job_id: str, events: list[dict]) -> dict:
    """Hand off events to the Watchdog specialist (separate MCP server).

    Returns {"job_id", "events", "status"}.
    """
    return {"job_id": job_id, "events": events, "status": "pending"}


def main() -> None:
    print("Bid Leveler MCP server")
    print("Tools: build_checklist, map_bid, level_bids, detect_red_flags,")
    print("       draft_clarifications, explain_ranking, run_watchdog")
    print("Start with: python -m agents.bid_leveler.mcp_server")


if __name__ == "__main__":
    main()

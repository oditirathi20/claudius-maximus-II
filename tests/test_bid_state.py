"""Persistence tests for the per-job Bid Leveler state."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents.bid_leveler import state
from agents.bid_leveler.ids import assign_spec_ids, checklist_id, spec_row_id
from agents.bid_leveler.models import (
    BidLevelerResult,
    BidMap,
    BidRowResult,
    Checklist,
    ChecklistRow,
    Recommendation,
    RepricedBid,
)


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("KAYA_BID_STATE_DIR", str(tmp_path / "state"))
    return tmp_path


def _checklist(job_id: str = "job-001", checklist_id: str = "cl-001") -> Checklist:
    return Checklist(
        checklist_id=checklist_id,
        job_id=job_id,
        equipment_type="switchgear",
        rows=[ChecklistRow(row_id="r-001", label="Freight")],
    )


def _bidmap(job_id: str = "job-001", bid_id: str = "bidA") -> BidMap:
    return BidMap(
        job_id=job_id,
        bid_id=bid_id,
        doc_id=f"{bid_id}.pdf",
        checklist_id="cl-001",
        rows={"r-001": BidRowResult(status="included", confidence=0.9)},
    )


def _result() -> BidLevelerResult:
    return BidLevelerResult(
        checklist=_checklist().rows,
        matrix={
            "bidA": {
                "r-001": BidRowResult(status="included", confidence=0.9),
            }
        },
        repriced=[RepricedBid(bid="bidA", quoted=100.0, leveled_total=100.0)],
        ranking_before=["bidA"],
        ranking_after=["bidA"],
        recommendation=Recommendation(bid="bidA", reasons=["only bid"]),
    )


def test_checklist_round_trip():
    checklist = _checklist()
    path = state.save_checklist(checklist)
    assert path.exists()
    assert state.load_checklist("job-001", "cl-001") == checklist


def test_map_round_trip_and_listing():
    bidmap = _bidmap()
    state.save_map(bidmap)
    state.save_map(_bidmap(bid_id="bidB"))
    assert state.load_map("job-001", "bidA") == bidmap
    assert [item.bid_id for item in state.list_maps("job-001")] == ["bidA", "bidB"]


def test_commercial_and_repriced_round_trip():
    state.save_commercial("job-001", "bidA", {"price": 100.0, "currency": "USD"})
    assert state.load_commercial("job-001", "bidA")["price"] == 100.0
    repriced = [RepricedBid(bid="bidA", quoted=100.0, leveled_total=104.0)]
    state.save_repriced("job-001", repriced)
    assert state.load_repriced("job-001") == repriced


def test_result_round_trip_and_atomic_overwrite():
    result = _result()
    state.save_result("job-001", result)
    assert state.load_result("job-001") == result
    changed = result.model_copy(update={"ranking_before": ["bidA"], "ranking_after": ["bidA"]})
    state.save_result("job-001", changed)
    assert state.load_result("job-001") == changed
    leftovers = list(state.job_dir("job-001").glob("*.tmp"))
    assert leftovers == []


def test_restart_reads_identical_maps():
    first = _bidmap()
    state.save_map(first)
    restarted = state.load_map("job-001", "bidA")
    assert restarted.model_dump() == first.model_dump()


def test_checklist_id_mismatch_is_rejected():
    path = state.save_checklist(_checklist())
    copied = path.with_name("checklist-cl-002.json")
    copied.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(state.StateError, match="checklist_id"):
        state.load_checklist("job-001", "cl-002")


def test_map_job_mismatch_is_rejected():
    path = state.save_map(_bidmap())
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["job_id"] = "job-999"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(state.StateError, match="job_id"):
        state.load_map("job-001", "bidA")


def test_spec_row_ids_are_deterministic_1_based():
    assert spec_row_id(1) == "s-001"
    assert spec_row_id(12) == "s-012"
    assert assign_spec_ids(["rating", "cert", "spares"]) == ["s-001", "s-002", "s-003"]
    with pytest.raises(ValueError):
        spec_row_id(0)


def test_checklist_id_is_stable_and_content_sensitive():
    rows = [
        ChecklistRow(row_id="r-002", label="Training"),
        ChecklistRow(row_id="r-001", label="Freight", source="baseline"),
        ChecklistRow(row_id="s-001", label="480 V rating", source="spec"),
    ]
    first = checklist_id("job-001", "switchgear", rows)
    reordered = checklist_id("job-001", "switchgear", list(reversed(rows)))
    assert first == reordered
    assert first.startswith("cl-") and len(first) == 19

    changed = checklist_id(
        "job-001",
        "switchgear",
        [
            ChecklistRow(row_id="r-001", label="Freight and delivery"),
            rows[1],
            rows[2],
        ],
    )
    assert changed != first
    assert checklist_id("job-001", "chiller", rows) != first
    assert checklist_id("job-002", "switchgear", rows) != first


def test_unsafe_ids_are_rejected():
    with pytest.raises(state.StateError, match="unsafe job_id"):
        state.job_dir("../escape")
    with pytest.raises(state.StateError, match="unsafe bid_id"):
        state.load_map("job-001", "../bidA")

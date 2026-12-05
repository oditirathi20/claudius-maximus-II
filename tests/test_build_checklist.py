"""build_checklist orchestration and persistence tests (T104).

Covers: baseline-only run (no model call), verified spec rows with stable
ids, dedupe against baseline, repeated-requirement merge, unverified-quote
drop, persistence round-trip/idempotency, invalid inputs.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from common import llm
from common.docstore import DocStore

from agents.bid_leveler import state
from agents.bid_leveler.checklist import BuildChecklistError, build_checklist
from agents.bid_leveler.checklist_baseline import ChecklistConfigError, load_rows


@pytest.fixture(autouse=True)
def fake_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    monkeypatch.setenv("KAYA_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("KAYA_COSTS_PATH", str(tmp_path / "costs.jsonl"))
    monkeypatch.setenv("KAYA_BID_STATE_DIR", str(tmp_path / "state"))
    llm.set_fake(None)
    yield
    llm.set_fake(None)


@pytest.fixture
def store(tmp_path: Path):
    doc = DocStore(str(tmp_path))
    yield doc
    doc.close()


def _ingest(tmp_path: Path, store: DocStore, pages: list[str]) -> str:
    path = tmp_path / "spec.txt"
    path.write_text("\f".join(pages), encoding="utf-8")
    return store.ingest(str(path))


def _requirement(label: str, quote: str, page: int, category: str = "other",
                  required: bool = True) -> dict:
    return {
        "label": label,
        "category": category,
        "quote": quote,
        "page": page,
        "required": required,
    }


def _baseline_rows() -> list[dict]:
    return [row.model_dump(mode="json") for row in load_rows("switchgear")]


def test_baseline_only_without_spec_docs(tmp_path: Path, store: DocStore):
    def no_model(prompt, schema):
        raise AssertionError("no model call expected for baseline-only checklist")

    llm.set_fake(no_model)
    result = build_checklist("job-001", [], "switchgear", store=store)

    baseline = _baseline_rows()
    assert result["job_id"] == "job-001"
    assert result["checklist_id"].startswith("cl-")
    assert result["checklist"] == baseline
    assert all(row["source"] == "baseline" for row in result["checklist"])
    assert result["run_meta"]["spec_rows"] == 0
    assert result["run_meta"]["rows"] == len(baseline)

    loaded = state.load_checklist("job-001", result["checklist_id"])
    assert [r.model_dump(mode="json") for r in loaded.rows] == baseline
    assert loaded.spec_doc_ids == []


def test_spec_rows_verified_and_ided(tmp_path: Path, store: DocStore):
    doc_id = _ingest(
        tmp_path, store, ["The equipment shall be rated 480 V, 3-phase, 60 Hz.\n"]
    )
    llm.set_fake(
        lambda prompt, schema: {
            "requirements": [
                _requirement(
                    "480 V, 3-phase, 60 Hz rating",
                    "rated 480 V, 3-phase, 60 Hz",
                    1,
                    category="ratings",
                )
            ]
        }
    )
    result = build_checklist("job-001", [doc_id], "switchgear", store=store)

    baseline = _baseline_rows()
    assert len(result["checklist"]) == len(baseline) + 1
    spec_rows = [row for row in result["checklist"] if row["source"] == "spec"]
    assert len(spec_rows) == 1
    row = spec_rows[0]
    assert row["row_id"] == "s-001"
    assert row["label"] == "480 V, 3-phase, 60 Hz rating"
    assert row["required"] is True
    assert row["category"] == "ratings"
    assert row["evidence"] == [
        {
            "doc_id": doc_id,
            "page": 1,
            "quote": "rated 480 V, 3-phase, 60 Hz",
            "verified": True,
            "kind": "verbatim",
            "pages_searched": None,
            "rationale": None,
        }
    ]
    assert result["run_meta"]["dropped_unverified"] == 0
    assert result["run_meta"]["spec_rows"] == 1


def test_spec_row_matching_baseline_is_not_duplicated(tmp_path: Path, store: DocStore):
    doc_id = _ingest(
        tmp_path,
        store,
        ["Startup and commissioning services are included in the scope of supply.\n"],
    )
    llm.set_fake(
        lambda prompt, schema: {
            "requirements": [
                _requirement(
                    "Startup and commissioning",
                    "Startup and commissioning services are included",
                    1,
                    category="commissioning",
                )
            ]
        }
    )
    result = build_checklist("job-001", [doc_id], "switchgear", store=store)

    baseline = _baseline_rows()
    # No new row: the requirement folded into baseline r-003.
    assert len(result["checklist"]) == len(baseline)
    assert result["run_meta"]["baseline_collisions"] == 1
    assert result["run_meta"]["spec_rows"] == 0
    r003 = next(row for row in result["checklist"] if row["row_id"] == "r-003")
    assert len(r003["evidence"]) == 1
    assert r003["evidence"][0]["quote"] == (
        "Startup and commissioning services are included"
    )
    assert r003["evidence"][0]["verified"] is True
    assert r003["evidence"][0]["kind"] == "verbatim"
    assert r003["source"] == "baseline"


def test_repeated_spec_requirement_merged_with_all_sources(tmp_path: Path, store: DocStore):
    doc_id = _ingest(
        tmp_path,
        store,
        [
            "The equipment shall be rated 415 V, 3-phase, 50 Hz.\n",
            "As noted, the equipment shall be rated 415 V, 3-phase, 50 Hz.\n",
        ],
    )
    llm.set_fake(
        lambda prompt, schema: {
            "requirements": [
                _requirement(
                    "415 V, 3-phase, 50 Hz rating",
                    "rated 415 V, 3-phase, 50 Hz",
                    1,
                    category="ratings",
                ),
                _requirement(
                    "415 V, 3-phase, 50 Hz rating",
                    "equipment shall be rated 415 V, 3-phase, 50 Hz",
                    2,
                    category="ratings",
                ),
            ]
        }
    )
    result = build_checklist("job-001", [doc_id], "switchgear", store=store)

    spec_rows = [row for row in result["checklist"] if row["source"] == "spec"]
    assert len(spec_rows) == 1
    assert spec_rows[0]["row_id"] == "s-001"
    pages = [ev["page"] for ev in spec_rows[0]["evidence"]]
    assert pages == [1, 2]
    assert all(ev["verified"] for ev in spec_rows[0]["evidence"])
    assert result["run_meta"]["duplicates_merged"] == 1


def test_unverified_quote_is_dropped_never_fact(tmp_path: Path, store: DocStore):
    doc_id = _ingest(tmp_path, store, ["The equipment shall be 480 V.\n"])
    llm.set_fake(
        lambda prompt, schema: {
            "requirements": [
                _requirement(
                    "Fabricated requirement",
                    "this quote is not on the page",
                    1,
                )
            ]
        }
    )
    result = build_checklist("job-001", [doc_id], "switchgear", store=store)

    baseline = _baseline_rows()
    assert result["checklist"] == baseline
    assert result["run_meta"]["spec_rows"] == 0
    assert result["run_meta"]["dropped_unverified"] >= 1


def test_persistence_round_trip_and_idempotent(tmp_path: Path, store: DocStore):
    doc_id = _ingest(
        tmp_path, store, ["The equipment shall be rated 480 V, 3-phase, 60 Hz.\n"]
    )

    def handler(prompt, schema):
        return {
            "requirements": [
                _requirement(
                    "480 V, 3-phase, 60 Hz rating",
                    "rated 480 V, 3-phase, 60 Hz",
                    1,
                    category="ratings",
                )
            ]
        }

    llm.set_fake(handler)
    first = build_checklist("job-001", [doc_id], "switchgear", store=store)
    second = build_checklist("job-001", [doc_id], "switchgear", store=store)

    assert first["checklist_id"] == second["checklist_id"]
    assert first["checklist"] == second["checklist"]

    loaded = state.load_checklist("job-001", first["checklist_id"])
    assert loaded.job_id == "job-001"
    assert [r.model_dump(mode="json") for r in loaded.rows] == first["checklist"]
    assert loaded.spec_doc_ids == [doc_id]

    # A changed checklist (different spec content) gets a different id.
    (tmp_path / "spec.txt").write_text(
        "The equipment shall be rated 415 V, 3-phase, 50 Hz.\n", encoding="utf-8"
    )
    store.ingest(str(tmp_path / "spec.txt"), doc_id=doc_id + "b")
    llm.set_fake(
        lambda prompt, schema: {
            "requirements": [
                _requirement(
                    "415 V, 3-phase, 50 Hz rating",
                    "rated 415 V, 3-phase, 50 Hz",
                    1,
                    category="ratings",
                )
            ]
        }
    )
    third = build_checklist("job-001", [doc_id + "b"], "switchgear", store=store)
    assert third["checklist_id"] != first["checklist_id"]

    # Wrong job is an error, not a silent wrong load.
    with pytest.raises(state.StateError):
        state.load_checklist("job-999", first["checklist_id"])


def test_invalid_inputs(tmp_path: Path, store: DocStore):
    with pytest.raises(BuildChecklistError):
        build_checklist("", ["x.pdf"], "switchgear", store=store)
    with pytest.raises(BuildChecklistError):
        build_checklist("  ", ["x.pdf"], "switchgear", store=store)
    with pytest.raises(BuildChecklistError):
        build_checklist("job-001", ["a.pdf", "a.pdf"], "switchgear", store=store)
    with pytest.raises(BuildChecklistError):
        build_checklist("job-001", [" "], "switchgear", store=store)
    with pytest.raises(BuildChecklistError):
        build_checklist("job-001", [123], "switchgear", store=store)


def test_unknown_spec_doc_and_equipment_type_raise(tmp_path: Path, store: DocStore):
    with pytest.raises(KeyError):
        build_checklist("job-001", ["missing.pdf"], "switchgear", store=store)
    with pytest.raises(ChecklistConfigError):
        build_checklist("job-001", [], "unknown_type", store=store)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

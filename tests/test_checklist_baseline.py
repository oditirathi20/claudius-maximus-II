"""Baseline checklist tests: YAML parsing + schema validation.

Tests that the baseline YAML files parse correctly and have the required structure.
"""
from __future__ import annotations

import re

import pytest
import yaml

from agents.bid_leveler.checklist_baseline import chiller, switchgear
from agents.bid_leveler.checklist_baseline import loader
from agents.bid_leveler.checklist_baseline.loader import (
    ChecklistConfigError,
    available_equipment_types,
    load_baseline,
    load_checklist,
    load_rows,
)
from agents.bid_leveler.models import ChecklistRow


def test_switchgear_parsing():
    """switchgear.yaml parses and has correct structure."""
    data = switchgear.data
    assert isinstance(data, list)
    assert len(data) == 17
    for row in data:
        assert "id" in row
        assert "label" in row
        assert "required" in row
        assert isinstance(row["id"], str)
        assert isinstance(row["label"], str)
        assert isinstance(row["required"], bool)


def test_chiller_parsing():
    """chiller.yaml parses and has correct structure."""
    data = chiller.data
    assert isinstance(data, list)
    assert len(data) == 23
    for row in data:
        assert "id" in row
        assert "label" in row
        assert "required" in row
        assert isinstance(row["id"], str)
        assert isinstance(row["label"], str)
        assert isinstance(row["required"], bool)


def test_switchgear_required_rows():
    """All switchgear rows are marked as required."""
    for row in switchgear.data:
        assert row["required"], f"switchgear row {row['id']} should be required"


def test_chiller_required_rows():
    """All chiller rows are marked as required."""
    for row in chiller.data:
        assert row["required"], f"chiller row {row['id']} should be required"


def test_switchgear_has_freight():
    """switchgear includes freight and delivery terms."""
    found = False
    for row in switchgear.data:
        if "freight" in row["label"].lower():
            found = True
            assert row["required"], "Freight should be a required row"
            break
    assert found, "Freight row not found in switchgear checklist"


def test_chiller_has_refrigerant():
    """chiller includes refrigerant type and charge."""
    found = False
    for row in chiller.data:
        if "refrigerant" in row["label"].lower():
            found = True
            assert row["required"], "Refrigerant should be a required row"
            break
    assert found, "Refrigerant row not found in chiller checklist"


def test_assumptions_switchgear():
    """assumptions.yaml parses and has correct structure."""
    from agents.bid_leveler.assumptions import data as switchgear_assumptions
    assert isinstance(switchgear_assumptions, list)
    assert len(switchgear_assumptions) > 0
    for assumption in switchgear_assumptions:
        assert "row_id" in assumption
        assert "row_label" in assumption
        assert "amount" in assumption
        assert "amount_type" in assumption
        assert "source" in assumption
        assert assumption["source"] == "assumption"


def test_assumptions_chiller():
    """chiller assumptions.yaml parses and has correct structure."""
    from agents.bid_leveler.assumptions.chiller import data as chiller_assumptions
    assert isinstance(chiller_assumptions, list)
    assert len(chiller_assumptions) > 0
    for assumption in chiller_assumptions:
        assert "row_id" in assumption
        assert "row_label" in assumption
        assert "amount" in assumption
        assert "amount_type" in assumption
        assert "source" in assumption
        assert assumption["source"] == "assumption"


# ------------------------------------------------- switchgear baseline (T100)

SECTION_5_SWITCHGEAR_TOPICS = {
    "freight/delivery": {"freight", "delivery"},
    "installation": {"installation"},
    "startup/commissioning": {"commissioning", "startup"},
    "factory acceptance testing": {"fat", "factory acceptance"},
    "site acceptance testing": {"sat", "site acceptance"},
    "spare parts": {"spare parts", "spares"},
    "training": {"training"},
    "o&m/documentation": {"manuals", "documentation"},
    "warranty": {"warranty"},
    "taxes/duties": {"taxes", "duties"},
    "price validity": {"validity"},
    "payment terms": {"payment"},
    "escalation/surcharge": {"escalation", "surcharge"},
    "partial shipment": {"partial shipment"},
    "lead time": {"lead time"},
    "accessories": {"accessories"},
    "certifications": {"certification", "certificates"},
}


def _searchable(row: ChecklistRow) -> str:
    return " ".join(
        [row.label.lower(), row.requirement_type or "", *(alias.lower() for alias in row.aliases)]
    )


def test_switchgear_covers_every_section_5_topic():
    rows = load_rows("switchgear")
    corpus = "\n".join(_searchable(row) for row in rows)
    for topic, needles in SECTION_5_SWITCHGEAR_TOPICS.items():
        assert any(needle in corpus for needle in needles), f"missing baseline topic: {topic}"


def test_switchgear_rows_have_retrieval_metadata_and_stable_ids():
    rows = load_rows("switchgear")
    assert [row.row_id for row in rows] == [f"r-{index:03d}" for index in range(1, 18)]
    assert len({row.row_id for row in rows}) == len(rows)
    for row in rows:
        assert row.requirement_type
        assert row.aliases, f"{row.row_id} needs retrieval aliases"
        assert all(alias.strip() for alias in row.aliases)


def test_switchgear_baseline_is_generic():
    rows = load_rows("switchgear")
    text = "\n".join(_searchable(row) for row in rows)
    for forbidden in ("project alpha", "project beta", "bidder", "vendor"):
        assert forbidden not in text
    assert not re.search(r"\b\d+\s*(?:kv|v|amps?|kw|mva)\b", text)


# ------------------------------------------------------------ chiller baseline (T101)

CHILLER_COMMERCIAL_TOPICS = {
    "freight": {"freight"},
    "installation": {"installation"},
    "commissioning": {"commissioning"},
    "FAT": {"fat"},
    "SAT": {"sat"},
    "spares": {"spare parts", "spares"},
    "training": {"training"},
    "O&M": {"manuals", "documentation"},
    "warranty": {"warranty"},
    "taxes": {"taxes"},
    "validity": {"validity"},
    "payment": {"payment"},
    "escalation": {"escalation", "surcharge"},
    "partial shipment": {"partial shipment"},
    "lead time": {"lead time"},
}

CHILLER_TECHNICAL_TOPICS = {
    "refrigerant": {"refrigerant"},
    "efficiency": {"ieer", "iseer", "efficiency"},
    "capacity": {"cooling capacity", "tons"},
    "compressor": {"compressor"},
    "condenser/evaporator": {"condenser", "evaporator"},
    "controls": {"controls", "control system"},
}


def test_chiller_covers_commercial_and_technical_topics():
    rows = load_rows("chiller")
    corpus = "\n".join(_searchable(row) for row in rows)
    for topic, needles in {**CHILLER_COMMERCIAL_TOPICS, **CHILLER_TECHNICAL_TOPICS}.items():
        assert any(needle in corpus for needle in needles), f"missing chiller topic: {topic}"


def test_chiller_ids_are_sequential_and_do_not_overlap_switchgear():
    chiller_ids = [row.row_id for row in load_rows("chiller")]
    switchgear_ids = {row.row_id for row in load_rows("switchgear")}
    assert chiller_ids == [f"c-{index:03d}" for index in range(1, len(chiller_ids) + 1)]
    assert not set(chiller_ids) & switchgear_ids
    assert len(set(chiller_ids)) == len(chiller_ids)


def test_chiller_baseline_is_generic():
    rows = load_rows("chiller")
    text = "\n".join(_searchable(row) for row in rows)
    for forbidden in ("project alpha", "project beta", "bidder", "vendor"):
        assert forbidden not in text
    assert not re.search(r"\b\d+\s*(?:tons?|tr|kw|btu)\b", text)


# --------------------------------------------------------- loader validation


def test_available_equipment_types_are_sorted_and_complete():
    assert available_equipment_types() == ["chiller", "switchgear"]


@pytest.mark.parametrize("equipment_type", ["switchgear", "chiller"])
def test_loader_returns_validated_domain_rows(equipment_type):
    rows = load_rows(equipment_type)
    assert rows
    assert all(isinstance(row, ChecklistRow) for row in rows)
    assert all(row.source == "baseline" for row in rows)
    assert all(row.required is True for row in rows)
    assert len({row.row_id for row in rows}) == len(rows)


def test_load_baseline_matches_legacy_yaml_shape():
    legacy = {row["id"]: row for row in switchgear.data}
    loaded = load_baseline("switchgear")
    assert {row["row_id"] for row in loaded} == set(legacy)
    for row in loaded:
        assert row["label"] == legacy[row["row_id"]]["label"]
        assert row["required"] == legacy[row["row_id"]]["required"]


def test_load_checklist_is_stable_and_has_expected_id():
    first = load_checklist("job-001", "switchgear")
    second = load_checklist("job-001", "switchgear")
    assert first.checklist_id == second.checklist_id
    assert first.checklist_id.startswith("cl-") and len(first.checklist_id) == 19
    assert first.job_id == "job-001"
    assert first.equipment_type == "switchgear"
    assert [row.row_id for row in first.rows] == [row["id"] for row in switchgear.data]
    assert load_checklist("job-002", "switchgear").checklist_id != first.checklist_id


def test_unknown_equipment_type_is_rejected():
    with pytest.raises(ChecklistConfigError, match="no baseline checklist"):
        load_rows("boiler")


@pytest.mark.parametrize("bad", ["../switchgear", "switchgear/../chiller", ""])
def test_unsafe_equipment_type_is_rejected(bad):
    with pytest.raises(ChecklistConfigError, match="equipment_type"):
        load_rows(bad)


def test_load_checklist_requires_job_id():
    with pytest.raises(ChecklistConfigError, match="job_id"):
        load_checklist("   ", "switchgear")


def _write_baseline(tmp_path, text: str):
    path = tmp_path / "testtype.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def patched_baseline_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(loader, "BASE_DIR", tmp_path)
    return tmp_path


def test_loader_rejects_duplicate_ids(patched_baseline_dir):
    _write_baseline(
        patched_baseline_dir,
        "- id: r-001\n  label: Freight\n  required: true\n"
        "- id: r-001\n  label: Training\n  required: true\n",
    )
    with pytest.raises(ChecklistConfigError, match="duplicate row id"):
        load_rows("testtype")


def test_loader_rejects_unknown_key(patched_baseline_dir):
    _write_baseline(
        patched_baseline_dir,
        "- id: r-001\n  label: Freight\n  required: true\n  requried: true\n",
    )
    with pytest.raises(ChecklistConfigError, match="unknown key"):
        load_rows("testtype")


def test_loader_rejects_missing_key(patched_baseline_dir):
    _write_baseline(patched_baseline_dir, "- id: r-001\n  label: Freight\n")
    with pytest.raises(ChecklistConfigError, match="missing key"):
        load_rows("testtype")


def test_loader_rejects_non_bool_required(patched_baseline_dir):
    _write_baseline(
        patched_baseline_dir,
        "- id: r-001\n  label: Freight\n  required: 'yes'\n",
    )
    with pytest.raises(ChecklistConfigError, match="must be a boolean"):
        load_rows("testtype")


def test_loader_rejects_blank_label(patched_baseline_dir):
    _write_baseline(
        patched_baseline_dir,
        "- id: r-001\n  label: '   '\n  required: true\n",
    )
    with pytest.raises(ChecklistConfigError, match="label"):
        load_rows("testtype")


def test_loader_rejects_spec_source(patched_baseline_dir):
    _write_baseline(
        patched_baseline_dir,
        "- id: r-001\n  label: Freight\n  required: true\n  source: spec\n",
    )
    with pytest.raises(ChecklistConfigError, match="source"):
        load_rows("testtype")


def test_loader_rejects_bad_aliases(patched_baseline_dir):
    _write_baseline(
        patched_baseline_dir,
        "- id: r-001\n  label: Freight\n  required: true\n  aliases: freight\n",
    )
    with pytest.raises(ChecklistConfigError, match="aliases"):
        load_rows("testtype")


def test_loader_rejects_non_list_and_empty_file(patched_baseline_dir):
    _write_baseline(patched_baseline_dir, "id: r-001\n")
    with pytest.raises(ChecklistConfigError, match="YAML list"):
        load_rows("testtype")
    _write_baseline(patched_baseline_dir, "")
    with pytest.raises(ChecklistConfigError, match="empty"):
        load_rows("testtype")
    _write_baseline(patched_baseline_dir, "[]\n")
    with pytest.raises(ChecklistConfigError, match="no rows"):
        load_rows("testtype")


def test_loader_accepts_optional_metadata(patched_baseline_dir):
    _write_baseline(
        patched_baseline_dir,
        "- id: s-001\n"
        "  label: 480 V rating\n"
        "  required: true\n"
        "  aliases: [480V, 480 volt]\n"
        "  category: ratings\n"
        "  requirement_type: rating\n",
    )
    rows = load_rows("testtype")
    assert rows[0].aliases == ["480V", "480 volt"]
    assert rows[0].category == "ratings"
    assert rows[0].requirement_type == "rating"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

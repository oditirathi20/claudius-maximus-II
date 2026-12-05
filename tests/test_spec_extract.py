"""Spec extraction tests (T102): good page, bad quote, empty page."""
from __future__ import annotations

from pathlib import Path

import pytest

from common import llm
from common.docstore import DocStore
from agents.bid_leveler.spec_extract import (
    SpecExtractResult,
    SpecRow,
    canonical_category,
    extract_relevant_quote,
    extract_spec_rows,
    merge_spec_rows,
)
from agents.bid_leveler.checklist_baseline import load_rows


@pytest.fixture(autouse=True)
def fake_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    monkeypatch.setenv("KAYA_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("KAYA_COSTS_PATH", str(tmp_path / "costs.jsonl"))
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


def _answer(*items: dict) -> dict:
    return {"requirements": list(items)}


def test_good_page_returns_verified_atomic_row(tmp_path: Path, store: DocStore):
    doc_id = _ingest(
        tmp_path,
        store,
        ["The switchgear shall be rated 480 V, 3-phase, 60 Hz.\n"],
    )
    calls: list[str] = []

    def handler(prompt: str, schema) -> dict:
        calls.append(prompt)
        return _answer(
            {
                "label": "480 V, 3-phase, 60 Hz rating",
                "category": "ratings",
                "quote": "rated 480 V, 3-phase, 60 Hz",
                "page": 1,
                "required": True,
            }
        )

    llm.set_fake(handler)
    result = extract_spec_rows(store, doc_id, job_id="job-001", window_pages=1)

    assert len(result.rows) == 1
    row = result.rows[0]
    assert isinstance(row, SpecRow)
    assert row.verified is True
    assert row.doc_id == doc_id and row.page == 1
    assert row.category == "ratings"
    assert row.required is True
    assert result.dropped_unverified == 0
    assert result.pages_seen == 1
    assert result.windows == 1
    assert len(calls) == 1


def test_prompt_contains_only_page_text_and_schema(tmp_path: Path, store: DocStore):
    doc_id = _ingest(tmp_path, store, ["The chiller shall use R-513A refrigerant.\n"])
    prompts: list[str] = []

    def handler(prompt: str, schema) -> dict:
        prompts.append(prompt)
        return _answer()

    llm.set_fake(handler)
    extract_spec_rows(store, doc_id, window_pages=1)
    prompt = prompts[0]
    assert "[page 1]" in prompt
    assert "The chiller shall use R-513A refrigerant." in prompt
    assert "ratings" in prompt and "certifications" in prompt
    for forbidden in ("bidA", "answer key", "answer_key", "project alpha", "expected ranking"):
        assert forbidden not in prompt.lower()


def test_bad_quote_is_retried_once_then_dropped(tmp_path: Path, store: DocStore):
    doc_id = _ingest(tmp_path, store, ["Freight is included in the quoted price.\n"])
    calls: list[str] = []

    def handler(prompt: str, schema) -> dict:
        calls.append(prompt)
        return _answer(
            {
                "label": "Freight included",
                "category": "delivery",
                "quote": "Freight is expressly excluded from the price.",
                "page": 1,
                "required": True,
            }
        )

    llm.set_fake(handler)
    result = extract_spec_rows(store, doc_id, window_pages=1)

    assert result.rows == []
    assert result.dropped_unverified == 1
    assert len(calls) == 2  # once + exactly one retry


def test_bad_quote_fixed_on_retry_is_kept(tmp_path: Path, store: DocStore):
    doc_id = _ingest(tmp_path, store, ["Freight is included in the quoted price.\n"])
    calls: list[str] = []

    def handler(prompt: str, schema) -> dict:
        calls.append(prompt)
        if len(calls) == 1:
            quote = "Freight is excluded from the price."
        else:
            quote = "Freight is included in the quoted price."
        return _answer(
            {
                "label": "Freight included",
                "category": "delivery",
                "quote": quote,
                "page": 1,
                "required": True,
            }
        )

    llm.set_fake(handler)
    result = extract_spec_rows(store, doc_id, window_pages=1)

    assert len(result.rows) == 1
    assert result.rows[0].quote == "Freight is included in the quoted price."
    assert result.dropped_unverified == 0
    assert len(calls) == 2


def test_wrong_page_is_not_accepted(tmp_path: Path, store: DocStore):
    doc_id = _ingest(
        tmp_path,
        store,
        ["Page one has the training requirement.\n", "Page two has the warranty text.\n"],
    )

    def handler(prompt: str, schema) -> dict:
        return _answer(
            {
                "label": "Training",
                "category": "training",
                "quote": "Page one has the training requirement.",
                "page": 2,
                "required": True,
            }
        )

    llm.set_fake(handler)
    result = extract_spec_rows(store, doc_id, window_pages=2)
    assert result.rows == []
    assert result.dropped_unverified == 1


def test_empty_page_is_skipped_and_counted(tmp_path: Path, store: DocStore):
    doc_id = _ingest(
        tmp_path,
        store,
        ["Spare parts list is attached.\n", "   \n", "Warranty is two years.\n"],
    )
    calls: list[str] = []

    def handler(prompt: str, schema) -> dict:
        calls.append(prompt)
        if "Spare parts" in prompt:
            return _answer(
                {
                    "label": "Spare parts",
                    "category": "spares",
                    "quote": "Spare parts list is attached.",
                    "page": 1,
                    "required": True,
                }
            )
        return _answer(
            {
                "label": "Two-year warranty",
                "category": "warranty",
                "quote": "Warranty is two years.",
                "page": 3,
                "required": True,
            }
        )

    llm.set_fake(handler)
    result = extract_spec_rows(store, doc_id, window_pages=1)

    assert result.empty_pages == [2]
    assert result.pages_seen == 3
    assert result.windows == 2
    assert len(calls) == 2  # the empty page never reaches the model
    assert {row.category for row in result.rows} == {"spare_parts", "warranty"}


def test_categories_are_canonicalised():
    assert canonical_category("Rating") == "ratings"
    assert canonical_category("spare parts") == "spare_parts"
    assert canonical_category("accessory") == "accessories"
    assert canonical_category("something unexpected") == "other"


def test_extract_requires_documents_and_positive_window(store: DocStore):
    with pytest.raises(ValueError, match="at least one spec doc_id"):
        extract_spec_rows(store, [])
    with pytest.raises(ValueError, match="window_pages"):
        extract_spec_rows(store, "spec.txt", window_pages=0)


def test_extract_relevant_quote_helper():
    assert extract_relevant_quote("short quote") == "short quote"
    assert extract_relevant_quote("") is None
    assert extract_relevant_quote("x" * 101) is None


# ------------------------------------------------- merge / dedupe (T103)


def _spec_row(**overrides) -> SpecRow:
    data = {
        "doc_id": "spec.txt",
        "label": "Warranty length and scope",
        "category": "warranty",
        "quote": "Equipment warranty is two years.",
        "page": 1,
        "required": True,
    }
    data.update(overrides)
    return SpecRow(**data)


def test_duplicate_across_pages_merges_and_keeps_all_sources():
    first = _spec_row(page=1, quote="Equipment warranty is two years.")
    duplicate = _spec_row(page=6, quote="Warranty: two years from startup.")
    result = merge_spec_rows([first, duplicate])

    assert len(result.spec_rows) == 1
    merged = result.spec_rows[0]
    assert merged.quote == first.quote  # first verified quote wins
    assert merged.page == 1
    assert [(source.page, source.quote) for source in merged.source_pages] == [
        (1, "Equipment warranty is two years."),
        (6, "Warranty: two years from startup."),
    ]
    assert result.duplicates_merged == 1


def test_duplicate_across_documents_merges_but_distinct_rows_survive():
    result = merge_spec_rows(
        [
            _spec_row(doc_id="specA.txt", quote="Warranty is two years."),
            _spec_row(doc_id="specB.txt", page=3, quote="Two-year warranty applies."),
            _spec_row(label="Training", category="training", quote="Operator training included."),
        ]
    )
    assert len(result.spec_rows) == 2
    warranty = next(row for row in result.spec_rows if row.category == "warranty")
    assert {source.doc_id for source in warranty.source_pages} == {"specA.txt", "specB.txt"}
    assert result.duplicates_merged == 1


def test_baseline_duplicate_is_folded_into_baseline_row():
    baseline = load_rows("switchgear")
    first_freight = next(row for row in baseline if row.row_id == "r-001")
    result = merge_spec_rows(
        [
            _spec_row(
                label="Freight and delivery terms",
                category="delivery",
                quote="Freight is DDP to site.",
                page=2,
            )
        ],
        baseline,
    )

    assert result.spec_rows == []
    assert result.baseline_collisions == 1
    folded = next(row for row in result.baseline_rows if row.row_id == "r-001")
    assert [evidence.quote for evidence in folded.evidence] == ["Freight is DDP to site."]
    assert folded.evidence[0].verified is True
    # The caller's baseline objects are not mutated.
    assert first_freight.evidence == []


def test_baseline_alias_collision_is_detected():
    baseline = load_rows("switchgear")
    result = merge_spec_rows(
        [
            _spec_row(
                label="Factory acceptance test",
                category="testing",
                quote="A factory acceptance test will be witnessed.",
                page=4,
            )
        ],
        baseline,
    )
    assert result.baseline_collisions == 1
    fat = next(row for row in result.baseline_rows if row.row_id == "r-004")
    assert fat.evidence[0].page == 4


def test_baseline_collision_requires_matching_category():
    baseline = load_rows("switchgear")
    result = merge_spec_rows(
        [
            _spec_row(
                label="Training",
                category="documentation",
                quote="Training manuals are supplied.",
                page=7,
            )
        ],
        baseline,
    )
    # Same word, different category: stays a spec row, not a baseline fold.
    assert result.baseline_collisions == 0
    assert len(result.spec_rows) == 1


def test_unverified_count_is_carried_through_merge():
    extraction = SpecExtractResult(
        rows=[_spec_row()],
        dropped_unverified=2,
        pages_seen=3,
        empty_pages=[2],
    )
    result = merge_spec_rows(extraction)
    assert result.dropped_unverified == 2
    assert len(result.spec_rows) == 1


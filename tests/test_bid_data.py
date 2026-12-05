"""Data gate for the bid data.

Part 1 — provenance completeness for data/PROVENANCE.md:
  1. every bid PDF under data/project_alpha/bids and data/project_beta/bids
     has a provenance entry (a table row);
  2. every bid source file under data/sources/project_alpha/bids and
     data/sources/project_beta/bids appears exactly once (by
     repo-relative path);
  3. an explicit synthetic disclosure is present;
  4. no answer-key quote is pasted (trap distribution stays high level;
     exact quotes live only in the answer keys);
  5. the "How produced" cell of every bid PDF row names at least one
     planted trap id (T<number>).

Part 2 — answer-key / PDF data validation (prevents fabricated answer
keys):
  6. every keyed doc in both answer keys exists, is a PDF, has the keyed
     page, and the keyed quote passes common.verify;
  7. S1 keys 3 bids, S9 keys 5, S6 keys one ambiguous bid, S8 keys 3
     chiller bids (project_beta's equipment type is chiller);
  8. before/after rankings list each scenario bid id exactly once;
  9. no row id anywhere in an answer key is missing from the checklist
     YAML for that project's equipment type.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROV = ROOT / "data" / "PROVENANCE.md"

ALPHA_BIDS = ROOT / "data" / "project_alpha" / "bids"
BETA_BIDS = ROOT / "data" / "project_beta" / "bids"
ALPHA_SRC = ROOT / "data" / "sources" / "project_alpha" / "bids"
BETA_SRC = ROOT / "data" / "sources" / "project_beta" / "bids"
KEYS = [
    ROOT / "data" / "project_alpha" / "answer_key.json",
    ROOT / "data" / "project_beta" / "answer_key.json",
]


def _content() -> str:
    assert PROV.exists(), "data/PROVENANCE.md is missing"
    return PROV.read_text(encoding="utf-8")


def _bid_pdfs() -> list[Path]:
    return sorted(p for d in (ALPHA_BIDS, BETA_BIDS) for p in d.glob("*.pdf"))


def _bid_sources() -> list[Path]:
    return sorted(p for d in (ALPHA_SRC, BETA_SRC) for p in d.glob("*.txt"))


def test_every_bid_pdf_has_provenance_entry():
    content = _content()
    for pdf in _bid_pdfs():
        rel = pdf.relative_to(ROOT).as_posix()
        assert rel in content, f"no provenance entry for {rel}"


def test_every_bid_source_appears_exactly_once():
    content = _content()
    for src in _bid_sources():
        rel = src.relative_to(ROOT).as_posix()
        n = content.count(rel)
        assert n == 1, f"{rel} appears {n}x in PROVENANCE.md (want exactly 1)"


def test_synthetic_disclosure_present():
    content = _content().lower()
    assert "synthetic" in content
    assert "fictional" in content


def test_no_answer_key_quotes_pasted():
    content = re.sub(r"\s+", " ", _content()).lower()
    for key_path in KEYS:
        key = json.loads(key_path.read_text(encoding="utf-8"))
        for scen in key["scenarios"].values():
            for trap in scen["traps"]:
                quote = re.sub(r"\s+", " ", trap["quote"]).lower()
                assert quote not in content, (
                    f"answer-key quote pasted into PROVENANCE.md: {quote!r}"
                )


def test_bid_pdf_rows_name_a_trap():
    content = _content()
    rows = [line for line in content.splitlines() if line.strip().startswith("|")]
    for pdf in _bid_pdfs():
        rel = pdf.relative_to(ROOT).as_posix()
        matching = [r for r in rows if rel in r]
        assert matching, f"no table row for {rel}"
        for row in matching:
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            produced = cells[1] if len(cells) > 1 else ""
            assert re.search(r"T\d+", produced), (
                f"'How produced' cell for {rel} names no trap id: {row}"
            )


# ---------------------------------------------------------------------------
# Part 2 — answer-key / PDF data validation (T113)
# ---------------------------------------------------------------------------

import tempfile  # noqa: E402

import pymupdf as fitz  # noqa: E402

from agents.bid_leveler.checklist_baseline.loader import (  # noqa: E402
    available_equipment_types,
    load_rows,
)
from common.docstore import DocStore  # noqa: E402
from common.schemas import Evidence  # noqa: E402
from common.verify import verify  # noqa: E402

PROJECTS = ("project_alpha", "project_beta")

BID_DIRS = {
    "project_alpha": ROOT / "data" / "project_alpha" / "bids",
    "project_beta": ROOT / "data" / "project_beta" / "bids",
}
SPEC_DIRS = {
    "project_alpha": (
        ROOT / "data" / "project_alpha" / "spec",
        ROOT / "data" / "sources" / "project_alpha" / "spec",
    ),
    "project_beta": (
        ROOT / "data" / "project_beta" / "spec",
        ROOT / "data" / "sources" / "project_beta" / "spec",
    ),
}

# Scenario -> number of distinct keyed bids it must contain.
EXPECTED_BID_COUNTS = {
    ("project_alpha", "S1"): 3,
    ("project_alpha", "S9"): 5,
    ("project_alpha", "S6"): 1,
    ("project_beta", "S8"): 3,
}

_ROW_ID_RE = re.compile(r"\b[rc]-\d{3}\b")


def _key(project: str) -> dict:
    return json.loads((ROOT / "data" / project / "answer_key.json").read_text(encoding="utf-8"))


def _scenario_docs(key: dict, scenario: str) -> list[str]:
    return sorted({trap["doc"] for trap in key["scenarios"][scenario]["traps"]})


def _bid_id(doc: str) -> str:
    """bidA.pdf -> 'A'; bid_ambiguous.pdf -> 'ambiguous'."""
    stem = doc.rsplit(".", 1)[0]
    if stem.startswith("bid_"):
        return stem[len("bid_"):]
    if stem.startswith("bid"):
        return stem[len("bid"):]
    raise AssertionError(f"cannot derive a bid id from doc name {doc!r}")


def _equipment_type(project: str) -> str:
    """Equipment type for a project, derived from its spec file names."""
    available = available_equipment_types()
    matched: set[str] = set()
    for spec_dir in SPEC_DIRS[project]:
        if not spec_dir.exists():
            continue
        for spec in spec_dir.iterdir():
            if spec.suffix.lower() not in (".txt", ".pdf"):
                continue
            matched.update(et for et in available if et in spec.stem)
    assert len(matched) == 1, (
        f"cannot derive equipment type for {project}: spec names match "
        f"{sorted(matched) or 'no available type'} "
        f"(available: {available})"
    )
    return matched.pop()


def _string_values(obj):
    """Every string anywhere inside a JSON-like object."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from _string_values(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _string_values(value)


def test_keyed_docs_exist_are_pdfs_and_verify():
    for project in PROJECTS:
        key = _key(project)
        bids_dir = BID_DIRS[project]
        with tempfile.TemporaryDirectory() as tmp:
            store = DocStore(str(Path(tmp) / "docs.db"))
            for pdf in sorted(bids_dir.glob("*.pdf")):
                store.ingest(str(pdf))
            for scenario, scen in key["scenarios"].items():
                for trap in scen["traps"]:
                    doc = trap["doc"]
                    path = bids_dir / doc
                    where = f"{project}/{scenario} trap {trap['id']}"
                    assert path.exists(), (
                        f"{where}: keyed doc {doc!r} is missing from {bids_dir}"
                    )
                    assert path.read_bytes()[:5] == b"%PDF-", (
                        f"{where}: keyed doc {doc!r} is not a PDF"
                    )
                    with fitz.open(str(path)) as pdfdoc:
                        n_pages = len(pdfdoc)
                    assert n_pages >= trap["page"], (
                        f"{where}: {doc} has {n_pages} pages but the keyed "
                        f"page is {trap['page']}"
                    )
                    result = verify(
                        Evidence(doc_id=doc, page=trap["page"], quote=trap["quote"]),
                        store,
                    )
                    assert result.verified, (
                        f"{where}: keyed quote does not verify on {doc} page "
                        f"{trap['page']}: {trap['quote']!r}"
                    )


def test_scenarios_key_the_expected_bid_counts():
    for project in PROJECTS:
        key = _key(project)
        for scenario in key["scenarios"]:
            expected = EXPECTED_BID_COUNTS.get((project, scenario))
            assert expected is not None, (
                f"{project}/{scenario}: no bid-count expectation; add it to "
                f"EXPECTED_BID_COUNTS"
            )
            docs = _scenario_docs(key, scenario)
            assert len(docs) == expected, (
                f"{project}/{scenario}: keys {len(docs)} bids {docs}, "
                f"want {expected}"
            )


def test_s6_is_the_single_ambiguous_bid():
    key = _key("project_alpha")
    docs = _scenario_docs(key, "S6")
    assert len(docs) == 1, f"S6 must key exactly one bid, got {docs}"
    assert "ambiguous" in docs[0], (
        f"S6's single bid {docs[0]!r} is not the ambiguous bid"
    )


def test_s8_is_the_chiller_project():
    assert _equipment_type("project_beta") == "chiller", (
        "S8 (project_beta) must be the held-out chiller project"
    )
    assert _equipment_type("project_alpha") == "switchgear"


def test_rankings_list_each_bid_id_exactly_once():
    for project in PROJECTS:
        key = _key(project)
        for scenario, scen in key["scenarios"].items():
            ids = {_bid_id(d) for d in _scenario_docs(key, scenario)}
            for phase in ("before", "after"):
                ranking = scen["expected_rankings"][phase]
                assert len(ranking) == len(set(ranking)), (
                    f"{project}/{scenario} {phase}: duplicate bid ids in "
                    f"{ranking}"
                )
                assert set(ranking) == ids, (
                    f"{project}/{scenario} {phase}: ranking {ranking} does "
                    f"not list each bid id {sorted(ids)} exactly once"
                )


def test_answer_key_row_ids_exist_in_checklist():
    for project in PROJECTS:
        key = _key(project)
        equipment = _equipment_type(project)
        row_ids = {row.row_id for row in load_rows(equipment)}
        problems = []
        for scenario, scen in key["scenarios"].items():
            for trap in scen["traps"]:
                for field, value in trap.items():
                    for text in _string_values(value):
                        for row_id in _ROW_ID_RE.findall(text):
                            if row_id not in row_ids:
                                problems.append(
                                    f"{project}/{scenario} trap {trap['id']} "
                                    f"field {field!r}: row id {row_id!r} does "
                                    f"not exist in checklist_baseline/"
                                    f"{equipment}.yaml"
                                )
        assert not problems, (
            "answer key references row ids missing from the checklist YAML: "
            + "; ".join(problems)
        )


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])

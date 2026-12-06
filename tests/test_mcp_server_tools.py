"""Bid Leveler tools on the sample bids with a SCRIPTED model.

These check what the code does with model answers (verification, relevance,
commercial overrides, pricing, ranking). Model accuracy needs a real run.
"""
from pathlib import Path

import pytest

from agents.bid_leveler import mcp_server as tools
from common import llm

PROJECT = Path(__file__).resolve().parents[1] / "data" / "project_alpha"
BIDS = ["bids/bidA.pdf", "bids/bidB.pdf", "bids/bidC.pdf"]


def scripted(prompt, schema):
    if schema.__name__ == "SpecExtraction":
        return {"requirements": []}
    rows = []
    if "BOLT & CO" in prompt:
        rows = [
            dict(row_id="r-003", status="included", quote="Startup and commissioning by others.", page=4, confidence=0.9),
            dict(row_id="r-002", status="excluded", quote="Startup and commissioning by others.", page=4, confidence=0.9),
            dict(row_id="r-007", status="included", quote="Training is thrown in free", page=3, confidence=0.9),
        ]
    return {"rows": rows}


@pytest.fixture()
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    monkeypatch.setenv("KAYA_PROJECT_DIR", str(PROJECT))
    monkeypatch.setenv("KAYA_AS_OF", "2027-01-20")
    monkeypatch.setenv("KAYA_COSTS_PATH", str(tmp_path / "calls.jsonl"))
    monkeypatch.chdir(tmp_path)  # bid leveler state goes under the temp folder
    llm.set_fake(scripted)
    yield tools.level_bids("job-001", BIDS, [], "switchgear", "2027-03-15")
    llm.set_fake(None)


def test_level_bids_reads_prices_from_the_bids(run) -> None:
    assert run["ranking_before"] == ["bidB", "bidA", "bidC"]
    assert {r["bid"]: r["quoted"] for r in run["repriced"]}["bidB"] == 1056413


def test_quotes_are_checked_for_wording_and_relevance(run) -> None:
    rows = run["matrix"]["bidB"]
    assert rows["r-003"]["status"] == "excluded"  # "by others" overrules the model
    assert rows["r-002"]["status"] == "unclear"  # quote is about commissioning
    assert rows["r-007"]["status"] == "unclear"  # invented quote
    assert rows["r-001"]["status"] == "excluded"  # FOB, read by code


def test_adders_are_labelled_and_explained(run) -> None:
    b = next(r for r in run["repriced"] if r["bid"] == "bidB")
    assert b["leveled_total"] == pytest.approx(b["quoted"] + sum(a["amount"] for a in b["adders"]))
    assert all(a["source"] == "assumption" for a in b["adders"])
    assert "leveled" in tools.explain_ranking("job-001")["explanation"]
    assert tools.draft_clarifications("job-001", "bidB")["questions"]


def test_paths_and_bid_count_are_checked(run) -> None:
    with pytest.raises(ValueError):
        tools.level_bids("job-002", [], [])
    with pytest.raises(FileNotFoundError):
        tools.map_bid("job-001", "../../README.md.pdf", "cl-x")


def test_a_bid_without_a_price_is_set_aside_not_fatal(tmp_path, monkeypatch) -> None:
    import shutil

    folder = tmp_path / "project" / "bids"
    folder.mkdir(parents=True)
    shutil.copy(PROJECT / "bids" / "bidA.pdf", folder / "bidA.pdf")
    (folder / "bidZ.txt").write_text("RANDOM CO\nHello world, no numbers here.", encoding="utf-8")
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    monkeypatch.setenv("KAYA_PROJECT_DIR", str(tmp_path / "project"))
    monkeypatch.setenv("KAYA_AS_OF", "2027-01-20")
    monkeypatch.setenv("KAYA_COSTS_PATH", str(tmp_path / "calls.jsonl"))
    monkeypatch.chdir(tmp_path)
    llm.set_fake(scripted)
    try:
        result = tools.level_bids("job-skip", ["bids/bidA.pdf", "bids/bidZ.txt"], [], "switchgear", "2027-03-15")
        assert result["ranking_after"] == ["bidA"]
        assert [s["bid"] for s in result["skipped"]] == ["bidZ"] and "TOTAL" in result["skipped"][0]["reason"]
        with pytest.raises(ValueError, match="None of the bids"):
            tools.level_bids("job-none", ["bids/bidZ.txt"], [], "switchgear", "2027-03-15")
    finally:
        llm.set_fake(None)

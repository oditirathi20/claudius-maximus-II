"""Delay Watchdog: scenarios, impact math, policy, idempotency, kill/restart
(docs/delay_watchdog.md §12). No model and no network."""
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from agents.watchdog import impact, ladder
from agents.watchdog.service import Watchdog
from eval.run_watchdog import replay, score

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "data" / "project_alpha"
S3 = "events/s3_silent_vendor.json"


@pytest.fixture(autouse=True)
def thresholds(monkeypatch):
    for name in ("VENDOR_SILENCE_DAYS", "SLACK_THRESHOLD_DAYS", "SUBMITTAL_REVIEW_DAYS"):
        monkeypatch.delenv(name, raising=False)


def make(tmp_path):
    return Watchdog(str(PROJECT), str(tmp_path / "wd.db"), str(tmp_path / "log.jsonl"))


def event(event_id, date, kind, po="PO-1001", **payload):
    return {"event_id": event_id, "sim_time": date, "type": kind, "po": po, "payload": payload}


@pytest.mark.parametrize("name", ["s3_watchdog", "s10_watchdog"])
def test_scenarios_match_answer_keys(tmp_path, name) -> None:
    key = json.loads((ROOT / f"eval/answer_keys/{name}.json").read_text(encoding="utf-8"))
    dog, job = replay(key, tmp_path)
    assert score(key, dog, job) == []


def test_impact_math() -> None:
    schedule = {
        "a": {"start": "2027-01-10", "end": "2027-01-15", "depends_on": []},
        "b": {"start": "2027-01-18", "end": "2027-01-20", "depends_on": ["a"]},
    }
    assert impact.slack("p", "2027-01-12", "2027-01-10") == -2
    assert impact.shifted("a", "2027-01-12", schedule) == [
        {"milestone": "a", "shift_days": 2, "old_end": "2027-01-15", "new_end": "2027-01-17"}
    ]  # b has float, so it does not move
    assert [m["shift_days"] for m in impact.shifted("a", "2027-01-20", schedule)] == [10, 7]
    schedule["a"]["depends_on"] = ["b"]
    with pytest.raises(ValueError):
        impact.downstream("a", schedule)


def test_repeating_anything_adds_nothing(tmp_path) -> None:
    dog = make(tmp_path)
    dog.load_scenario("job-001", S3)
    dog.advance_clock("job-001", 13)
    before = dog.get_outbox("job-001")
    assert dog.load_scenario("job-001", S3)["events_added"] == 0
    assert dog.advance_clock("job-001", 0) == []
    assert dog.get_outbox("job-001") == before


def test_kill_after_queue_then_restart_has_no_duplicates(tmp_path) -> None:
    dog = make(tmp_path)
    dog.load_scenario("job-001", S3)
    dog.box.store.close()
    crash = textwrap.dedent(
        f"""
        import os
        from agents.watchdog.outbox import Outbox
        from agents.watchdog.service import Watchdog
        real = Outbox.queue
        def queue_then_die(self, *a, **k):
            if real(self, *a, **k):
                os._exit(9)  # message committed, nothing after it runs
        Outbox.queue = queue_then_die
        Watchdog({str(PROJECT)!r}, {str(tmp_path / 'wd.db')!r}, {str(tmp_path / 'log.jsonl')!r}).advance_clock("job-001", 13)
        """
    )
    assert subprocess.run([sys.executable, "-c", crash], cwd=ROOT).returncode == 9
    dog = make(tmp_path)
    assert [m["step"] for m in dog.get_outbox("job-001")] == ["status_request"]
    assert dog.envelope("job-001").result["sim_time"] == "2027-01-13"
    assert dog.advance_clock("job-001", 0) == []
    dog.advance_clock("job-001", 10)
    keys = [m["idempotency_key"] for m in dog.get_outbox("job-001")]
    assert len(keys) == len(set(keys)) == 7


def test_commitments_wait_for_a_human(tmp_path) -> None:
    dog = make(tmp_path)
    dog.load_scenario("job-001", "events/s10_slip_chain.json")
    dog.advance_clock("job-001", 2)
    held = next(m for m in dog.get_outbox("job-001") if m["status"] == "awaiting_approval")
    assert held["step"] == "expedite_request"
    approval = dog.box.store.get_approval(held["approval_id"])
    assert approval["status"] == "pending"
    dog.box.store.save_approval({**approval, "status": "rejected", "decided_by": "pm"})
    assert next(m for m in dog.get_outbox("job-001") if m["msg_id"] == held["msg_id"])["status"] == "rejected"
    routine = {"to": "Vendor", "subject": "s", "body": "We will pay an expediting fee.\nRecords used:\n- x"}
    assert ladder.requires_approval("status_request", routine)


def test_drafts_use_only_recorded_facts(tmp_path) -> None:
    dog = make(tmp_path)
    dog.load_scenario("job-001", S3)
    dog.advance_clock("job-001", 13)
    known = (PROJECT / "po_schedule/pos.csv").read_text() + (PROJECT / S3).read_text()
    derived = {"2027-02-27", "2027-03-12", "2027-01-10"}  # delivery = ship + transit; award date
    schedule = (PROJECT / "po_schedule/schedule.csv").read_text()
    for m in dog.get_outbox("job-001"):
        for found in re.findall(r"\d{4}-\d{2}-\d{2}|PO-\d+", m["body"]):
            assert found in known + schedule or found in derived, (found, m["body"])
    first = dog.envelope("job-001").findings[0]
    assert first.status == "verified" and all(e.verified for e in first.evidence)


def test_out_of_order_unknown_po_and_conflicting_dates(tmp_path) -> None:
    dog = make(tmp_path)
    dog.load_schedule("job-001", "po_schedule", "2027-01-10")
    dog.ingest_event("job-001", event("b", "2027-01-10", "ship_date_change", new_ship_date="2027-02-25", text="Ship moves to 25 Feb."))
    dog.ingest_event("job-001", event("a", "2027-01-10", "ship_date_change", new_ship_date="2027-02-22", text="Ship moves to 22 Feb."))
    dog.ingest_event("job-001", event("c", "2027-01-10", "vendor_reply", po="PO-9999", text="Who is this about?"))
    dog.ingest_event("job-001", event("d", "2027-01-30", "vendor_reply", text="Later news."))
    new = dog.advance_clock("job-001", 0)
    doubtful = [m for m in new if m["trigger"] in ("unknown_po", "conflicting_dates")]
    assert {m["to"] for m in doubtful} == {"project-manager"} and len(doubtful) == 2
    findings = dog.envelope("job-001").findings
    assert any(f.status == "needs_human" for f in findings)
    assert not any("events/d" == e.doc_id for f in findings for e in f.evidence)  # not due yet
    with pytest.raises(ValueError):
        dog.ingest_event("job-001", event("e", "2027-01-11", "ship_date_change"))


def test_tool_failure_queues_then_retries(tmp_path) -> None:
    dog = make(tmp_path)
    dog.load_schedule("job-001", "po_schedule", "2027-01-10")
    dog.ingest_event("job-001", event("f", "2027-01-13", "tool_failure", text="Mail gateway down."))
    dog.advance_clock("job-001", 3)
    on_the_day = [m for m in dog.box.messages("job-001") if m["sim_date"] == "2027-01-13"]
    assert on_the_day and {m["status"] for m in on_the_day} == {"queued"}
    dog.advance_clock("job-001", 1)
    assert not any(m["status"] == "queued" for m in dog.box.messages("job-001"))


def test_missing_document(tmp_path) -> None:
    dog = make(tmp_path)
    dog.load_schedule("job-001", "po_schedule", "2027-02-16")
    triggers = {r["trigger"] for r in dog.envelope("job-001").result["risks"]}
    assert "document_missing" in triggers


def test_paths_stay_in_the_project(tmp_path) -> None:
    dog = make(tmp_path)
    with pytest.raises(ValueError):
        dog.load_schedule("job-001", "../../common", "2027-01-10")
    with pytest.raises(KeyError):
        dog.advance_clock("nope", 1)

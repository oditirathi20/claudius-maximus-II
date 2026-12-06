"""Regressions: resume after a kill, replanning keys, budget conflicts, vague wording."""
import pytest

from common.schemas import Finding, Impact, Job, Step
from common.store import Store
from conductor import planner
from conductor.crosscheck import crosscheck
from conductor.executor import Executor


def test_interrupted_step_can_be_requeued(tmp_path) -> None:
    db = Store(str(tmp_path / "s.db"))
    db.save_job(Job(job_id="job-1", goal_text="g", status="running"))
    step = Step(step_id="step-x", job_id="job-1", name="n", idempotency_key="k")
    db.save_step(step)
    db.save_step(step.model_copy(update={"status": "running"}))
    executor = Executor.__new__(Executor)
    executor.db, executor.job_id = db, "job-1"
    executor.resume()
    assert db.get_step("step-x")["status"] == "pending"
    db.close()


def test_rejection_gives_rerun_steps_new_keys() -> None:
    job = Job(job_id="job-1", goal_text="g")
    old = [s.model_copy(update={"status": "done"}) for s in planner.plan(job)]
    again = planner.replan(job, "human rejected recommendation: x", existing=old)
    gate = next(s for s in again if s.step_id == "step-5-approval-request")
    assert gate.status == "pending" and gate.idempotency_key.endswith("#r1")
    third = planner.replan(job, "human rejected recommendation: y", existing=again)
    assert next(s for s in third if s.step_id == gate.step_id).idempotency_key.endswith("#r2")


def test_budget_conflict_once_per_bid() -> None:
    bid = Finding(finding_id="bl-rank-x", type="info", summary="s", status="verified", confidence=0.9,
                  vendor="x", rank=1, impact=Impact(cost_delta=1500.0))
    first = crosscheck([bid], budget=1000)
    assert sum("budget" in f.summary for f in first) == 1
    assert len(crosscheck(first, budget=1000)) == len(first)
    assert len(crosscheck([bid], budget=2000)) == 1


def test_job_settings_survive_resaving_the_row(tmp_path) -> None:
    db = Store(str(tmp_path / "j.db"))
    db.save_job(Job(job_id="job-1", goal_text="g", project="alpha", need_by="2027-03-15", budget={"amount": 5}))
    for status in ("running", "waiting_human", "done"):
        db.save_job({**db.get_job("job-1"), "status": status})
    row = db.get_job("job-1")
    assert row["status"] == "done" and row["need_by"] == "2027-03-15"
    assert row["params_json"]["budget"]["amount"] == 5 and "params_json" not in row["params_json"]
    db.close()


def test_failures_are_explained_in_plain_words() -> None:
    from ui import workspace

    assert "OPENAI_API_KEY" in workspace.friendly("openai.AuthenticationError: Incorrect API key provided")
    assert "billing" in workspace.friendly("Error code: 429 - insufficient_quota")
    assert "total price" in workspace.friendly("ValueError: bidA.pdf: no total price could be read")
    assert workspace.friendly("KeyError: 'weird'")  # never empty
    assert workspace.last_error_line("ok\nTraceback\nValueError: boom\n") == "ValueError: boom"


def test_junk_bid_upload_warns_and_blocks_an_empty_run(tmp_path, monkeypatch) -> None:
    from ui import workspace

    monkeypatch.setenv("KAYA_WORKSPACES", str(tmp_path))
    ws = workspace.create("Junk", "switchgear")
    ws.add_document("spec", "s.txt", b"The equipment shall be good.")
    ws.add_document("bid", "b.txt", b"ACME\nhello there")
    assert ws.price_of("bidA") is None
    with pytest.raises(ValueError, match="readable total price"):
        ws.new_run("Award the switchgear package for Project junk by 2027-03-01")


@pytest.mark.parametrize("line,expected", [
    ("TOTAL: 1,252,680", 1252680.0),
    ("TOTAL: 15,635,000 INR (Base Scope Incl. Commissioning, Freight & 18% GST;", 15635000.0),
    ("Grand Total - Rs. 1,56,35,000", 15635000.0),
    ("Total Price (USD): $1,234,567.50", 1234567.5),
    ("TOTAL 987654 EUR", 987654.0),
])
def test_total_lines_as_vendors_write_them(line, expected) -> None:
    from agents.bid_leveler.commercial import _price_field

    field = _price_field({1: "Item list\n" + line + "\nMore text"})
    assert field.value == expected and field.quote == line.strip()


@pytest.mark.parametrize("line", ["Total: 3 years", "TOTAL: 18%", "Total Taxes: 2,385,000", "Total liability shall not exceed the price"])
def test_lines_that_are_not_a_price_are_ignored(line) -> None:
    from agents.bid_leveler.commercial import _price_field

    assert _price_field({1: line}).value is None


def test_lead_time_is_read_from_a_stated_delivery_date() -> None:
    import datetime as dt

    from agents.bid_leveler.commercial import _delivery_date_field

    pages = {2: "Scope\nDelivery deadline at site\n15-Aug-2027 (6 weeks ahead)\nGA drawings within 2 weeks of PO"}
    field = _delivery_date_field(pages, dt.date(2026, 12, 20))
    assert field.value == 238 and "15-Aug-2027" in field.quote
    assert _delivery_date_field({1: "Delivery by 1-Jan-2027"}, dt.date(2026, 12, 20)).value == 12
    assert _delivery_date_field({1: "GA drawings delivery by 1-Jan-2027"}, dt.date(2026, 12, 20)) is None
    assert _delivery_date_field({1: "ITP submit and delivery by 1-Jan-2027"}, dt.date(2026, 12, 20)) is None


def test_vendor_names_come_from_the_file_name_or_the_first_page() -> None:
    from ui.workspace import guess_vendor, name_from_filename

    assert name_from_filename("Bid 01 Apex Thermal Engineering Pvt. Ltd..pdf") == "Apex Thermal Engineering Pvt. Ltd"
    assert name_from_filename("bidA.pdf") == ""
    assert guess_vendor(["Bid-01 | Package: Chiller | Reference Spec: X", "Apex Thermal Engineering Pvt. Ltd."]) == "Apex Thermal Engineering Pvt. Ltd."
    assert guess_vendor(["BOLT & CO. ELECTRICAL", "Letter"]) == "Bolt & Co. Electrical"

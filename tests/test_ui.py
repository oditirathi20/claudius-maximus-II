"""Web UI over a real local socket: scenario, approval, escaping, refusals."""
import re
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from ui import app


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("KAYA_DB_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("KAYA_LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("KAYA_REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.delenv("KAYA_PROJECT_DIR", raising=False)
    server = app.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.read().decode()


def post(url, headers=None, **form):
    request = urllib.request.Request(url, urllib.parse.urlencode(form).encode(), headers or {})
    with urllib.request.urlopen(request, timeout=20) as r:
        return r.read().decode()


def test_run_a_scenario_and_approve(base) -> None:
    assert "Start a scenario" in get(base + "/watch")
    html = post(base + "/scenario", scenario="events/s10_slip_chain.json")
    job = "s10-slip-chain-1"
    html = post(base + "/advance", job=job, days="2")
    assert "Waiting for your approval (1)" in html and "energization moves 12 days" in html
    approval = re.search(r'name="approval_id" value="([^"]+)"', html).group(1)
    html = post(base + "/decide", approval_id=approval, decision="approved", job=job)
    assert "Waiting for your approval (0)" in html and "approval_decided" in html
    again = post(base + "/decide", approval_id=approval, decision="rejected", job=job)
    assert "already approved" in again


def test_page_view_highlights_and_flags(base) -> None:
    query = {"doc": "subA.pdf", "page": 2, "q": "Rated voltage: 635 V"}
    assert "<mark>Rated voltage: 635 V</mark>" in get(base + "/page?" + urllib.parse.urlencode(query))
    query["q"] = "Rated voltage: 35 V"
    assert "NOT found" in get(base + "/page?" + urllib.parse.urlencode(query))


def test_text_is_escaped(base) -> None:
    html = get(base + "/?" + urllib.parse.urlencode({"error": "<script>x</script>"}))
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_foreign_origin_and_bad_input_are_refused(base) -> None:
    with pytest.raises(urllib.error.HTTPError) as exc:
        post(base + "/scenario", {"Origin": "http://evil.example"}, scenario="events/s10_slip_chain.json")
    assert exc.value.code == 403
    assert "unknown scenario" in post(base + "/scenario", scenario="../../README.md")


def test_compliance_failure_is_shown(base, monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise RuntimeError("OPENAI_API_KEY is not set")

    monkeypatch.setattr(app.checker, "check_submittal", fail)
    html = post(base + "/check", spec="spec/26_13_00_switchgear.pdf", submittal="submittals/subA.pdf")
    assert "OPENAI_API_KEY is not set" in html and "No reports yet" in html


def test_stale_approval_is_marked(base) -> None:
    post(base + "/scenario", scenario="events/s3_silent_vendor.json")
    job = "s3-silent-vendor-1"
    html = post(base + "/advance", job=job, days="12")
    assert "no longer applies" not in html
    html = post(base + "/advance", job=job, days="1")  # the vendor replies
    assert html.count("risk no longer applies today") == 1


def test_guided_screens_without_a_run(base) -> None:
    home = get(base + "/")
    assert "Where the data goes" in home and "Start analysis" in home and "Bolt &amp; Co" in home
    for path in ("/bids", "/specs", "/decide"):
        assert "nothing to show yet" in get(base + path)
    assert "starts after you confirm" in get(base + "/track")


def test_guided_screens_explain_a_run(base, tmp_path) -> None:
    from common.schemas import Finding, Job, Step
    from common.store import Store

    db = Store(str(tmp_path / "ui.db"))
    db.save_job(Job(job_id="job-a", goal_text="g", status="waiting_human", need_by="2027-03-15"))
    db.save_step(Step(step_id="step-2-bid-leveler", job_id="job-a", name="Bid Leveler"))
    db.save_step_output(step_id="step-2-bid-leveler", output={
        "ranking_before": ["bidB"], "ranking_after": ["bidB"], "checklist": [{"row_id": "r-1", "label": "Training"}],
        "repriced": [{"bid": "bidB", "quoted": 1000.0, "leveled_total": 1200.0,
                      "adders": [{"row_id": "r-1", "assumption": "Training (excluded)", "amount": 200.0}]}]})
    db.save_finding("job-a", Finding(finding_id="f1", type="conflict", summary="over <budget>", status="verified", confidence=1))
    db.save_approval({"approval_id": "ap-1", "job_id": "job-a", "kind": "decision", "payload": {}, "status": "pending"})
    db.close()
    bids = get(base + "/bids")
    assert "Fair comparison price" in bids and "$1,200" in bids and "left out" in bids
    decide = get(base + "/decide")
    assert "does not award, order or email anyone" in decide and "over &lt;budget&gt;" in decide

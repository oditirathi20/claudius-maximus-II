"""Web workspace over a real local socket."""
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from common.schemas import Finding, Job, Step
from ui import app, ask, views, workspace


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("KAYA_WORKSPACES", str(tmp_path / "ws"))
    monkeypatch.setenv("KAYA_COSTS_PATH", str(tmp_path / "calls.jsonl"))
    server = app.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def get(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read().decode()


def post(url, headers=None, **form):
    request = urllib.request.Request(url, urllib.parse.urlencode(form).encode(), headers or {})
    with urllib.request.urlopen(request, timeout=30) as r:
        return r.read().decode()


def upload(url, filename, content, **fields):
    mark = "XBOUNDARYX"
    body = b""
    for key, value in fields.items():
        body += f'--{mark}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
    body += f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n\r\n'.encode()
    body += content + f"\r\n--{mark}--\r\n".encode()
    request = urllib.request.Request(url + "/upload", body, {"Content-Type": f"multipart/form-data; boundary={mark}"})
    with urllib.request.urlopen(request, timeout=30) as r:
        return r.read().decode()


def test_new_project_upload_and_remove(base) -> None:
    assert "Upload a specification" not in get(base + "/")  # the sample is ready to run
    html = post(base + "/new", name="My Chiller Job", equipment="chiller")
    assert "Upload a specification" in html
    ws = workspace.Workspace("my-chiller-job")
    upload(base, "our spec.txt", b"Chiller shall provide 500 tons.", ws=ws.id, kind="spec")
    html = upload(base, "offer.txt", b"ACME COOLING\nPrice 100", ws=ws.id, kind="bid")
    assert ws.bids() == ["bidA"] and "Acme Cooling" in html
    upload(base, "sheet.txt", b"Capacity 450 tons", ws=ws.id, kind="datasheet", bid="bidA")
    assert ws.datasheet("bidA").name == "subA.txt"
    assert "could not read" in upload(base, "empty.txt", b"   ", ws=ws.id, kind="bid")
    assert "not a real PDF" in upload(base, "x.pdf", b"hello", ws=ws.id, kind="bid")
    assert "please choose a" in upload(base, "x.exe", b"MZ", ws=ws.id, kind="bid")
    post(base + "/remove", ws=ws.id, name="bidA.txt")
    assert ws.bids() == [] and ws.datasheet("bidA") is None


def test_goal_is_read_from_typed_text(base) -> None:
    ws = workspace.ensure_sample()
    goal = workspace.goal_text(ws, "award it, needed 1 April 2027, budget 1.5 million")
    assert goal.endswith("by 2027-04-01 within budget 1500000") and "Project sample" in goal
    assert workspace.read_budget("budget of 900,000") == 900000


def seed(ws):
    from common.store import Store

    db = Store(ws.db)
    db.save_job(Job(job_id="job-a", goal_text="g", status="waiting_human"))
    db.save_step(Step(step_id="step-2-bid-leveler", job_id="job-a", name="Bid Leveler"))
    db.save_step_output(step_id="step-2-bid-leveler", output={
        "ranking_before": ["bidB", "bidA"], "ranking_after": ["bidB", "bidA"],
        "checklist": [{"row_id": "r-003", "label": "Startup and commissioning", "required": True}],
        "matrix": {"bidB": {"r-003": {"status": "excluded", "evidence": []}}, "bidA": {"r-003": {"status": "included", "evidence": []}}},
        "repriced": [{"bid": "bidB", "quoted": 1000.0, "leveled_total": 1040.0, "adders": [], "excluded_rows": ["r-003"]},
                     {"bid": "bidA", "quoted": 1100.0, "leveled_total": 1100.0, "adders": [], "excluded_rows": []}],
        "clarification_questions": {"bidB": ["Is commissioning included?"]}})
    db.save_finding("job-a", Finding(finding_id="f1", type="conflict", summary="over <budget>", status="verified", confidence=1))
    db.close()


def test_compare_what_if_changes_the_order(base) -> None:
    ws = workspace.ensure_sample()
    seed(ws)
    run = views.Run(ws)
    rules = views._assumptions(ws)
    cheap = views.what_if(run, rules, {"r-003": 4})
    dear = views.what_if(run, rules, {"r-003": 30})
    assert min(cheap, key=lambda r: r["leveled_total"])["bid"] == "bidB"
    assert min(dear, key=lambda r: r["leveled_total"])["bid"] == "bidA"
    html = get(base + "/?tab=compare&ws=sample&a_r-003=30")
    assert "your assumptions" in html and "Left out" in html
    assert "fair price" in get(base + "/export?ws=sample")


def test_choose_vendor_prepares_letter_and_tracking(base) -> None:
    ws = workspace.ensure_sample()
    seed(ws)
    assert "tick the box" in urllib.parse.unquote_plus(post(base + "/choose", ws=ws.id, bid="bidB", ship="2027-02-20"))\
        or ws.settings.get("chosen") is None
    ws.start = lambda *a: None  # the Conductor itself is tested elsewhere
    app.do_choose(ws, {"bid": "bidB", "ship": "2027-02-20", "accept": "on", "email": "sales@example.com"})
    html = get(base + "/?tab=decide&ws=sample")
    assert "mail.google.com" in html and "not a purchase order" in html
    html = post(base + "/track-event", ws=ws.id, po="PO-DRAFT-1", type="ship_date_change", new_ship_date="2027-03-12", text="Slot moved")
    assert "needs your approval" in html


def test_answers_need_verified_quotes(base, monkeypatch) -> None:
    llm = ask.llm  # the very module the page uses

    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    ws = workspace.ensure_sample()
    llm.set_fake(lambda p, s: {"found": True, "answer": "Bolt excludes it.", "citations": [
        {"doc_id": "bidB.pdf", "page": 4, "quote": "Startup and commissioning by others."}]})
    html = post(base + "/command", ws=ws.id, q="Who excludes commissioning?", mode="ask")
    assert "backed by quotes" in html and "Bolt excludes it." in html
    llm.set_fake(lambda p, s: {"found": True, "answer": "Made up.", "citations": [{"doc_id": "bidB.pdf", "page": 4, "quote": "Free gold."}]})
    item = ask.ask(ws, "Anything free?")
    llm.set_fake(None)
    assert not item["supported"] and "Made up." not in item["answer"]


def test_escaping_and_refusals(base) -> None:
    ws = workspace.ensure_sample()
    seed(ws)
    html = get(base + "/?ws=sample&msg=" + urllib.parse.quote("<script>x</script>"))
    assert "<script>" not in html
    with pytest.raises(urllib.error.HTTPError) as exc:
        post(base + "/stop", {"Origin": "http://evil.example"}, ws="sample")
    assert exc.value.code == 403
    with pytest.raises(urllib.error.HTTPError):
        get(base + "/page?ws=sample&doc=..%2F..%2Fsettings.json")
    with pytest.raises(urllib.error.HTTPError):
        get(base + "/?ws=..%2F..")

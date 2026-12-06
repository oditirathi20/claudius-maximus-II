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


class FakeSMTP:
    sent = []

    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def login(self, user, password): FakeSMTP.user = user
    def send_message(self, message): FakeSMTP.sent.append(message)


@pytest.fixture()
def gmail_on(monkeypatch):
    from ui import mail

    FakeSMTP.sent = []
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setenv("GMAIL_ADDRESS", "me@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.delenv("KAYA_MAIL_REDIRECT", raising=False)


def test_mail_sends_once_logs_and_can_redirect(gmail_on, tmp_path, monkeypatch) -> None:
    from ui import mail

    entry = mail.send(tmp_path, "sales@vendor.com", "Hello", "Body")
    assert entry["to"] == "sales@vendor.com" and FakeSMTP.sent[0]["From"] == "me@example.com"
    with pytest.raises(mail.MailError, match="already sent"):
        mail.send(tmp_path, "sales@vendor.com", "Hello", "Body")
    with pytest.raises(mail.MailError, match="not a valid"):
        mail.send(tmp_path, "a@b.com\nBcc: x@y.com", "Hi", "Body")
    monkeypatch.setenv("KAYA_MAIL_REDIRECT", "test@example.com")
    mail.send(tmp_path, "other@vendor.com", "Hello", "Body")
    assert FakeSMTP.sent[1]["To"] == "test@example.com" and "meant for other@vendor.com" in FakeSMTP.sent[1]["Subject"]
    assert len(mail.sent_log(tmp_path)) == 2


def test_send_needs_a_connection_and_a_button(base, tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("GMAIL_ADDRESS", raising=False)
    ws = workspace.ensure_sample()
    html = post(base + "/send", ws=ws.id, to="a@b.com", subject="s", body="b")
    assert "Gmail is not connected" in html


def test_approve_and_send_in_one_step(base, gmail_on) -> None:
    ws = workspace.ensure_sample()
    seed(ws)
    ws.start = lambda *a: None
    app.do_choose(ws, {"bid": "bidB", "ship": "2027-02-20", "accept": "on", "email": "sales@example.com"})
    post(base + "/track-event", ws=ws.id, po="PO-DRAFT-1", type="ship_date_change", new_ship_date="2027-03-12", text="Slot moved")
    html = get(base + "/?ws=sample&tab=delivery")
    assert "Approve and send from Gmail" in html
    import re
    approval = re.search(r'name="approval_id" value="([^"]+)"', html).group(1)
    html = post(base + "/track-answer", ws=ws.id, approval_id=approval, decision="approved", send="1")
    assert "sent to sales@example.com" in html.lower() or "Approved and sent" in html
    assert FakeSMTP.sent and FakeSMTP.sent[-1]["To"] == "sales@example.com"


@pytest.mark.parametrize("text,expected", [
    ("go to delivery", "nav:delivery"), ("Open the comparison tab", "nav:compare"), ("show me the flags", "nav:review"),
    ("skip ahead 3 days", "skip:3"), ("Award the chiller package by 2027-06-01", "run"), ("run analysis", "run"),
    ("stop", "stop"), ("approve the award", "refuse"), ("send the email to the vendor", "refuse"),
    ("Who excludes commissioning?", "ask"), ("Which bid has the longest warranty?", "ask"),
])
def test_voice_and_typed_commands_are_routed(text, expected) -> None:
    assert app.route(text) == expected


def test_voice_script_and_policy(base) -> None:
    request = urllib.request.urlopen(base + "/voice.js", timeout=20)
    assert "SpeechRecognition" in request.read().decode()
    assert "script-src 'self'" in request.headers["Content-Security-Policy"]
    html = get(base + "/?ws=sample")
    assert 'id="mic"' in html and 'src="/voice.js"' in html and "Gmail not connected" in html


def test_review_walks_through_flags_one_by_one(base) -> None:
    from common.schemas import Evidence
    from common.store import Store

    ws = workspace.ensure_sample()
    seed(ws)
    db = Store(ws.db)
    for n, (kind, quote) in enumerate([("exclusion", "Startup by others."), ("risk", "Valid for 30 days.")]):
        db.save_finding("job-a", Finding(finding_id=f"x{n}", type=kind, summary=f"bidB: Thing {n}", status="verified", confidence=0.9,
                                         evidence=[Evidence(doc_id="bidB.pdf", page=4, quote=quote)], specialist="bid_leveler", vendor="bidB"))
    db.close()
    first = get(base + "/?ws=sample&tab=review&i=0")
    assert "flag 1 of 2" in first and "serious" in first and "Deal-breaker" in first
    after = post(base + "/triage", ws=ws.id, flag="x0", choice="deal", next="1")
    assert "flag 2 of 2" in after
    done = post(base + "/triage", ws=ws.id, flag="x1", choice="ask", next="2")
    assert "Review complete" in done and "1 deal-breaker" in done
    assert "you marked 1 deal-breaker" in get(base + "/?ws=sample&tab=decide")
    assert "Review them one by one" in get(base + "/?ws=sample&tab=compare")
    assert "unknown flag" in urllib.parse.unquote_plus(post(base + "/triage", ws=ws.id, flag="nope", choice="deal", next="1"))

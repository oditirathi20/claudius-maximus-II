"""Local web UI: compliance reports, delivery watch, approvals and timeline.

Run from the repo folder:  python -m ui.app      (http://127.0.0.1:8765)

Standard library only. It listens on this machine only, and every value from a
document or the database is HTML-escaped. No real email is ever sent.
"""
from __future__ import annotations

import os
import re
import sys
import threading
from datetime import datetime, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from dotenv import load_dotenv

from agents.compliance import checker
from agents.compliance.deps import Deps
from agents.watchdog.service import Watchdog
from common.docstore import DocStore
from common.schemas import Evidence
from common.verify import verify
from ui import award

ROOT = Path(__file__).resolve().parents[1]
_WRITE_LOCK = threading.Lock()  # one state-changing request at a time

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#17202a;--dim:#5d6975;--line:#dfe3e8;--accent:#1f5fbf;
--bad:#b3261e;--warn:#8a5a00;--ok:#1b6e3c;--mark:#ffe58a}
@media(prefers-color-scheme:dark){:root{--bg:#12161b;--card:#1b2128;--ink:#e6e9ed;--dim:#9aa5b1;
--line:#2d353f;--accent:#7fb0ff;--bad:#ff8a80;--warn:#f0c060;--ok:#7bd39a;--mark:#6b5300}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,sans-serif}
header{background:var(--card);border-bottom:1px solid var(--line);padding:12px 24px;display:flex;gap:20px;align-items:baseline}
header b{font-size:16px}a{color:var(--accent)}main{max-width:1180px;margin:0 auto;padding:20px 24px}
section{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px;margin-bottom:16px;overflow-x:auto}
h2{font-size:15px;margin:0 0 10px}table{border-collapse:collapse;width:100%}
th,td{text-align:left;vertical-align:top;padding:7px 10px;border-top:1px solid var(--line)}th{color:var(--dim);font-weight:600}
blockquote{margin:0 0 4px;padding-left:8px;border-left:3px solid var(--line);white-space:pre-wrap}
.tag{display:inline-block;border:1px solid currentColor;border-radius:99px;padding:0 8px;font-size:12px;white-space:nowrap}
.bad{color:var(--bad)}.warn{color:var(--warn)}.ok{color:var(--ok)}.dim{color:var(--dim)}
form{display:inline-block;margin:0 8px 6px 0}input{max-width:100%}button,select,input{font:inherit;padding:5px 12px;border-radius:6px;
border:1px solid var(--line);background:var(--card);color:var(--ink)}button{cursor:pointer;border-color:var(--accent);color:var(--accent)}
pre{white-space:pre-wrap;margin:0;font:12px/1.5 ui-monospace,monospace}mark{background:var(--mark);color:inherit}
.notice{border-color:var(--warn)}
"""

_TONE = {
    "deviates": "bad", "missing": "bad", "rejected": "bad", "unverified": "bad",
    "unclear": "warn", "needs_human": "warn", "awaiting_approval": "warn", "queued": "warn", "pending": "warn",
    "complies": "ok", "verified": "ok", "sent": "ok", "approved": "ok",
}


def project_dir() -> Path:
    return Path(os.getenv("KAYA_PROJECT_DIR", str(ROOT / "data/project_alpha"))).resolve()


def watchdog() -> Watchdog:
    return Watchdog(str(project_dir()))


def e(value) -> str:
    return escape(str(value), quote=True)


def tag(value: str) -> str:
    return f'<span class="tag {_TONE.get(value, "dim")}">{e(value.replace("_", " "))}</span>'


def table(headings: list[str], rows: list[list[str]], empty: str) -> str:
    if not rows:
        return f'<p class="dim">{e(empty)}</p>'
    head = "".join(f"<th>{e(h)}</th>" for h in headings)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def section(title: str, body: str, cls: str = "") -> str:
    return f'<section class="{cls}"><h2>{e(title)}</h2>{body}</section>'


def button(action: str, label: str, **fields) -> str:
    hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in fields.items())
    return f'<form method="post" action="{e(action)}">{hidden}<button>{e(label)}</button></form>'


def select(name: str, options: list[str]) -> str:
    return f'<select name="{e(name)}">' + "".join(f"<option>{e(o)}</option>" for o in options) + "</select>"


def page(title: str, body: str, message: str = "", refresh: bool = False) -> str:
    note = section("Notice", e(message), "notice") if message else ""
    return (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>{e(title)} · Amber Award Desk</title><style>{CSS}</style>"
        + ('<meta http-equiv="refresh" content="4">' if refresh else "") +
        '<header><b>Amber Award Desk</b><a href="/award">Award</a><a href="/">Delivery watch</a><a href="/compliance">Compliance</a>'
        '<span class="dim">Local demo. Emails go to a mock outbox only.</span></header>'
        f"<main>{note}{body}</main></html>"
    )


def project_files(folder: str, suffixes: tuple[str, ...]) -> list[str]:
    base = project_dir() / folder
    return sorted(f"{folder}/{p.name}" for p in base.glob("*") if p.suffix.lower() in suffixes)


def evidence_html(ev: dict | None) -> str:
    if not ev:
        return '<span class="dim">no quote</span>'
    where = f"{ev['doc_id']}, page {ev['page']}"
    if "/" not in ev["doc_id"] or ev["doc_id"].startswith("po_schedule/"):
        link = "/page?" + urlencode({"doc": ev["doc_id"], "page": ev["page"], "q": ev["quote"]})
        where = f'<a href="{e(link)}">{e(where)}</a>'
    else:
        where = e(where)  # an event record, not a file
    mark = "" if ev.get("verified") else " " + tag("unverified")
    return f"<blockquote>{e(ev['quote'])}</blockquote><small class=\"dim\">{where}</small>{mark}"


# ------------------------------------------------------------------ pages


def job_ids(dog: Watchdog) -> list[str]:
    return [r[0] for r in dog.box.conn.execute("SELECT job_id FROM wd_jobs ORDER BY rowid DESC")]


def approvals_section(dog: Watchdog, job_id: str) -> str:
    """Every pending approval, whichever component asked for it."""
    ids = dog.box.conn.execute("SELECT approval_id FROM approvals WHERE status='pending' ORDER BY rowid")
    rows = []
    current: dict[str, set[str]] = {}
    for (approval_id,) in ids.fetchall():
        a = dog.box.store.get_approval(approval_id)
        p = a["payload"] if isinstance(a["payload"], dict) else {"body": a["payload"]}
        if a["kind"] != "watchdog_message":
            # A Conductor request: say what it is and why, not its field names.
            p = {**p, "subject": p.get("what") or a["kind"]}
            p["body"] = (chr(10) * 2).join(str(x) for x in (p.get("why"), p.get("draft_body")) if x)
        detail = p.get("body") or chr(10).join(f"{k}: {v}" for k, v in p.items())
        what = f"<b>{e(p.get('subject', a['kind']))}</b><br><span class=\"dim\">job {e(a['job_id'])}"
        what += f" · to {e(p['to'])}</span>" if "to" in p else "</span>"
        if a["kind"] == "watchdog_message":
            if a["job_id"] not in current:
                current[a["job_id"]] = {f.finding_id for f in dog.envelope(a["job_id"]).findings}
            if p.get("finding_id") not in current[a["job_id"]]:
                what += '<br><span class="tag warn">risk no longer applies today</span>'
        act = "".join(
            button("/decide", label, approval_id=approval_id, decision=value, job=job_id)
            for label, value in (("Approve", "approved"), ("Reject", "rejected"))
        )
        rows.append([what, f"<pre>{e(detail)}</pre>", act + '<br><small class="dim">If you do nothing, nothing is sent.</small>'])
    return section(f"Waiting for your approval ({len(rows)})", table(["What", "Message", "Decision"], rows, "Nothing is waiting."))


def watch_page(job_id: str, message: str = "") -> str:
    dog = watchdog()
    jobs = job_ids(dog)
    job_id = job_id if job_id in jobs else (jobs[0] if jobs else "")
    scenarios = project_files("events", (".json",))
    start = f'<form method="post" action="/scenario">{select("scenario", scenarios)} <button>Start new run</button></form>'
    if jobs:
        links = " ".join(f"<b>{e(j)}</b>" if j == job_id else f'<a href="/?job={e(j)}">{e(j)}</a>' for j in jobs[:10])
        start += f'<p class="dim">Runs: {links}</p>'
    if not job_id:
        return page("Delivery watch", section("Start a scenario", start), message)

    dog.box.sync(job_id)
    envelope = dog.envelope(job_id)
    findings = {f.finding_id: f for f in envelope.findings}
    clock = "".join(button("/advance", label, job=job_id, days=days) for label, days in (("+1 day", 1), ("+3 days", 3), ("+7 days", 7)))
    top = f"<p>Simulated date: <b>{e(envelope.result['sim_time'])}</b> · run {e(job_id)}</p>{clock}<hr>{start}"

    risks = []
    for r in envelope.result["risks"]:
        f = findings[r["finding_id"]]
        moves = "".join(f"<br><small>{e(m['milestone'])} moves {e(m['shift_days'])} days</small>" for m in r["milestones_moved"])
        slack = "" if r["slack_days"] is None else e(r["slack_days"])
        risks.append([
            str(r["rank"]), e(r["summary"]) + moves, slack,
            f"{tag(f.status)}<br><small class=\"dim\">confidence {f.confidence:.2f}</small>",
            "".join(evidence_html(x.model_dump()) for x in f.evidence),
        ])

    outbox = [
        [e(m["sim_date"]), e(m["step"].replace("_", " ")), e(m["to"]),
         f"<details><summary>{e(m['subject'])}</summary><pre>{e(m['body'])}</pre></details>", tag(m["status"])]
        for m in reversed(envelope.result["outbox"])
    ]
    body = (
        section("Simulation", top)
        + approvals_section(dog, job_id)
        + section("Risks, worst first", table(["#", "Risk", "Slack (days)", "Status", "Evidence"], risks, "No risks today."))
        + section("Mock outbox", table(["Date", "Step", "To", "Message", "Status"], outbox, "No messages yet."))
        + section("Timeline", f"<pre>{e(dog.log.timeline(job_id) or 'Nothing logged yet.')}</pre>")
    )
    return page("Delivery watch", body, message)


def saved_reports() -> list[dict]:
    folder = checker._reports_dir()
    reports = []
    for path in sorted(folder.glob("cr-*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        reports.append(checker.load_report(path.stem))
    return reports


def report_section(report: dict) -> str:
    reqs = {q["req_id"]: q for q in report["requirements"]}
    s = report["summary"]
    summary = " ".join(f"{tag(k)} <b>{s[k]}</b>" for k in ("deviates", "missing", "unclear", "complies"))
    summary = f"<p>{summary} · blocking <b class=\"bad\">{s['blocking']}</b> · searched {report['pages_searched']} pages</p>"
    rows = []
    for r in report["results"]:
        q = reqs[r["req_id"]]
        verdict = tag(r["verdict"]) + (' <b class="bad">blocking</b>' if r["blocking"] else "")
        verdict += f"<br><small class=\"dim\">confidence {r['confidence']:.2f}</small>"
        offered = evidence_html(r["submittal_evidence"]) + "".join(evidence_html(x) for x in r["extra_evidence"])
        rows.append([e(q["text"]), verdict, evidence_html(q["spec_evidence"]), offered, e(r["explanation"])])
    body = summary + table(["Requirement", "Verdict", "Spec says", "Submittal says", "Why"], rows, "No requirements.")
    for c in report["contradictions"]:
        body += f"<h2>Contradiction: {e(c['summary'])}</h2>" + "".join(evidence_html(x) for x in c["evidence"])
    if report["rejected_requirements"]:
        items = "".join(f"<li>{e(x['text'])} ({e(x['reason'])})</li>" for x in report["rejected_requirements"])
        body += f"<h2>Dropped: quote not found in the spec</h2><ul>{items}</ul>"
    if report.get("uncovered_clauses"):
        body += "<h2>Not checked: review these spec clauses by hand</h2>"
        body += "".join(evidence_html(c) for c in report["uncovered_clauses"])
    return section(f"{report['submittal_doc_id']} against {report['spec_doc_id']}", body)


def compliance_page(report_id: str, message: str = "") -> str:
    specs = project_files("spec", (".pdf", ".txt"))
    subs = project_files("submittals", (".pdf", ".txt"))
    form = (
        f'<form method="post" action="/check">Spec {select("spec", specs)} Submittal {select("submittal", subs)} '
        "<button>Run check</button></form>"
        '<p class="dim">Calls the configured model (needs OPENAI_API_KEY in .env; costs money). It can take a minute.</p>'
    )
    reports = saved_reports()
    current = next((r for r in reports if r["report_id"] == report_id), reports[0] if reports else None)
    listing = " ".join(
        f'<a href="/compliance?report={e(r["report_id"])}">{e(r["submittal_doc_id"])} ({e(r["report_id"])})</a>' for r in reports
    )
    body = section("Check a submittal", form + (f"<p>Saved reports: {listing}</p>" if reports else ""))
    body += report_section(current) if current else section("No reports yet", "Run a check to see results here.")
    return page("Compliance", body, message)


def document_page(doc: str, number: int, quote: str) -> str:
    """Show a cited page with the quote highlighted."""
    matches = [p for p in project_dir().rglob(Path(doc).name) if p.is_file()]
    if not matches:
        raise KeyError(f"document not found: {doc}")
    store = DocStore(str(project_dir()))
    doc_id = store.ingest(str(matches[0]))
    text = store.get_page(doc_id, number)
    found = verify(Evidence(doc_id=doc_id, page=number, quote=quote), store)
    if found.span:
        a, b = found.span
        shown = f"{e(text[:a])}<mark>{e(text[a:b])}</mark>{e(text[b:])}"
        note = ""
    else:
        shown, note = e(text), "The quote was NOT found on this page."
    return page(doc_id, section(f"{doc_id}, page {number}", f"<pre>{shown}</pre>"), note)


# ------------------------------------------------------------------ actions


def do_scenario(form: dict) -> str:
    scenario = form["scenario"]
    if scenario not in project_files("events", (".json",)):
        raise ValueError("unknown scenario")
    dog = watchdog()
    stem = re.sub(r"[^a-z0-9]+", "-", Path(scenario).stem.lower())
    taken, n = set(job_ids(dog)), 1
    while f"{stem}-{n}" in taken:
        n += 1
    job_id = f"{stem}-{n}"
    dog.load_scenario(job_id, scenario)
    dog.advance_clock(job_id, 0)
    return "/?" + urlencode({"job": job_id})


def do_advance(form: dict) -> str:
    days = int(form["days"])
    if not 0 <= days <= 60:
        raise ValueError("days must be between 0 and 60")
    watchdog().advance_clock(form["job"], days)
    return "/?" + urlencode({"job": form["job"]})


def do_decide(form: dict) -> str:
    if form["decision"] not in ("approved", "rejected"):
        raise ValueError("unknown decision")
    dog = watchdog()
    approval = dog.box.store.get_approval(form["approval_id"])
    if approval and approval["kind"] != "watchdog_message":
        # The Conductor records the decision and carries the job on.
        if approval["status"] != "pending":
            raise ValueError(f"already {approval['status']}")
        if form["decision"] == "approved":
            award.start("approve", approval["approval_id"])
        else:
            award.start("reject", approval["approval_id"], "--reason", form.get("reason") or "rejected in the web page")
        return "/award"
    if approval is None:
        raise KeyError("no such approval")
    if approval["status"] != "pending":
        raise ValueError(f"already {approval['status']}")
    now = datetime.now(timezone.utc).isoformat()
    dog.box.store.save_approval({**approval, "status": form["decision"], "decided_by": "ui user", "decided_at": now})
    dog.box.sync(approval["job_id"])
    dog.log.log("approval_decided", approval["job_id"], {"actor": "human", "approval_id": approval["approval_id"], "decision": form["decision"]})
    return "/?" + urlencode({"job": form.get("job") or approval["job_id"]})


def do_check(form: dict) -> str:
    if form["spec"] not in project_files("spec", (".pdf", ".txt")) or form["submittal"] not in project_files("submittals", (".pdf", ".txt")):
        raise ValueError("unknown document")
    envelope = checker.check_submittal(Deps(str(project_dir()), "ui"), form["spec"], form["submittal"])
    return "/compliance?" + urlencode({"report": envelope.result["report_id"]})


def do_run(form: dict) -> str:
    goal = form.get("goal", "").strip()
    if not goal or goal.startswith("-"):
        raise ValueError("type a goal in plain English")
    award.start("run", goal)
    return "/award"


def do_archive(form: dict) -> str:
    award.archive()
    return "/award"


ACTIONS = {"/run": do_run, "/archive": do_archive, "/scenario": do_scenario, "/advance": do_advance, "/decide": do_decide, "/check": do_check}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, html: str = "", location: str = "") -> None:
        data = html.encode("utf-8")
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
        self.end_headers()
        self.wfile.write(data)

    def _local(self) -> bool:
        """Refuse other host names, and posts sent by other websites."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or urlsplit(origin).netloc in hosts)

    def do_GET(self) -> None:
        if not self._local():
            return self._send(403, page("Refused", "", "Request refused."))
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/":
                with _WRITE_LOCK:
                    html = watch_page(query.get("job", ""), query.get("error", ""))
            elif url.path == "/award":
                with _WRITE_LOCK:
                    html = page("Award", award.body(sys.modules[__name__]), query.get("error", ""), award.running())
            elif url.path == "/compliance":
                html = compliance_page(query.get("report", ""), query.get("error", ""))
            elif url.path == "/page":
                html = document_page(query["doc"], int(query["page"]), query.get("q", ""))
            else:
                return self._send(404, page("Not found", "", "No such page."))
        except Exception as exc:
            return self._send(500, page("Error", "", f"{type(exc).__name__}: {exc}"))
        self._send(200, html)

    def do_POST(self) -> None:
        if not self._local():
            return self._send(403, page("Refused", "", "Request refused."))
        action = ACTIONS.get(urlsplit(self.path).path)
        if action is None:
            return self._send(404, page("Not found", "", "No such action."))
        length = min(int(self.headers.get("Content-Length") or 0), 10_000)
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8")).items()}
        try:
            with _WRITE_LOCK:
                target = action(form)
        except Exception as exc:
            back = {"/check": "/compliance", "/run": "/award", "/archive": "/award"}.get(self.path, "/")
            target = f"{back}?" + urlencode({"error": f"{type(exc).__name__}: {exc}"})
        self._send(303, location=target)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("ui: " + fmt % args + "\n")


def make_server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> None:
    load_dotenv()
    port = int(os.getenv("KAYA_UI_PORT", "8765"))
    print(f"Amber Award Desk UI on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    make_server(port).serve_forever()


if __name__ == "__main__":
    main()

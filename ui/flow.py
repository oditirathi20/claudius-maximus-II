"""The guided demo: six screens, one question each.

1 Documents -> 2 Reading -> 3 Compare bids -> 4 Check specs -> 5 Decide -> 6 Track delivery

Everything shown comes from the project documents or the saved run. Nothing is
emailed or ordered.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import time
from datetime import date, timedelta
from html import escape
from pathlib import Path
from urllib.parse import urlencode

from common.docstore import DocStore
from common.store import Store
from ui import award

STEPS = [
    ("/", "Documents"), ("/progress", "Reading"), ("/bids", "Compare bids"),
    ("/specs", "Check specs"), ("/decide", "Decide"), ("/track", "Track delivery"),
]
SCENARIO = "events/s3_silent_vendor.json"
_started = 0.0


def e(value) -> str:
    return escape(str(value), quote=True)


def money(value) -> str:
    return f"${value:,.0f}"


def day(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def doc_link(doc: str, page: int = 1, quote: str = "", label: str = "") -> str:
    href = "/page?" + urlencode({"doc": doc, "page": page, "q": quote})
    return f'<a href="{e(href)}">{e(label or f"{doc}, page {page}")}</a>'


def quote_html(ev: dict | None, empty: str = "Nothing found in the document.") -> str:
    if not ev:
        return f'<p class="dim">{e(empty)}</p>'
    return f"<blockquote>{e(ev['quote'])}</blockquote><small>{doc_link(ev['doc_id'], ev['page'], ev['quote'])}</small>"


def next_link(href: str, label: str) -> str:
    return f'<p class="next"><a class="cta" href="{e(href)}">{e(label)} &rarr;</a></p>'


# ------------------------------------------------------------------ the run


class Run:
    """The latest saved job and its step outputs."""

    def __init__(self) -> None:
        self.job: dict | None = None
        self.steps: list[dict] = []
        self.out: dict[str, dict] = {}
        self.findings: list[dict] = []
        self.approvals: list[dict] = []
        if not Path(award.db_path()).exists():
            return
        store = Store(award.db_path())
        try:
            jobs = store.get_jobs()
            if not jobs:
                return
            self.job = jobs[-1]
            job_id = self.job["job_id"]
            self.steps = store.get_steps_by_job(job_id)
            self.out = {s["step_id"]: (store.get_step_output(s["step_id"]) or {}) for s in self.steps}
            for row in store.get_findings_by_job(job_id):
                data = row["json"]
                self.findings.append(json.loads(data) if isinstance(data, str) else data)
            self.approvals = store.get_approvals_by_job(job_id)
        finally:
            store.close()

    @property
    def params(self) -> dict:
        params = (self.job or {}).get("params_json") or {}
        return json.loads(params) if isinstance(params, str) else params

    @property
    def bids(self) -> dict:
        return self.out.get("step-2-bid-leveler", {})

    @property
    def reports(self) -> dict[str, dict]:
        """bid id -> compliance report for its submittal."""
        found = {}
        for reply in self.out.get("step-3-compliance", {}).get("reports", []):
            result = reply.get("result", {})
            letter = Path(result.get("submittal_doc_id", "")).stem.replace("sub", "", 1)
            found[f"bid{letter}"] = result
        return found

    def decision(self) -> dict | None:
        return next((a for a in self.approvals if a["kind"] == "decision" and a["status"] == "pending"), None)

    def status_of(self, step_id: str) -> str:
        return next((s["status"] for s in self.steps if s["step_id"] == step_id), "pending")


def vendor(project: Path, bid: str) -> str:
    """The vendor's name as written at the top of its bid."""
    try:
        store = DocStore(str(project))
        doc = store.ingest(f"bids/{bid}.pdf")
        first = next(line.strip() for line in store.get_page(doc, 1).splitlines() if line.strip())
    except Exception:
        return bid
    return first.title() if first.isupper() else first


def frame(current: str, run: Run, body: str) -> str:
    done = {
        "/": run.job is not None,
        "/progress": bool(run.bids) and not award.running(),
        "/bids": bool(run.bids),
        "/specs": bool(run.reports),
        "/decide": run.status_of("step-6-award-recommendation") == "done",
        "/track": False,
    }
    items = []
    for number, (href, label) in enumerate(STEPS, 1):
        cls = "now" if href == current else ("done" if done[href] else "")
        mark = "&#10003;" if done[href] and href != current else str(number)
        items.append(f'<a class="step {cls}" href="{href}"><span>{mark}</span>{e(label)}</a>')
    return f'<nav class="steps">{"".join(items)}</nav>{body}'


def waiting(title: str) -> str:
    return (
        f"<h1>{e(title)}</h1><section><p>There is nothing to show yet. Start an analysis first.</p>"
        f'{next_link("/", "Go to the documents")}</section>'
    )


# ------------------------------------------------------------- 1 documents


def start_page(project: Path) -> str:
    run = Run()
    store = DocStore(str(project))

    def cards(folder: str, names: list[str], title_of) -> str:
        out = []
        for name in names:
            path = project / folder / name
            if not path.is_file():
                continue
            doc = store.ingest(str(path))
            out.append(
                f'<div class="card"><b>{e(title_of(name))}</b><span class="dim">{e(name)} &middot; '
                f"{store.page_count(doc)} pages</span>{doc_link(doc, 1, '', 'Open')}</div>"
            )
        return f'<div class="cards">{"".join(out)}</div>'

    listing = project / "bids" / "package.txt"
    bids = [n.strip() for n in listing.read_text(encoding="utf-8").split() if n.strip()] if listing.is_file() else sorted(p.name for p in (project / "bids").glob("*.pdf"))
    specs = sorted(p.name for p in (project / "spec").glob("*.pdf"))
    subs = sorted(p.name for p in (project / "submittals").glob("*.pdf"))

    body = (
        "<h1>Which switchgear bid should we accept?</h1>"
        '<p class="lead">Three vendors sent bids. The assistant reads every page, finds what each bid leaves out, '
        "checks the technical documents against the specification, and asks you to decide.</p>"
        "<section><h2>The documents it will read</h2>"
        "<h3>What we asked for (specification)</h3>" + cards("spec", specs, lambda n: "Switchgear specification")
        + "<h3>What vendors offered (bids)</h3>" + cards("bids", bids, lambda n: vendor(project, Path(n).stem))
        + "<h3>Technical data sheets (submittals)</h3>"
        + cards("submittals", subs, lambda n: vendor(project, "bid" + Path(n).stem.replace("sub", "", 1)))
        + "</section>"
        '<section class="info"><h2>Where the data goes</h2><ul>'
        f"<li>These are <b>made-up sample files</b> already on this computer, in <code>{e(project.name)}</code>. You upload nothing.</li>"
        "<li>The text of the pages is <b>sent to OpenAI</b> so the model can read it.</li>"
        "<li>Results are saved <b>on this computer</b> only.</li>"
        "<li><b>No email is sent and no order is placed.</b></li></ul></section>"
        "<section><h2>Your goal, in plain English</h2>"
        f'<form method="post" action="/run" class="wide"><input name="goal" value="{e(award.DEFAULT_GOAL)}">'
        '<button class="cta">Start analysis &rarr;</button></form>'
        '<p class="dim">Takes about 3 minutes the first time, much less when answers are already saved.</p></section>'
    )
    if run.job and run.bids and not award.running():
        body += f'<section><p>You already have results from the last run.</p>{next_link("/bids", "See the last results")}</section>'
    return frame("/", run, body)


def start_run(goal: str) -> None:
    global _started
    if award.running():
        raise RuntimeError("an analysis is already running")
    award.archive()
    award.start("run", goal)
    _started = time.monotonic()


# --------------------------------------------------------------- 2 reading


_PHASES = [
    ("step-1-ingest", "Opening the documents", "Splitting every file into pages so each quote can be checked."),
    ("step-2-bid-leveler", "Comparing the bids", "Finding what each vendor includes, excludes or leaves unclear."),
    ("step-3-compliance", "Checking against the specification", "Comparing the leading vendors' data sheets line by line."),
    ("step-4-crosscheck", "Looking for conflicts", "Price, technical problems, delivery date and budget against each other."),
    ("step-5-approval-request", "Preparing your decision", "Collecting the evidence you need."),
    ("step-6-award-recommendation", "Writing the position", "Summarising where each bid stands."),
    ("step-7-watchdog", "Starting delivery tracking", "Loading the purchase orders and schedule."),
    ("step-8-report", "Finishing the report", "Saving everything with its evidence."),
]


def progress_page(target: str) -> tuple[str, str, bool]:
    """Return (html, redirect, refresh)."""
    run = Run()
    working = award.running()
    failed = not working and award.last_failed()
    if not working and not failed:
        if run.job is None:
            return "", "/", False
        if target:
            return "", target, False
    rows = []
    active = False
    for step_id, title, detail in _PHASES:
        status = run.status_of(step_id)
        if status == "done":
            state, mark = "done", "&#10003;"
        elif working and not active:
            state, mark, active = "now", '<i class="spin"></i>', True
        else:
            state, mark = "", "&middot;"
        rows.append(f'<li class="{state}"><span>{mark}</span><div><b>{e(title)}</b><small>{e(detail)}</small></div></li>')
    if working:
        seconds = int(time.monotonic() - _started) if _started else 0
        head = f'<h1>Working on it&hellip;</h1><p class="lead">{seconds} seconds so far. This screen moves on by itself.</p>'
        tail = ""
    elif failed:
        head = '<h1>Something went wrong</h1><p class="lead">The analysis stopped. The details are below.</p>'
        tail = f"<section><pre>{e(award.log_tail())}</pre></section>"
    else:
        head, tail = "<h1>Reading complete</h1>", next_link("/bids", "See the bid comparison")
    html = head + f'<section><ol class="phases">{"".join(rows)}</ol></section>' + tail
    return frame("/progress", run, html), "", working


# ----------------------------------------------------------- 3 compare bids


def _flag_text(summary: str) -> str:
    text = re.sub(r"^bid\w+: ", "", summary)
    return text.split(": ", 1)[0] if ": " in text else text


def bids_page(project: Path) -> str:
    run = Run()
    if not run.bids.get("repriced"):
        return frame("/bids", run, waiting("Compare bids"))
    rows = {r["bid"]: r for r in run.bids["repriced"]}
    labels = {r["row_id"]: r["label"] for r in run.bids.get("checklist", [])}
    names = {b: vendor(project, b) for b in rows}
    budget = (run.params.get("budget") or {}).get("amount")
    scale = max([r["leveled_total"] for r in rows.values()] + [budget or 0]) * 1.05
    cheapest = run.bids["ranking_before"][0]
    after = run.bids["ranking_after"][0]

    headline = (
        f"<b>{e(names[cheapest])}</b> quotes the lowest price, {money(rows[cheapest]['quoted'])}. "
        f"After adding estimated costs for what is missing it becomes {money(rows[cheapest]['leveled_total'])}"
        + (" and is still the lowest." if after == cheapest else f", and <b>{e(names[after])}</b> becomes the lowest.")
    )
    cards = []
    for bid in run.bids["ranking_after"]:
        r = rows[bid]
        extra = r["leveled_total"] - r["quoted"]
        bar = (
            f'<div class="bar"><i style="width:{100 * r["quoted"] / scale:.1f}%"></i>'
            f'<i class="extra" style="width:{100 * extra / scale:.1f}%"></i>'
            + (f'<u style="left:{100 * budget / scale:.1f}%"></u>' if budget else "")
            + "</div>"
        )
        adders = "".join(
            f"<tr><td>{e(labels.get(a['row_id'], a['row_id']))}</td>"
            f"<td>{'left out' if '(excluded)' in a['assumption'] else 'not clearly stated'}</td>"
            f"<td class='num'>+{money(a['amount'])}</td></tr>"
            for a in r["adders"]
        )
        flags = [f for f in run.findings if f.get("vendor") == bid and f.get("specialist") == "bid_leveler" and f.get("rank") is None and f["type"] != "conflict"]
        flag_html = "".join(f"<li><b>{e(_flag_text(f['summary']))}</b>{quote_html((f.get('evidence') or [None])[0])}</li>" for f in flags)
        over = ""
        if budget:
            gap = r["leveled_total"] - budget
            over = f'<span class="pill bad">{money(gap)} over budget</span>' if gap > 0 else f'<span class="pill ok">within budget</span>'
        cards.append(
            f"<section><h2>{e(names[bid])} {over}</h2>"
            f'<div class="prices"><div><small>Quoted</small><b>{money(r["quoted"])}</b></div>'
            f'<div><small>Estimated missing items</small><b class="warn">+{money(extra)}</b></div>'
            f'<div><small>Fair comparison price</small><b>{money(r["leveled_total"])}</b></div></div>{bar}'
            + (f"<table><tr><th>Missing item</th><th>Why</th><th class='num'>Estimate</th></tr>{adders}</table>" if adders else "<p>Nothing missing was priced.</p>")
            + (f"<details><summary>{len(flags)} warnings found in this bid, with the exact wording</summary><ul class='flags'>{flag_html}</ul></details>" if flags else "")
            + "</section>"
        )
    body = (
        f'<h1>What does each bid really cost?</h1><p class="lead">{headline}</p>'
        '<p class="legend"><i></i> quoted price <i class="extra"></i> estimated missing items <u></u> your budget'
        " &nbsp; Estimates are our editable assumptions, not vendor prices.</p>"
        + "".join(cards)
        + next_link("/specs", "Next: does the equipment meet the specification?")
    )
    return frame("/bids", run, body)


# ------------------------------------------------------------ 4 check specs


def specs_page(project: Path) -> str:
    run = Run()
    if not run.reports:
        return frame("/specs", run, waiting("Check specs"))
    blocks = []
    for bid in run.bids.get("ranking_after", []):
        report = run.reports.get(bid)
        if not report:
            blocks.append(f"<section><h2>{e(vendor(project, bid))}</h2><p class='dim'>Not checked: only the two leading bids with a data sheet are checked.</p></section>")
            continue
        reqs = {q["req_id"]: q for q in report["requirements"]}
        s = report["summary"]

        def item(r: dict) -> str:
            word, tone = {"deviates": ("Does not meet", "bad"), "missing": ("Missing", "bad"), "unclear": ("Needs your judgement", "warn"), "complies": ("Meets", "ok")}[r["verdict"]]
            q = reqs[r["req_id"]]
            return (
                f'<div class="check"><p><span class="pill {tone}">{word}</span> <b>{e(q["text"])}</b></p>'
                f'<div class="two"><div><small>The specification says</small>{quote_html(q["spec_evidence"])}</div>'
                f'<div><small>The vendor says</small>{quote_html(r["submittal_evidence"], "Not mentioned anywhere.")}</div></div>'
                f'<p class="dim">{e(r["explanation"])}</p></div>'
            )

        problems = [r for r in report["results"] if r["verdict"] != "complies"]
        passes = [r for r in report["results"] if r["verdict"] == "complies"]
        blocks.append(
            f"<section><h2>{e(vendor(project, bid))}</h2>"
            f'<p><span class="pill bad">{s["deviates"] + s["missing"]} problems</span> '
            f'<span class="pill warn">{s["unclear"]} need your judgement</span> '
            f'<span class="pill ok">{s["complies"]} requirements met</span></p>'
            + "".join(item(r) for r in problems)
            + f"<details><summary>Show the {len(passes)} requirements that are met</summary>{''.join(item(r) for r in passes)}</details></section>"
        )
    body = (
        "<h1>Does the equipment meet the specification?</h1>"
        '<p class="lead">Each line shows what we asked for beside what the vendor wrote. Click a file name to see it highlighted on the page.</p>'
        + "".join(blocks)
        + next_link("/decide", "Next: your decision")
    )
    return frame("/specs", run, body)


# ----------------------------------------------------------------- 5 decide


def _standing(run: Run, project: Path) -> str:
    rows = {r["bid"]: r for r in run.bids.get("repriced", [])}
    budget = (run.params.get("budget") or {}).get("amount")
    need = run.params.get("need_by")
    order = date.fromisoformat(os.getenv("KAYA_AS_OF") or date.today().isoformat())
    out = []
    for bid in run.bids.get("ranking_after", []):
        report = run.reports.get(bid)
        if report:
            count = report["summary"]["deviates"] + report["summary"]["missing"]
            spec = f'<span class="pill {"bad" if count else "ok"}">{count} problems</span>'
        else:
            spec = '<span class="pill warn">not checked</span>'
        lead = next((f.get("lead_time_days") for f in run.findings if f.get("vendor") == bid and f.get("lead_time_days")), None)
        if lead and need:
            arrives = order + timedelta(days=lead)
            late = arrives > date.fromisoformat(need)
            delivery = f'<span class="pill {"bad" if late else "ok"}">{day(arrives)}{" (late)" if late else ""}</span>'
        else:
            delivery = '<span class="dim">no late delivery found</span>'
        total = rows[bid]["leveled_total"]
        money_cell = money(total) + (f' <span class="pill bad">over budget</span>' if budget and total > budget else "")
        out.append(f"<tr><td><b>{e(vendor(project, bid))}</b></td><td>{money_cell}</td><td>{spec}</td><td>{delivery}</td></tr>")
    need_text = day(date.fromisoformat(need)) if need else "not given"
    return (
        f"<table class='big'><tr><th>Vendor</th><th>Fair price</th><th>Specification</th><th>Delivery (needed by {e(need_text)})</th></tr>"
        f"{''.join(out)}</table><p class='dim'>Delivery dates assume an order on {day(order)}.</p>"
    )


def decide_page(project: Path) -> str:
    run = Run()
    if not run.bids.get("repriced"):
        return frame("/decide", run, waiting("Decide"))
    request = run.decision()
    conflicts = [f for f in run.findings if f["type"] == "conflict"]
    doubled = re.compile(r"(bid[A-Z]): (bid[A-Z]: )?")
    cleaned = [doubled.sub(lambda m: m.group(1) + ": ", f["summary"]) for f in conflicts]
    items = "".join(f"<li>{e(text)}</li>" for text in cleaned)
    questions = "".join(
        f"<details><summary>{e(vendor(project, bid))}: {len(q)} questions</summary><ul>{''.join(f'<li>{e(x)}</li>' for x in q)}</ul></details>"
        for bid, q in sorted(run.bids.get("clarification_questions", {}).items())
    )
    body = (
        "<h1>Your decision</h1>"
        '<p class="lead">No bid is clean, so the assistant does <b>not</b> pick a winner for you.</p>'
        f"<section><h2>Where each vendor stands</h2>{_standing(run, project)}"
        f"<details><summary>All {len(conflicts)} conflicts found</summary><ul>{items}</ul></details></section>"
    )
    if award.running():
        body += f'<section>{next_link("/progress?next=/decide", "Still working: watch progress")}</section>'
    elif request:
        body += (
            '<section class="decide"><h2>What do you want to do?</h2>'
            '<div class="two"><div><h3>I have reviewed these problems</h3>'
            "<p>Records your review, writes the final report and starts delivery tracking. "
            "<b>It does not award, order or email anyone.</b></p>"
            f'<form method="post" action="/answer"><input type="hidden" name="approval_id" value="{e(request["approval_id"])}">'
            '<input type="hidden" name="decision" value="approved"><button class="cta">Confirm review</button></form></div>'
            "<div><h3>Send it back with a condition</h3>"
            "<p>Say what should change. The assistant records it and prepares the decision again.</p>"
            f'<form method="post" action="/answer" class="wide"><input type="hidden" name="approval_id" value="{e(request["approval_id"])}">'
            '<input type="hidden" name="decision" value="rejected">'
            '<input name="reason" placeholder="Example: do not consider bidB until the warranty is fixed" required>'
            "<button>Send back</button></form></div></div></section>"
        )
    else:
        position = run.out.get("step-6-award-recommendation", {}).get("recommendation", "")
        for bid in run.bids.get("ranking_after", []):
            position = position.replace(f"{bid}:", f"{vendor(project, bid)}:")
        lines = [p for p in re.split(r"\s(?=\d\. |Your constraint)", position) if p]
        body += (
            '<section class="done"><h2>&#10003; Your review is recorded</h2>'
            + "".join(f"<p>{e(line)}</p>" for line in lines)
            + f'{next_link("/track", "Next: track delivery")}</section>'
        )
    body += (
        "<section><h2>Questions you could send the vendors</h2>"
        "<p class='dim'>Drafts only, quoting each bid. Copy them into your own email; this system sends nothing.</p>"
        f"{questions}</section>"
    )
    return frame("/decide", run, body)


# ------------------------------------------------------------------ 6 track


_ACTIONS = {
    "status_request": "Asked the vendor for an update", "reminder": "Sent the vendor a reminder",
    "escalation": "Warned the project manager", "alternative": "Asks: look for another supplier?",
    "expedite_request": "Asks: request faster delivery?",
}


def track_page(project: Path, dog) -> str:
    run = Run()
    if not run.job or run.status_of("step-7-watchdog") != "done":
        return frame("/track", run, "<h1>Track delivery</h1><section><p>Delivery tracking starts after you confirm your review.</p>"
                     + next_link("/decide", "Go to the decision") + "</section>")
    job_id = run.job["job_id"]
    envelope = dog.envelope(job_id)
    now = date.fromisoformat(envelope.result["sim_time"])
    text = (project / "po_schedule" / "pos.csv").read_text(encoding="utf-8-sig")
    orders = "".join(
        f"<tr><td>{e(r['po_id'])}</td><td>{e(r['item'])}</td><td>{e(r['vendor'])}</td>"
        f"<td>{day(date.fromisoformat(r['promised_ship_date']))}</td><td>{day(date.fromisoformat(r['need_by']))}</td></tr>"
        for r in csv.DictReader(io.StringIO(text))
    )

    def hidden(**fields) -> str:
        return "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in fields.items())

    controls = "".join(
        f'<form method="post" action="/track-advance">{hidden(days=n)}<button>Skip ahead {n} day{"s" if n > 1 else ""}</button></form>'
        for n in (1, 3, 7)
    )
    risks = "".join(
        f"<li><b>{e(r['summary'])}</b></li>" for r in envelope.result["risks"]
    ) or "<li class='dim'>No problems today.</li>"
    waiting_rows, history = [], []
    for m in reversed(envelope.result["outbox"]):
        what = _ACTIONS.get(m["step"], m["step"])
        message = f"<details><summary>Read the message</summary><pre>{e(m['body'])}</pre></details>"
        if m["status"] == "awaiting_approval":
            buttons = "".join(
                f'<form method="post" action="/track-answer">{hidden(approval_id=m["approval_id"], decision=value)}'
                f'<button class="{cls}">{label}</button></form>'
                for label, value, cls in (("Allow", "approved", "cta"), ("Do not send", "rejected", ""))
            )
            waiting_rows.append(f'<div class="check"><p><span class="pill warn">needs your OK</span> <b>{e(what)}</b> &rarr; {e(m["to"])}</p>{message}{buttons}</div>')
        else:
            word, tone = {"sent": ("done (practice outbox)", "ok"), "rejected": ("not sent", "bad")}.get(m["status"], (m["status"], "warn"))
            history.append(f"<tr><td>{day(date.fromisoformat(m['sim_date']))}</td><td>{e(what)}<br><small class='dim'>to {e(m['to'])}</small>{message}</td><td><span class='pill {tone}'>{word}</span></td></tr>")
    body = (
        "<h1>Will the equipment arrive on time?</h1>"
        '<p class="lead">This is a simulation: you move the calendar forward and the assistant reacts to scripted vendor events. '
        "The purchase orders are sample data, not created by your decision.</p>"
        f"<section><h2>Orders being watched</h2><table><tr><th>Order</th><th>Item</th><th>Vendor</th><th>Promised to ship</th><th>Needed on site</th></tr>{orders}</table></section>"
        f'<section class="decide"><h2>Today in the simulation: {day(now)}</h2>'
        f'<form method="post" action="/track-events">{hidden(scenario=SCENARIO)}<button class="cta">1. Load the vendor events</button></form> '
        f"<span class='dim'>2. then skip ahead</span> {controls}</section>"
        f"<section><h2>Problems right now</h2><ul>{risks}</ul></section>"
        + (f"<section><h2>Waiting for your OK ({len(waiting_rows)})</h2>{''.join(waiting_rows)}</section>" if waiting_rows else "")
        + "<section><h2>What the assistant has done</h2>"
        + (f"<table><tr><th>Date</th><th>Action</th><th>Result</th></tr>{''.join(history)}</table>" if history else "<p class='dim'>Nothing yet. Skip ahead a few days.</p>")
        + "</section>"
    )
    return frame("/track", run, body)

"""HTML for the project workspace. Every value from a document, the database or
a form is escaped. Nothing here changes state."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode

from agents.bid_leveler import pricing
from agents.watchdog.service import Watchdog
from common.docstore import DocStore
from common.schemas import Evidence
from common.verify import verify
from ui import mail
from ui import workspace
from ui.workspace import EQUIPMENT, MAX_BIDS, ROOT, Workspace

TABS = [("run", "Overview"), ("compare", "Compare bids"), ("review", "Review flags"), ("specs", "Spec check"),
        ("decide", "Decide & email"), ("delivery", "Delivery"), ("ask", "Answers")]

PHASES = [
    ("step-1-ingest", "Opening the documents"), ("step-2-bid-leveler", "Reading and comparing every bid"),
    ("step-3-compliance", "Checking data sheets against the specification"), ("step-4-crosscheck", "Looking for conflicts"),
    ("step-5-approval-request", "Preparing your decision"), ("step-6-award-recommendation", "Writing the position"),
    ("step-7-watchdog", "Setting up delivery tracking"), ("step-8-report", "Finishing the report"),
]
ACTIONS = {
    "status_request": "Ask the vendor for an update", "reminder": "Reminder to the vendor",
    "escalation": "Warning to the project manager", "alternative": "Look for another supplier?",
    "expedite_request": "Ask for faster delivery",
}


def e(value) -> str:
    return escape(str(value), quote=True)


_SYMBOL = {"USD": "$"}
_currency = "USD"


def money(value) -> str:
    """Amount in the bids' own currency (set from the latest run)."""
    symbol = _SYMBOL.get(_currency, _currency + " ")
    return f"{symbol}{value:,.0f}"


def day(value) -> str:
    value = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{value.day} {value:%b %Y}"


def pill(text: str, tone: str = "") -> str:
    return f'<span class="pill {tone}">{e(text)}</span>'


def hidden(**fields) -> str:
    return "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in fields.items())


def post(action: str, ws: Workspace, label: str, cls: str = "", **fields) -> str:
    return f'<form method="post" action="{action}">{hidden(ws=ws.id, **fields)}<button class="{cls}">{e(label)}</button></form>'


def url(ws: Workspace, tab: str, **more) -> str:
    return "/?" + urlencode({"ws": ws.id, "tab": tab, **more})


def card(title: str, body: str, cls: str = "") -> str:
    return f'<section class="{cls}">' + (f"<h2>{e(title)}</h2>" if title else "") + f"{body}</section>"


def gmail(to: str, subject: str, body: str, label: str = "Open in Gmail") -> str:
    """A Gmail compose window filled in; the person reads it and presses Send."""
    link = "https://mail.google.com/mail/?view=cm&fs=1&to=" + quote(to) + "&su=" + quote(subject) + "&body=" + quote(body[:6000])
    return f'<a class="cta" target="_blank" rel="noopener noreferrer" href="{e(link)}">{e(label)} &#8599;</a>'


def send_box(ws: Workspace, to: str, subject: str, body: str, label: str = "Approve and send from my Gmail", back: str = "decide") -> str:
    """A send form when Gmail is connected, otherwise a compose window."""
    key = mail.message_key(to or "?", subject, body)
    sent = mail.was_sent(ws.path, key) if to else None
    if sent:
        return pill(f"sent to {sent['to']} at {sent['at'][11:16]} UTC", "ok")
    if not mail.configured():
        return gmail(to, subject, body)
    default = to or mail.approver()
    return (f'<form method="post" action="/send" class="grid send">{hidden(ws=ws.id, subject=subject, body=body, back=back)}'
            f'<label>Send to<input type="email" name="to" value="{e(default)}" required></label>'
            f'<button class="cta">{e(label)}</button></form>'
            f'<small class="dim">Nothing is sent until you press the button. {e(mail.status())}</small> ' + gmail(default, subject, body, "or open as a draft"))


def quote_html(ws: Workspace, ev: dict | None, empty: str = "Nothing found in the document.") -> str:
    if not ev or not ev.get("quote"):
        return f'<p class="dim">{e(empty)}</p>'
    where = f"{ev['doc_id']}, page {ev['page']}"
    if "/" not in ev["doc_id"] or ev["doc_id"].startswith("po_schedule/"):
        link = "/page?" + urlencode({"ws": ws.id, "doc": ev["doc_id"], "page": ev["page"], "q": ev["quote"]})
        where = f'<a href="{e(link)}">{e(where)}</a>'
    else:
        where = e(where)
    return f"<blockquote>{e(ev['quote'])}</blockquote><small>{where}</small>"


class Run:
    """The project's latest analysis."""

    def __init__(self, ws: Workspace) -> None:
        self.job, self.steps, self.out, self.findings, self.approvals = None, [], {}, [], []
        store = ws.store()
        if store is None:
            return
        try:
            jobs = [j for j in store.get_jobs() if not j["job_id"].startswith("delivery")]
            if not jobs:
                return
            self.job = jobs[-1]
            job_id = self.job["job_id"]
            self.steps = store.get_steps_by_job(job_id)
            self.out = {s["step_id"]: (store.get_step_output(s["step_id"]) or {}) for s in self.steps}
            global _currency
            first = (self.out.get("step-2-bid-leveler", {}).get("repriced") or [{}])[0]
            _currency = str(first.get("currency") or "USD")
            for row in store.get_findings_by_job(job_id):
                data = row["json"]
                self.findings.append(json.loads(data) if isinstance(data, str) else data)
            self.approvals = store.get_approvals_by_job(job_id)
        finally:
            store.close()

    @property
    def bids(self) -> dict:
        return self.out.get("step-2-bid-leveler", {})

    @property
    def ready(self) -> bool:
        return bool(self.bids.get("repriced"))

    @property
    def reports(self) -> dict[str, dict]:
        found = {}
        for reply in self.out.get("step-3-compliance", {}).get("reports", []):
            result = reply.get("result", {})
            letter = Path(result.get("submittal_doc_id", "")).stem.replace("sub", "", 1)
            found[f"bid{letter}"] = result
        return found

    def status_of(self, step_id: str) -> str:
        return next((s["status"] for s in self.steps if s["step_id"] == step_id), "pending")

    def decision(self) -> dict | None:
        return next((a for a in self.approvals if a["kind"] == "decision" and a["status"] == "pending"), None)

    def lead_days(self, bid: str) -> int | None:
        return next((f.get("lead_time_days") for f in self.findings if f.get("vendor") == bid and f.get("lead_time_days")), None)

    def failure(self) -> dict | None:
        """A step the Conductor gave up on, if any."""
        return next((a for a in self.approvals if a["kind"] == "step_failure" and a["status"] == "pending"), None)

    def problems(self, bid: str) -> list[str]:
        """What stands in the way of choosing this vendor, in plain words."""
        out = []
        report = self.reports.get(bid)
        if report:
            reqs = {q["req_id"]: q["text"] for q in report["requirements"]}
            out += [f"{reqs[r['req_id']]} ({'not shown' if r['verdict'] == 'missing' else 'not met'})"
                    for r in report["results"] if r["verdict"] in ("deviates", "missing")]
        labels = {r["row_id"]: r["label"] for r in self.bids.get("checklist", []) if r.get("source") != "spec"}
        row = next((r for r in self.bids.get("repriced", []) if r["bid"] == bid), {})
        out += [f"{labels.get(k, k)} is excluded from the offer" for k in row.get("excluded_rows", []) if k in labels]
        return out


# ------------------------------------------------------------------ layout


def sidebar(ws: Workspace, projects: list[Workspace]) -> str:
    options = "".join(f'<option value="{e(p.id)}"{" selected" if p.id == ws.id else ""}>{e(p.settings["name"])}</option>' for p in projects)
    kinds = "".join(f'<option value="{k}">{e(k.title())}</option>' for k in EQUIPMENT)
    switch = (
        f'<form method="get" action="/" class="stack"><label>Project</label><select name="ws">{options}</select><button>Open</button></form>'
        f'<details><summary>+ New project</summary><form method="post" action="/new" class="stack">'
        f'<input name="name" placeholder="Project name" required><select name="equipment">{kinds}</select>'
        '<button class="cta">Create</button></form></details>'
    )

    def doc(path: Path, title: str = "") -> str:
        link = "/page?" + urlencode({"ws": ws.id, "doc": path.name, "page": 1})
        return (f'<div class="doc"><a href="{e(link)}">{e(title or path.name)}</a>'
                f'{post("/remove", ws, "remove", "link", name=path.name)}</div>')

    def upload(kind: str, label: str, accept: str, extra: str = "", **fields) -> str:
        return (f'<form method="post" action="/upload" enctype="multipart/form-data" class="stack up">'
                f'{hidden(ws=ws.id, kind=kind, **fields)}{extra}<input type="file" name="file" accept="{accept}" required>'
                f"<button>{e(label)}</button></form>")

    spec = ws.files("spec")
    parts = [switch, "<h3>1. Specification</h3>", "".join(doc(p) for p in spec) or "<p class='dim'>None yet.</p>",
             f"<details{'' if spec else ' open'}><summary>{'Replace' if spec else 'Upload'}</summary>{upload('spec', 'Upload specification', '.pdf,.txt')}</details>",
             f"<h3>2. Vendor bids <small>({len(ws.bids())} of {MAX_BIDS})</small></h3>"]
    for bid in ws.bids():
        path = next(p for p in ws.files("bids") if p.stem == bid)
        sheet = ws.datasheet(bid)
        parts.append(f'<div class="vendor"><b>{e(ws.vendor(bid))}</b>{doc(path, "Bid")}'
                     + (doc(sheet, "Data sheet") if sheet else f"<details><summary>+ data sheet</summary>{upload('datasheet', 'Upload data sheet', '.pdf,.txt', bid=bid)}</details>")
                     + "</div>")
    if len(ws.bids()) < MAX_BIDS:
        parts.append(f"<details{'' if ws.bids() else ' open'}><summary>+ Add a bid</summary>"
                     + upload("bid", "Upload bid", ".pdf,.txt", '<input name="vendor" placeholder="Vendor name (optional)">') + "</details>")
    pos = ws.files("po_schedule", (".csv",))
    parts += ["<h3>3. Purchase orders <small>(optional)</small></h3>", "".join(doc(p) for p in pos) or "<p class='dim'>Created when you choose a vendor.</p>",
              f"<details><summary>Upload CSV</summary>{upload('pos', 'Upload pos.csv', '.csv')}{upload('schedule', 'Upload schedule.csv', '.csv')}</details>"]
    return f'<aside>{"".join(parts)}</aside>'


def layout(ws: Workspace, projects: list[Workspace], tab: str, body: str, css: str, message: str = "", refresh: bool = False) -> str:
    tabs = "".join(f'<a class="{"on" if key == tab else ""}" href="{e(url(ws, key))}">{e(label)}</a>' for key, label in TABS)
    ask_bar = (
        f'<form method="post" action="/command" class="ask" id="askform">{hidden(ws=ws.id)}'
        '<input name="q" id="q" autocomplete="off" placeholder="Type or speak: Who excludes commissioning?  |  Award by 2027-03-15 within budget 1200000  |  go to delivery" required>'
        '<button type="button" id="mic" class="mic">🎤 Speak</button><span id="micnote" class="micnote"></span>'
        '<label class="auto"><input type="checkbox" id="autosend" checked> send when I stop</label>'
        '<button class="cta" name="mode" value="auto">Go</button>'
        '<button name="mode" value="ask">Ask</button><button name="mode" value="run">Run analysis</button></form>'
    )
    gmail_note = f'<div class="gmail {"on" if mail.configured() else ""}">{e(mail.status())}</div>'
    note = f'<section class="notice">{e(message)}</section>' if message else ""
    busy = f'<section class="notice">An analysis is running ({ws.seconds()}s). <a href="{e(url(ws, "run"))}">Watch it</a></section>' if ws.running() and tab != "run" else ""
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>{e(ws.settings['name'])} · Amber Award Desk</title><style>{css}</style>"
        + ('<meta http-equiv="refresh" content="4">' if refresh else "")
        + f'<header><b>Amber Award Desk</b>{ask_bar}</header>{gmail_note}<div class="shell">{sidebar(ws, projects)}'
        f'<main><nav class="tabs">{tabs}</nav>{note}{busy}{body}</main></div><script src="/voice.js"></script></html>'
    )


# ---------------------------------------------------------------- overview


def overview(ws: Workspace) -> str:
    run, s = Run(ws), ws.settings
    form = (
        f'<form method="post" action="/analyse" class="grid">{hidden(ws=ws.id)}'
        f'<label>Needed on site by<input type="date" name="need_by" value="{e(s.get("need_by") or "")}" required></label>'
        f'<label>Budget (same currency as the bids, optional)<input name="budget" inputmode="numeric" value="{e(int(s["budget"]) if s.get("budget") else "")}"></label>'
        f'<label>Order date assumed<input type="date" name="as_of" value="{e(s.get("as_of") or date.today().isoformat())}"></label>'
        f'<button class="cta">{"Run again" if run.job else "Run analysis"} &rarr;</button></form>'
        "<p class='dim'>Page text is sent to OpenAI to be read; results stay on this computer. A first run takes a few minutes.</p>"
    )
    head = f"<h1>{e(s['name'])}</h1>"
    if ws.running():
        rows, active = [], False
        for step_id, title in PHASES:
            status = run.status_of(step_id)
            if status == "done":
                cls, mark = "done", "&#10003;"
            elif not active:
                cls, mark, active = "now", '<i class="spin"></i>', True
            else:
                cls, mark = "", "&middot;"
            rows.append(f'<li class="{cls}"><span>{mark}</span><b>{e(title)}</b></li>')
        return head + card(f"Working… {ws.seconds()} seconds", f'<ol class="phases">{"".join(rows)}</ol>' + post("/stop", ws, "Stop", ""))
    problem = ""
    stopped = run.failure()
    if ws.failed():
        problem = card("The last run stopped", f"<p><b>{e(workspace.friendly(ws.log_tail()))}</b></p>"
                       f"<details><summary>Technical details</summary><pre>{e(ws.log_tail())}</pre></details>", "notice")
    elif stopped:
        why = str((stopped["payload"] or {}).get("why", "")) if isinstance(stopped["payload"], dict) else ""
        problem = card("A step could not finish", f"<p><b>{e(workspace.friendly(why))}</b></p>"
                       f"<details><summary>Technical details</summary><pre>{e(why)}</pre></details>"
                       "<p>Fix the cause above, then press Run analysis again below.</p>", "notice")
    elif run.job and run.job["status"] in ("running", "planning"):
        problem = card("The last run was interrupted", "<p>It can continue from where it stopped, without repeating finished work.</p>" + post("/resume", ws, "Resume", "cta"), "notice")
    if not run.ready:
        todo = []
        if not ws.files("spec"):
            todo.append("Upload a specification (left).")
        if not ws.bids():
            todo.append("Upload one to five vendor bids (left), each with its data sheet if you have it.")
        steps = "".join(f"<li>{e(t)}</li>" for t in todo)
        return head + problem + (card("Before you start", f"<ul>{steps}</ul>") if todo else "") + card("Run the analysis", form)
    rows = run.bids["repriced"]
    left_out = "".join(f"<li>{e(ws.vendor(s['bid']))}: {e(s['reason'])}</li>" for s in run.bids.get("skipped", []))
    if left_out:
        problem += card("Some bids were left out of the comparison", f"<ul>{left_out}</ul>", "notice")
    low_quote = min(rows, key=lambda r: r["quoted"])
    low_fair = min(rows, key=lambda r: r["leveled_total"])
    checked = {b: sum(1 for r in rep["results"] if r["verdict"] in ("deviates", "missing")) for b, rep in run.reports.items()}
    cleanest = min(checked, key=checked.get) if checked else None

    def stat(label, bid, value):
        return f'<div class="stat"><small>{e(label)}</small><b>{e(ws.vendor(bid))}</b><span>{e(value)}</span></div>'

    stats = stat("Lowest quote", low_quote["bid"], money(low_quote["quoted"])) + stat("Lowest after adding missing items", low_fair["bid"], money(low_fair["leveled_total"]))
    if cleanest:
        stats += stat("Fewest specification problems", cleanest, f"{checked[cleanest]} problems")
    conflicts = sum(1 for f in run.findings if f["type"] == "conflict")
    state = "Waiting for your decision" if run.decision() else ("Reviewed" if run.status_of("step-8-report") == "done" else "In progress")
    summary = (f'<div class="stats">{stats}</div><p>{pill(state, "warn" if run.decision() else "ok")} {conflicts} conflicts found.</p>'
               f'<p><a class="cta" href="{e(url(ws, "compare"))}">Compare the bids</a> <a href="{e(url(ws, "decide"))}">Go to the decision</a></p>')
    return head + problem + card("Results", summary) + card("Change the inputs and run again", form)


# ----------------------------------------------------------------- compare


def _assumptions(ws: Workspace) -> list[dict]:
    folder = ROOT / "agents" / "bid_leveler" / "assumptions"
    path = folder / f"{ws.settings['equipment']}.yaml"
    return pricing.load_assumptions(path if path.exists() else folder / "assumptions.yaml")


def what_if(run: Run, rules: list[dict], changes: dict[str, float]) -> list[dict]:
    """Re-price the saved bid mapping with the person's own percentages (code only)."""
    matrix = run.bids.get("matrix", {})
    required = {r["row_id"] for r in run.bids.get("checklist", []) if r.get("required", True)}
    adjusted = [{**a, "amount": changes[a["row_id"]]} if a["row_id"] in changes else a for a in rules]
    quoted = {r["bid"]: r["quoted"] for r in run.bids["repriced"]}
    bids = [{"bid_id": b, "quoted_price": quoted[b], "rows": {k: v for k, v in matrix.get(b, {}).items() if k in required}} for b in quoted]
    return pricing.level_bids(bids, [a for a in adjusted if a["row_id"] in required])


def compare(ws: Workspace, query: dict) -> str:
    run = Run(ws)
    if not run.ready:
        return _empty(ws, "Compare bids")
    rules = _assumptions(ws)
    left_out = "".join(f"<li>{e(ws.vendor(s['bid']))}: {e(s['reason'])}</li>" for s in run.bids.get("skipped", []))
    skipped_note = card("Left out of this comparison", f"<ul>{left_out}</ul>", "notice") if left_out else ""
    changes = {}
    for key, value in query.items():
        if key.startswith("a_") and value.strip():
            changes[key[2:]] = min(max(float(value), 0.0), 100.0)
    saved = run.bids["repriced"]
    shown = what_if(run, rules, changes) if changes and run.bids.get("matrix") else saved
    order = sorted(shown, key=lambda r: r["leveled_total"])
    budget = ws.settings.get("budget")
    scale = max([r["leveled_total"] for r in order] + [budget or 0]) * 1.05
    body = []
    for rank, r in enumerate(order, 1):
        extra = r["leveled_total"] - r["quoted"]
        over = ""
        if budget:
            gap = r["leveled_total"] - budget
            over = pill(f"{money(gap)} over budget", "bad") if gap > 0 else pill("within budget", "ok")
        bar = (f'<div class="bar"><i style="width:{100 * r["quoted"] / scale:.1f}%"></i><i class="extra" style="width:{100 * extra / scale:.1f}%"></i>'
               + (f'<u style="left:{100 * budget / scale:.1f}%"></u>' if budget else "") + "</div>")
        body.append(f'<div class="row"><div class="rank">{rank}</div><div class="grow"><b>{e(ws.vendor(r["bid"]))}</b> {over}'
                    f'<div class="dim">quoted {money(r["quoted"])} + missing items {money(extra)} = <b>{money(r["leveled_total"])}</b></div>{bar}</div></div>')
    labels = {r["row_id"]: r["label"] for r in run.bids.get("checklist", [])}
    seen: dict[str, dict] = {}
    for a in rules:
        if a["row_id"] in labels and a.get("amount_type", "percent_of_equipment").startswith("percent"):
            seen.setdefault(a["row_id"], a)
    inputs = "".join(f'<label>{e(labels[k])} (%)<input name="a_{e(k)}" inputmode="decimal" value="{changes.get(k, a["amount"]):g}"></label>' for k, a in seen.items())
    tuner = (f'<p class="dim">These percentages are assumptions, not vendor prices. Change them and see whether the order changes.</p>'
             f'<form method="get" action="/" class="grid">{hidden(ws=ws.id, tab="compare")}{inputs}<button class="cta">Recalculate</button></form>'
             + (f'<p><a href="{e(url(ws, "compare"))}">Back to the original assumptions</a></p>' if changes else ""))
    flags = flags_for(ws, run)
    todo = [f for f in flags if f.id not in ws.settings.get("triage", {})]
    invite = card("", f'<p><b>{len(flags)} red flags</b> were found across these bids ({len(todo)} not reviewed yet). '
                      f'<a class="cta" href="{e(url(ws, "review"))}">Review them one by one &rarr;</a></p>') if flags else ""
    return ("<h1>Compare bids</h1>" + skipped_note + invite
            + card("Ranked by fair price" + (" (your assumptions)" if changes else ""), "".join(body)
                   + f'<p><a href="/export?{e(urlencode({"ws": ws.id}))}">Download comparison (CSV)</a></p>')
            + card("What if the missing items cost more or less?", tuner)
            + _matrix(ws, run, [r["bid"] for r in order]))


def _matrix(ws: Workspace, run: Run, bids: list[str]) -> str:
    matrix = run.bids.get("matrix", {})
    if not matrix:
        return ""
    look = {"included": ("✓ Included", "ok"), "excluded": ("✕ Left out", "bad"), "unclear": ("? Unclear", "warn"), "conflicting": ("! Conflicting", "bad")}

    def line(row: dict) -> str:
        cells = []
        statuses = set()
        for bid in bids:
            result = matrix.get(bid, {}).get(row["row_id"])
            if not result:
                cells.append("<td></td>")
                continue
            statuses.add(result["status"])
            word, tone = look[result["status"]]
            ev = next((x for x in result.get("evidence", []) if x.get("quote")), None)
            detail = f"<details><summary>why</summary>{quote_html(ws, ev)}</details>" if ev else "<small class='dim'>not mentioned</small>"
            cells.append(f"<td>{pill(word, tone)}{detail}</td>")
        differs = ' class="differs"' if len(statuses) > 1 else ""
        return f"<tr{differs}><th>{e(row['label'])}</th>{''.join(cells)}</tr>"

    head = "<tr><th>Scope item</th>" + "".join(f"<th>{e(ws.vendor(b))}</th>" for b in bids) + "</tr>"
    base = [r for r in run.bids["checklist"] if r.get("source") != "spec"]
    spec = [r for r in run.bids["checklist"] if r.get("source") == "spec"]
    extra = f"<details><summary>{len(spec)} more rows taken from your specification</summary><table class='matrix'>{head}{''.join(map(line, spec))}</table></details>" if spec else ""
    return card("What each vendor includes (highlighted rows are where they differ)", f"<table class='matrix'>{head}{''.join(map(line, base))}</table>{extra}")


def export_csv(ws: Workspace) -> str:
    run = Run(ws)
    if not run.ready:
        raise ValueError("nothing to export yet")
    out = io.StringIO()
    writer = csv.writer(out)
    bids = [r["bid"] for r in run.bids["repriced"]]
    safe = lambda text: "'" + text if str(text)[:1] in "=+-@" else text  # no spreadsheet formulas
    writer.writerow(["item", *[safe(ws.vendor(b)) for b in bids]])
    writer.writerow(["quoted", *[r["quoted"] for r in run.bids["repriced"]]])
    writer.writerow(["fair price", *[r["leveled_total"] for r in run.bids["repriced"]]])
    for row in run.bids.get("checklist", []):
        writer.writerow([safe(row["label"]), *[run.bids.get("matrix", {}).get(b, {}).get(row["row_id"], {}).get("status", "") for b in bids]])
    return out.getvalue()


def _empty(ws: Workspace, title: str) -> str:
    return f"<h1>{e(title)}</h1>" + card("", f'<p>No results yet. <a href="{e(url(ws, "run"))}">Run the analysis</a> first.</p>')


# ------------------------------------------------------------ red flag review


class Flag:
    def __init__(self, id: str, bid: str, kind: str, severity: str, title: str, why: str, evidence: list[dict]) -> None:
        self.id, self.bid, self.kind, self.severity, self.title, self.why, self.evidence = id, bid, kind, severity, title, why, evidence


_ORDER = {"high": 0, "medium": 1, "low": 2}
_WHY = {
    "exclusion": "The vendor leaves this out of the price, so you would pay for it separately.",
    "deviation": "This is worse than what the specification or the standard terms ask for.",
    "risk": "This could cost you money or time later.",
    "info": "Worth knowing before you choose.",
}


def _plain(text: str) -> str:
    text = re.sub(r"^bid[A-Z]: ", "", text)
    text = re.sub(r"^\[[a-z, ]+\] ", "", text)
    return text[:240]


def flags_for(ws: Workspace, run: Run) -> list[Flag]:
    """Every red flag, vendor by vendor (leading bid first), worst first."""
    out: list[Flag] = []
    for bid in run.bids.get("ranking_after", []):
        mine: list[Flag] = []
        seen: set[str] = set()
        for f in run.findings:
            if f.get("vendor") != bid or f.get("specialist") != "bid_leveler" or f.get("rank") is not None or f["type"] == "conflict":
                continue
            ev = [x for x in f.get("evidence", []) if x.get("quote")]
            key = (ev[0]["quote"][:80] if ev else f["summary"]).lower()
            if key in seen:
                continue
            seen.add(key)
            severity = "high" if f["type"] in ("exclusion", "deviation") else "medium" if f["type"] == "risk" else "low"
            mine.append(Flag(f["finding_id"], bid, "bid", severity, _plain(f["summary"]), _WHY.get(f["type"], ""), ev[:1]))
        report = run.reports.get(bid)
        if report:
            reqs = {q["req_id"]: q for q in report["requirements"]}
            for r in report["results"]:
                if r["verdict"] == "complies":
                    continue
                q = reqs[r["req_id"]]
                word = {"deviates": "does not meet", "missing": "is missing", "unclear": "needs your judgement"}[r["verdict"]]
                evidence = [q["spec_evidence"]] + ([r["submittal_evidence"]] if r.get("submittal_evidence") else [])
                mine.append(Flag(f"{bid}-{r['req_id']}", bid, "spec", "high" if r["verdict"] != "unclear" else "medium",
                                 f"Specification: {q['text']} ({word})", r["explanation"], evidence))
        out += sorted(mine, key=lambda f: _ORDER[f.severity])
    return out


def with_context(ws: Workspace, ev: dict) -> dict:
    """A quote that starts mid-sentence gets the line before it, so it reads on its own."""
    quote = ev.get("quote", "")
    if not quote[:1].islower():
        return ev
    try:
        store = DocStore(str(ws.project))
        doc = store.ingest(str(ws.find(ev["doc_id"])))
        found = verify(Evidence(doc_id=doc, page=ev["page"], quote=quote), store)
        text = store.get_page(doc, ev["page"])
        if not found.span:
            return ev
        before = [x.strip() for x in text[: found.span[0]].splitlines() if x.strip()]
        if not before:
            return ev
        longer = " ".join([before[-1], text[found.span[0] : found.span[1]]])
        return {**ev, "quote": " ".join(longer.split())}
    except Exception:
        return ev


_CHOICES = [("accept", "✓ Acceptable risk", ""), ("ask", "? Ask the vendor", ""), ("deal", "✕ Deal-breaker", "bad")]


def review(ws: Workspace, index: int) -> str:
    run = Run(ws)
    if not run.ready:
        return _empty(ws, "Review flags")
    flags = flags_for(ws, run)
    triage = ws.settings.get("triage", {})
    if not flags:
        return "<h1>Review flags</h1>" + card("", "<p>No red flags were found.</p>")
    if index >= len(flags):
        rows = []
        for bid in run.bids["ranking_after"]:
            mine = [f for f in flags if f.bid == bid]
            count = lambda c: sum(1 for f in mine if triage.get(f.id) == c)
            deal = count("deal")
            rows.append(f"<tr><td><b>{e(ws.vendor(bid))}</b></td><td>{count('accept')}</td><td>{count('ask')}</td>"
                        f"<td>{pill(str(deal) + ' deal-breaker' + ('s' if deal != 1 else ''), 'bad') if deal else '0'}</td>"
                        f"<td>{sum(1 for f in mine if f.id not in triage)}</td></tr>")
        done = (f'<table><tr><th>Vendor</th><th>Acceptable</th><th>To ask</th><th>Deal-breakers</th><th>Not reviewed</th></tr>{"".join(rows)}</table>'
                f'<p><a class="cta" href="{e(url(ws, "decide"))}">Go to the decision &rarr;</a> <a href="{e(url(ws, "review", i=0))}">Start the review again</a></p>')
        return "<h1>Review complete</h1>" + card("What you decided", done, "done")
    f = flags[index]
    mine = [x for x in flags if x.bid == f.bid]
    position = mine.index(f) + 1
    percent = int(100 * index / len(flags))
    chosen = triage.get(f.id)
    evidence = "".join(
        f"<div><small>{e('The specification says' if f.kind == 'spec' and n == 0 else 'The vendor wrote' if f.kind == 'spec' else 'The bid says')}</small>{quote_html(ws, with_context(ws, ev))}</div>"
        for n, ev in enumerate(f.evidence)
    ) or "<p class='dim'>No quote: the vendor does not mention it.</p>"
    buttons = "".join(
        f'<form method="post" action="/triage">{hidden(ws=ws.id, flag=f.id, choice=value, next=index + 1)}'
        f'<button class="{"cta" if chosen == value else tone}">{e(label)}</button></form>'
        for value, label, tone in _CHOICES
    )
    back = f'<a href="{e(url(ws, "review", i=index - 1))}">&larr; Back</a>' if index else ""
    skip = f'<a href="{e(url(ws, "review", i=index + 1))}">Skip &rarr;</a>'
    tone = {"high": "bad", "medium": "warn", "low": ""}[f.severity]
    return (
        f'<h1>Review flags</h1><div class="progress"><i style="width:{percent}%"></i></div>'
        f'<p class="dim">{e(ws.vendor(f.bid))}: flag {position} of {len(mine)} &middot; overall {index + 1} of {len(flags)}</p>'
        + card("", f'<p>{pill({"high": "serious", "medium": "worth checking", "low": "for information"}[f.severity], tone)} '
                   f'{pill("specification" if f.kind == "spec" else "bid wording")}</p><h2>{e(f.title)}</h2>'
                   f'<p>{e(f.why)}</p><div class="two">{evidence}</div>'
                   f'<h3>What do you want to do about it?</h3><div class="choices">{buttons}</div><p>{back} &nbsp; {skip}</p>'
                   + (f"<p class='dim'>You marked this: {e(dict((v, l) for v, l, _ in _CHOICES)[chosen])}</p>" if chosen else ""))
    )


# ------------------------------------------------------------------- specs


def specs(ws: Workspace) -> str:
    run = Run(ws)
    unchecked = "".join(f"<li>{e(f['summary'])}</li>" for f in run.findings if f["finding_id"].endswith("-unchecked"))
    unchecked_card = card("Could not be checked", f"<ul>{unchecked}</ul>", "notice") if unchecked else ""
    if not run.reports:
        note = unchecked_card or "<p>No data sheet was checked. Add a data sheet to the leading bids and run again.</p>"
        return ("<h1>Spec check</h1>" + card("", note)) if run.ready else _empty(ws, "Spec check")
    blocks = []
    for bid, report in run.reports.items():
        reqs = {q["req_id"]: q for q in report["requirements"]}
        s = report["summary"]

        def item(r: dict) -> str:
            word, tone = {"deviates": ("Does not meet", "bad"), "missing": ("Missing", "bad"), "unclear": ("Needs your judgement", "warn"), "complies": ("Meets", "ok")}[r["verdict"]]
            q = reqs[r["req_id"]]
            return (f'<div class="check"><p>{pill(word, tone)} <b>{e(q["text"])}</b></p><div class="two">'
                    f'<div><small>The specification says</small>{quote_html(ws, q["spec_evidence"])}</div>'
                    f'<div><small>The vendor says</small>{quote_html(ws, r["submittal_evidence"], "Not mentioned anywhere.")}</div></div>'
                    f'<p class="dim">{e(r["explanation"])}</p></div>')

        bad = [r for r in report["results"] if r["verdict"] != "complies"]
        good = [r for r in report["results"] if r["verdict"] == "complies"]
        blocks.append(card(ws.vendor(bid), f'<p>{pill(str(s["deviates"] + s["missing"]) + " problems", "bad")} {pill(str(s["unclear"]) + " need judgement", "warn")} {pill(str(s["complies"]) + " met", "ok")}</p>'
                           + "".join(map(item, bad)) + f"<details><summary>Show the {len(good)} met requirements</summary>{''.join(map(item, good))}</details>"))
    unchecked = [ws.vendor(b) for b in run.bids.get("ranking_after", []) if b not in run.reports]
    if unchecked:
        blocks.append(card("Not checked", f"<p class='dim'>{e(', '.join(unchecked))}: only the two leading bids that have a data sheet are checked.</p>"))
    return "<h1>Does the equipment meet the specification?</h1>" + unchecked_card + "".join(blocks)


# ------------------------------------------------------------------ decide


def award_letter(ws: Workspace, run: Run, bid: str) -> tuple[str, str]:
    row = next(r for r in run.bids["repriced"] if r["bid"] == bid)
    triage = ws.settings.get("triage", {})
    open_items = run.problems(bid) + [f.title for f in flags_for(ws, run) if f.bid == bid and triage.get(f.id) in ("ask", "deal")]
    lines = [f"Dear {ws.vendor(bid)},", "",
             f"Following our review of your offer for the {EQUIPMENT[ws.settings['equipment']]} package, we intend to proceed with you.",
             f"Your quoted price: {money(row['quoted'])}.",
             f"Equipment is needed on site by {day(ws.settings['need_by'])}."]
    if open_items:
        lines += ["", "Before any order can be placed, please resolve and confirm in writing:"] + [f"{n}. {x}" for n, x in enumerate(open_items, 1)]
    lines += ["", "This message is not a purchase order and does not authorize any cost.", "", "Kind regards"]
    return f"Intent to award: {EQUIPMENT[ws.settings['equipment']]}", "\n".join(lines)


def decide(ws: Workspace) -> str:
    run = Run(ws)
    if not run.ready:
        return _empty(ws, "Decide & email")
    s = ws.settings
    chosen = s.get("chosen")
    order = date.fromisoformat(s.get("as_of") or date.today().isoformat())
    cards = []
    ranked = sorted(run.bids["repriced"], key=lambda r: r["leveled_total"])
    for r in ranked:
        bid = r["bid"]
        problems = run.problems(bid)
        lead = run.lead_days(bid)
        facts = [f"Fair price <b>{money(r['leveled_total'])}</b>"]
        if s.get("budget") and r["leveled_total"] > s["budget"]:
            facts.append(pill("over budget", "bad"))
        if lead:
            arrives = order + timedelta(days=lead)
            late = arrives > date.fromisoformat(s["need_by"])
            facts.append(pill(f"arrives {day(arrives)}" + (" (late)" if late else ""), "bad" if late else "ok"))
        if bid not in run.reports:
            facts.append(pill("data sheet not checked", "warn"))
        items = "".join(f"<li>{e(x)}</li>" for x in problems) or "<li class='dim'>No blocking problem found.</li>"
        default_ship = (order + timedelta(days=lead)).isoformat() if lead else s["need_by"]
        action = ""
        if not chosen and not ws.running():
            action = (f'<form method="post" action="/choose" class="grid">{hidden(ws=ws.id, bid=bid)}'
                      '<label>Vendor email (optional)<input type="email" name="email" placeholder="sales@vendor.com"></label>'
                      f'<label>Promised ship date<input type="date" name="ship" value="{e(default_ship)}" required></label>'
                      + ('<label class="check-box"><input type="checkbox" name="accept" required> I have read the problems above</label>' if problems else "")
                      + f'<button class="cta">Choose {e(ws.vendor(bid))}</button></form>')
        breakers = sum(1 for f in flags_for(ws, run) if f.bid == bid and s.get("triage", {}).get(f.id) == "deal")
        if breakers:
            facts.append(pill(f"you marked {breakers} deal-breaker{'s' if breakers != 1 else ''}", "bad"))
        mine = " chosen" if chosen == bid else ""
        cards.append(f'<section class="option{mine}"><h2>{e(ws.vendor(bid))} {pill("your choice", "ok") if mine else ""}</h2><p>{" ".join(facts)}</p>'
                     f"<details{' open' if len(problems) <= 4 else ''}><summary>{len(problems)} things to resolve</summary><ul>{items}</ul></details>{action}</section>")
    top = "<h1>Decide &amp; email</h1><p class='lead'>The assistant lays out the options. You choose; nothing is sent until you press Send in your own Gmail.</p>"
    if chosen:
        subject, body = award_letter(ws, run, chosen)
        email = s.get("vendor_emails", {}).get(chosen, "")
        top += card(f"Letter to {ws.vendor(chosen)}", f"<pre>{e(body)}</pre><p>{send_box(ws, email, subject, body)} "
                    f'<a href="{e(url(ws, "delivery"))}">Track the delivery &rarr;</a></p>{post("/unchoose", ws, "Change my choice", "link")}', "done")
    questions = []
    for bid, asked in sorted(run.bids.get("clarification_questions", {}).items()):
        if not asked:
            continue
        email = s.get("vendor_emails", {}).get(bid, "")
        marked = [f.title for f in flags_for(ws, run) if f.bid == bid and ws.settings.get("triage", {}).get(f.id) == "ask"]
        asked = list(asked) + [f"You flagged: {t}" for t in marked]
        body = "\n".join([f"Dear {ws.vendor(bid)},", "", "Please clarify the following points in your offer:", ""] + [f"{n}. {q}" for n, q in enumerate(asked[:12], 1)] + ["", "Kind regards"])
        questions.append(f"<details><summary>{e(ws.vendor(bid))}: {len(asked)} questions</summary><pre>{e(body)}</pre><p>{send_box(ws, email, 'Clarification on your bid', body, 'Approve and send these questions')}</p></details>")
    return top + "".join(cards) + card("Ask the vendors first", "".join(questions) or "<p class='dim'>No questions.</p>")


# ---------------------------------------------------------------- delivery


def delivery(ws: Workspace) -> str:
    head = "<h1>Delivery tracking</h1>"
    files = [p for p in ws.files("po_schedule", (".csv",)) if p.name == "pos.csv"]
    if not files:
        return head + card("", f'<p>No purchase order yet. <a href="{e(url(ws, "decide"))}">Choose a vendor</a> or upload pos.csv on the left.</p>')
    rows = list(csv.DictReader(io.StringIO(files[0].read_text(encoding="utf-8-sig"))))
    table = "".join(f"<tr><td>{e(r.get('po_id', ''))}</td><td>{e(r.get('item', ''))}</td><td>{e(r.get('vendor', ''))}</td>"
                    f"<td>{e(r.get('promised_ship_date', ''))}</td><td>{e(r.get('need_by', ''))}</td></tr>" for r in rows)
    orders = card("Orders being watched", f"<table><tr><th>Order</th><th>Item</th><th>Vendor</th><th>Ships</th><th>Needed</th></tr>{table}</table>")
    job = ws.settings.get("delivery_job")
    if not job:
        return head + orders + card("", post("/track-start", ws, "Start tracking", "cta"))
    dog = Watchdog(str(ws.project), ws.db, ws.actions_log)
    try:
        envelope = dog.envelope(job)
    except KeyError:
        return head + orders + card("", post("/track-start", ws, "Start tracking", "cta"))
    finally:
        pass
    now = envelope.result["sim_time"]
    skip = "".join(post("/track-advance", ws, f"+{n} day{'s' if n > 1 else ''}", "", days=n) for n in (1, 3, 7))
    options = "".join(f'<option value="{e(r.get("po_id", ""))}">{e(r.get("po_id", ""))} · {e(r.get("vendor", ""))}</option>' for r in rows)
    event = (f'<form method="post" action="/track-event" class="grid">{hidden(ws=ws.id)}<label>Order<select name="po">{options}</select></label>'
             '<label>What happened<select name="type"><option value="ship_date_change">The ship date moved</option>'
             '<option value="vendor_reply">The vendor replied</option><option value="milestone_missed">A factory milestone was missed</option></select></label>'
             '<label>New ship date (if moved)<input type="date" name="new_ship_date"></label>'
             '<label>What the vendor wrote<input name="text" maxlength="400" placeholder="Our factory slot moved."></label>'
             '<button class="cta">Report it today</button></form>')
    clock = card(f"Simulated today: {day(now)}", f"<p>Move time forward and watch the assistant react.</p>{skip}", "decide")
    risks = "".join(f"<li><b>{e(r['summary'])}</b></li>" for r in envelope.result["risks"]) or "<li class='dim'>No problems today.</li>"
    messages = []
    for m in reversed(envelope.result["outbox"]):
        subject, body = m["subject"], m["body"].split("\nRecords used:")[0].strip()
        if m["status"] == "awaiting_approval":
            label = "Approve and send from Gmail" if mail.configured() else "Approve"
            buttons = (post("/track-answer", ws, label, "cta", approval_id=m["approval_id"], decision="approved", send="1")
                       + post("/track-answer", ws, "Reject", "", approval_id=m["approval_id"], decision="rejected"))
            state = pill("needs your approval", "warn")
        elif m["status"] == "rejected":
            buttons, state = "", pill("rejected", "bad")
        else:
            to = mail.approver() if m["to"] == "project-manager" else ws.settings.get("vendor_emails", {}).get(ws.settings.get("chosen") or "", "")
            buttons, state = send_box(ws, to, subject, body, back="delivery"), pill("approved", "ok")
        messages.append(f'<div class="check"><p>{state} <b>{e(ACTIONS.get(m["step"], m["step"]))}</b> &rarr; {e(m["to"])} <span class="dim">{day(m["sim_date"])}</span></p>'
                        f"<details><summary>{e(subject)}</summary><pre>{e(m['body'])}</pre></details>{buttons}</div>")
    return (head + orders + clock + card("Tell it what happened", event) + card("Problems right now", f"<ul>{risks}</ul>")
            + card("Messages it prepared", "".join(messages) or "<p class='dim'>None yet. Move time forward a few days.</p>"))


# ----------------------------------------------------------------- answers


def answers(ws: Workspace) -> str:
    history = ws.settings.get("answers", [])
    if not history:
        return "<h1>Answers</h1>" + card("", "<p>Type a question in the bar at the top. Every answer comes with quotes checked against your documents.</p>")
    blocks = []
    for item in reversed(history):
        cites = "".join(quote_html(ws, c) for c in item["citations"])
        tone = pill("backed by quotes", "ok") if item["supported"] else pill("not found", "warn")
        dropped = f"<p class='dim'>{item['rejected']} quote(s) from the model failed the check and were removed.</p>" if item["rejected"] else ""
        say = f'<button type="button" class="link" data-say="{e(item["answer"])}">🔊 Read aloud</button>'
        blocks.append(card(item["question"], f"<p>{tone} {say}</p><p>{e(item['answer'])}</p>{cites}{dropped}"))
    return "<h1>Answers</h1>" + "".join(blocks)


# --------------------------------------------------------------- documents


def document(ws: Workspace, doc: str, number: int, quoted: str) -> str:
    path = ws.find(doc)
    store = DocStore(str(ws.project))
    doc_id = store.ingest(str(path))
    total = store.page_count(doc_id)
    text = store.get_page(doc_id, number)
    shown, note = e(text), ""
    if quoted:
        found = verify(Evidence(doc_id=doc_id, page=number, quote=quoted), store)
        if found.span:
            a, b = found.span
            shown = f"{e(text[:a])}<mark>{e(text[a:b])}</mark>{e(text[b:])}"
        else:
            note = card("", "The quote was NOT found on this page.", "notice")
    pages = " ".join(f"<b>{n}</b>" if n == number else f'<a href="/page?{e(urlencode({"ws": ws.id, "doc": doc, "page": n}))}">{n}</a>' for n in range(1, total + 1))
    return f"<h1>{e(doc_id)}</h1><p>Page: {pages}</p>{note}" + card("", f"<pre>{shown}</pre>")

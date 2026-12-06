"""Local web workspace: projects, uploads, questions, analysis, decisions.

Run from the repo folder:  python -m ui.app      (http://127.0.0.1:8765)

Standard library server, listening on this machine only. This system never
sends email itself: it prepares a Gmail compose window the person sends.
"""
from __future__ import annotations

import csv
import io
import re
import os
import sys
import threading
from pathlib import Path
import time
from datetime import date, datetime, timezone
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from dotenv import load_dotenv

from agents.watchdog.service import Watchdog
from ui import ask, mail, views, workspace
from ui.workspace import Workspace

MAX_BODY = 20 * 1024 * 1024
ROOT_UI = Path(__file__).resolve().parent
_WRITE_LOCK = threading.Lock()

CSS = """
:root{color-scheme:light;--bg:#f4f6fa;--card:#fff;--ink:#16202e;--dim:#5b6778;--line:#dde3ec;--accent:#1d5bd6;--bad:#b3261e;--warn:#9a5b00;--ok:#177245}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,sans-serif}a{color:var(--accent)}
header{background:#101b33;color:#fff;padding:12px 22px;display:flex;gap:22px;align-items:center;position:sticky;top:0;z-index:2}header b{font-size:17px;white-space:nowrap}
.ask{display:flex;gap:8px;flex:1;margin:0}.ask input{flex:1;min-width:200px}
.shell{display:flex;align-items:flex-start}aside{width:290px;flex:none;background:#fff;border-right:1px solid var(--line);padding:16px;min-height:calc(100vh - 62px)}
main{flex:1;min-width:0;padding:20px 26px;max-width:1100px}
aside h3{font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--dim);margin:20px 0 6px}
.vendor{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin-bottom:8px}.doc{display:flex;justify-content:space-between;gap:8px;align-items:center}.doc a{overflow:hidden;text-overflow:ellipsis}
form{display:inline-block;margin:0 8px 6px 0}.stack{display:flex;flex-direction:column;gap:6px;margin:6px 0;width:100%}.up{background:#f6f8fc;border-radius:8px;padding:8px}
button,select,input,.cta{font:inherit;padding:8px 13px;border-radius:8px;border:1px solid #bcc7da;background:#fff;color:var(--ink);max-width:100%}
button{cursor:pointer;color:var(--accent);border-color:var(--accent)}.cta,button.cta{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600;text-decoration:none;display:inline-block}
button.link{border:0;background:none;color:var(--dim);padding:0;font-size:12px;text-decoration:underline}
.grid{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end;width:100%}.grid label{display:flex;flex-direction:column;gap:3px;font-size:13px;color:var(--dim)}.grid label.check-box{flex-direction:row;align-items:center;gap:8px}
.tabs{display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--line);margin-bottom:12px}.tabs a{padding:9px 14px;text-decoration:none;color:var(--dim);border-bottom:3px solid transparent}.tabs a.on{color:var(--accent);border-color:var(--accent);font-weight:600}
h1{font-size:24px;margin:8px 0 12px}h2{font-size:17px;margin:0 0 10px}.lead{color:#34415a}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin-bottom:16px;overflow-x:auto}
.notice{border-color:var(--warn);background:#fff8e8}.decide,.option.chosen,.done{border:2px solid var(--accent)}.done{border-color:var(--ok)}
table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;padding:8px 10px;border-top:1px solid var(--line)}th{font-weight:600;font-size:13px}
.matrix tr.differs{background:#fffaf0}.matrix th:first-child{width:24%}
blockquote{margin:4px 0;padding:6px 12px;border-left:4px solid #b9c6de;background:#f7f9fd;white-space:pre-wrap}
.pill{display:inline-block;border-radius:99px;padding:1px 10px;font-size:12px;font-weight:600;background:#e9edf5;white-space:nowrap}.pill.bad{background:#fdeceb;color:var(--bad)}.pill.warn{background:#fff2d8;color:var(--warn)}.pill.ok{background:#e4f5ec;color:var(--ok)}
.dim{color:var(--dim)}pre{white-space:pre-wrap;margin:6px 0;font:13px/1.5 ui-monospace,monospace}mark{background:#ffe58a}summary{cursor:pointer;color:var(--accent)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}.stat{border:1px solid var(--line);border-radius:10px;padding:12px}.stat small,.stat span{display:block;color:var(--dim)}.stat b{font-size:18px}
.row{display:flex;gap:14px;padding:10px 0;border-top:1px solid var(--line)}.grow{flex:1}.rank{width:32px;height:32px;border-radius:50%;background:#101b33;color:#fff;display:grid;place-items:center;font-weight:700;flex:none}
.bar{position:relative;display:flex;height:14px;background:#eef1f7;border-radius:6px;margin-top:6px}.bar i{background:#4a76c9}.bar i.extra{background:#f0a830}.bar u{position:absolute;top:-4px;bottom:-4px;width:3px;background:var(--bad)}
.check{border-top:1px solid var(--line);padding:10px 0}.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}.two small{color:var(--dim)}
.phases{list-style:none;padding:0}.phases li{display:flex;gap:12px;padding:8px 0;color:var(--dim)}.phases li>span{width:26px;height:26px;border-radius:50%;background:#e7ebf3;display:grid;place-items:center}.phases li.done,.phases li.now{color:var(--ink)}.phases li.done>span{background:var(--ok);color:#fff}
.spin{width:15px;height:15px;border:3px solid #b9c6de;border-top-color:var(--accent);border-radius:50%;animation:s 1s linear infinite}@keyframes s{to{transform:rotate(360deg)}}
.micnote{color:#ffd98a;font-size:12px;max-width:260px;line-height:1.2}.mic{color:#fff;border-color:#4b6cb7;background:#22345c}.mic.live{background:#b3261e;border-color:#b3261e}.ask .auto input{flex:none;padding:0;width:16px;height:16px;min-width:0}.auto{color:#bcd0ff;font-size:12px;display:flex;gap:4px;align-items:center;white-space:nowrap}
.gmail{background:#fff3d6;color:#7a4b00;font-size:12px;padding:4px 22px}.gmail.on{background:#e4f5ec;color:#126b3a}
.progress{height:8px;background:#e3e8f1;border-radius:6px;overflow:hidden;margin:8px 0}.progress i{display:block;height:100%;background:var(--accent)}
.choices{display:flex;gap:10px;flex-wrap:wrap;margin:6px 0}.choices button{padding:12px 20px;font-size:16px}.choices button.bad{color:var(--bad);border-color:var(--bad)}
.send{align-items:flex-end}.send input[type=email]{min-width:260px}
@media(max-width:860px){.shell{flex-direction:column}aside{width:100%;min-height:0}header{flex-wrap:wrap}}
"""


def _current(ident: str) -> Workspace:
    return Workspace(ident) if ident else workspace.ensure_sample()


def render(ws: Workspace, tab: str, query: dict, message: str = "") -> str:
    pages = {
        "run": views.overview, "specs": views.specs, "decide": views.decide,
        "delivery": views.delivery, "ask": views.answers,
    }
    tab = tab if tab in (*pages, "compare", "review") else "run"
    if tab == "compare":
        body = views.compare(ws, query)
    elif tab == "review":
        body = views.review(ws, max(0, int(query.get("i", "0") or 0)) if str(query.get("i", "0")).lstrip("-").isdigit() else 0)
    else:
        body = pages[tab](ws)
    return views.layout(ws, workspace.all_projects(), tab, body, CSS, message, refresh=tab == "run" and ws.running())


# ----------------------------------------------------------------- actions
# Each returns (tab, message) and may switch project by returning a third item.


_TABS = {"overview": "run", "compare": "compare", "comparison": "compare", "flag": "review", "flags": "review", "review": "review",
         "spec": "specs", "specification": "specs", "decide": "decide", "decision": "decide", "email": "decide",
         "delivery": "delivery", "tracking": "delivery", "answers": "ask"}
_RUN = re.compile(r"^(please )?(award|run|start|analy[sz]e|evaluate|level|compare the bids?)\b")
_NAV = re.compile(r"^(go to|open|show( me)?|take me to)( the)? (?P<where>[a-z ]+?)( tab| page| screen)?$")
_SKIP = re.compile(r"^(skip|advance|move|go)( ahead| forward)?( by)? (?P<n>\d{1,2}) days?$")
_REFUSE = re.compile(r"\b(approve|send|choose|select|accept|confirm|order|reject)\b")


def route(text: str) -> str:
    """What a typed or spoken line means: run, nav:<tab>, skip:<n>, stop, refuse or ask."""
    t = re.sub(r"[.!?]+$", "", text.lower().strip())
    nav = _NAV.match(t)
    if nav and nav.group("where").strip() in _TABS:
        return "nav:" + _TABS[nav.group("where").strip()]
    skip = _SKIP.match(t)
    if skip:
        return "skip:" + skip.group("n")
    if t in ("stop", "stop the analysis", "cancel"):
        return "stop"
    if _RUN.match(t) and not t.endswith("?"):
        return "run"
    if _REFUSE.match(t) and len(t.split()) <= 12:
        return "refuse"
    return "ask"


def do_command(ws: Workspace, form: dict):
    typed = form.get("q", "").strip()
    if not typed:
        raise ValueError("type something first")
    mode = form.get("mode")
    if mode == "auto":
        action = route(typed)
        if action.startswith("nav:"):
            return action[4:], ""
        if action.startswith("skip:"):
            return do_track_advance(ws, {"days": action[5:]})
        if action == "stop":
            return do_stop(ws, form)
        if action == "refuse":
            return "run", "For safety, approving, choosing and sending are never done by voice or by typing in this bar. Use the buttons on the Decide and Delivery tabs."
        mode = "run" if action == "run" else "ask"
    if mode == "run":
        ws.new_run(workspace.goal_text(ws, typed))
        return "run", ""
    item = ask.ask(ws, typed)
    ws.save(answers=(ws.settings.get("answers", []) + [item])[-10:])
    return "ask", ""


def do_analyse(ws: Workspace, form: dict):
    need = form.get("need_by", "")
    date.fromisoformat(need)
    as_of = form.get("as_of", "")
    if as_of:
        date.fromisoformat(as_of)
    budget = form.get("budget", "").replace(",", "").strip()
    ws.save(need_by=need, as_of=as_of, budget=float(budget) if budget else None)
    ws.new_run(workspace.goal_text(ws))
    return "run", ""


def do_stop(ws: Workspace, form: dict):
    ws.stop()
    return "run", "Stopped. Press Resume to continue where it left off."


def do_resume(ws: Workspace, form: dict):
    ws.start("resume")
    return "run", ""


def do_upload(ws: Workspace, form: dict):
    if ws.running():
        raise RuntimeError("wait for the analysis to finish, or press Stop, before changing documents")
    filename, content = form.get("file", ("", b""))
    path = ws.add_document(form.get("kind", ""), filename, content, form.get("bid", ""), form.get("vendor", ""))
    message = f"Added {filename} as {path.name}. Run the analysis again to include it."
    if form.get("kind") == "bid" and ws.price_of(path.stem) is None:
        message += " Warning: no total price could be found in this bid, so it will be left out of the price comparison. A bid needs a line such as 'TOTAL: 1,234,567'."
    return "run", message


def do_remove(ws: Workspace, form: dict):
    if ws.running():
        raise RuntimeError("wait for the analysis to finish, or press Stop, before changing documents")
    ws.remove_document(form.get("name", ""))
    return "run", "Removed. Run the analysis again to update the results."


def do_choose(ws: Workspace, form: dict):
    """Record the person's choice: purchase order draft, tracking, and the decision."""
    if ws.running():
        raise RuntimeError("wait for the analysis to finish first")
    run = views.Run(ws)
    bid = form.get("bid", "")
    row = next((r for r in run.bids.get("repriced", []) if r["bid"] == bid), None)
    if row is None:
        raise ValueError("unknown vendor")
    if run.problems(bid) and not form.get("accept"):
        raise ValueError("tick the box to confirm you have read the problems")
    ship = date.fromisoformat(form.get("ship", "")).isoformat()
    folder = ws.project / "po_schedule"
    folder.mkdir(parents=True, exist_ok=True)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow("po_id item vendor qty price currency promised_ship_date transit_days need_by status".split())
    writer.writerow(["PO-DRAFT-1", workspace.EQUIPMENT[ws.settings["equipment"]], ws.vendor(bid), 1, f"{row['quoted']:.0f}", "USD", ship, 0, ws.settings["need_by"], "open"])
    (folder / "pos.csv").write_text(out.getvalue(), encoding="utf-8")
    (folder / "schedule.csv").unlink(missing_ok=True)
    emails = {**ws.settings.get("vendor_emails", {})}
    if form.get("email", "").strip():
        emails[bid] = form["email"].strip()[:120]
    ws.save(chosen=bid, vendor_emails=emails, delivery_job=None)
    _start_tracking(ws)
    pending = run.decision()
    if pending:
        ws.start("approve", pending["approval_id"])
    return "decide", f"Recorded: you chose {ws.vendor(bid)}. The letter below is ready for you to send."


def do_unchoose(ws: Workspace, form: dict):
    ws.save(chosen=None)
    return "decide", "Choice cleared."


def _start_tracking(ws: Workspace) -> None:
    job = f"delivery-{ws.id}-{int(time.time() * 1000)}"
    dog = Watchdog(str(ws.project), ws.db, ws.actions_log)
    dog.load_schedule(job, "po_schedule", ws.settings.get("as_of") or date.today().isoformat())
    dog.advance_clock(job, 0)
    ws.save(delivery_job=job)


def do_track_start(ws: Workspace, form: dict):
    _start_tracking(ws)
    return "delivery", ""


def _dog(ws: Workspace) -> tuple[Watchdog, str]:
    job = ws.settings.get("delivery_job")
    if not job:
        raise ValueError("start tracking first")
    return Watchdog(str(ws.project), ws.db, ws.actions_log), job


def do_track_advance(ws: Workspace, form: dict):
    days = int(form.get("days", "1"))
    if not 0 <= days <= 60:
        raise ValueError("days must be between 0 and 60")
    dog, job = _dog(ws)
    dog.advance_clock(job, days)
    return "delivery", ""


def do_track_event(ws: Workspace, form: dict):
    dog, job = _dog(ws)
    now = dog.envelope(job).result["sim_time"]
    kind = form.get("type", "")
    if kind not in ("ship_date_change", "vendor_reply", "milestone_missed"):
        raise ValueError("unknown event")
    payload = {"text": form.get("text", "").strip()[:400] or kind.replace("_", " ")}
    if kind == "ship_date_change":
        if not form.get("new_ship_date"):
            raise ValueError("give the new ship date")
        payload["new_ship_date"] = date.fromisoformat(form["new_ship_date"]).isoformat()
    if kind == "milestone_missed":
        payload["milestone"] = payload["text"]
    dog.ingest_event(job, {"event_id": f"ui-{int(time.time() * 1000)}", "sim_time": now, "type": kind, "po": form.get("po", ""), "payload": payload})
    dog.advance_clock(job, 0)
    return "delivery", "Noted. See what the assistant prepared below."


def do_track_answer(ws: Workspace, form: dict):
    if form.get("decision") not in ("approved", "rejected"):
        raise ValueError("unknown decision")
    dog, job = _dog(ws)
    approval = dog.box.store.get_approval(form.get("approval_id", ""))
    if approval is None or approval["job_id"] != job:
        raise KeyError("no such approval")
    if approval["status"] != "pending":
        raise ValueError(f"already {approval['status']}")
    now = datetime.now(timezone.utc).isoformat()
    dog.box.store.save_approval({**approval, "status": form["decision"], "decided_by": "web user", "decided_at": now})
    dog.box.sync(job)
    dog.log.log("approval_decided", job, {"actor": "human", "decision": form["decision"]})
    if form["decision"] != "approved":
        return "delivery", "Rejected."
    if form.get("send") and mail.configured():
        payload = approval["payload"] if isinstance(approval["payload"], dict) else {}
        recipient = mail.approver() if payload.get("to") == "project-manager" else ws.settings.get("vendor_emails", {}).get(ws.settings.get("chosen") or "", "")
        if not recipient:
            return "delivery", "Approved. Add the vendor's email on the Decide tab, then send it from here."
        body = str(payload.get("body", "")).split("\nRecords used:")[0]
        entry = mail.send(ws.path, recipient, str(payload.get("subject", "")), body)
        return "delivery", f"Approved and sent to {entry['to']}."
    return "delivery", "Approved. Send it with the button below."


def do_triage(ws: Workspace, form: dict):
    choice = form.get("choice", "")
    if choice not in ("accept", "ask", "deal"):
        raise ValueError("unknown choice")
    run = views.Run(ws)
    known = {f.id for f in views.flags_for(ws, run)}
    if form.get("flag") not in known:
        raise ValueError("unknown flag")
    triage = {**ws.settings.get("triage", {}), form["flag"]: choice}
    ws.save(triage=triage)
    return "review&i=" + str(max(0, int(form.get("next", "0") or 0))), ""


def do_send(ws: Workspace, form: dict):
    entry = mail.send(ws.path, form.get("to", ""), form.get("subject", ""), form.get("body", ""))
    return form.get("back", "decide"), f"Sent to {entry['to']}" + (f" (meant for {entry['meant_for']})" if entry["to"] != entry["meant_for"] else "") + "."


ACTIONS = {
    "/triage": do_triage, "/send": do_send,
    "/command": do_command, "/analyse": do_analyse, "/stop": do_stop, "/resume": do_resume,
    "/upload": do_upload, "/remove": do_remove, "/choose": do_choose, "/unchoose": do_unchoose,
    "/track-start": do_track_start, "/track-advance": do_track_advance,
    "/track-event": do_track_event, "/track-answer": do_track_answer,
}
_BACK = {"/triage": "review", "/send": "decide", "/choose": "decide", "/unchoose": "decide", "/command": "ask"}


def _explain(exc: Exception) -> str:
    """Show a clear message for any failure: our own plain messages as they are, the rest translated."""
    text = str(exc) or type(exc).__name__
    if isinstance(exc, (ValueError, RuntimeError, KeyError, mail.MailError)) and "Traceback" not in text and len(text) < 300:
        return text.strip("'\"")
    return workspace.friendly(f"{type(exc).__name__}: {text}")


def read_form(content_type: str, body: bytes) -> dict:
    """URL-encoded or multipart form; an uploaded file becomes (filename, bytes)."""
    if not content_type.startswith("multipart/form-data"):
        return {k: v[0] for k, v in parse_qs(body.decode("utf-8")).items()}
    message = BytesParser(policy=email_policy).parsebytes(b"Content-Type: " + content_type.encode("latin-1") + b"\r\n\r\n" + body)
    form: dict = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        data = part.get_payload(decode=True) or b""
        if part.get_filename() is not None:
            form[name] = (part.get_filename(), data)
        else:
            form[name] = data.decode("utf-8")
    return form


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, text: str = "", location: str = "", kind: str = "text/html", extra: dict | None = None) -> None:
        data = text.encode("utf-8")
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; form-action 'self'")
        self.end_headers()
        self.wfile.write(data)

    def _local(self) -> bool:
        """Refuse other host names, and posts sent by other websites."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or urlsplit(origin).netloc in hosts)

    def _error(self, status: int, message: str) -> None:
        self._send(status, f'<!doctype html><meta charset="utf-8"><p>{views.e(message)}</p><p><a href="/">Back</a></p>')

    def do_GET(self) -> None:
        if not self._local():
            return self._error(403, "Request refused.")
        parts = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        try:
            ws = _current(query.get("ws", ""))
            with _WRITE_LOCK:
                if parts.path == "/":
                    return self._send(200, render(ws, query.get("tab", "run"), query, query.get("msg", "")))
                if parts.path == "/page":
                    body = views.document(ws, query["doc"], int(query.get("page", 1)), query.get("q", ""))
                    return self._send(200, views.layout(ws, workspace.all_projects(), "", body, CSS))
                if parts.path == "/voice.js":
                    return self._send(200, (ROOT_UI / "voice.js").read_text(encoding="utf-8"), kind="text/javascript")
                if parts.path == "/export":
                    return self._send(200, views.export_csv(ws), kind="text/csv", extra={"Content-Disposition": 'attachment; filename="comparison.csv"'})
            return self._error(404, "No such page.")
        except Exception as exc:
            self._error(500, f"Something went wrong showing this page ({type(exc).__name__}: {exc}). Go back and try again.")

    def do_POST(self) -> None:
        if not self._local():
            return self._error(403, "Request refused.")
        path = urlsplit(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._error(413, "That upload is too large (20 MB limit).")
        ws = None
        try:
            form = read_form(self.headers.get("Content-Type", ""), self.rfile.read(length))
            with _WRITE_LOCK:
                if path == "/new":
                    ws = workspace.create(form.get("name", ""), form.get("equipment", ""))
                    tab, message = "run", "Project created. Upload your documents on the left."
                else:
                    action = ACTIONS.get(path)
                    if action is None:
                        return self._error(404, "No such action.")
                    ws = Workspace(form.get("ws", ""))
                    tab, message = action(ws, form)
        except Exception as exc:
            tab, message = _BACK.get(path, "delivery" if path.startswith("/track") else "run"), _explain(exc)
        extra = {}
        if "&i=" in tab:
            tab, _, index = tab.partition("&i=")
            extra["i"] = index
        target = {"tab": tab, "msg": message, **extra}
        if ws is not None:
            target["ws"] = ws.id
        self._send(303, location="/?" + urlencode(target))

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("ui: " + fmt % args + "\n")


def make_server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> None:
    load_dotenv()
    port = int(os.getenv("KAYA_UI_PORT", "8765"))
    workspace.ensure_sample()
    print(f"Amber Award Desk on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    make_server(port).serve_forever()


if __name__ == "__main__":
    main()

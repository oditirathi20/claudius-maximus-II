"""Sending approved messages through the person's own Gmail account.

Opt-in: set GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env (a Google "app
password", not the normal password). Without them the page offers a Gmail
compose window instead and nothing is ever sent from here.

Safety: a send only happens from a button the person presses after seeing the
recipient, subject and text; every send is logged; the same message is never
sent twice; and KAYA_MAIL_REDIRECT sends everything to one address (for demos).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

_ADDRESS = re.compile(r"^[^@\s,;<>]{1,64}@[^@\s,;<>]{1,255}\.[A-Za-z]{2,}$")
HOST, PORT = "smtp.gmail.com", 465


class MailError(Exception):
    """A message could not be sent; the text says why in plain words."""


def sender() -> str:
    return os.getenv("GMAIL_ADDRESS", "").strip()


def configured() -> bool:
    return bool(sender() and os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", ""))


def approver() -> str:
    """Where messages meant for the project manager go (default: the sender)."""
    return os.getenv("KAYA_APPROVER_EMAIL", "").strip() or sender()


def redirect() -> str:
    return os.getenv("KAYA_MAIL_REDIRECT", "").strip()


def status() -> str:
    if not configured():
        return "Gmail not connected: messages open as drafts"
    note = f" (all mail redirected to {redirect()})" if redirect() else ""
    return f"Gmail connected as {sender()}{note}"


def message_key(to: str, subject: str, body: str) -> str:
    return hashlib.sha256(f"{to}\n{subject}\n{body}".encode("utf-8")).hexdigest()[:16]


def _log_path(folder: Path) -> Path:
    return folder / "sent.jsonl"


def sent_log(folder: Path) -> list[dict]:
    path = _log_path(folder)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def was_sent(folder: Path, key: str) -> dict | None:
    return next((s for s in sent_log(folder) if s.get("key") == key), None)


def send(folder: Path, to: str, subject: str, body: str) -> dict:
    """Send one message from the person's Gmail. Returns the log entry."""
    to = to.strip()
    if not configured():
        raise MailError("Gmail is not connected. Add GMAIL_ADDRESS and GMAIL_APP_PASSWORD to .env and restart.")
    if not _ADDRESS.match(to):
        raise MailError(f"'{to}' is not a valid email address.")
    subject = " ".join(subject.split())[:200]
    body = body.strip()[:8000]
    if not subject or not body:
        raise MailError("The message is empty.")
    key = message_key(to, subject, body)
    earlier = was_sent(folder, key)
    if earlier:
        raise MailError(f"This exact message was already sent to {earlier['to']} at {earlier['at'][:16].replace('T', ' ')}.")

    actual = redirect() or to
    if not _ADDRESS.match(actual):
        raise MailError("KAYA_MAIL_REDIRECT is not a valid email address.")
    message = EmailMessage()
    message["From"] = sender()
    message["To"] = actual
    message["Subject"] = (f"[demo, meant for {to}] " if actual != to else "") + subject
    message.set_content((f"This message was redirected. It was meant for {to}.\n\n" if actual != to else "") + body)
    try:
        with smtplib.SMTP_SSL(HOST, PORT, context=ssl.create_default_context(), timeout=25) as server:
            server.login(sender(), os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", ""))
            server.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError("Gmail refused the login. Use an app password (Google account > Security > 2-Step Verification > App passwords).") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError(f"Could not reach Gmail: {exc}") from exc
    entry = {"key": key, "at": datetime.now(timezone.utc).isoformat(), "to": actual, "meant_for": to, "subject": subject}
    folder.mkdir(parents=True, exist_ok=True)
    with _log_path(folder).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return entry

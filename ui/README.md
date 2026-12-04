# ui

Local web page for the delivery watch (risks, evidence, mock outbox, approvals,
timeline) and compliance reports (verdicts with both quotes, page highlight).

Run from the repo folder, then open http://127.0.0.1:8765

    .venv\Scripts\python -m ui.app          (Windows)
    .venv/bin/python -m ui.app              (macOS/Linux)

Running a compliance check needs OPENAI_API_KEY in `.env`. The delivery watch
needs no key. There is no screen for the bid leveler or the conductor yet.

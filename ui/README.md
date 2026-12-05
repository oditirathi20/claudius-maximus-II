# ui

Local web workspace. Create a project, upload a specification, one to five bids and their data
sheets, then ask questions or run the analysis. Compare vendors, change the assumed prices,
choose a vendor, open the prepared letter in Gmail, and track delivery.

Run from the repo folder, then open http://127.0.0.1:8765

    .venv\Scripts\python -m ui.app          (Windows)
    .venv/bin/python -m ui.app              (macOS/Linux)

Analysis and questions need OPENAI_API_KEY in `.env`. The system never sends email itself:
it opens a filled-in Gmail compose window and the person presses Send.

VENV := .venv
PY := $(VENV)/bin/python
GOAL := Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget 1200000.

.PHONY: setup demo eval test documents

setup:
	python3 -m venv $(VENV)
	$(PY) -m pip install -e '.[dev]'

demo:
	$(PY) -m conductor.main run "$(GOAL)"

eval:
	$(PY) -m eval.run_eval

documents:
	$(PY) data/build_documents.py

test:
	$(PY) -m pytest -q

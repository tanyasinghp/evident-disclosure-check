PYTHON ?= python3.12
VENV   := .venv
PY     := $(VENV)/bin/python

.PHONY: setup test test-unit mini mini-b mini-report data render-check render-review eval

setup:
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -e ".[dev]"

# Full suite. Tests marked `ollama` skip automatically if the server or model is unavailable.
test:
	$(PY) -m pytest -q -rs

test-unit:
	$(PY) -m pytest -q -m "not ollama"

mini:
	$(PY) experiments/mini/run_mini.py run main

mini-b:
	$(PY) experiments/mini/run_mini.py run m1b

mini-report:
	$(PY) experiments/mini/run_mini.py report

# Render documents, degrade scans, build labels. Deterministic: run twice -> identical manifest.
data:
	$(PY) -W ignore::FutureWarning scripts/generate_docs.py
	$(PY) -W ignore::FutureWarning scripts/degrade_scans.py
	$(PY) scripts/build_labels.py

# Rendered-anchor check on clean PDFs + OCR anchor recovery on scans -> reports/render_check.md
render-check:
	$(PY) -W ignore::FutureWarning scripts/render_check.py

render-review:
	$(PY) -W ignore::FutureWarning scripts/make_review_pdf.py

eval:
	@echo "make eval: not implemented yet (M6)"; exit 1

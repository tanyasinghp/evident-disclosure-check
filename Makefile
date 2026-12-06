PYTHON ?= python3.12
VENV   := .venv
PY     := $(VENV)/bin/python

.PHONY: setup test test-unit mini mini-b mini-report data render-check render-review ingest-check extract-dev extraction-report eval eval-resume freeze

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
	$(PY) scripts/generate_docs.py
	$(PY) scripts/degrade_scans.py
	$(PY) scripts/build_labels.py

# Rendered-anchor check on clean PDFs + OCR anchor recovery on scans -> reports/render_check.md
render-check:
	$(PY) scripts/render_check.py

render-review:
	$(PY) scripts/make_review_pdf.py

# M4: readability fixtures + dev scan, raw vs binarised OCR -> reports/ingest_check.md
ingest-check:
	$(PY) scripts/ingest_check.py

# M4: ingest -> extract -> normalise on the dev split; K=1 while iterating, K=5 for the final run
K ?= 1
extract-dev:
	$(PY) scripts/run_extract.py --k $(K)

# Rebuild reports/extraction_dev.md from the latest runs/extract_dev_* (or RUN=runs/extract_dev_<ts>)
extraction-report:
	$(PY) eval/extraction_report.py $(RUN)

# M6: all three systems, k = eval.k_runs; resumable. The split is chosen with --split only (default dev),
# never by editing config.yaml. test/oot need the m6-freeze manifest and a clean tree (Decision 92).
# Examples: ARGS="--cases C001 C033 --k 1"   ARGS="--split test"
# Resume an interrupted run: make eval-resume RUN=runs/eval_dev_<ts>
eval:
	$(PY) eval/run_eval.py $(ARGS)

eval-resume:
	$(PY) eval/run_eval.py --resume $(RUN)

# Write eval/m6_freeze_manifest.json from the commit tagged m6-freeze (once).
freeze:
	$(PY) eval/freeze.py

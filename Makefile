PYTHON ?= python3.12
VENV   := .venv
PY     := $(VENV)/bin/python

.PHONY: setup test test-unit mini mini-b mini-report data eval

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

data:
	@echo "make data: not implemented yet (M3)"; exit 1

eval:
	@echo "make eval: not implemented yet (M6)"; exit 1

# FilingDelta Makefile. Run `make setup` once, then `make test`.
PYTHON ?= /opt/homebrew/bin/python3.12
VENV := .venv
BIN := $(VENV)/bin

.PHONY: setup test lint run evals clean-db api web

setup:
	test -d $(VENV) || $(PYTHON) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -e ".[dev]"

test: lint
	$(BIN)/pytest -q -m "not ollama"

lint:
	$(BIN)/ruff check .

# Full pipeline for all configured companies (needs network + Ollama).
run:
	$(BIN)/fd discover
	$(BIN)/fd fetch
	$(BIN)/fd parse
	$(BIN)/fd chunk
	$(BIN)/fd embed
	$(BIN)/fd diff
	$(BIN)/fd status

# Full local eval run (needs Ollama).
evals:
	$(BIN)/fd evals

# Deletes only the DuckDB file. Never touches data/raw/.
clean-db:
	rm -f data/filingdelta.duckdb data/filingdelta.duckdb.wal

# Optional API (http://127.0.0.1:8000) and UI dev server (http://127.0.0.1:5173). Not investment advice.
api:
	$(BIN)/uvicorn fd.api:app --host 127.0.0.1 --port 8000

web:
	cd web && npm install && npm run dev

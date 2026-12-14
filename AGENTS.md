# AGENTS.md (for Codex). Same rules as CLAUDE.md; keep the two in sync.


## What this repo is
An SEC EDGAR pipeline for 10 US retailers (10-K and 10-Q, Risk Factors and MD&A). It:
- detects paragraph-level changes between consecutive filings,
- re-embeds only changed text,
- serves cited Q&A and "what changed" reports,
- and is gated by a verified golden dataset.

It's not investment advice, and every doc that mentions outputs says so.

The owner (Pranav) will learn this codebase module by module after it's built. **Write code that's easy to learn from:** small files, clear names, and a short docstring at the top of each module saying what it does and why.

## Hard rules
1. **SEC fair access.** Every request to sec.gov or data.sec.gov goes through `fd/http.py`, which:
   - sets `User-Agent` from `SEC_USER_AGENT` in `.env` (format: `Name email`), and refuses to run if it's missing
   - limits requests to at most 8 per second (token bucket)
   - retries 429/5xx with exponential backoff
   - never re-fetches a filing document already in the raw cache (filings never change)
   - fetches each company's submissions JSON at most once per calendar day, cached as `data/raw/submissions/{cik}/{YYYY-MM-DD}.json` (it changes when new filings arrive)

   No other module makes network calls to SEC.
2. **No paid APIs.** Embeddings and generation go through `fd/llm.py`: Ollama by default (`nomic-embed-text`, `qwen2.5:7b`, both configurable), with Groq (free tier) allowed for generation only, when `GROQ_API_KEY` is set. Everything must work with Ollama alone.
3. **Idempotent stages.** Re-running any stage must leave the tables identical. Each stage has a test that runs it twice and compares.
4. **Quarantine, never drop.** Anything that fails to parse goes to the `quarantine` table with a reason.
5. **The citation-support checker is deterministic Python.** No LLM inside `fd/citations/`.
6. **Never fake measurements.**
   - Pipeline and eval numbers appear in docs only after a script in this repo produced them. Use `[TBD]` until then.
   - Report the held-out split separately from the tuning split.
7. **Golden set integrity.** `evals/golden.yaml` items carry `verified_by` and `verified_date`. The gate only counts items where both are set. You may draft questions into `evals/drafts.yaml`, but never mark anything verified.
8. **Log AI mistakes honestly.** When a test, a run, or review catches a mistake you (the AI) made, add a row to `AI_WORKFLOW.md`.
9. **Data files.** Raw filings and the DuckDB file are gitignored (`data/`). Small trimmed fixture filings for tests go in `tests/fixtures/`. They're public SEC documents, so committing them is fine.
10. **Embedding input size.** Plan chunk sizes against nomic-embed-text's 2048-token context and call the embed API with `truncate: false`, so an over-long chunk errors instead of being silently cut.

## Layout
```
fd/
  config.py        # companies, forms, items, thresholds, model names
  http.py          # the only SEC network client
  discover.py      # submissions JSON -> filings table
  fetch.py         # raw cache
  parse/           # HTML -> text, Item boundary finder, quarantine
  chunk.py         # paragraph split, sha256 chunk ids
  diff.py          # added/removed/modified/unchanged vs previous same-form filing; 10-Q Q1 diffs compare against the prior fiscal year's Q3 10-Q and are tagged so reports say so
  embed.py         # cache keyed on (chunk_id, model), embeds misses only
  retrieve.py      # cosine search in DuckDB
  answer.py        # cited Q&A prompt, refusals
  citations/       # deterministic validity + support checks
  report.py        # "what changed" per filing
  runs.py          # pipeline_runs bookkeeping (rows in/out/quarantined)
  cli.py           # Typer: fd discover|fetch|parse|chunk|diff|embed|ask|report|evals
evals/
  golden.yaml, holdout.yaml, drafts.yaml, change_labels.yaml
  recorded/        # recorded LLM outputs for CI replay
  results/         # committed JSON from local full runs
  thresholds.yaml
tests/ (with fixtures/)
.github/workflows/ci.yml
```

## Eval gate (two tiers)
- **Tier 1, in CI on every PR:**
  - pytest and ruff
  - parser tests on fixtures
  - idempotency tests
  - diff tests
  - citation-checker tests
  - replay of `evals/recorded/`
  - a freshness check: the latest `evals/results/*.json` must record a sha256 of `fd/answer.py`, `fd/retrieve.py`, `fd/embed.py`, `fd/diff.py` and `fd/config.py` that matches the current files (never file timestamps), and must meet `evals/thresholds.yaml`
- **Tier 2, local:** `fd evals` runs retrieval, answer, refusal and change-detection evals against Ollama. It writes results JSON with model names, a hardware note and a timestamp. Ragas is optional (`--ragas`), uses Ollama as judge, is reported, and never gates.

## Metrics the eval run must output
- recall@5
- citation validity and citation support
- correct-refusal and false-refusal rates
- change-detection precision and recall per class
- judge-vs-human agreement
- re-embed savings
- parse coverage
- quarantine count
- runtime

## Working style
- Build in this order. At the end of each step, run `make test`, commit, and `git push` to `origin main`. A step isn't done until it's pushed:
  1. config + http + discover + fetch (test against one company first)
  2. parse + quarantine
  3. chunk + embed cache
  4. diff (uses cosine similarity from the embedding cache)
  5. retrieve + answer + citations
  6. evals + CI
  7. optional API/UI
- Write tests alongside each module.
- Run `make test` before saying any step is done.
- Start with one company end to end before scaling to ten.
- Keep these README sections:
  - What it does
  - Why it's built this way
  - Quickstart (clean clone)
  - SEC fair-access compliance
  - Pipeline metrics
  - Evals
  - Limitations
  - Not investment advice
  - AI workflow link

## Commands
```
make setup   # venv + deps
make test    # pytest + ruff
make run     # full pipeline for all configured companies
make evals   # full local eval run (needs Ollama)
```

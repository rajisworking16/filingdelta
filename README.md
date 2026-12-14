# FilingDelta

Paragraph-level change detection and cited Q&A over SEC 10-K and 10-Q filings for 10 US retailers, gated by a human-verified golden dataset.

**Not investment advice.** Research and portfolio project built on public SEC filings. It does not recommend buying, selling or holding any security.

## What it does

For Walmart, Target, Costco, Kroger, Home Depot, Lowe's, Amazon, Best Buy, Dollar General and Dollar Tree, FilingDelta:

1. **Discovers and fetches** the latest three 10-Ks and four 10-Qs from SEC EDGAR, politely (see below).
2. **Parses** Risk Factors and MD&A (10-K Items 1A and 7; 10-Q Part I Item 2 and Part II Item 1A). Anything it can't parse goes to a `quarantine` table with a reason. Nothing is silently dropped.
3. **Chunks** each section into paragraphs with content-hash ids (`sha256` of normalized text).
4. **Embeds** only paragraphs it hasn't seen before (cache keyed on chunk hash + embedding spec), with a local model.
5. **Diffs** each filing against the previous filing of the same form: every paragraph is `unchanged`, `modified`, `added` or `removed`.
6. **Answers questions with citations** (`fd ask`) and prints a **"what changed" report** per filing (`fd report`). Every claim cites a paragraph and its sec.gov link, and deterministic checks confirm each citation is real and supports the claim.

```
discover -> fetch -> parse -> chunk -> embed -> diff -> report / ask
   (SEC, cached)   (quarantine)  (sha256)  (cache)  (cosine, one-to-one)
```

## Why it's built this way

- **Content hashes make "unchanged" free.** A paragraph repeated from last year has the same `chunk_id`, so it's matched exactly and never re-embedded. Only edited and new text costs anything.
- **Embed before diff.** "Modified" means "a previous paragraph with cosine similarity at or above a threshold", matched greedily one-to-one, so the diff needs vectors first.
- **Same-form comparisons.** A 10-K is compared with the previous 10-K, a 10-Q with the previous 10-Q. A fiscal Q1 10-Q is compared with the prior fiscal year's Q3 10-Q (there is no Q4 10-Q) and the report says so. Fiscal quarters come from the filing's period end and the company's fiscal year end, never the calendar month: these retailers' years end in January, February or August.
- **Quarantine, never drop.** A filing whose layout the parser doesn't understand is an honest, visible result, not a silent gap.
- **Idempotent stages.** Re-running any stage leaves the tables identical, and each stage has a run-twice test.
- **Deterministic citation checks.** `fd/citations/` is plain Python with no model calls: every number and quoted phrase in an answer must appear in a cited paragraph.
- **Local and free.** Embeddings (`nomic-embed-text`) and generation (`qwen2.5:7b`) run on local Ollama. DuckDB is the only database, with brute-force cosine search (no vector database needed at this size).

## Quickstart (clean clone)

Needs Python 3.12 and [Ollama](https://ollama.com) running locally.

```zsh
git clone https://github.com/rajisworking16/filingdelta && cd filingdelta
make setup                       # venv + pinned dependencies
cp .env.example .env             # then set SEC_USER_AGENT=Your Name you@example.com (no quotes)
mkdir -p data/raw
ollama pull nomic-embed-text && ollama pull qwen2.5:7b
make test                        # pytest + ruff; no network, no Ollama needed
make run                         # full pipeline for all ten companies
.venv/bin/fd status              # counts from the database
.venv/bin/fd report <accession>  # "what changed" for one filing
.venv/bin/fd ask "What did Target add to its risk factors in its latest 10-K?"
make evals                       # local eval run (needs Ollama)
```

### Optional API and UI

`make api` serves `POST /ask`, `GET /filings` and `GET /report/{accession}` on 127.0.0.1:8000 (thin wrappers over the CLI's functions). `make web` starts a small React + TypeScript page with two tabs, Ask (answer, citations with sec.gov links, checker badges) and What changed (pick a company and filing, read the report). Both show: Not investment advice. Research and portfolio project built on public SEC filings.

## SEC fair-access compliance

All requests to `sec.gov` and `data.sec.gov` go through `fd/http.py`, and no other module talks to the SEC.

- **User-Agent** from `SEC_USER_AGENT` in `.env` (name and contact email). If it's missing or malformed, the client refuses before making any request.
- **At most 8 requests per second**: a token bucket with capacity 1, so requests are spaced at least 125 ms apart (the SEC's limit is 10 per second).
- **Backoff**: 429 and 5xx are retried with exponential backoff and jitter, honoring `Retry-After`. 403 and 404 are never retried.
- **Cache**: filing documents are stored gzipped in `data/raw/` and never downloaded again. Submissions JSON is fetched at most once per company per day, because it changes when new filings arrive.
- `Accept-Encoding: gzip, deflate` on every request.

## Pipeline metrics

<!-- metrics:start -->
Measured by `fd metrics` into `evals/results/pipeline_metrics.json`. Numbers are copied here by hand only after review.

| Metric | Value |
|---|---|
| Filings processed | [TBD] |
| Parse coverage | [TBD] (ok_reference sections: [TBD]) |
| Quarantine count | [TBD] |
| Re-embed savings | [TBD] |
| End-to-end runtime | [TBD] |
<!-- metrics:end -->

Definitions:

- **Parse coverage**: the share of fetched filings where every target Item for that form ended with status `ok` or `ok_reference`. `ok_reference` (a short section that refers back to the 10-K, common for 10-Q Part II Item 1A) is also reported as its own count.
- **Re-embed savings**: for each filing after a company's first filing of that form, the share of its chunks whose `chunk_id` already appeared in an earlier filing (by filed date) of the same company. Reported as the mean across those filings, plus the overall share `1 - distinct chunk_ids / total chunk rows`. Computed from the `chunks` table, so it doesn't depend on run order. Identical boilerplate across different companies doesn't count.
- **Runtime**: per stage, from `pipeline_runs`: the latest run (which may be a warm-cache rerun) and the slowest recorded run.

## Evals

**Gate status: INACTIVE until the golden set is verified.** The gate is built, and it activates once there are verified golden items.

- **Golden set**: `evals/golden.yaml` (tuning) and `evals/holdout.yaml` (held out, about a quarter of items, assigned by a fixed hash rule in `fd/evals/golden.py`). Only items with both `verified_by` and `verified_date` count, and only a human sets those, after checking each item against the filing text. `evals/drafts.yaml` holds AI-drafted candidates that count for nothing.
- **Metrics** (reported separately for tuning and holdout): recall@5, citation validity, citation support, correct-refusal rate, false-refusal rate, change-detection precision and recall per class (against hand labels in `evals/change_labels.yaml`), judge-vs-human agreement (not run yet), plus the pipeline metrics above.

| Metric | Tuning | Holdout |
|---|---|---|
| Verified items | [TBD] | [TBD] |
| recall@5 | [TBD] | [TBD] |
| Citation validity | [TBD] | [TBD] |
| Citation support | [TBD] | [TBD] |
| Correct-refusal rate | [TBD] | [TBD] |
| False-refusal rate | [TBD] | [TBD] |
| Change detection P / R | [TBD] | [TBD] |

**Two tiers:**

- **Tier 1, CI on every PR and push** (`.github/workflows/ci.yml`): ruff; pytest (parser tests on trimmed real filings, idempotency, diff, citation checkers); replay of recorded model outputs in `evals/recorded/` through the deterministic answer path; then `fd gate`. The gate checks that the newest results JSON was produced from the current `fd/answer.py`, `fd/retrieve.py`, `fd/embed.py`, `fd/diff.py` and `fd/config.py` (by sha256, never timestamps), then compares metrics to `evals/thresholds.yaml`. With 0 verified items it prints `GATE: INACTIVE (0 verified golden items)`. It never prints PASS when nothing was gated, but stale results still fail it.
- **Tier 2, local** (`make evals`): runs retrieval, answer, refusal and change-detection evals against Ollama and writes `evals/results/{timestamp}.json` with model names, a hardware note and the source hashes.

## Limitations

- **Tables are excluded** from parsed text in v1. MD&A tables flatten into number soup, so financial figures that appear only in tables can't be retrieved. Each section records how many tables were dropped.
- **Rules-based parser.** Item boundaries come from heading patterns. Filings with unusual layouts are quarantined, not guessed. Some 10-Qs omit Part II Item 1A entirely, and those are quarantined as `item_not_found`.
- **The "modified" threshold (cosine 0.90) is a placeholder** until it's tuned against hand-labeled paragraph pairs.
- **Local 7B model.** Answers come from `qwen2.5:7b` running locally. It can blur details, such as calling a modified paragraph "added". The citation checks catch unsupported numbers and quotes, not every paraphrase.
- **Ten companies, latest three 10-Ks and four 10-Qs each.** Amendments (10-K/A, 10-Q/A) are counted and excluded.
- **Not real-time.** EDGAR indexes update nightly, and submissions are re-read at most once a day.
- **Fiscal year labels** use the calendar year in which the fiscal year ends, for all ten companies. Some companies name their years differently.

## Not investment advice

Not investment advice. Research and portfolio project built on public SEC filings. The answer path refuses buy/sell/hold, price-target and valuation questions with a fixed message before any retrieval or model call, and the prompt forbids recommendations.

## AI workflow

This repo was built with AI coding tools and is being learned and rebuilt by hand by its owner. The honest record, including every AI mistake caught by a test, a run or review, is in [AI_WORKFLOW.md](AI_WORKFLOW.md).

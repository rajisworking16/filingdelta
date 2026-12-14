# FilingDelta

Paragraph-level change detection and cited Q&A over SEC 10-K and 10-Q filings for 10 US retailers, gated by a golden dataset. The golden set and change labels were verified by an AI (Claude) against the filing text, not by a human; see [Evals](#evals).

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
From `evals/results/pipeline_metrics.json` (`fd metrics`, 2026-12-14; the file records the commit it ran on), reviewed before copying.

| Metric | Value |
|---|---|
| Filings processed | 70 (10 companies x 3 10-Ks + 4 10-Qs) |
| Parse coverage | 88.6% (62/70 filings); ok_reference sections: 28 |
| Quarantine count | 8, all `item_not_found` (BBY and KR 10-Qs that omit Part II Item 1A) |
| Chunks | 6,532 rows, 4,929 distinct chunk ids |
| Re-embed savings | 31.6% of a filing's paragraphs reuse an earlier filing's chunk id (mean over 50 non-first filings); 24.5% overall (1 - distinct/total) |
| Warm-cache rerun, all stages | 13.3 s, 0 SEC requests, 0 new embeddings (latest `make run`, sum of stage times in `pipeline_runs`) |
| Slowest recorded run per stage | 178.1 s summed (embed 98.3 s, parse 38.9 s, fetch 15.2 s, diff 13.8 s, chunk 10.1 s, discover 1.8 s). These come from different runs, so this is not one cold end-to-end run |

Hardware: MacBook Air (Mac17,3), Apple M5, 24 GB RAM. A cold end-to-end run was not re-measured, because that would mean downloading filings again.
<!-- metrics:end -->

Definitions:

- **Parse coverage**: the share of fetched filings where every target Item for that form ended with status `ok` or `ok_reference`. `ok_reference` (a short section that refers back to the 10-K, common for 10-Q Part II Item 1A) is also reported as its own count.
- **Re-embed savings**: for each filing after a company's first filing of that form, the share of its chunks whose `chunk_id` already appeared in an earlier filing (by filed date) of the same company. Reported as the mean across those filings, plus the overall share `1 - distinct chunk_ids / total chunk rows`. Computed from the `chunks` table, so it doesn't depend on run order. Identical boilerplate across different companies doesn't count.
- **Runtime**: per stage, from `pipeline_runs`: the latest run (which may be a warm-cache rerun) and the slowest recorded run.
- **Why re-embed savings is modest**: MD&A paragraphs roll numbers forward every period, so most of them are edited text with new hashes: 27.5% of MD&A paragraph rows reuse an earlier chunk id, against 44.0% for Risk Factors (`reused_share_by_section`).

## Evals

**Gate status: ACTIVE, passing on the tuning split** (`fd gate` on `evals/results/20261214T165545.json`, commit 092f926).

**Who verified the data.** On 2026-12-14 the owner asked Claude (an AI) to do the verification he had planned to do by hand. So every golden item says `verified_by: claude (AI, not human-reviewed)` and every change label says `labeled_by: claude (AI, not human-reviewed)`. Nothing here was checked by a human. The checks that were done, and that `scripts/verify_golden.py` re-runs, are: the expected phrase appears in the sec.gov filing text; every number in the reference answer appears in the expected paragraph; for change questions, the phrase is absent from the previous filing and the diff marks the paragraph `added`; for refusal questions, no paragraph in the corpus answers them. Questions were rewritten in analyst wording rather than the paragraph's own words, so recall is not inflated by word overlap. Two drafts were rejected because their "this is new" premise was false, and one was converted to a factual question.

- **Golden set**: 48 items, `evals/golden.yaml` (40 tuning) and `evals/holdout.yaml` (8 held out), assigned by the fixed rule in `fd/evals/golden.py` (last hex digit of `sha256(id)` in 0 to 3 goes to holdout). Only items with both `verified_by` and `verified_date` count. `evals/drafts.yaml` keeps the rejected drafts.
- **Change labels**: 60 pairs in `evals/change_labels.yaml` (47 tuning, 13 holdout), sampled across the whole similarity range by `sample_pairs_by_similarity`, each with a written reason.
- **Modified threshold**: 0.85, chosen on the tuning labels only with `scripts/tune_threshold.py` (sweep in `evals/results/sweeps/`).
- **recall@5 is a hit rate**: the share of answerable questions where at least one expected paragraph is in the top 5. Refusal questions are excluded.
- **Judge**: no LLM judge is built in v1, so judge-vs-human agreement is not measured. Ragas was not run.

| Metric | Tuning | Holdout |
|---|---|---|
| Verified items (factual / change / refusal) | 40 (20 / 12 / 8) | 8 (3 / 3 / 2) |
| recall@5 (hit rate) | 0.781 (25/32) | 0.333 (2/6) |
| Citation validity | 1.000 (28/28 answers) | 1.000 (6/6) |
| Citation support | 0.857 (24/28) | 1.000 (6/6) |
| Correct-refusal rate | 1.000 (8/8) | 1.000 (2/2) |
| False-refusal rate | 0.125 (4/32) | 0.000 (0/6) |
| Change detection, macro P / R | 0.750 / 0.907 (47 pairs) | 0.917 / 0.889 (13 pairs, no `removed` labels) |

Generation `qwen2.5:7b` on Ollama (temperature 0, seed 42), embeddings `nomic-embed-text`. Two full runs on the same commit gave identical per-item results. The holdout split is small (6 answerable questions), so its recall@5 has a wide margin of error, but it is well below tuning and is reported as measured. Thresholds were set from the tuning split only, at or a little below each measured value (`evals/thresholds.yaml`); the gate checks the tuning split. Full write-up: [docs/RESULTS.md](docs/RESULTS.md).

**Two tiers:**

- **Tier 1, CI on every PR and push** (`.github/workflows/ci.yml`): ruff; pytest (parser tests on trimmed real filings, idempotency, diff, citation checkers); replay of recorded model outputs in `evals/recorded/` through the deterministic answer path; then `fd gate`. The gate checks that the newest results JSON was produced from the current `fd/answer.py`, `fd/retrieve.py`, `fd/embed.py`, `fd/diff.py` and `fd/config.py` (by sha256, never timestamps), then compares metrics to `evals/thresholds.yaml`. With 0 verified items it prints `GATE: INACTIVE (0 verified golden items)`; it also fails if the golden set changed since the results were produced. It never prints PASS when nothing was gated.
- **Tier 2, local** (`make evals`): runs retrieval, answer, refusal and change-detection evals against Ollama and writes `evals/results/{timestamp}.json` with model names, a hardware note and the source hashes.

## Limitations

- **Tables are excluded** from parsed text in v1. MD&A tables flatten into number soup, so financial figures that appear only in tables can't be retrieved. Each section records how many tables were dropped.
- **Rules-based parser.** Item boundaries come from heading patterns. Filings with unusual layouts are quarantined, not guessed. Some 10-Qs omit Part II Item 1A entirely, and those are quarantined as `item_not_found`.
- **The "modified" threshold (cosine 0.85)** was tuned on 47 AI-labeled pairs, not human labels. With so few pairs the choice is noisy (macro F1 0.82 at 0.81 and at 0.85 to 0.86, 0.77 at the old 0.90 placeholder).
- **AI-verified evaluation data.** The golden set and change labels were verified by Claude against the filing text, not by a human. Treat every eval number as provisional until a person reviews them.
- **Exact-paragraph recall.** recall@5 counts a hit only for the paragraph listed in the golden item. The same fact can appear in another paragraph (for example an executive summary), so some "misses" still produce correct, supported answers.
- **Citation support checks numbers and quoted phrases**, not whether the answer is the right answer to the question.
- **Chunking leftovers** (accepted at the `chunking-v1` freeze, see [docs/CHUNKING_REVIEW.md](docs/CHUNKING_REVIEW.md)): footnotes of dropped tables survive as their own paragraphs, and superscript footnote markers stick to words ("EPS1").
- **Local 7B model.** Answers come from `qwen2.5:7b` running locally. It can blur details, such as calling a modified paragraph "added". The citation checks catch unsupported numbers and quotes, not every paraphrase.
- **Ten companies, latest three 10-Ks and four 10-Qs each.** Amendments (10-K/A, 10-Q/A) are counted and excluded.
- **Not real-time.** EDGAR indexes update nightly, and submissions are re-read at most once a day.
- **Fiscal year labels** use the calendar year in which the fiscal year ends, for all ten companies. Some companies name their years differently.

## Not investment advice

Not investment advice. Research and portfolio project built on public SEC filings. The answer path refuses buy/sell/hold, price-target and valuation questions with a fixed message before any retrieval or model call, and the prompt forbids recommendations.

## AI workflow

This repo was built with AI coding tools and is being learned and rebuilt by hand by its owner. The honest record, including every AI mistake caught by a test, a run or review, is in [AI_WORKFLOW.md](AI_WORKFLOW.md).

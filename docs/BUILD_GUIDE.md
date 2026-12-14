# FilingDelta: Full Build Guide

**Build window:** Sat Dec 19 and Sun Dec 20, 2026 (Central).
**Prerequisite:** every box in `SETUP_GUIDE.md` Part G is ticked, and Project 1's tests are green.
**Who builds:** Claude Code (and Codex for second opinions). You drive, review, and decide.
**Who this guide is for:** you. It tells you what each step must produce, what to check before you accept it, and the traps the AI is most likely to fall into. It is a spec and a review checklist, not code.

How to read each step:
- **Atom:** the smallest idea you need to judge the step. Read it before the AI starts.
- **Build:** what must exist when the step is done.
- **Traps:** where AI-written code for this step usually goes wrong. Check these yourself.
- **Done when:** tests and manual checks. Don't let the AI say "done" until all of them pass.
- **Feeds:** which resume framing this step supports (DE or FDE). Keep them separate.

---

## Part 1: Plan for the two days

### Timeline

| When (Central) | Step | Est. |
|---|---|---|
| Sat morning | Kickoff, Step 0 (scaffold, schema, Makefile) | 0.5 h |
| Sat morning | Step 1: polite ingestion (http, discover, fetch) for WMT | 1.5 h |
| Sat afternoon | Step 2: parse + quarantine for WMT | 2.5 h |
| Sat afternoon | Step 3: chunk | 1 h |
| Sat evening | Step 4: embed cache | 1 h |
| Sat evening | Step 5: diff, WMT end to end | 1.5 h |
| Sun morning | Step 6: scale to all 10, inspect quarantine | 1 h |
| Sun morning | Step 7: retrieve + answer + citations | 2.5 h |
| Sun afternoon | Step 8: evals harness + CI gate | 2.5 h |
| Sun evening | Step 9: README, metrics, AI_WORKFLOW, handoff | 1 h |
| Only if all above is done | Step 10: optional API + UI | 2 h+ |

That is about 15 hours of work across two days. It's tight. The cut list below decides what goes first if you fall behind.

**Stage order note.** This guide runs **embed before diff**, because D2 defines "modified" with cosine similarity, which needs vectors. You approved this on Dec 13 (decision 4 in `SETUP_GUIDE.md` Part F).

### Cut list (cut from the top)

1. Step 10, the API and UI.
2. Ragas (`--ragas` flag). Leave a stub that says "not implemented".
3. The LLM judge. Keep its slot in the results JSON as `null`.
4. 10-Qs. Run 10-Ks only. Config change, not a code change.
5. Groq fallback.

**Never cut:** quarantine, idempotency tests, the deterministic citation checker, the verified-only rule for the golden set, the two-tier CI gate. Those are the claims both resumes rest on.

If Project 1 slips and you only have Sunday: do Steps 0 to 5 on WMT 10-Ks only, then Steps 7 and 8. Scale to 10 companies on a weeknight.

### Rules the AI must follow (recap from CLAUDE.md)

- Every SEC request goes through `fd/http.py`. No other module imports `httpx` for SEC.
- No paid APIs. Ollama for embeddings and generation; Groq only as an optional generation fallback.
- Every stage is idempotent and has a run-twice test.
- Parse failures go to `quarantine`. Nothing is silently dropped.
- `fd/citations/` contains no LLM calls.
- No number goes in any doc unless a script in the repo produced it. `[TBD]` until then.
- **Every step ends with `make test`, a commit, and `git push`.** Pushing after each step means GitHub always has your last working state, CI runs on it, and a laptop problem costs you at most one step.
- The AI may write `evals/drafts.yaml`. It may never set `verified_by` or `verified_date`.
- Every AI mistake a test or review catches gets a row in `AI_WORKFLOW.md`.

---

## Part 2: Kickoff

Open Terminal, `cd ~/projects/filingdelta`, start Claude Code, and paste the kickoff prompt from the pack. Then paste these additions as the next message, so the session follows the decisions you closed during setup:

```
Additions to the kickoff, read before planning:
1. BUILD_GUIDE.md (I'll put it in docs/) is the spec for each step. Use its "Build" and "Done when" sections as acceptance criteria.
2. Stage order is: discover, fetch, parse, chunk, embed, diff. Diff uses cosine similarity from the embedding cache.
3. The eval freshness check compares sha256 hashes of fd/answer.py, fd/retrieve.py, fd/embed.py, fd/diff.py and fd/config.py recorded in the results JSON. Do not use file timestamps.
4. Python 3.12, venv at .venv/, dependencies pinned in pyproject.toml.
5. Use WMT 10-K only until Step 5 passes, then add WMT 10-Qs, then scale to all ten.
6. Before each commit, tell me which AI_WORKFLOW.md rows you are adding, if any.
7. At the end of every step: run make test, commit, and git push to origin main. A step isn't done until it's pushed. If a push fails, stop and tell me; don't keep building on unpushed work.
```

Then `mkdir docs && cp /path/to/BUILD_GUIDE.md docs/` and commit it with Step 0.

Review the plan it proposes against the timeline above. Push back if it bundles steps, skips tests, or proposes extra infrastructure (Docker, Airflow, Postgres, a vector database). None of those are in scope.

---

## Step 0: Scaffold, schema, Makefile (0.5 h)

**Atom: what a schema is.** A schema is the list of tables and the columns in each, with their types. Writing it first forces every later stage to agree on names. DuckDB is a database that lives in one file (`data/filingdelta.duckdb`) and runs inside your Python process, so there's no server to start.

**Build**
- `pyproject.toml` with pinned dependencies: `httpx`, `beautifulsoup4`, `lxml`, `duckdb`, `typer`, `pyyaml`, `python-dotenv`, `numpy`; dev: `pytest`, `respx` (mocks httpx), `ruff`. Optional: `rapidfuzz` for a lexical diagnostic in Step 5.
- `Makefile` with `setup`, `test`, `run`, `evals`, plus `lint` and `clean-db` (deletes only the DuckDB file, never `data/raw/`).
- `fd/config.py`: the ten tickers with their CIKs from your setup handoff, forms, target items, `MAX_RPS = 8`, model names, `MODIFIED_THRESHOLD = 0.90` (placeholder until tuned), chunk size limits, paths. It checks that `data/` resolves to an existing directory and stops with a clear message if not (external drive unplugged).
- `fd/db.py`: opens DuckDB and creates the tables below if missing.
- `fd/runs.py`: a context manager that writes one `pipeline_runs` row per stage run.
- `fd/cli.py`: Typer app with stub commands.
- `.gitignore` and `.env.example` already exist from setup (`data/`, `.venv/`, `.env` ignored; placeholders only, no quotes around values). Don't loosen them; add new ignore lines only if Step 0 creates new generated files.

**Schema** (refines the brief's table list; the primary keys matter)

```sql
filings(cik VARCHAR, ticker VARCHAR, form VARCHAR, accession VARCHAR PRIMARY KEY,
        filed_date DATE, report_date DATE, primary_doc VARCHAR, url VARCHAR,
        fetched_at TIMESTAMP, raw_path VARCHAR)

sections(accession VARCHAR, item VARCHAR, text VARCHAR, char_count INTEGER,
         parse_status VARCHAR,           -- ok | ok_reference | quarantined
         PRIMARY KEY (accession, item))

quarantine(accession VARCHAR, stage VARCHAR, item VARCHAR, reason VARCHAR,
           detail VARCHAR, created_at TIMESTAMP,
           PRIMARY KEY (accession, stage, item))

chunks(accession VARCHAR, item VARCHAR, para_idx INTEGER, chunk_id VARCHAR,
       text VARCHAR, n_words INTEGER,
       PRIMARY KEY (accession, item, para_idx))

embeddings(chunk_id VARCHAR, embed_spec VARCHAR, vector FLOAT[768],
           created_at TIMESTAMP, PRIMARY KEY (chunk_id, embed_spec))

chunk_diffs(accession VARCHAR, prev_accession VARCHAR, item VARCHAR,
            chunk_id VARCHAR, para_idx INTEGER,
            status VARCHAR,              -- added | removed | modified | unchanged
            matched_prev_chunk_id VARCHAR, similarity DOUBLE,
            lexical_ratio DOUBLE)        -- optional diagnostic

pipeline_runs(run_id VARCHAR, stage VARCHAR, started_at TIMESTAMP,
              finished_at TIMESTAMP, rows_in INTEGER, rows_out INTEGER,
              rows_quarantined INTEGER, note VARCHAR)
```

Two things differ from the brief on purpose. Check the AI kept them:
1. `chunks` is keyed on `(accession, item, para_idx)`, **not** on `chunk_id`. The whole point of content hashing is that the same paragraph appears in many filings with the same `chunk_id`, so `chunk_id` can't be unique in `chunks`. It is unique in `embeddings`.
2. The embedding cache is keyed on `embed_spec`, not just the model name. `embed_spec` is something like `nomic-embed-text|search_document|v1`. If you ever change the prefix or the model, the old vectors must not be reused.

**Done when**
- `make setup && make test` passes on an empty test suite plus one test that creates the schema in a temp DuckDB file.
- `fd --help` lists all commands.
- `git status` does not list `.env`, `.venv/` or `data/` before the first commit.
- **Commit and push:** `git commit -m "step 0: scaffold, schema, makefile"`, then `git push`. Check the commit shows on GitHub before starting the next step.

---

## Step 1: Polite ingestion for WMT (1.5 h). Feeds: DE

### Atoms

**HTTP request and response.** Your code sends a request (method `GET`, a URL, headers). The server sends back a status code and a body. `200` OK. `403` forbidden (for SEC, almost always a missing User-Agent). `404` not found. `429` too many requests. `5xx` server error, worth retrying.

**Rate limit and token bucket.** A token bucket holds up to N tokens and refills at R tokens per second. Each request takes one token; if the bucket is empty, the request waits. With R = 8, you can never exceed 8 requests per second averaged over any second, no matter how the code is called.

**Exponential backoff.** When a request fails with 429 or 5xx, wait 1 s, then 2, 4, 8 (plus a little randomness, called jitter, so parallel clients don't retry in sync), up to a cap. If the server sends a `Retry-After` header, obey it.

**Cache and idempotency.** A cache is a local copy keyed by something stable. Here the key is the accession number. Idempotent means "running it again changes nothing". A light switch set to ON is idempotent; a toggle button isn't. Fetch is idempotent because a second run finds every file already in the cache and does nothing.

### Build

`fd/http.py`, the only SEC client:
- Loads `SEC_USER_AGENT` from `.env`. Missing or not matching "something, a space, something with @" means it raises before any request.
- Token bucket at `config.MAX_RPS`, with **capacity 1** (requests spaced at least `1/MAX_RPS` = 125 ms apart). A bucket of capacity 8 that starts full allows about 16 requests in its first second (8 burst plus 8 refilled), so it would not really cap at 8 per second.
- Retries 429 and 5xx with exponential backoff and jitter, honors `Retry-After`, gives up after a set number of tries and raises.
- Does **not** retry 403 or 404. A 403 is a config bug; retrying it just hammers the SEC.
- Sets `Accept-Encoding: gzip, deflate`, as the SEC asks.
- Counts requests made in a module-level counter that tests can read.

`fd/discover.py`:
- For each configured CIK, fetches `https://data.sec.gov/submissions/CIK{cik:010d}.json`.
- `filings.recent` is a set of parallel lists. Zip `form`, `accessionNumber`, `filingDate`, `reportDate`, `primaryDocument` by index.
- **Also reads `filings.files`.** `recent` holds roughly the last year or last 1,000 filings, whichever is more. Walmart files a lot of insider forms (Form 4), so three years of 10-Ks may not all be in `recent`. The older pages are listed in `filings.files` and live at `https://data.sec.gov/submissions/{name}`.
- Keeps forms exactly `10-K` and `10-Q`. Amendments (`10-K/A`, `10-Q/A`) are excluded and logged as a count, not silently dropped.
- Selects the latest 3 10-Ks and latest 4 10-Qs per company by `filing_date`.
- Builds the document URL: `https://www.sec.gov/Archives/edgar/data/{cik as int}/{accession without dashes}/{primaryDocument}`.
- Upserts into `filings` (insert new, leave existing untouched).
- Submissions JSON is cached with the date in the filename, `data/raw/submissions/{cik}/{YYYY-MM-DD}.json`, so it's fetched at most once a day. It changes when new filings arrive, so "cache forever" would mean never discovering new filings. The never-re-download rule applies to filings, which never change.

`fd/fetch.py`:
- For each row in `filings` with no `raw_path`, downloads the primary document to `data/raw/{cik}/{accession}.html.gz`.
- Writes to a temp file and renames it into place when complete. A crash mid-download must not leave a half file that looks cached.
- If the file already exists, makes zero requests for it.
- 404 goes to `quarantine` with `stage='fetch'`.

### Traps to check
- Any `import httpx` or `requests` outside `fd/http.py` that talks to sec.gov.
- `asyncio.gather` over many URLs with no limiter. The bucket must sit under every request, including concurrent ones.
- A User-Agent hard-coded in source instead of read from `.env`.
- Only reading `filings.recent`.
- Cache check that looks at the DB instead of the file on disk (or vice versa). Check: file exists and is non-empty, then skip.

### Done when
- Unit test with `respx`: run `discover` + `fetch` for WMT against mocked responses, then run again, and the request counter is **0** on the second run.
- Unit test: missing `SEC_USER_AGENT` raises before any request.
- Unit test: a mocked 429 then 200 succeeds and waits; a mocked 403 fails immediately with no retry.
- Unit test: the limiter (capacity 1), called 40 times, takes at least 39 / 8 = 4.875 seconds, and no 1-second window holds more than 8 calls. Use a fake clock so the test is fast and exact.
- Real run for WMT: `fd discover --ticker WMT && fd fetch --ticker WMT`. Then the same commands again; the log shows zero downloads.
- `SELECT form, count(*) FROM filings GROUP BY form` shows 3 10-Ks and 4 10-Qs for WMT.
- **Commit and push:** `git commit -m "step 1: polite ingestion (http, discover, fetch)"`, then `git push`. Check the commit shows on GitHub before starting the next step.

**Rebuild target later:** Learning Module 1.

---

## Step 2: Parse + quarantine for WMT (2.5 h). Feeds: DE

This is the hardest step. Budget for it.

### Atoms

**What's in a 10-K and a 10-Q.** A 10-K is the annual report; a 10-Q is the quarterly report for Q1 to Q3 (there's no Q4 10-Q, the 10-K covers it). Both are split into numbered Items.

| Form | Item | Contents | Ends where |
|---|---|---|---|
| 10-K | Item 1A | Risk Factors | Item 1B (Unresolved Staff Comments), or Item 1C (Cybersecurity, required since 2023), or Item 2 |
| 10-K | Item 7 | MD&A, management's discussion of results | Item 7A or Item 8 |
| 10-Q | Part I, Item 2 | MD&A | Part I, Item 3 |
| 10-Q | Part II, Item 1A | Risk Factors (often just "no material changes") | Part II, Item 2 |

**What the HTML looks like.** Modern filings are inline XBRL: HTML with hidden machine-readable tags mixed in. There's a hidden header block (`ix:header`) and elements styled `display:none` that contain data, not prose. They must be removed before extracting text.

**Rules-based boundary finding.** Convert HTML to text with one block per line, find lines that look like an Item heading with a regular expression, and take the text between this Item's heading and the next Item's heading.

### Build

`fd/parse/html_to_text.py`:
- Parse with BeautifulSoup and `lxml`.
- Remove `ix:header`, `script`, `style`, and elements with `display:none`.
- **Tables: exclude in v1** and count how many were dropped per section. MD&A tables flatten into number soup that pollutes chunks and retrieval. This is a stated limitation in the README, not a hidden one.
- Emit one line per block element (`p`, `div`, `li`, headings). Strip lines that are just a page number or "Table of Contents".

`fd/parse/items.py`:
- Heading regex per item, case-insensitive, tolerant of `Item 1A.`, `ITEM 1A:`, `Item 1A -`, non-breaking spaces, and the heading split across two lines.
- **The table-of-contents trap.** Every 10-K mentions "Item 1A. Risk Factors" twice: once in the table of contents near the top, once at the real section. The TOC match is followed by a few dozen characters before the next item heading. The real one is followed by tens of thousands. Pick the occurrence with the longest span to the next item heading, and test that this works on the fixture.
- **The 10-Q Part trap.** "Item 2" appears in Part I (MD&A) and in Part II (Unregistered Sales of Equity Securities). Find the "Part II" heading first and search for Part I items before it and Part II items after it.
- Statuses:
  - `ok`: found, above a minimum length.
  - `ok_reference`: found but short and says something like "no material changes" from the 10-K. Common for 10-Q Part II Item 1A. Kept, chunked, and counted separately in parse coverage.
  - Quarantined: not found, found but empty, or the text says it's incorporated by reference to an exhibit (some companies put MD&A in Exhibit 13). The reason is a short code (`item_not_found`, `item_empty`, `incorporated_by_reference`, `html_parse_error`) plus a detail string.

**Parse coverage definition** (write it in the code's docstring and README exactly): the share of fetched filings where every target Item for that form ended with status `ok` or `ok_reference`. Report `ok_reference` as its own count too.

### Fixtures

`tests/fixtures/` gets:
- One real WMT 10-K, trimmed: keep the TOC, the Item 1A and Item 7 headings with a few paragraphs each, and the following headings. A few hundred KB at most.
- One real WMT 10-Q, trimmed the same way, keeping both Parts.
- One synthetic broken filing with no Item headings.

### Traps to check
- Regex that matches "Item 1A" in the TOC and returns a 50-character section.
- Regex that matches "item 7" inside a sentence like "as discussed in Item 7" in the middle of a paragraph. Headings should be anchored to the start of a line.
- 10-K Item 1A ending at Item 2 even when Item 1B or 1C exists.
- Quietly returning an empty string instead of quarantining.

### Done when
- Tests on all three fixtures: correct start text, correct end text, TOC not selected, Part I and Part II Item 2 not confused, broken fixture lands in `quarantine` with `item_not_found`.
- Idempotency test: run parse twice, `sections` and `quarantine` are identical (compare all columns except timestamps).
- Real run on WMT, then show:
  ```sql
  SELECT f.form, s.item, s.parse_status, s.char_count
  FROM sections s JOIN filings f USING (accession) ORDER BY f.filed_date, s.item;
  SELECT * FROM quarantine;
  ```
  You read the first and last 300 characters of at least two sections against the filing on sec.gov. The kickoff prompt asks the AI to show you this before scaling.
- **Commit and push:** `git commit -m "step 2: parse + quarantine"`, then `git push`. Check the commit shows on GitHub before starting the next step.

**Rebuild target later:** Learning Module 2.

---

## Step 3: Chunk (1 h). Feeds: DE

### Atoms

**Hash.** A function that turns any text into a fixed-length string, like a fingerprint. sha256 always gives the same output for the same input, and a one-character change gives a completely different output. So "same hash" means "same text", which is how we detect unchanged paragraphs for free.

**Normalization.** Two paragraphs that differ only in invisible ways (curly vs straight quotes, two spaces vs one, a non-breaking space) should count as the same. Normalize first, then hash.

### Build

`fd/chunk.py`:
- Split each section into paragraphs on the block lines from Step 2.
- Normalize: Unicode NFKC, curly quotes and dashes to plain ASCII equivalents, collapse whitespace, strip. **Keep case.** Lowercasing would merge paragraphs that differ only in a defined term, and you lose nothing by keeping it.
- Merge very short lines (bold risk-factor headings, typically one sentence under ~25 words) into the following paragraph, so the heading travels with its body.
- Split paragraphs over a word cap (start with 300 words) at sentence boundaries, so no chunk can exceed the embed model's context window. Record the cap in config.
- `chunk_id = sha256(normalized_text)`.
- Write `(accession, item, para_idx, chunk_id, text, n_words)`.

### Traps to check
- Hashing the raw text instead of the normalized text.
- `chunk_id` as the primary key of `chunks` (see Step 0).
- Using Python's built-in `hash()`, which changes between runs. It must be `hashlib.sha256`.

### Done when
- Test: two paragraphs that differ only by curly quotes and extra spaces get the same `chunk_id`.
- Test: a paragraph over the cap is split, and every piece is under it.
- Test: chunking the same section twice gives identical rows (idempotency).
- On WMT: the count of distinct `chunk_id` vs total chunk rows across the three 10-Ks. A large overlap is what you expect. Don't write the number anywhere yet; it gets measured properly in Step 9.
- **Commit and push:** `git commit -m "step 3: chunk with content-hash ids"`, then `git push`. Check the commit shows on GitHub before starting the next step.

**Important for Dec 21 to 27:** once you start verifying golden questions, the chunking rules are **frozen**. Golden items store expected `chunk_id`s; changing normalization or the word cap changes the ids and silently breaks every verified item. Step 8 adds a check that fails loudly if that happens.

---

## Step 4: Embedding cache (1 h). Feeds: DE (cost discipline)

### Atoms

**Embedding.** A model turns a piece of text into a list of numbers (here 768 of them), positioned so that texts with similar meaning end up close together.

**Cosine similarity.** A measure of how closely two of those lists point in the same direction. 1.0 means same direction, 0 means unrelated. It ignores length, so a long and a short paragraph about the same thing can still score high.

**Cache keyed on (hash, spec).** If a paragraph's hash is already in the cache for this model and prefix, its vector is reused. Paragraphs repeated across filings are embedded once.

### Build

`fd/llm.py`:
- `embed(texts, kind)` where `kind` is `document` or `query`. Adds the `search_document: ` or `search_query: ` prefix that nomic-embed-text expects. Calls `POST {OLLAMA_HOST}/api/embed` with `input` as a batch list and `truncate: false`, so an over-long input errors instead of being silently cut.
- `generate(...)` for Step 7. Ollama by default, Groq only if `GROQ_API_KEY` is set and a flag asks for it. Never Groq for embeddings.

`fd/embed.py`:
- Selects distinct `chunk_id`s from `chunks` that have no row in `embeddings` for the current `embed_spec` (an anti-join).
- Embeds only those, in batches (start at 32), and inserts.
- Writes `rows_in` (distinct chunk ids considered) and `rows_out` (newly embedded) to `pipeline_runs`.

**Re-embed savings definition.** Write this into the docstring and README so the number can't drift:

> For each filing after a company's first filing of that form, the share of its chunks whose `chunk_id` already appeared in an earlier filing (by `filed_date`) of the same company. Reported as the mean across those filings, plus the overall share: `1 - distinct chunk_ids / total chunk rows`.

This is computed from the `chunks` table by a query, not from embed timings, so it doesn't depend on the order you happened to run things in. Note that identical boilerplate across *different* companies (forward-looking-statement disclaimers) also hash-matches. The per-company definition above excludes that, which keeps the number honest.

### Traps to check
- Prefix missing on documents or on queries. Both must be there.
- Re-embedding everything because the anti-join uses the model name and the code stores `embed_spec`, or the other way round.
- Vectors stored as `DOUBLE[]` (variable length) instead of `FLOAT[768]`. `array_cosine_similarity` needs fixed-size arrays of the same length.
- Embedding test that calls the real Ollama in CI. Unit tests mock `fd/llm.py`. Real-Ollama tests are marked `@pytest.mark.ollama` and skipped in CI.

### Done when
- Test with a fake embedder: run embed twice, second run embeds 0.
- Test: changing `embed_spec` makes everything a miss.
- Real run on WMT 10-Ks. Second run embeds 0.
- **Commit and push:** `git commit -m "step 4: embedding cache keyed on chunk hash"`, then `git push`. Check the commit shows on GitHub before starting the next step.

**Rebuild target later:** Learning Module 4.

---

## Step 5: Diff, WMT end to end (1.5 h). Feeds: DE (change detection)

### Atoms

**Greedy one-to-one matching.** You have the new filing's paragraphs and the previous filing's paragraphs. Some match exactly (same hash). For the rest, compute every pairwise similarity, take the highest pair, lock both paragraphs, take the next highest among the unlocked, and stop when the best remaining is below the threshold. Each paragraph matches at most once.

**Why the threshold needs labels.** "Modified" vs "added" depends on a number (0.90 in D2). Too low and unrelated paragraphs count as edits; too high and a light rewrite looks like a new risk. The only honest way to pick it is against paragraphs you've labeled yourself. Until then, 0.90 is a placeholder and docs say so.

### Build

`fd/diff.py`, per filing and per item:
1. Previous filing = the latest filing with the same CIK and form, an earlier `filed_date`, and a non-quarantined section for this item. None means this is the baseline: write nothing for it and log `baseline` in `pipeline_runs.note`.
2. Exact match on `chunk_id`: status `unchanged`, `matched_prev_chunk_id = chunk_id`, `similarity = 1.0`. Handle duplicates within a filing by matching counts, not sets.
3. Unmatched current vs unmatched previous: cosine similarity from the embedding cache (numpy or DuckDB), greedy one-to-one, at or above `MODIFIED_THRESHOLD` becomes `modified`.
4. Remaining current: `added`. Remaining previous: `removed` (stored with the current filing's accession and the previous paragraph's `chunk_id`, `para_idx` from the previous filing).
5. Optional: `lexical_ratio` (character-level similarity) for every `modified` and near-miss pair. Not used for decisions; it's for comparing against your labels later.
6. Tag 10-Q Q1 diffs (whose previous 10-Q is the prior year's Q3) in `pipeline_runs.note` or a column, per setup decision 6, so the report can say so.

`fd/report.py`: `fd report <accession>` prints a Markdown "what changed" report: counts by status per item, then each added paragraph, each removed paragraph, and each modified paragraph shown as old and new with the similarity. Every paragraph has its citation (accession, item, paragraph index, sec.gov link). The footer says: "Not investment advice. Generated from public SEC filings."

### Traps to check
- Comparing against the previous filing of *any* form (a 10-K diffed against a 10-Q).
- Using set operations on `chunk_id`, which miscounts when a filing repeats a paragraph.
- Many-to-one matches (two new paragraphs both "modified from" the same old one).
- Treating the threshold as tuned.
- Finding "Q1" by calendar month. Retailers' fiscal years don't follow the calendar (WMT's ends Jan 31, so its fiscal Q1 ends Apr 30). Find the fiscal quarter from `reportDate` and the company's `fiscalYearEnd` in the submissions JSON (store `fiscal_year_end` per company), and test it on WMT's dates.

### Done when
- Unit tests on synthetic sections: one unchanged, one lightly edited (modified), one new (added), one deleted (removed), one duplicated paragraph. All five statuses come out right.
- Idempotency test on diff.
- **WMT end to end**, 10-K only: discover, fetch, parse, chunk, embed, diff, report. You read the report for the latest 10-K and spot-check five "added" and five "modified" paragraphs against the actual filings. Note anything wrong in `AI_WORKFLOW.md`.
- Then enable WMT 10-Qs and run again. Only the new filings should be fetched and embedded.
- **Commit and push:** `git commit -m "step 5: diff + what-changed report (WMT end to end)"`, then `git push`. Check the commit shows on GitHub before starting the next step.

**Rebuild target later:** Learning Module 3.

---

## Step 6: Scale to all ten (1 h). Feeds: DE

### Build
- `make run` runs all stages for all configured companies.
- `fd status` prints, from the database (no hand counting):
  - filings discovered and fetched, by company and form
  - parse coverage overall and by company, `ok_reference` count
  - quarantine count by reason
  - chunk rows, distinct chunk ids
  - embeddings stored
  - diff rows by status

### What to look for
- **Quarantine by company.** If one company has most of the quarantine rows, its filings use a heading format the regex doesn't know. Fix the parser for real formats, but don't loosen it until it matches junk. A quarantined filing is an honest result.
- **AMZN.** Expect its MD&A to be dominated by AWS and advertising. Fine. Note what the diff shows; it's an interview talking point.
- **Request count.** About 10 submissions requests (plus any `filings.files` pages) and about 70 filing downloads. If the logs show hundreds, something is re-fetching.

### Done when
- `make run` completes. Running it again makes zero filing downloads and embeds zero new chunks.
- Paste `fd status` output into your notes. These are your first real measured pipeline numbers, but don't put them on a resume until Step 9 generates them into the README by script.
- **Commit and push:** `git commit -m "step 6: all ten companies"`, then `git push`. Check the commit shows on GitHub before starting the next step.

---

## Step 7: Retrieve + answer + citations (2.5 h). Feeds: FDE (and DE for retrieval)

### Atoms

**Retrieval.** Embed the question (with the `search_query: ` prefix), compute cosine similarity against every stored chunk vector, return the top k. With tens of thousands of chunks, comparing against all of them ("brute force") takes well under a second in DuckDB, so no index is needed.

**Grounded answer.** The LLM only sees the retrieved paragraphs and is told to answer from them alone and to cite which ones it used. If they don't contain the answer, it must refuse.

**Citation validity vs citation support.** Validity: the cited paragraph exists and belongs to the cited filing. Support: what the answer claims is actually in that paragraph. Validity is easy; support is what catches hallucinations.

### Build

`fd/retrieve.py`:
- `search(question, k=5, ticker=None, form=None, accession=None, statuses=None)`.
- SQL shape:
  ```sql
  SELECT c.accession, c.item, c.para_idx, c.chunk_id, c.text,
         array_cosine_similarity(e.vector, ?::FLOAT[768]) AS score
  FROM chunks c
  JOIN embeddings e ON e.chunk_id = c.chunk_id AND e.embed_spec = ?
  JOIN filings f USING (accession)
  WHERE (? IS NULL OR f.ticker = ?) ...
  ORDER BY score DESC LIMIT ?;
  ```
- Ticker filter from the question by a simple alias map in config ("Walmart", "WMT", "Home Depot", "Lowe's", ...). Rule-based and logged, not an LLM call.
- Change questions ("added", "new risk", "removed", "changed", "compared to last year"): restrict to `chunk_diffs` rows with status `added`, `modified` or `removed` for the latest filing of that company. Also rule-based.

`fd/answer.py`:
- **Advice pre-filter, before any retrieval:** questions asking whether to buy, sell or hold, for price targets, or for valuation opinions are refused with a fixed message. Deterministic, tested.
- Prompt: the k paragraphs as numbered blocks `[C1]` to `[C5]`, each with ticker, form, filed date, item and paragraph index. Instructions: answer only from these blocks, cite block labels for every claim, quote numbers exactly, refuse if the blocks don't contain the answer, never give investment advice.
- Ask Ollama for JSON output: `{"refused": bool, "answer": str, "citations": ["C2", ...]}`. Temperature 0 and a fixed seed, so runs are as repeatable as the model allows.
- Map `C2` back to `(accession, item, para_idx, chunk_id, url)`.
- Malformed JSON: one retry, then a logged failure, never a crash.

`fd/citations/` (no LLM imports, enforced by a test that greps the folder):
- `validity.py`: each citation's `chunk_id` exists in `chunks` with that accession and item.
- `support.py`: extract every number (handle `$`, `%`, commas, decimals, "billion"/"million") and every quoted phrase from the answer. Each must appear in the normalized text of at least one cited paragraph. A non-refused answer with zero citations fails.
- Returns a per-answer result with the list of unsupported tokens, so a failure is explainable.

CLI: `fd ask "What did Target add to its risk factors in its latest 10-K?"` prints the answer, the citations with links, and the checker results.

### Traps to check
- Query embedded without the `search_query: ` prefix.
- Citation check that only checks the format of `C2`, not that the chunk exists.
- Support check that passes when the answer has no numbers or quotes and also no citations.
- A system prompt that says "you are a financial advisor" or anything like it.
- Any LLM call inside `fd/citations/`.

### Done when
- Unit tests for support: an answer quoting "$1.2 billion" passes when the paragraph says "$1.2 billion" and fails when it says "$1.3 billion"; quoted phrase present passes, absent fails; non-refused with no citations fails.
- Unit test: advice questions are refused without calling the LLM (mock asserts zero calls).
- Unit test: no file under `fd/citations/` imports `fd.llm`, `httpx`, `ollama` or `groq`.
- Manual: five real questions across three companies. Click each sec.gov link and find the paragraph.
- **Commit and push:** `git commit -m "step 7: retrieval, cited answers, deterministic citation checks"`, then `git push`. Check the commit shows on GitHub before starting the next step.

**Rebuild target later:** Learning Module 5.

---

## Step 8: Evals + CI gate (2.5 h). Feeds: FDE

### Atoms

**Golden dataset.** A fixed set of questions with known correct answers, checked by a human against the source. Every change to the system is measured against it. If the answers weren't checked by a human, the gate measures nothing.

**Held-out split.** About a quarter of the golden items are set aside and never looked at while tuning thresholds or prompts. They tell you whether improvements are real or you just fit the tuning set.

**recall@5.** For questions that have an answer: the share where at least one expected paragraph is in the top 5 retrieved.

**LLM-as-judge.** Using a model to grade answers. Cheap but unreliable until you've measured how often it agrees with you on items you graded yourself. Until that agreement number exists, the judge is reported, never trusted, never gating.

### Build

**Files**

`evals/drafts.yaml`: the AI may write up to ~50 draft questions here, mixed per the brief (~15 factual, ~15 change, ~10 refusal, plus spares). Nothing here counts.

`evals/golden.yaml` (tuning) and `evals/holdout.yaml` (held out), same schema:
```yaml
- id: g001
  type: factual            # factual | change | refusal
  question: "What does Costco list as a main supply-chain risk in its latest 10-K?"
  expected:
    ticker: COST
    accession: "[fill]"
    item: "1A"
    chunk_ids: ["[sha256]"]
    must_contain: "[a short exact phrase from the paragraph]"
  reference_answer: "[your short answer]"
  verified_by: null        # you set this to Pranav, never the AI
  verified_date: null      # YYYY-MM-DD, Central
  notes: ""
```
`must_contain` is the safety net for the chunk-id freeze. If chunking changes and the expected `chunk_id` no longer exists, the eval finds the paragraph by phrase, reports the item as `stale`, and the gate fails until you re-verify. That's a loud failure instead of a silent one.

Split assignment: decided **when you verify an item**, by a fixed rule (for example, the last hex digit of `sha256(id)` in 0 to 3 goes to holdout). Decide the rule now and never move items between files after seeing results.

`evals/change_labels.yaml`: ~60 paragraph pairs, each with `accession`, `prev_accession`, `item`, the two `chunk_id`s (or one, for added and removed), your label, `labeled_by`, `labeled_date`. Use the same split rule so threshold tuning has a held-out check too.

`evals/thresholds.yaml`: every threshold starts as `null`. Set them after your first full run on the **tuning split only**, at or a little below what you measured, and write the date and the results file they came from next to them.

**Commands**

- `fd evals` (Tier 2, local, needs Ollama): runs only verified items. Outputs `evals/results/{timestamp}.json` with:
  - `timestamp` (Central), git commit, `embed_spec`, generation model and backend (Ollama or Groq, never mixed in one run), a hardware note (your Mac model and RAM, typed once in config)
  - `source_hashes`: sha256 of `fd/answer.py`, `fd/retrieve.py`, `fd/embed.py`, `fd/diff.py`, `fd/config.py`
  - counts: verified items per split per type, stale items
  - metrics, each per split (tuning and holdout separately):
    - recall@5
    - citation validity rate, citation support rate
    - correct-refusal rate (refused among should-refuse), false-refusal rate (refused among answerable)
    - change detection precision and recall per class
    - judge correctness and judge-vs-human agreement (`null` until you've labeled 20 items)
    - pipeline: re-embed savings, parse coverage, quarantine count, end-to-end runtime
- `fd evals --record`: also writes `evals/recorded/{id}.json` per item with the question, the retrieved chunks with text, and the raw LLM output.
- `fd evals --ragas`: optional, Ollama as judge, reported in its own block, never gating. First to cut.
- `fd label-pairs`: an interactive helper that samples pairs from `chunk_diffs` (stratified across statuses and concentrated near the threshold, where labels are most informative) and asks you for a label in the terminal. It never labels anything itself.
- `fd gate` (Tier 1, runs in CI): no Ollama, no network.
  1. Load the newest results JSON.
  2. Recompute `source_hashes` and compare. Mismatch fails with "eval results are stale, run `make evals`".
  3. Compare metrics to `thresholds.yaml`. Any `null` threshold is reported as "not yet gated".
  4. If there are zero verified items, print "gate inactive: 0 verified golden items" and exit 0. That's honest during the build week, and the README says the gate is inactive until the golden set is verified.

**CI** (`.github/workflows/ci.yml`), on pull requests and pushes to `main`, Python 3.12 on `ubuntu-latest`:
1. Install from `pyproject.toml`.
2. `ruff check .`
3. `pytest -m "not ollama"`: unit, parser-on-fixtures, idempotency, diff, citation checker.
4. Replay test: for each file in `evals/recorded/`, feed the stored LLM output through the JSON parser and the citation checkers and assert the same results as recorded. This tests every deterministic part of the answer path without a GPU.
5. `fd gate`.

### Traps to check
- The AI filling `verified_by`. Grep for it in the diff before you accept the commit.
- Thresholds chosen by looking at holdout numbers.
- recall@5 computed over refusal questions (they have no expected paragraph; exclude them).
- A gate that exits 0 when results are stale.
- CI trying to reach Ollama or sec.gov.

### Done when
- `make test` passes, including replay tests on a few recorded items made from drafts (drafts can be recorded for testing the machinery; they still don't count in metrics).
- `fd gate` prints "gate inactive" with 0 verified items, and fails when you edit `fd/retrieve.py` without re-running evals.
- A PR on GitHub shows the CI run green.
- **Commit and push:** `git commit -m "step 8: evals harness + two-tier CI gate"`, then `git push`. Check the commit shows on GitHub before starting the next step.

**Rebuild target later:** Learning Module 6.

---

## Step 9: README, metrics, AI_WORKFLOW, handoff (1 h)

### Build
- `fd metrics --write-readme` replaces the content between markers in the README (`<!-- metrics:start -->` and `<!-- metrics:end -->`) with numbers from the database and the latest results JSON, plus the date and commit. You never type these numbers by hand. Anything not measured shows `[TBD]`.
- README sections, per CLAUDE.md: What it does; Why it's built this way; Quickstart (clean clone); SEC fair-access compliance (User-Agent, 8 req/s cap, cache, never re-download); Pipeline metrics; Evals (gate status, verified count, held-out reported separately); Limitations (tables excluded, rules-based parser, threshold placeholder until labeled, 10 companies, local 7B model, not real-time, EDGAR indexes update nightly); Not investment advice; AI workflow link.
- `AI_WORKFLOW.md`: tools used, where AI helped, every caught mistake from the two days.
- **Commit and push:** `git commit -m "step 9: readme, metrics, ai workflow"`, then `git push`, before the clean-clone check below (the check clones from GitHub, so it only tests what you pushed).

### Clean-clone check
```zsh
cd /tmp && rm -rf fd-check && git clone https://github.com/rajisworking16/filingdelta fd-check
cd fd-check && cp ~/projects/filingdelta/.env . && make setup && make test
```
Must pass without your `data/` folder. If it needs data to run tests, a test is reaching outside the fixtures.

### What you may and may not claim on Dec 20

| Claim | Allowed on Dec 20? |
|---|---|
| Built an idempotent, incremental SEC ingestion pipeline with quarantine | Yes, with "AI-assisted build" honesty in interviews, and only narrated after your Module 1 to 3 rebuilds |
| Any pipeline number (filings, parse coverage, re-embed savings) | Only as generated into the README by Step 9, copied exactly |
| Any eval number (recall@5, citation support, refusal rates) | **No.** Nothing is verified yet. Wait for Dec 21 to 27 |
| "CI-gated" | Say "two-tier CI gate built; activates on verified golden set" until it's active |
| Modified threshold | Say "placeholder, tuned against hand labels" only after you've labeled |

Keep DE and FDE claims apart. Pipeline, idempotency, quarantine, incremental embedding and data quality belong on the DE resume. Golden set, retrieval and citation evals, refusal behavior, judge calibration and the CI gate belong on the FDE resume.

---

## Step 10: Optional API + UI (only if Steps 0 to 9 are done)

- FastAPI: `POST /ask`, `GET /filings`, `GET /report/{accession}`. Thin wrappers over the same functions the CLI calls.
- A small React + TypeScript page with two tabs: Ask (answer, citations with sec.gov links, checker badges) and What Changed (pick company and filing, see the report).
- "Not investment advice" visible on both tabs.
- No new logic lives in the API or UI. If it needs logic, it goes in `fd/` with tests.

---

## Part 3: After the build, Dec 21 to 27 (3 to 4 hours, before the audit)

This is where the eval numbers become real. In order:

1. **Freeze chunking.** Tag the commit (`git tag chunking-v1`). Any later change to `fd/chunk.py` or the parser means re-verifying affected items.
2. **Verify golden questions.** For each draft: open the filing on sec.gov, find the paragraph, run `fd show-chunk <accession> <item> <para_idx>` (ask Claude Code to add this small helper) to get the `chunk_id`, write `must_contain` and your own short reference answer, set `verified_by: Pranav` and today's date, and move it to `golden.yaml` or `holdout.yaml` by the split rule. Rewrite or delete drafts that are wrong. Target about 40 verified.
3. **Label change pairs.** `fd label-pairs` until about 60.
4. **Label 20 answers yourself** for judge agreement.
5. **Run `make evals`**, set `thresholds.yaml` from the tuning split, commit results and thresholds together, and run `fd metrics --write-readme`.
6. **Tune the modified threshold** on the tuning labels, report holdout precision and recall at the chosen value, and update `MODIFIED_THRESHOLD` with a comment pointing to the results file. Because `fd/config.py` changed, re-run evals so the gate's hashes match.

---

## Handoff block for `04_HANDOFF.md` at the end of Dec 20

Fill only what's true.

```markdown
**Last updated:** 2026-12-20 (Central)

## Status
- Phase: build done through Step [ ]. Optional UI: [built / skipped].
- Clean-clone check: [pass / fail].
- CI on main: [green / red]. Eval gate: inactive (0 verified items).

## Measured numbers (from README metrics block, commit [sha])
- Filings processed: [ ]
- Parse coverage: [ ] (ok_reference: [ ])
- Quarantine count: [ ] by reason [ ]
- Re-embed savings: [ ]
- End-to-end runtime on my Mac: [ ]
- Eval metrics: none yet (golden set unverified)

## Decisions made during the build
- [ ]

## AI mistakes caught (also in AI_WORKFLOW.md)
- [ ]

## Golden set progress
- Drafted: [ ]. Verified: 0. Change pairs labeled: 0.

## Learning checkpoints passed
- None yet.

## Next step
Dec 21 to 27: freeze chunking, verify golden set, label pairs, run make evals. Then start Module 0 atoms.
```

# AI_WORKFLOW.md

This repo was built with AI coding tools (Claude Code and Codex) and is being learned and rebuilt by hand by its owner. This file is the honest record of that.

## Tools used
| Tool | Used for |
|---|---|
| Claude Code | Built Steps 0 to 9 in one supervised run on 2026-12-14 from docs/BUILD_GUIDE.md: code, tests, fixtures, draft eval questions, CI. Log in docs/BUILD_LOG.md |
| Codex | Not used in the 2026-12-14 build run |

## Where AI helped
- 2026-12-14 fd/http.py, discover.py, fetch.py: polite SEC client (User-Agent guard, capacity-1 token bucket, backoff), discovery incl. `filings.files` pages, gzip raw cache with atomic writes
- 2026-12-14 fd/fiscal.py: fiscal quarter from period end + fiscal year end, checked against real 10-Q cover pages for seven companies
- 2026-12-14 fd/parse/: HTML to text (layout vs data tables, footers), Item boundary finder (TOC trap, 10-Q Parts), quarantine; trimmed real WMT fixtures
- 2026-12-14 fd/chunk.py, embed.py, diff.py, report.py: content-hash chunks, embedding cache, one-to-one diff, "what changed" report
- 2026-12-14 fd/retrieve.py, answer.py, citations/: rule-based query planning, cited answers, deterministic validity and support checks
- 2026-12-14 fd/evals/, CI: eval run, gate, replay fixtures, 50 UNVERIFIED draft questions in evals/drafts.yaml

## Where AI was wrong, and how it was caught
| Date | Module | What was wrong | How it was caught (test / eval / review) | Fix |
|---|---|---|---|---|
| 2026-12-14 | docs/BUILD_GUIDE.md Step 1 (SEC rate limiter spec) | Specified a token bucket with capacity 8 refilling at 8/s, which lets about 16 requests through in the first second and breaks the 8 req/s cap. The first corrected version repeated the mistake. | Review | Capacity 1, 125 ms spacing; Step 1 test asserts 40 calls take at least 4.875 s and no 1-second window holds more than 8 calls, on a fake clock |
| 2026-12-14 | fd/http.py | `SecClient(user_agent="")` treated the empty string as "not given" (`user_agent or load_user_agent()`) and silently fell back to `.env`, so an explicitly empty User-Agent was accepted | Test (`test_malformed_user_agent_rejected[]`) | Only `None` loads from `.env`; any given value is validated |
| 2026-12-14 | fd/parse/html_to_text.py | First version dropped every `<table>`, following the "exclude tables" rule literally. WMT puts its Item headings ("ITEM 1A." / "RISK FACTORS") and its table of contents in layout tables, so no Item headings survived and every section would have been `item_not_found` | Run (real WMT 10-K text dump showed Part headings but zero Item headings) | Keep tables with at most one non-empty row or any Item/Part heading row as text; drop and count only data tables |
| 2026-12-14 | fd/chunk.py | Sentence splitter treated every ". " + capital as a sentence end, so "U.S. Environmental Protection Agency" was cut after "U.S."; and paragraphs cut by page breaks became separate chunks starting mid-sentence (40 lowercase-start chunks in WMT 10-Ks) | Review (Step 5 spot-check of modified/added paragraphs) | Abbreviation/initials-aware splitting; re-join page-break continuations; split giant list sentences at semicolons before a word cut. Tests added |
| 2026-12-14 | fd/parse/items.py | Reference-language patterns missed TGT's "risk factors discussed in Part I, Item 1A, Risk Factors of our Form 10-K", so two genuine reference sections were quarantined as `item_empty` | Run (Step 6 quarantine review by company) | Added the "discussed/described/... in ... Form 10-K" pattern with a test; BBY/KR 10-Q Part II 1A stays quarantined because those filings omit the item (TOC confirms) |
| 2026-12-14 | build process (step commit helper) | Step 7 was committed and pushed while `make test` failed on a ruff line-length error: the command piped `make test` into `tail`, so the failure's exit status was lost and the commit step ran | Review (read the command output after the push) | Fixed the line in a follow-up commit; the helper now runs `make test` itself with `set -o pipefail` and refuses to commit on failure |
| 2026-12-14 | fd/retrieve.py | Two retrieval-planning bugs: any question containing "quarter" was routed to 10-Qs (Amazon's Q1 guidance lives in its 10-K), and the embedded query kept company names and form words ("Best Buy ... latest 10-K"), so every Best Buy paragraph scored alike and the rare-earth paragraph fell to 7th | Run (draft smoke run with `fd evals --record`) | Form rule needs "10-Q"/"quarterly report"; names and form words are stripped from the embedded text (they are already filters). Tests added |
| 2026-12-14 | fd/parse/html_to_text.py | Running page footers ("TARGET CORPORATION 2025 Form 10-K 14") were merged into the next paragraph's chunk | Review (reading draft candidate paragraphs) | Drop short lines naming Form 10-K/10-Q and ending in a page number; test added; done before the chunking freeze |
| 2026-12-14 | fd/chunk.py | Short-heading merge only handled headings under 25 words, so WMT/HD/LOW risk headings of 25 to 60 words became heading-only chunks with their evidence in the next chunk. Logged as "flagged for review" in Step 3 but not fixed before golden drafts were written against those chunk ids | Review (pre-freeze chunking review, docs/CHUNKING_REVIEW.md) | Long one-sentence risk headings in Item 1A / II-1A merge into the following paragraph; tests added; re-chunked before `chunking-v1` |
| 2026-12-14 | build process (finishing run) | Commit cf1983d (golden set) was pushed while `make test` failed: `test_committed_eval_files_have_no_verified_items` still encoded the old "AI never verifies" rule. Same root cause as the Step 7 row: `make test | tail` without `pipefail`, so the commit ran anyway | Review (read the test output right after the push) | Replaced the guard with a test that every golden item names its verifier, AI-verified items say "not human-reviewed", and each item sits in the file its split rule assigns; later commits run with `set -o pipefail` |

## Human-verified data
- Golden questions verified by me against the filing text: [count] of [count] drafted
- Change-detection pairs labeled by me: [count]

## What I rebuilt by hand
| Module | Date rebuilt | Can narrate? |
|---|---|---|
| Polite ingestion (http + cache) | | |
| Parsing + quarantine | | |
| Chunking + diff | | |
| Incremental embedding | | |
| Retrieval + citations | | |
| Evals + CI gate | | |

## What I'd still not trust without review
- [fill in honestly]

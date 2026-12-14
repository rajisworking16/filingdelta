# FilingDelta: Setup Report

**Date:** 2026-12-14 (Central)

## Environment (measured)
- Python 3.12.14, venv at .venv/
- Ollama 0.40.15
- nomic-embed-text vector length: 768
- nomic-embed-text context length: 2048
- qwen2.5:7b first-reply time: 4.09 s (reply: OK)
- data/: local folder (gitignored)

## CIKs (from sec.gov company_tickers.json)
```
WMT 0000104169 Walmart Inc.
TGT 0000027419 TARGET CORP
COST 0000909832 COSTCO WHOLESALE CORP /NEW
KR 0000056873 KROGER CO
HD 0000354950 HOME DEPOT, INC.
LOW 0000060667 LOWES COMPANIES INC
AMZN 0001018724 AMAZON COM INC
BBY 0000764478 BEST BUY CO INC
DG 0000029534 DOLLAR GENERAL CORP
DLTR 0000935703 DOLLAR TREE, INC.
```

## SEC check (2 requests, both HTTP 200)
- WMT fiscalYearEnd: 0131 (fiscal Q1 ends Apr 30, so Q1 10-Qs are filed around late May / early June)
- WMT `filings.recent`: 1000 filings, oldest 2023-06-29; holds all 3 latest 10-Ks and 14 10-K/10-Q rows; 0 amendments
- Extra submissions pages in `filings.files`: 2

## Decisions
1. Ragas: optional, reported, never gates
2. Companies: the 10 retailers
3. Repo name: filingdelta
4. Stage order: embed before diff (approved 2026-12-13)
5. Freshness check by content hash (approved 2026-12-13)
6. 10-Q diff baseline: previous 10-Q, Q1 diffs tagged (approved 2026-12-13)
7. Push to GitHub after every build step (2026-12-13)
8. Generation model tag: qwen2.5:7b (2026-12-14)
9. Embed chunk cap: plan against nomic-embed-text's 2048-token context; truncate: false (2026-12-14)
10. Submissions JSON cached at most once a day; filing documents never re-fetched (2026-12-14)
11. SEC limiter: token bucket capacity 1 at 8 req/s, 125 ms spacing (2026-12-14)
12. Fiscal quarters from reportDate + fiscalYearEnd, never calendar month (2026-12-14)

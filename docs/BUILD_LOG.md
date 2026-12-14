# Build log

One line per finished step. No metric values here.

| Step | Date/time (Central) | Commit | Tests | Note |
|---|---|---|---|---|
| step 0 | 2026-12-14 14:35 | 2577f44 | 4 passed, ruff clean | schema + CLI stubs; companies table and fiscal_period/q1 tag columns added beyond guide schema |
| step 1 | 2026-12-14 14:38 | b2830d1 | 41 passed, ruff clean | WMT real run; rerun made 0 SEC requests; fiscal.py + WMT real-data cases; AI_WORKFLOW row (empty UA fallback) |
| step 2 | 2026-12-14 14:42 | ab81d55 | 57 passed, ruff clean | WMT 14/14 sections parsed (10-Q II-1A ok_reference); trimmed WMT fixtures; AI_WORKFLOW row (layout tables); Pranav to spot-check vs sec.gov |
| step 3 | 2026-12-14 14:43 | a62618e | 66 passed, ruff clean | WMT 10-K chunked; no chunk over the word cap; long bold risk headings (>25 words) stay separate chunks, flagged for review |
| step 4 | 2026-12-14 14:44 | ce86ffa | 71 passed + 1 ollama test, ruff clean | WMT 10-K embedded; second run embedded 0; truncate:false verified against real Ollama |

# Build log

One line per finished step. No metric values here.

| Step | Date/time (Central) | Commit | Tests | Note |
|---|---|---|---|---|
| step 0 | 2026-12-14 14:35 | 2577f44 | 4 passed, ruff clean | schema + CLI stubs; companies table and fiscal_period/q1 tag columns added beyond guide schema |
| step 1 | 2026-12-14 14:38 | b2830d1 | 41 passed, ruff clean | WMT real run; rerun made 0 SEC requests; fiscal.py + WMT real-data cases; AI_WORKFLOW row (empty UA fallback) |
| step 2 | 2026-12-14 14:42 | ab81d55 | 57 passed, ruff clean | WMT 14/14 sections parsed (10-Q II-1A ok_reference); trimmed WMT fixtures; AI_WORKFLOW row (layout tables); Pranav to spot-check vs sec.gov |
| step 3 | 2026-12-14 14:43 | a62618e | 66 passed, ruff clean | WMT 10-K chunked; no chunk over the word cap; long bold risk headings (>25 words) stay separate chunks, flagged for review |
| step 4 | 2026-12-14 14:44 | ce86ffa | 71 passed + 1 ollama test, ruff clean | WMT 10-K embedded; second run embedded 0; truncate:false verified against real Ollama |
| step 5 | 2026-12-14 14:49 | 0436a59 | 82 passed + 1 ollama test, ruff clean | WMT 10-K then 10-Q end to end; Q1 10-Q tagged vs prior Q3; spot-check found chunking bugs (AI_WORKFLOW row), fixed before chunking freeze |
| step 6 | 2026-12-14 14:55 | c86c9ba | 94 passed + 1 ollama test, ruff clean | make run x2: requests ok (second run 0 downloads, 0 new embeddings); fd status added; remaining quarantine = BBY/KR 10-Qs omit Part II 1A; fiscal real cases for TGT KR DG BBY COST |
| step 7 | 2026-12-14 14:59 | ea921cc | 121 passed + 1 ollama test; ruff FAILED at this commit (fixed in next commit, see AI_WORKFLOW) | 5 real questions (TGT, WMT, COST, HD, LOW advice refusal) all valid+supported; Groq path present, off by default, not called |
| step 8 | 2026-12-14 15:14 | 79607a1 | 146 passed (incl. 8 replay) + 1 ollama test, ruff clean | 50 unverified drafts; 8 recorded for replay (drafts_smoke only); fd evals results with 0 verified -> metrics null; fd gate INACTIVE, fails on stale hash; show-chunk + label-pairs added |
| step 9 | 2026-12-14 15:16 | d7b8e2c | 146 passed + 1 ollama test, ruff clean | README with [TBD] for every number; fd metrics -> evals/results/pipeline_metrics.json (not reviewed, not in README); AI_WORKFLOW tools + where AI helped |
| step 10 | 2026-12-14 15:19 | 25a0ef0 | 149 passed + 1 ollama test, ruff clean; web tsc+vite build ok | FastAPI wrappers (ask/filings/report) smoke-tested live; React+TS two-tab UI with disclaimer on both tabs; CI web job |
| part 3: chunking freeze | 2026-12-14 16:20 | chunking-v1 | 151 passed, ruff clean | long risk headings merge into body; 20-chunk spot check (docs/CHUNKING_REVIEW.md) |
| part 3: golden set | 2026-12-14 16:35 | 09e3928 | 151 passed, ruff clean | 48 AI-verified items (40 tuning / 8 holdout), 2 rejected; verified_by says AI, not human-reviewed |
| part 3: change labels + threshold | 2026-12-14 16:48 | aa7df34 | 152 passed, ruff clean | 60 AI-labeled pairs; MODIFIED_THRESHOLD 0.85 from tuning sweep |
| part 3: evals + gate | 2026-12-14 16:55 | 092f926 | 152 passed, ruff clean | two identical eval runs; thresholds from tuning; gate ACTIVE, PASS on tuning |
| part 3: README, RESULTS | 2026-12-14 17:05 | (this commit) | 152 passed, ruff clean | measured numbers only; docs/RESULTS.md with handoff block |

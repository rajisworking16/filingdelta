# FilingDelta: Results

**Date:** 2026-12-14 (Central). **Eval run:** `evals/results/20261214T165545.json` (commit 092f926).
**Hardware:** MacBook Air (Mac17,3), Apple M5, 24 GB RAM. **Models:** `nomic-embed-text` (embeddings), `qwen2.5:7b` (generation, temperature 0, seed 42), both on local Ollama. No paid APIs.

Not investment advice. Research and portfolio project built on public SEC filings.

## Read this first: who verified what

The build guide reserved golden-set verification and change labeling for a human. On 2026-12-14 Pranav
asked Claude (an AI) to do it, because learning it now would interrupt other study. So:

- All 48 golden items carry `verified_by: claude (AI, not human-reviewed)`.
- All 60 change labels carry `labeled_by: claude (AI, not human-reviewed)`.
- **No item or label was checked by a human.** Every eval number below rests on AI judgements.
- No LLM judge exists in v1, so judge-vs-human agreement is **not built**, not "pending".

What "AI-verified" means here, concretely (all re-checked by `scripts/verify_golden.py`, which fails loudly):

1. The `must_contain` phrase appears in the filing's own text (the cached sec.gov HTML for that accession, converted by the parser), not only in the chunk table.
2. Expected chunk ids are looked up fresh against `chunking-v1`, so no item is stale.
3. Every number in the reference answer appears in the expected paragraph.
4. Change items: the phrase is absent from the previous same-form filing, and the diff marks the paragraph `added`.
5. Refusal items: a regex search confirms no paragraph answers them (fiscal 2010, Apple, CEO pay, 2030 forecast, earnings call), or they ask for investment advice.
6. Questions were rewritten in analyst wording ("domestic segment", "private-label business", "debt principal paid down") instead of the paragraph's own words, so recall is not inflated by word overlap.

Of 50 AI drafts, 2 were rejected (false "newly added" premise: WMT d021, BBY d050) and 1 was converted from a change question to a factual one (HD d030). Those were drafting mistakes by the AI, logged in `AI_WORKFLOW.md`.

## Step 1: Chunking freeze

Three open questions were resolved with data, then the repo was tagged `chunking-v1`. Details and the
20-chunk spot check (WMT, TGT, KR): [CHUNKING_REVIEW.md](CHUNKING_REVIEW.md).

| Question | Decision |
|---|---|
| Long risk headings (25 to 60 words) became heading-only chunks | Changed: in Risk Factors items, one-sentence risk headings merge into the following paragraph |
| Layout-table rule | Kept: no number soup found |
| Footer rule | Kept: 0 footer leaks found in WMT, TGT, KR |

Spot check after the change: 17 ok, 3 minor, 0 wrong boundaries. Re-chunking needed 281 new embeddings (5 s).

## Step 2 and 4: Golden set and retrieval/answer evals

Split by the fixed rule (last hex digit of `sha256(id)` in 0 to 3 goes to holdout). The rule happened to send
8 of 48 items to holdout, fewer than the expected quarter. Items were not moved.

| Metric | Tuning | Holdout |
|---|---|---|
| Items (factual / change / refusal) | 40 (20 / 12 / 8) | 8 (3 / 3 / 2) |
| recall@5 (hit rate, answerable only) | **0.781** (25/32) | **0.333** (2/6) |
| Citation validity (answered) | 1.000 (28/28) | 1.000 (6/6) |
| Citation support (answered) | 0.857 (24/28) | 1.000 (6/6) |
| Correct-refusal rate | 1.000 (8/8) | 1.000 (2/2) |
| False-refusal rate | 0.125 (4/32) | 0.000 (0/6) |

By type, tuning: factual recall 13/20, change recall 12/12; all 4 false refusals are factual questions
whose paragraph was not retrieved, and the model then refused rather than guessed.

**recall@5 is a hit rate**: an answerable question counts as a hit if any expected paragraph is in the top 5.
It counts only the paragraph named in the golden item. The same fact can sit in another paragraph (an
executive summary, a 10-Q), so a "miss" can still produce a correct, supported answer. That happened on both
splits (for example, tuning d017 and d030 were answered with supported citations despite a miss).

**Determinism:** two full runs on the same commit (20261214T165028 and 20261214T165545) gave identical
per-item results on both splits. Eval runtime: 188 s for 48 items on the second run.

### Holdout reading

Holdout recall@5 (0.333) is far below tuning (0.781). With only 6 answerable holdout questions, one question
moves the rate by 0.17, so the interval is wide, but the gap is large enough to take seriously: retrieval
probably generalizes worse than the tuning number suggests. Nothing was changed after seeing holdout
results; any retrieval change now would have to be judged on new held-out items.

### Tuning-split misses (safe to study; holdout misses are deliberately not itemized here)

| Item | Question (analyst wording) | What happened |
|---|---|---|
| d004 | Costco top-line growth and revenue figure | Expected paragraph not retrieved; answer cited numbers not found in the cited paragraphs (support failed) |
| d010 | Kroger private-label business in dollars | Not retrieved; model refused ("Our Brands" vs "private-label") |
| d014 | Walmart domestic segment revenue growth | Not retrieved; refused ("Walmart U.S." vs "domestic") |
| d016 | Sam's Club U.S. revenue growth | Not retrieved; refused |
| d020 | Costco logistics and delivery spending risk | Not retrieved; refused |
| d017, d030 | Home Depot staffing / store fleet | Not retrieved, but answered from other paragraphs with supported citations |
| d022, d028, d034 | Change questions (WMT AI cyber, DLTR tariffs, LOW PPI) | Retrieved, but the answer failed the support check (d034 used a number, "10", not in the cited text) |

The pattern is vocabulary mismatch: analyst wording ("domestic", "private-label") does not match the
filing's proper names ("Walmart U.S.", "Our Brands"). Query expansion with company-specific segment names is
the obvious next experiment, judged on fresh held-out items.

## Step 3: Change detection and the modified threshold

60 pairs were labeled (47 tuning, 13 holdout), sampled across the whole similarity range (the old helper
sampled only around 0.90). Each label has a written reason in `evals/change_labels.yaml`.

`scripts/tune_threshold.py` re-ran the real diff algorithm at every threshold from 0.60 to 0.98 on the
tuning pairs only (`evals/results/sweeps/threshold_sweep_tuning.json`):

| Threshold | Macro P | Macro R | Macro F1 |
|---|---|---|---|
| 0.74 | 0.782 | 0.764 | 0.773 |
| 0.81 | 0.817 | 0.826 | 0.822 (one-point spike; 0.82 drops to 0.755) |
| **0.85 (chosen)** | 0.750 | 0.907 | 0.821 (plateau 0.85 to 0.86) |
| 0.90 (old placeholder) | 0.708 | 0.852 | 0.773 |

Chosen: 0.85, for stability. Measured in the eval run at 0.85:

| Class | Tuning P / R (labeled) | Holdout P / R (labeled) |
|---|---|---|
| added | 0.667 / 1.000 (12) | 0.750 / 1.000 (6) |
| removed | 0.333 / 1.000 (2) | n/a (0) |
| modified | 1.000 / 0.630 (27) | 1.000 / 0.667 (6) |
| unchanged | 1.000 / 1.000 (6) | 1.000 / 1.000 (1) |
| **macro** | **0.750 / 0.907** | **0.917 / 0.889** |

Reading: when the diff says "modified", it was right every time; but about a third of truly modified
paragraphs are called "added" (or their old version "removed"). The main cause is one-to-one matching: when
a filer splits or merges paragraphs, or rolls a recurring line item forward, the best previous match is
often already taken. Macro scores lean heavily on classes with 1 or 2 labels (removed, unchanged).

## Step 4: Gate

`evals/thresholds.yaml` was set from the tuning split of the first run (20261214T165028), at or a little
below each measured value, and the gate was then checked against a fresh second run:

```
GATE: PASS (7 thresholds on the tuning split)
recall_at_5 0.7812 >= 0.75, citation_validity 1.0 >= 0.95, citation_support 0.8571 >= 0.80,
correct_refusal_rate 1.0 >= 0.85, false_refusal_rate 0.125 <= 0.15,
change_precision_macro 0.75 >= 0.70, change_recall_macro 0.9074 >= 0.85
```

The gate checks the **tuning** split, as `thresholds.yaml` is designed. Holdout is reported, not gated.
If the gate were pointed at holdout with these thresholds, it would **fail** on recall@5 (0.333 < 0.75).
That is the honest state of generalization, not a gate bug.

## Step 5: Pipeline metrics (reviewed)

From `evals/results/pipeline_metrics.json`:

| Metric | Value | Review note |
|---|---|---|
| Filings | 70 | 10 companies x (3 10-K + 4 10-Q) |
| Parse coverage | 88.6% (62/70); 28 ok_reference sections | All 8 misses are BBY/KR 10-Qs that omit Part II Item 1A (TOC confirms) |
| Quarantine | 8, all `item_not_found` | Same 8 |
| Chunks | 6,532 rows, 4,929 distinct ids | after the `chunking-v1` change (was 6,791 / 5,053) |
| Re-embed savings | 31.6% mean per non-first filing (50 filings); 24.5% overall | Risk Factors reuse 44.0% of rows, MD&A 27.5%: MD&A rolls numbers forward |
| Warm rerun, all stages | 13.3 s, 0 SEC requests, 0 new embeddings | Real `make run` on a full cache |
| Slowest recorded stage times | 178.1 s summed | Different runs per stage, so not one cold run. A cold run was not re-measured because it would re-download filings |

## What can go on which resume (only measured, only true)

Keep the two framings separate.

**Data Engineering:** incremental, idempotent SEC ingestion (8 req/s cap, 0 requests on rerun), content-hash
chunking and an embedding cache (re-embed savings 31.6% mean per filing), paragraph-level change detection
with a tuned threshold, quarantine with 88.6% parse coverage over 70 filings. Change-detection P/R (0.75 /
0.91 tuning) may be cited with "AI-labeled".

**Forward Deployment Engineer:** 48-item golden set with a fixed held-out split, deterministic citation checks,
two-tier CI gate (active), refusal handling (8/8 and 2/2 correct refusals). recall@5 0.78 tuning / 0.33
holdout must be quoted together, and with "AI-verified, not human-reviewed".

Under the project's honesty rules, these numbers should not go on a resume until Pranav has reviewed at
least the golden items himself, because the rule was "golden-set answers are verified by me". That is his
call; this document only records what was measured.

## Handoff block for 04_HANDOFF.md

```markdown
**Last updated:** 2026-12-14 (Central)

## Status
- Phase: build done through Step 10 (optional UI built). Part 3 (verification, labels, evals) done by Claude at my request.
- Branch: claude/project-thread-pyh4ys (not yet merged to main). Tag: chunking-v1.
- Eval gate: ACTIVE, PASS on the tuning split (7 thresholds). Holdout reported, not gated.

## Measured numbers (README + docs/RESULTS.md, eval run 20261214T165545, commit 092f926)
- Filings processed: 70. Parse coverage: 88.6% (62/70), ok_reference 28. Quarantine: 8, all item_not_found.
- Re-embed savings: 31.6% mean per filing (24.5% overall). Warm rerun: 13.3 s, 0 SEC requests.
- recall@5 (hit rate): 0.781 tuning (25/32), 0.333 holdout (2/6).
- Citation validity 1.0 / 1.0; citation support 0.857 / 1.0; correct refusals 8/8 and 2/2; false refusals 4/32 and 0/6.
- Change detection macro P/R at threshold 0.85: 0.750 / 0.907 tuning, 0.917 / 0.889 holdout.
- Judge-vs-human agreement: not built (no LLM judge in v1).

## Decisions made
- Long risk headings merge into their body in Risk Factors; chunking frozen as chunking-v1.
- MODIFIED_THRESHOLD = 0.85 from the tuning sweep (plateau, not the 0.81 spike).
- Gate stays on the tuning split; holdout recall gap documented, nothing tuned after seeing it.
- Verification and labeling delegated to Claude; every item says "claude (AI, not human-reviewed)".

## AI mistakes caught (also in AI_WORKFLOW.md)
- Heading-only risk chunks; 3 false-premise change drafts; threshold sweep file the gate would have read;
  gate tests tied to committed thresholds; one commit pushed with a failing test (pipe without pipefail).

## Golden set progress
- Drafted: 50. AI-verified: 48 (40 tuning, 8 holdout); rejected 2. Human-verified: 0. Change pairs labeled: 60 (AI).

## Learning checkpoints passed
- None yet.

## Next step
- Decide whether to merge the branch to main. Before any eval number goes on a resume, spot-check the golden
  items myself (honesty rule). Then Module 0 atoms.
```

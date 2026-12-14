# Chunking review before the `chunking-v1` freeze

**Date:** 2026-12-14 (Central). **Reviewer:** Claude (AI), at Pranav's request. Not human-reviewed.

Once golden items store expected `chunk_id`s, any change to `fd/parse/` or `fd/chunk.py` changes ids and
makes verified items stale. This review closes the three chunking questions left open by the build, then
the repo is tagged `chunking-v1`.

## Questions and decisions

| # | Question | What the data showed | Decision |
|---|---|---|---|
| 1 | Long bold risk headings (WMT, over 25 words) stay as separate chunks | In WMT's FY2026 10-K Item 1A, 24 of 100 chunks were a single sentence under 80 words; most were risk headings standing alone ("If we do not timely identify ... could negatively affect our reputation ...") with their body in the next chunk. HD, LOW, BBY, COST, DG, DLTR have the same pattern. A heading-only chunk retrieves well but carries no evidence, and its body chunk loses the heading's topic words | **Changed.** In Risk Factors items only (`1A`, `II-1A`), a one-sentence paragraph of at most 60 words (`RISK_HEADING_MAX_WORDS`) that ends in a period and reads like a risk ("could/may ... adversely/materially/harm/affect ...") merges into the following paragraph, the same way short headings already did. MD&A is excluded: there the same pattern matched body sentences (WMT cash-transferability sentence, DLTR quarterly text). Tests: `test_long_risk_heading_*` |
| 2 | Layout-table rule (a table with at most one non-empty row, or any Item/Part heading row, is kept as text) | Across WMT, TGT and KR chunks, 2 chunks had more than 12% digits and both were ordinary prose (inventory and LIFO sentences). No number soup from single-row tables found | **Kept as is.** |
| 3 | Footer rule (short line naming Form 10-K/10-Q and ending in a 1 to 3 digit page number is dropped) | 0 chunks in WMT, TGT, KR contain a "Form 10-K/10-Q + page number" footer. Four-digit years ("fiscal 2025") cannot match the 1 to 3 digit page-number tail | **Kept as is.** |

## Effect of the change (measured on the local database)

| | Before | After |
|---|---|---|
| Chunk rows | 6,791 | 6,532 |
| Distinct chunk ids | 5,053 | 4,929 |
| New embeddings needed | | 281 (5 s on the local Mac; everything else came from the cache) |

## Spot check (20 chunks, after the change)

Sample: the latest 10-K and 10-Q of WMT, TGT and KR, two chunks per company and item, picked by
`sha256(chunk_id)` order (deterministic, not hand-picked). Criteria: starts and ends at a paragraph or
sentence boundary, heading travels with its body, no page footer, no table number soup, under the
300-word cap.

| Company | Form | Item | para | Words | Verdict |
|---|---|---|---|---|---|
| KR | 10-K | 1A | 4 | 108 | ok |
| KR | 10-K | 1A | 23 | 159 | ok |
| KR | 10-K | 7 | 10 | 35 | ok ("OVERVIEW Notable items for 2025 are: ..." heading merged with first bullet) |
| KR | 10-K | 7 | 50 | 32 | ok |
| KR | 10-Q | I-2 | 37 | 215 | ok |
| KR | 10-Q | I-2 | 41 | 25 | minor: orphan table footnote "(2) This column represents ..." (its table was dropped) |
| TGT | 10-K | 1A | 36 | 237 | ok |
| TGT | 10-K | 1A | 44 | 196 | ok (heading "Litigation ... may adversely affect ..." attached) |
| TGT | 10-K | 7 | 38 | 54 | ok |
| TGT | 10-K | 7 | 39 | 32 | ok |
| TGT | 10-Q | I-2 | 1 | 32 | minor: footnote marker glued to a word ("Adjusted EPS1") |
| TGT | 10-Q | I-2 | 40 | 54 | ok (same text as 10-K para 38, so same chunk id, as designed) |
| TGT | 10-Q | II-1A | 0 | 38 | ok (reference section) |
| WMT | 10-K | 1A | 0 | 135 | ok |
| WMT | 10-K | 1A | 48 | 129 | minor: starts lowercase; a piece of one 300+ word list sentence split at a semicolon by the word cap |
| WMT | 10-K | 7 | 40 | 89 | ok |
| WMT | 10-K | 7 | 79 | 141 | ok |
| WMT | 10-Q | I-2 | 2 | 186 | ok |
| WMT | 10-Q | I-2 | 50 | 60 | ok |
| WMT | 10-Q | II-1A | 0 | 135 | ok (reference section) |

Result: 17 ok, 3 minor, 0 wrong boundaries. The WMT heading chunks that motivated question 1 now carry
their body (for example WMT 10-K 1A para 1 went from 31 words, heading only, to 88 words).

## Known residual issues (accepted for v1, listed in README Limitations)

- **Orphan table footnotes.** 129 chunks across all companies start with "(1)", "(2)" and so on: footnotes
  under data tables that were dropped. They are accurate filing text, just without their table.
- **Footnote markers glued to words** ("EPS1") because superscripts are flattened.
- **Giant list sentences.** 12 of 6,532 chunks start lowercase: pieces of a single sentence over 300 words
  that the cap split at a semicolon.

"""Diff: paragraph-level changes between a filing and the previous same-form filing.

For each filing and target item:
1. Previous filing = latest filing of the same company AND same form with an earlier
   filed_date and a chunked (non-quarantined) section for this item. None -> baseline:
   nothing is written, and pipeline_runs.note says so.
2. Exact match on chunk_id -> `unchanged` (similarity 1.0). Duplicates are matched by
   COUNT, not as sets: a paragraph that appears twice now and once before gives one
   unchanged and one leftover.
3. Leftover current vs leftover previous paragraphs: cosine similarity from the embedding
   cache, then greedy one-to-one matching (best pair first, both locked, repeat). Pairs at
   or above MODIFIED_THRESHOLD -> `modified`. Each paragraph matches at most once.
4. Remaining current -> `added`; remaining previous -> `removed` (stored under the current
   accession with the previous paragraph's chunk_id and para_idx).
5. lexical_ratio (character-level, rapidfuzz) is recorded for modified pairs and near
   misses. Diagnostic only, never used for decisions.
6. 10-Q whose fiscal quarter is Q1: its previous 10-Q is the prior fiscal year's Q3 (there is
   no Q4 10-Q). Rows get q1_vs_prior_q3 = true so reports say so (decision 6). The quarter
   comes from fd/fiscal.py, never the calendar month.

For `added` rows, `similarity` holds the best similarity to any leftover previous paragraph
(a nearest neighbour, not a match), which is what threshold labeling needs.

MODIFIED_THRESHOLD was tuned on the tuning split of evals/change_labels.yaml (see fd/config.py).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import duckdb
import numpy as np
from rapidfuzz import fuzz

from fd import config
from fd.fiscal import fiscal_quarter
from fd.runs import stage_run


@dataclass
class Para:
    para_idx: int
    chunk_id: str
    text: str


class MissingEmbeddings(RuntimeError):
    pass


def _paras(con: duckdb.DuckDBPyConnection, accession: str, item: str) -> list[Para]:
    rows = con.execute(
        "SELECT para_idx, chunk_id, text FROM chunks WHERE accession = ? AND item = ? ORDER BY para_idx",
        [accession, item],
    ).fetchall()
    return [Para(*r) for r in rows]


def previous_filing(con: duckdb.DuckDBPyConnection, accession: str, item: str) -> str | None:
    row = con.execute(
        """SELECT p.accession FROM filings cur
           JOIN filings p ON p.cik = cur.cik AND p.form = cur.form AND p.filed_date < cur.filed_date
           JOIN sections s ON s.accession = p.accession AND s.item = ? AND s.parse_status IN ('ok', 'ok_reference')
           WHERE cur.accession = ? AND EXISTS (SELECT 1 FROM chunks c WHERE c.accession = p.accession AND c.item = ?)
           ORDER BY p.filed_date DESC, p.accession DESC LIMIT 1""",
        [item, accession, item],
    ).fetchone()
    return row[0] if row else None


def is_q1_vs_prior_q3(con: duckdb.DuckDBPyConnection, accession: str) -> bool:
    row = con.execute(
        "SELECT f.form, f.report_date, c.fiscal_year_end FROM filings f LEFT JOIN companies c USING (ticker) "
        "WHERE f.accession = ?",
        [accession],
    ).fetchone()
    if not row or row[0] != "10-Q" or row[1] is None or not row[2]:
        return False
    return fiscal_quarter(row[1], row[2])[1] == "Q1"


def _vectors(con: duckdb.DuckDBPyConnection, chunk_ids: list[str], spec: str) -> dict[str, np.ndarray]:
    if not chunk_ids:
        return {}
    rows = con.execute(
        "SELECT chunk_id, vector FROM embeddings WHERE embed_spec = ? AND list_contains(?, chunk_id)",
        [spec, sorted(set(chunk_ids))],
    ).fetchall()
    vecs = {cid: np.asarray(v, dtype=np.float64) for cid, v in rows}
    missing = set(chunk_ids) - set(vecs)
    if missing:
        raise MissingEmbeddings(f"{len(missing)} chunks have no vector for {spec}; run `fd embed` first")
    return {cid: v / (np.linalg.norm(v) or 1.0) for cid, v in vecs.items()}


def diff_paragraphs(cur: list[Para], prev: list[Para], vec: dict[str, np.ndarray], threshold: float) -> list[dict]:
    """Pure diff of two paragraph lists. Returns row dicts (without accession columns)."""
    rows: list[dict] = []
    prev_pool = Counter(p.chunk_id for p in prev)
    cur_left: list[Para] = []
    for c in cur:  # 2. exact matches by count
        if prev_pool[c.chunk_id] > 0:
            prev_pool[c.chunk_id] -= 1
            rows.append({"para": c, "status": "unchanged", "match": c.chunk_id, "sim": 1.0, "lex": None})
        else:
            cur_left.append(c)
    prev_left: list[Para] = []
    used = Counter()
    exact_taken = Counter(p.chunk_id for p in prev) - prev_pool
    for p in prev:  # previous paragraphs not consumed by exact matches, in order
        if used[p.chunk_id] < exact_taken[p.chunk_id]:
            used[p.chunk_id] += 1
        else:
            prev_left.append(p)

    sims = np.zeros((len(cur_left), len(prev_left)))
    if cur_left and prev_left:  # 3. greedy one-to-one on cosine similarity
        a = np.stack([vec[c.chunk_id] for c in cur_left])
        b = np.stack([vec[p.chunk_id] for p in prev_left])
        sims = a @ b.T
    order = sorted((-sims[i, j], i, j) for i in range(len(cur_left)) for j in range(len(prev_left)))
    cur_match: dict[int, int] = {}
    prev_locked: set[int] = set()
    for neg, i, j in order:
        if -neg < threshold:
            break
        if i in cur_match or j in prev_locked:
            continue
        cur_match[i] = j
        prev_locked.add(j)

    for i, c in enumerate(cur_left):  # 4. modified / added
        if i in cur_match:
            p = prev_left[cur_match[i]]
            lex = fuzz.ratio(c.text, p.text) / 100.0
            rows.append(
                {"para": c, "status": "modified", "match": p.chunk_id, "sim": float(sims[i, cur_match[i]]), "lex": lex}
            )
        else:
            best = None
            free = [j for j in range(len(prev_left)) if j not in prev_locked]
            if free:
                j = max(free, key=lambda k: (sims[i, k], -k))
                best = float(sims[i, j])
            lex = None
            if best is not None and best >= threshold - config.NEAR_MISS_MARGIN:
                lex = fuzz.ratio(c.text, prev_left[j].text) / 100.0
            rows.append({"para": c, "status": "added", "match": None, "sim": best, "lex": lex})
    for j, p in enumerate(prev_left):
        if j not in prev_locked:
            rows.append({"para": p, "status": "removed", "match": None, "sim": None, "lex": None})
    return rows


def diff_filing(con: duckdb.DuckDBPyConnection, accession: str, item: str, spec: str, threshold: float) -> str:
    """Diff one filing/item and write rows. Returns 'baseline' or 'diffed'."""
    con.execute("DELETE FROM chunk_diffs WHERE accession = ? AND item = ?", [accession, item])
    prev_acc = previous_filing(con, accession, item)
    if prev_acc is None:
        return "baseline"
    cur, prev = _paras(con, accession, item), _paras(con, prev_acc, item)
    vec = _vectors(con, [p.chunk_id for p in cur + prev], spec)
    q1 = is_q1_vs_prior_q3(con, accession)
    rows = diff_paragraphs(cur, prev, vec, threshold)
    con.executemany(
        "INSERT INTO chunk_diffs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            [
                accession,
                prev_acc,
                item,
                r["para"].chunk_id,
                r["para"].para_idx,
                r["status"],
                r["match"],
                r["sim"],
                r["lex"],
                q1,
            ]
            for r in rows
        ],
    )
    return "diffed"


def diff(
    con: duckdb.DuckDBPyConnection,
    tickers: list[str],
    forms: list[str] | None = None,
    threshold: float = config.MODIFIED_THRESHOLD,
    spec: str | None = None,
) -> dict:
    spec = spec or config.embed_spec("search_document")
    targets = con.execute(
        "SELECT DISTINCT c.accession, c.item, f.ticker, f.form FROM chunks c JOIN filings f USING (accession) "
        "WHERE list_contains(?, f.ticker) AND (? IS NULL OR list_contains(?, f.form)) ORDER BY c.accession, c.item",
        [tickers, forms, forms],
    ).fetchall()
    counts = {"diffed": 0, "baseline": 0}
    with stage_run(con, "diff") as run:
        run.rows_in = len(targets)
        run.note(f"threshold={threshold}")
        for accession, item, ticker, form in targets:
            result = diff_filing(con, accession, item, spec, threshold)
            counts[result] += 1
            if result == "baseline":
                run.note(f"baseline {ticker} {form} {accession} {item}")
            elif is_q1_vs_prior_q3(con, accession):
                run.note(f"q1_vs_prior_q3 {ticker} {accession} {item}")
        run.rows_out = con.execute(
            "SELECT count(*) FROM chunk_diffs d JOIN filings f USING (accession) WHERE list_contains(?, f.ticker)",
            [tickers],
        ).fetchone()[0]
    return counts

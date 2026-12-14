"""'What changed' report for one filing, as Markdown.

Counts by status per item, then every added, removed and modified paragraph. Modified
paragraphs show old and new text with their similarity. Every paragraph carries its
citation: accession, item, paragraph index and the sec.gov link of the filing it's from.
"""

from __future__ import annotations

import duckdb

from fd import config

DISCLAIMER = "Not investment advice. Research and portfolio project built on public SEC filings."
ITEM_NAMES = {
    "1A": "Item 1A, Risk Factors",
    "7": "Item 7, MD&A",
    "I-2": "Part I, Item 2, MD&A",
    "II-1A": "Part II, Item 1A, Risk Factors",
}


def _cite(con: duckdb.DuckDBPyConnection, accession: str, item: str, para_idx: int) -> str:
    url = con.execute("SELECT url FROM filings WHERE accession = ?", [accession]).fetchone()[0]
    return f"[{accession}, {item}, para {para_idx}]({url})"


def _text(con: duckdb.DuckDBPyConnection, accession: str, item: str, para_idx: int) -> str:
    return con.execute(
        "SELECT text FROM chunks WHERE accession = ? AND item = ? AND para_idx = ?", [accession, item, para_idx]
    ).fetchone()[0]


def _prev_para_idx(con, prev_acc: str, item: str, chunk_id: str, used: set[int]) -> int:
    rows = con.execute(
        "SELECT para_idx FROM chunks WHERE accession = ? AND item = ? AND chunk_id = ? ORDER BY para_idx",
        [prev_acc, item, chunk_id],
    ).fetchall()
    for (idx,) in rows:
        if idx not in used:
            used.add(idx)
            return idx
    return rows[0][0]


def render_report(con: duckdb.DuckDBPyConnection, accession: str) -> str:
    f = con.execute(
        "SELECT ticker, form, filed_date, fiscal_period, url FROM filings WHERE accession = ?", [accession]
    ).fetchone()
    if f is None:
        raise ValueError(f"unknown accession {accession}")
    ticker, form, filed, period, url = f
    out = [
        f"# What changed: {ticker} {form} filed {filed} ({period or 'period n/a'})",
        "",
        f"Filing: [{accession}]({url})",
        "",
    ]
    items = [
        r[0]
        for r in con.execute(
            "SELECT DISTINCT item FROM chunks WHERE accession = ? ORDER BY item", [accession]
        ).fetchall()
    ]
    if not items:
        out.append("No parsed sections for this filing (see the quarantine table).")
    for item in items:
        rows = con.execute(
            "SELECT status, chunk_id, para_idx, matched_prev_chunk_id, similarity, prev_accession, q1_vs_prior_q3 "
            "FROM chunk_diffs WHERE accession = ? AND item = ? ORDER BY status, para_idx",
            [accession, item],
        ).fetchall()
        out.append(f"## {ITEM_NAMES.get(item, item)}")
        out.append("")
        if not rows:
            out += ["Baseline: no earlier filing of this form to compare with.", ""]
            continue
        prev_acc = rows[0][5]
        prev_url = con.execute("SELECT url FROM filings WHERE accession = ?", [prev_acc]).fetchone()[0]
        out.append(f"Compared with [{prev_acc}]({prev_url}).")
        if rows[0][6]:
            out.append(
                "Note: this is a fiscal Q1 10-Q, so it is compared with the prior fiscal year's Q3 10-Q "
                "(there is no Q4 10-Q; the 10-K covers Q4)."
            )
        counts = {s: sum(r[0] == s for r in rows) for s in ("unchanged", "modified", "added", "removed")}
        out += [
            "",
            "| unchanged | modified | added | removed |",
            "|---|---|---|---|",
            f"| {counts['unchanged']} | {counts['modified']} | {counts['added']} | {counts['removed']} |",
            "",
        ]
        out.append(
            f"Modified means cosine similarity >= {config.MODIFIED_THRESHOLD} to a previous paragraph "
            "(placeholder threshold, not yet tuned against hand labels)."
        )
        out.append("")
        for status, title in (("added", "Added"), ("removed", "Removed"), ("modified", "Modified")):
            sel = [r for r in rows if r[0] == status]
            if not sel:
                continue
            out += [f"### {title} ({len(sel)})", ""]
            used: set[int] = set()
            for _, _cid, idx, match, sim, prev, _ in sel:
                if status == "added":
                    out += [f"- {_text(con, accession, item, idx)}", f"  - {_cite(con, accession, item, idx)}"]
                elif status == "removed":
                    out += [f"- {_text(con, prev, item, idx)}", f"  - {_cite(con, prev, item, idx)}"]
                else:
                    pidx = _prev_para_idx(con, prev, item, match, used)
                    out += [
                        f"- Similarity {sim:.3f}",
                        f"  - Before: {_text(con, prev, item, pidx)} ({_cite(con, prev, item, pidx)})",
                        f"  - After: {_text(con, accession, item, idx)} ({_cite(con, accession, item, idx)})",
                    ]
            out.append("")
    out += ["---", DISCLAIMER, ""]
    return "\n".join(out)

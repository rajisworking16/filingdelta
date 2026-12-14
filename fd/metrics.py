"""Pipeline metrics, computed from the database by query (never typed by hand).

Definitions (kept identical in the README):

- Parse coverage: the share of fetched filings where every target Item for that form ended
  with status ok or ok_reference. ok_reference is also reported as its own count.
- Re-embed savings: for each filing after a company's first filing of that form, the share of
  its chunks whose chunk_id already appeared in an earlier filing (by filed_date) of the same
  company. Reported as the mean across those filings, plus the overall share
  1 - distinct chunk_ids / total chunk rows, and the reused share of paragraph rows split into
  Risk Factors (1A, II-1A) and MD&A.
- Quarantine count: rows in `quarantine`, also by reason.
"""

from __future__ import annotations

import duckdb

from fd import config


def parse_coverage(con: duckdb.DuckDBPyConnection, by_ticker: bool = False) -> list[tuple]:
    """Rows of (ticker or 'ALL', covered filings, fetched filings, coverage share)."""
    targets = [(form, item) for form, items in config.TARGET_ITEMS.items() for item in items]
    con.execute("CREATE OR REPLACE TEMP TABLE _targets(form VARCHAR, item VARCHAR)")
    con.executemany("INSERT INTO _targets VALUES (?, ?)", targets)
    group = "f.ticker" if by_ticker else "'ALL'"
    return con.execute(
        f"""WITH per_filing AS (
              SELECT f.accession, f.ticker,
                     bool_and(s.parse_status IN ('ok', 'ok_reference')) AND count(s.item) = count(*) AS covered
              FROM filings f JOIN _targets t ON t.form = f.form
              LEFT JOIN sections s ON s.accession = f.accession AND s.item = t.item
              WHERE f.raw_path IS NOT NULL GROUP BY f.accession, f.ticker)
            SELECT {group} AS grp, count(*) FILTER (covered), count(*),
                   round(count(*) FILTER (covered) / count(*), 4)
            FROM per_filing f GROUP BY grp ORDER BY grp"""
    ).fetchall()


def reembed_savings(con: duckdb.DuckDBPyConnection) -> dict:
    per_filing = con.execute(
        """WITH c AS (
              SELECT f.ticker, f.form, f.accession, f.filed_date, ch.chunk_id
              FROM chunks ch JOIN filings f USING (accession)),
            firsts AS (SELECT ticker, form, min(filed_date) AS first_date FROM c GROUP BY ticker, form),
            seen AS (
              SELECT c.accession, c.chunk_id,
                     EXISTS (SELECT 1 FROM c AS e WHERE e.ticker = c.ticker AND e.filed_date < c.filed_date
                             AND e.chunk_id = c.chunk_id) AS reused
              FROM c JOIN firsts USING (ticker, form) WHERE c.filed_date > firsts.first_date)
            SELECT accession, avg(reused::INT) FROM seen GROUP BY accession"""
    ).fetchall()
    by_section = con.execute(
        """WITH c AS (
              SELECT f.ticker, f.form, f.filed_date, ch.item, ch.chunk_id
              FROM chunks ch JOIN filings f USING (accession)),
            firsts AS (SELECT ticker, form, min(filed_date) AS first_date FROM c GROUP BY ticker, form)
            SELECT CASE WHEN c.item IN ('1A', 'II-1A') THEN 'risk_factors' ELSE 'mdna' END,
                   avg((EXISTS (SELECT 1 FROM c AS e WHERE e.ticker = c.ticker AND e.filed_date < c.filed_date
                                AND e.chunk_id = c.chunk_id))::INT)
            FROM c JOIN firsts USING (ticker, form) WHERE c.filed_date > firsts.first_date GROUP BY 1"""
    ).fetchall()
    total, distinct = con.execute("SELECT count(*), count(DISTINCT chunk_id) FROM chunks").fetchone()
    mean = sum(v for _, v in per_filing) / len(per_filing) if per_filing else None
    return {
        "mean_per_filing": round(mean, 4) if mean is not None else None,
        "filings_measured": len(per_filing),
        "overall_share": round(1 - distinct / total, 4) if total else None,
        "chunk_rows": total,
        "distinct_chunk_ids": distinct,
        "reused_share_by_section": {k: round(v, 4) for k, v in sorted(by_section)},
    }


def quarantine_by_reason(con: duckdb.DuckDBPyConnection) -> list[tuple]:
    return con.execute("SELECT stage, reason, count(*) FROM quarantine GROUP BY ALL ORDER BY ALL").fetchall()


def pipeline_metrics(con: duckdb.DuckDBPyConnection) -> dict:
    cov = parse_coverage(con)
    ok_ref = con.execute("SELECT count(*) FROM sections WHERE parse_status = 'ok_reference'").fetchone()[0]
    return {
        "filings_fetched": con.execute("SELECT count(*) FROM filings WHERE raw_path IS NOT NULL").fetchone()[0],
        "parse_coverage": cov[0][3] if cov else None,
        "parse_coverage_filings": f"{cov[0][1]}/{cov[0][2]}" if cov else None,
        "ok_reference_sections": ok_ref,
        "quarantine_count": con.execute("SELECT count(*) FROM quarantine").fetchone()[0],
        "quarantine_by_reason": {f"{s}:{r}": n for s, r, n in quarantine_by_reason(con)},
        "reembed_savings": reembed_savings(con),
        "embeddings_stored": con.execute(
            "SELECT count(*) FROM embeddings WHERE embed_spec = ?", [config.embed_spec()]
        ).fetchone()[0],
        "diff_rows_by_status": dict(con.execute("SELECT status, count(*) FROM chunk_diffs GROUP BY 1").fetchall()),
    }

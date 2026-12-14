"""`fd status`: pipeline counts from the database (no hand counting)."""

from __future__ import annotations

import duckdb

from fd import config, metrics


def status_report(con: duckdb.DuckDBPyConnection) -> str:
    out: list[str] = []
    out.append("Filings (discovered / fetched) by company and form")
    for t, form, disc, fetched in con.execute(
        "SELECT ticker, form, count(*), count(raw_path) FROM filings GROUP BY ALL ORDER BY ALL"
    ).fetchall():
        out.append(f"  {t:5} {form:5} {disc:3} / {fetched:3}")
    out.append("\nParse coverage (filings with every target item ok or ok_reference)")
    for grp, cov, tot, share in metrics.parse_coverage(con) + metrics.parse_coverage(con, by_ticker=True):
        out.append(f"  {grp:5} {cov:3}/{tot:3}  {share:.1%}")
    ok_ref = con.execute("SELECT count(*) FROM sections WHERE parse_status = 'ok_reference'").fetchone()[0]
    out.append(f"  ok_reference sections: {ok_ref}")
    out.append("\nQuarantine by reason")
    rows = metrics.quarantine_by_reason(con)
    out += [f"  {s:6} {r:26} {n}" for s, r, n in rows] or ["  (none)"]
    total, distinct = con.execute("SELECT count(*), count(DISTINCT chunk_id) FROM chunks").fetchone()
    out.append(f"\nChunks: {total} rows, {distinct} distinct chunk ids")
    n_emb = con.execute("SELECT count(*) FROM embeddings WHERE embed_spec = ?", [config.embed_spec()]).fetchone()[0]
    out.append(f"Embeddings stored ({config.embed_spec()}): {n_emb}")
    out.append("\nDiff rows by status")
    for s, n in con.execute("SELECT status, count(*) FROM chunk_diffs GROUP BY 1 ORDER BY 1").fetchall():
        out.append(f"  {s:9} {n}")
    return "\n".join(out)

"""DuckDB connection and schema.

DuckDB is a single-file database that runs inside this Python process. `connect()`
opens the file and creates any missing tables, so every stage agrees on names and keys.

Key choices (see docs/BUILD_GUIDE.md Step 0):
- `chunks` is keyed on (accession, item, para_idx), NOT chunk_id: the same paragraph
  appears in many filings with the same content hash.
- `embeddings` is keyed on (chunk_id, embed_spec), so changing model or prefix never
  reuses old vectors.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from fd import config

SCHEMA: list[str] = [
    """CREATE TABLE IF NOT EXISTS companies(
        ticker VARCHAR PRIMARY KEY, cik INTEGER, name VARCHAR, fiscal_year_end VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS filings(
        cik VARCHAR, ticker VARCHAR, form VARCHAR, accession VARCHAR PRIMARY KEY,
        filed_date DATE, report_date DATE, primary_doc VARCHAR, url VARCHAR,
        fetched_at TIMESTAMP, raw_path VARCHAR, fiscal_period VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS sections(
        accession VARCHAR, item VARCHAR, text VARCHAR, char_count INTEGER,
        parse_status VARCHAR, tables_dropped INTEGER,
        PRIMARY KEY (accession, item))""",
    """CREATE TABLE IF NOT EXISTS quarantine(
        accession VARCHAR, stage VARCHAR, item VARCHAR, reason VARCHAR,
        detail VARCHAR, created_at TIMESTAMP,
        PRIMARY KEY (accession, stage, item))""",
    """CREATE TABLE IF NOT EXISTS chunks(
        accession VARCHAR, item VARCHAR, para_idx INTEGER, chunk_id VARCHAR,
        text VARCHAR, n_words INTEGER,
        PRIMARY KEY (accession, item, para_idx))""",
    f"""CREATE TABLE IF NOT EXISTS embeddings(
        chunk_id VARCHAR, embed_spec VARCHAR, vector FLOAT[{config.EMBED_DIM}],
        created_at TIMESTAMP, PRIMARY KEY (chunk_id, embed_spec))""",
    """CREATE TABLE IF NOT EXISTS chunk_diffs(
        accession VARCHAR, prev_accession VARCHAR, item VARCHAR,
        chunk_id VARCHAR, para_idx INTEGER, status VARCHAR,
        matched_prev_chunk_id VARCHAR, similarity DOUBLE, lexical_ratio DOUBLE,
        q1_vs_prior_q3 BOOLEAN)""",
    """CREATE TABLE IF NOT EXISTS pipeline_runs(
        run_id VARCHAR, stage VARCHAR, started_at TIMESTAMP,
        finished_at TIMESTAMP, rows_in INTEGER, rows_out INTEGER,
        rows_quarantined INTEGER, note VARCHAR)""",
]


def connect(path: Path | str | None = None) -> duckdb.DuckDBPyConnection:
    """Open (or create) the DuckDB file and make sure every table exists."""
    db_path = Path(path) if path is not None else config.DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    for ddl in SCHEMA:
        con.execute(ddl)
    return con


def table_rows(con: duckdb.DuckDBPyConnection, table: str, exclude: tuple[str, ...] = ()) -> list[tuple]:
    """All rows of a table, sorted, minus excluded columns. Used by idempotency tests."""
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall() if r[0] not in exclude]
    collist = ", ".join(cols)
    return con.execute(f"SELECT {collist} FROM {table} ORDER BY ALL").fetchall()

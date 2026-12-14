"""Parse stage: raw filing -> `sections` rows, failures -> `quarantine`.

Re-running replaces a filing's sections and its parse-stage quarantine rows, so the
tables end up identical (idempotent), and a parser fix clears old quarantine rows.
"""

from __future__ import annotations

import duckdb

from fd import quarantine
from fd.fetch import read_raw
from fd.parse.html_to_text import html_to_lines
from fd.parse.items import extract_sections
from fd.runs import stage_run


def parse_filing(con: duckdb.DuckDBPyConnection, accession: str, form: str, raw_path: str) -> tuple[int, int]:
    """Parse one filing. Returns (sections written, items quarantined)."""
    con.execute("DELETE FROM sections WHERE accession = ?", [accession])
    quarantine.clear(con, accession, "parse")
    try:
        lines = html_to_lines(read_raw(raw_path))
    except Exception as exc:  # noqa: BLE001 - any parser failure is quarantined, never dropped
        quarantine.add(con, accession, "parse", None, "html_parse_error", f"{type(exc).__name__}: {exc}")
        return 0, 1
    written = quarantined = 0
    for sec in extract_sections(lines, form):
        if sec.status == "quarantined":
            quarantine.add(con, accession, "parse", sec.item, sec.reason, sec.detail)
            quarantined += 1
            if not sec.text:
                continue
        con.execute(
            "INSERT INTO sections VALUES (?, ?, ?, ?, ?, ?)",
            [accession, sec.item, sec.text, sec.char_count, sec.status, sec.tables_dropped],
        )
        written += 1
    return written, quarantined


def parse(con: duckdb.DuckDBPyConnection, tickers: list[str], forms: list[str] | None = None) -> dict:
    rows = con.execute(
        "SELECT accession, form, raw_path FROM filings WHERE raw_path IS NOT NULL AND list_contains(?, ticker) "
        "AND (? IS NULL OR list_contains(?, form)) ORDER BY accession",
        [tickers, forms, forms],
    ).fetchall()
    counts = {"filings": len(rows), "sections": 0, "quarantined": 0}
    with stage_run(con, "parse") as run:
        run.rows_in = len(rows)
        for accession, form, raw_path in rows:
            w, q = parse_filing(con, accession, form, raw_path)
            counts["sections"] += w
            counts["quarantined"] += q
        run.rows_out = counts["sections"]
        run.rows_quarantined = counts["quarantined"]
    return counts

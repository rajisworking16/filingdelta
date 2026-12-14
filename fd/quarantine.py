"""Quarantine: anything that fails a stage is recorded here with a reason, never dropped.

Reasons are short codes (item_not_found, item_empty, incorporated_by_reference,
html_parse_error, http_404, ...) plus a free-text detail.
"""

from __future__ import annotations

from datetime import datetime

import duckdb

NO_ITEM = "-"  # item value for filing-level failures (fetch)


def add(con: duckdb.DuckDBPyConnection, accession: str, stage: str, item: str | None,
        reason: str, detail: str = "") -> None:
    """Record a failure. Keeps the first created_at if the same failure recurs."""
    con.execute(
        """INSERT INTO quarantine VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT (accession, stage, item) DO UPDATE SET reason = excluded.reason, detail = excluded.detail""",
        [accession, stage, item or NO_ITEM, reason, detail, datetime.now()],
    )


def clear(con: duckdb.DuckDBPyConnection, accession: str, stage: str) -> None:
    """Remove a filing's quarantine rows for a stage before re-running that stage on it."""
    con.execute("DELETE FROM quarantine WHERE accession = ? AND stage = ?", [accession, stage])

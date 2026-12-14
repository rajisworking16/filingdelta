"""Fetch: download each filing's primary document into the raw cache.

Cache layout: data/raw/{cik}/{accession}.html.gz. If that file exists and is non-empty we
make zero requests for it (filings never change). Downloads go to a temp file and are
renamed into place only when complete, so a crash can't leave a half file that looks cached.
A 404 goes to quarantine (stage='fetch'); other errors stop the run.
"""

from __future__ import annotations

import gzip
from datetime import datetime
from pathlib import Path

import duckdb

from fd import config, quarantine
from fd.discover import atomic_write
from fd.http import SecClient, SecHTTPError
from fd.runs import stage_run


def raw_path_for(raw_dir: Path, cik: str, accession: str) -> Path:
    return raw_dir / str(int(cik)) / f"{accession}.html.gz"


def read_raw(path: Path | str) -> bytes:
    return gzip.decompress(Path(path).read_bytes())


def fetch(
    con: duckdb.DuckDBPyConnection, client: SecClient | None, tickers: list[str], raw_dir: Path = config.RAW_DIR
) -> dict:
    """Fetch every filing for these tickers that isn't cached yet. Returns counts."""
    counts = {"downloaded": 0, "already_cached": 0, "quarantined": 0}
    rows = con.execute(
        "SELECT accession, cik, url, raw_path FROM filings WHERE list_contains(?, ticker) ORDER BY accession",
        [tickers],
    ).fetchall()
    with stage_run(con, "fetch") as run:
        run.rows_in = len(rows)
        for accession, cik, url, raw_path in rows:
            path = raw_path_for(raw_dir, cik, accession)
            if path.exists() and path.stat().st_size > 0:
                counts["already_cached"] += 1
                if raw_path != str(path):  # DB was reset but the file is cached: no request
                    fetched_at = datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0)
                    con.execute(
                        "UPDATE filings SET raw_path = ?, fetched_at = ? WHERE accession = ?",
                        [str(path), fetched_at, accession],
                    )
                continue
            if client is None:
                raise RuntimeError(f"{accession} not cached and no client given")
            try:
                body = client.get(url)
            except SecHTTPError as e:
                if e.status == 404:
                    quarantine.add(con, accession, "fetch", None, "http_404", url)
                    counts["quarantined"] += 1
                    continue
                raise
            atomic_write(path, gzip.compress(body, mtime=0))
            fetched_at = datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0)
            con.execute(
                "UPDATE filings SET raw_path = ?, fetched_at = ? WHERE accession = ?",
                [str(path), fetched_at, accession],
            )
            counts["downloaded"] += 1
        run.rows_out = counts["downloaded"]
        run.rows_quarantined = counts["quarantined"]
        run.note(f"already_cached={counts['already_cached']}")
    return counts

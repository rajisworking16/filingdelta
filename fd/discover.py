"""Discover filings: SEC submissions JSON -> `filings` table.

For each configured company we read https://data.sec.gov/submissions/CIK##########.json.
`filings.recent` holds parallel lists (form, accessionNumber, filingDate, ...) that we zip
by index. `recent` only covers roughly the last 1,000 filings; companies with many insider
Form 4s (WMT) push older 10-Ks out of it, into the pages listed in `filings.files`. We read
those pages only when `recent` doesn't already hold enough 10-K/10-Q rows (pages hold
strictly older filings, so they can't change which filings are latest).

Submissions JSON changes when new filings arrive, so it's cached per day:
data/raw/submissions/{cik}/{YYYY-MM-DD}.json (at most one fetch per CIK per day).

Forms kept: exactly "10-K" and "10-Q". Amendments (10-K/A, 10-Q/A) are counted and noted in
pipeline_runs, not silently dropped. Latest 3 10-Ks and 4 10-Qs by filing date.
Upsert = insert new accessions, leave existing rows untouched (idempotent).
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from pathlib import Path

import duckdb

from fd import config
from fd.fiscal import fiscal_period
from fd.http import SecClient
from fd.runs import stage_run

SUBMISSIONS_URL = "https://data.sec.gov/submissions/{name}"


def atomic_write(path: Path, data: bytes) -> None:
    """Write to a temp file in the same folder, then rename: no half files in the cache."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd_, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd_, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_submissions(client: SecClient | None, cik: int, name: str, raw_dir: Path, today: date) -> dict:
    """Load one submissions JSON (main or page) from today's cache, fetching it if missing."""
    path = raw_dir / "submissions" / f"{cik:010d}" / f"{today.isoformat()}-{name}"
    if path.exists() and path.stat().st_size > 0:
        return json.loads(path.read_bytes())
    if client is None:
        raise RuntimeError("client required: submissions not cached for today")
    body = client.get(SUBMISSIONS_URL.format(name=name))
    atomic_write(path, body)
    return json.loads(body)


def rows_from_block(block: dict) -> list[dict]:
    """Zip the parallel lists of a `recent` block or a page into row dicts."""
    keys = ["form", "accessionNumber", "filingDate", "reportDate", "primaryDocument"]
    cols = [block.get(k, []) for k in keys]
    return [dict(zip(keys, vals, strict=True)) for vals in zip(*cols, strict=True)]


def _enough(rows: list[dict]) -> bool:
    return all(sum(r["form"] == f for r in rows) >= n for f, n in config.KEEP_LATEST.items())


def select_latest(rows: list[dict]) -> tuple[list[dict], int]:
    """Keep exact 10-K/10-Q forms, latest N of each by filing date. Returns (rows, amendments)."""
    amendments = sum(r["form"] in {f + "/A" for f in config.FORMS} for r in rows)
    chosen: list[dict] = []
    for form, n in config.KEEP_LATEST.items():
        same = sorted(
            (r for r in rows if r["form"] == form), key=lambda r: (r["filingDate"], r["accessionNumber"]), reverse=True
        )
        chosen.extend(same[:n])
    return chosen, amendments


def filing_url(cik: int, accession: str, primary_doc: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{primary_doc}"


def discover_company(
    con: duckdb.DuckDBPyConnection,
    client: SecClient | None,
    ticker: str,
    raw_dir: Path = config.RAW_DIR,
    today: date | None = None,
) -> dict:
    """Discover one company's filings. Returns counts for logging."""
    today = today or date.today()
    cik = config.COMPANIES[ticker]
    main = load_submissions(client, cik, f"CIK{cik:010d}.json", raw_dir, today)
    fye = main.get("fiscalYearEnd")
    rows = rows_from_block(main["filings"]["recent"])
    pages_read = 0
    for page in main["filings"].get("files", []):
        if _enough(rows):
            break
        rows += rows_from_block(load_submissions(client, cik, page["name"], raw_dir, today))
        pages_read += 1
    chosen, amendments = select_latest(rows)
    con.execute("INSERT OR REPLACE INTO companies VALUES (?, ?, ?, ?)", [ticker, cik, main.get("name"), fye])
    before = con.execute("SELECT count(*) FROM filings WHERE ticker = ?", [ticker]).fetchone()[0]
    for r in chosen:
        report = date.fromisoformat(r["reportDate"]) if r["reportDate"] else None
        con.execute(
            "INSERT OR IGNORE INTO filings (cik, ticker, form, accession, filed_date, report_date, primary_doc, "
            "url, fiscal_period) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                f"{cik:010d}",
                ticker,
                r["form"],
                r["accessionNumber"],
                r["filingDate"],
                report,
                r["primaryDocument"],
                filing_url(cik, r["accessionNumber"], r["primaryDocument"]),
                fiscal_period(report, fye),
            ],
        )
    after = con.execute("SELECT count(*) FROM filings WHERE ticker = ?", [ticker]).fetchone()[0]
    return {"selected": len(chosen), "new": after - before, "amendments": amendments, "pages": pages_read}


def discover(
    con: duckdb.DuckDBPyConnection,
    client: SecClient | None,
    tickers: list[str],
    raw_dir: Path = config.RAW_DIR,
    today: date | None = None,
) -> dict[str, dict]:
    results = {}
    with stage_run(con, "discover") as run:
        for t in tickers:
            res = discover_company(con, client, t, raw_dir, today)
            results[t] = res
            run.rows_in += res["selected"]
            run.rows_out += res["new"]
            run.note(f"{t}: amendments_excluded={res['amendments']} pages={res['pages']}")
    return results

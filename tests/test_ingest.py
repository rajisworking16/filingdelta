"""discover + fetch against mocked SEC responses: correctness, pages, idempotency, zero re-fetch."""

import gzip
from datetime import date

import httpx
import respx

from fd import db, http
from fd.discover import discover
from fd.fetch import fetch
from fd.http import SecClient

UA = "Test Person test@example.com"
TODAY = date(2026, 12, 14)
CIK = 104169


def _block(rows):
    keys = ["form", "accessionNumber", "filingDate", "reportDate", "primaryDocument"]
    return {k: [r[i] for r in rows] for i, k in enumerate(keys)}


RECENT = [
    ("4", "0000104169-26-000900", "2026-12-01", "", "x.xml"),
    ("10-Q", "0000104169-26-000174", "2026-11-30", "2026-10-31", "q3.htm"),
    ("10-Q", "0000104169-26-000154", "2026-08-28", "2026-07-31", "q2.htm"),
    ("10-Q", "0000104169-26-000102", "2026-05-29", "2026-04-30", "q1.htm"),
    ("10-K/A", "0000104169-26-000060", "2026-03-20", "2026-01-31", "ka.htm"),
    ("10-K", "0000104169-26-000055", "2026-03-13", "2026-01-31", "k26.htm"),
    ("10-Q", "0000104169-25-000191", "2025-12-03", "2025-10-31", "q3b.htm"),
    ("10-Q", "0000104169-25-000137", "2025-08-29", "2025-07-31", "q2b.htm"),
]
PAGE = [
    ("10-K", "0000104169-25-000021", "2025-03-14", "2025-01-31", "k25.htm"),
    ("10-K", "0000104169-24-000056", "2024-03-15", "2024-01-31", "k24.htm"),
    ("10-K", "0000104169-23-000020", "2023-03-17", "2023-01-31", "k23.htm"),
]
MAIN = {
    "name": "Walmart Inc.",
    "fiscalYearEnd": "0131",
    "filings": {"recent": _block(RECENT), "files": [{"name": "CIK0000104169-submissions-001.json"}]},
}


def _mock(router):
    router.get(f"https://data.sec.gov/submissions/CIK{CIK:010d}.json").respond(200, json=MAIN)
    router.get("https://data.sec.gov/submissions/CIK0000104169-submissions-001.json").respond(200, json=_block(PAGE))
    router.get(url__regex=r"https://www\.sec\.gov/Archives/edgar/data/104169/.*").mock(
        side_effect=lambda req: httpx.Response(200, text=f"<html>{req.url.path}</html>")
    )


def _run(con, raw):
    client = SecClient(user_agent=UA)
    discover(con, client, ["WMT"], raw_dir=raw, today=TODAY)
    return fetch(con, client, ["WMT"], raw_dir=raw)


def test_discover_and_fetch_then_zero_requests_on_rerun(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    raw = tmp_path / "raw"
    with respx.mock(assert_all_called=False) as router:
        _mock(router)
        http.reset_request_count()
        counts = _run(con, raw)
        first = http.REQUEST_COUNT
        assert counts["downloaded"] == 7
        assert first == 2 + 7  # main + one page + 7 documents

        snapshot = db.table_rows(con, "filings")
        http.reset_request_count()
        counts2 = _run(con, raw)
        assert http.REQUEST_COUNT == 0
        assert counts2 == {"downloaded": 0, "already_cached": 7, "quarantined": 0}
        assert db.table_rows(con, "filings") == snapshot


def test_selection_amendments_pages_and_urls(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    with respx.mock(assert_all_called=False) as router:
        _mock(router)
        _run(con, tmp_path / "raw")
    by_form = dict(con.execute("SELECT form, count(*) FROM filings GROUP BY form").fetchall())
    assert by_form == {"10-K": 3, "10-Q": 4}
    accs = {r[0] for r in con.execute("SELECT accession FROM filings").fetchall()}
    assert "0000104169-26-000060" not in accs  # 10-K/A excluded
    assert "0000104169-23-000020" not in accs  # only latest 3 10-Ks
    assert "0000104169-24-000056" in accs  # came from filings.files page
    note = con.execute("SELECT note FROM pipeline_runs WHERE stage='discover'").fetchone()[0]
    assert "amendments_excluded=1" in note
    url, fp = con.execute("SELECT url, fiscal_period FROM filings WHERE accession='0000104169-26-000102'").fetchone()
    assert url == "https://www.sec.gov/Archives/edgar/data/104169/000010416926000102/q1.htm"
    assert fp == "FY2027 Q1"


def test_cached_file_is_gzip_and_complete(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    with respx.mock(assert_all_called=False) as router:
        _mock(router)
        _run(con, tmp_path / "raw")
    path = con.execute("SELECT raw_path FROM filings WHERE accession='0000104169-26-000055'").fetchone()[0]
    assert gzip.decompress(open(path, "rb").read()).startswith(b"<html>")
    assert not list((tmp_path / "raw").rglob(".tmp-*"))


def test_fetch_404_goes_to_quarantine(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    with respx.mock(assert_all_called=False) as router:
        router.get(f"https://data.sec.gov/submissions/CIK{CIK:010d}.json").respond(200, json=MAIN)
        router.get("https://data.sec.gov/submissions/CIK0000104169-submissions-001.json").respond(
            200, json=_block(PAGE)
        )
        router.get(url__regex=r".*/q1\.htm").respond(404)
        router.get(url__regex=r"https://www\.sec\.gov/Archives/.*").respond(200, text="<html/>")
        counts = _run(con, tmp_path / "raw")
    assert counts["quarantined"] == 1
    assert con.execute("SELECT stage, reason FROM quarantine").fetchall() == [("fetch", "http_404")]


def test_submissions_cached_per_day(tmp_path):
    con = db.connect(tmp_path / "t.duckdb")
    raw = tmp_path / "raw"
    with respx.mock(assert_all_called=False) as router:
        _mock(router)
        client = SecClient(user_agent=UA)
        http.reset_request_count()
        discover(con, client, ["WMT"], raw_dir=raw, today=TODAY)
        discover(con, client, ["WMT"], raw_dir=raw, today=TODAY)
        assert http.REQUEST_COUNT == 2  # same day: main + page fetched once
        discover(con, client, ["WMT"], raw_dir=raw, today=date(2026, 12, 15))
        assert http.REQUEST_COUNT == 4  # next day: refreshed

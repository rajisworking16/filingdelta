"""Diff: all statuses on synthetic sections, duplicates by count, one-to-one matching,
same-form previous filing, baseline, Q1-vs-prior-Q3 tagging, idempotency, report."""

from datetime import date

import numpy as np

from fd import db
from fd.chunk import chunk_id
from fd.diff import Para, diff, diff_paragraphs
from fd.report import DISCLAIMER, render_report

SPEC = "test|search_document|v1"
DIM = 768


def unit(*hot: float) -> np.ndarray:
    v = np.zeros(DIM)
    v[: len(hot)] = hot
    return v / np.linalg.norm(v)


def P(i, text):
    return Para(i, chunk_id(text), text)


def test_all_statuses_and_duplicates_pure():
    prev = [P(0, "same"), P(1, "old wording"), P(2, "gone"), P(3, "dup")]
    cur = [P(0, "same"), P(1, "new wording"), P(2, "brand new"), P(3, "dup"), P(4, "dup")]
    vec = {
        chunk_id("same"): unit(1),
        chunk_id("old wording"): unit(0, 1, 0.1),
        chunk_id("new wording"): unit(0, 1, 0.2),  # cos ~0.995 -> modified
        chunk_id("gone"): unit(0, 0, 0, 1),
        chunk_id("brand new"): unit(0, 0, 0, 0, 1),
        chunk_id("dup"): unit(0, 0, 0, 0, 0, 1),
    }
    rows = diff_paragraphs(cur, prev, vec, threshold=0.9)
    got = sorted((r["status"], r["para"].para_idx, r["para"].chunk_id == chunk_id("gone")) for r in rows)
    assert ("unchanged", 0, False) in got
    assert ("modified", 1, False) in got
    assert ("added", 2, False) in got
    assert ("removed", 2, True) in got
    dup = [r["status"] for r in rows if r["para"].chunk_id == chunk_id("dup")]
    assert sorted(dup) == ["added", "unchanged"]  # duplicates matched by count, not as a set
    assert len(rows) == 6


def test_one_to_one_no_many_to_one():
    prev = [P(0, "old")]
    cur = [P(0, "new a"), P(1, "new b")]
    vec = {chunk_id("old"): unit(1, 0), chunk_id("new a"): unit(1, 0.05), chunk_id("new b"): unit(1, 0.1)}
    rows = diff_paragraphs(cur, prev, vec, threshold=0.9)
    statuses = {r["para"].text: r["status"] for r in rows}
    assert statuses == {"new a": "modified", "new b": "added"}  # best pair wins, old locked once


def test_below_threshold_is_added_and_removed():
    rows = diff_paragraphs([P(0, "x")], [P(0, "y")], {chunk_id("x"): unit(1), chunk_id("y"): unit(0, 1)}, 0.9)
    assert sorted(r["status"] for r in rows) == ["added", "removed"]


# --- database-level ---


def _filing(con, acc, form, filed, report, ticker="WMT"):
    con.execute(
        "INSERT INTO filings (cik, ticker, form, accession, filed_date, report_date, url) VALUES (?,?,?,?,?,?,?)",
        ["1", ticker, form, acc, filed, report, f"https://www.sec.gov/Archives/edgar/data/1/{acc}/x.htm"],
    )


def _section(con, acc, item, texts, vecs):
    con.execute("INSERT INTO sections VALUES (?, ?, 'x', 1, 'ok', 0)", [acc, item])
    for i, t in enumerate(texts):
        con.execute("INSERT INTO chunks VALUES (?, ?, ?, ?, ?, 1)", [acc, item, i, chunk_id(t), t])
        con.execute(
            "INSERT OR IGNORE INTO embeddings VALUES (?, ?, ?::FLOAT[768], now())",
            [chunk_id(t), SPEC, vecs[t].tolist()],
        )


VECS = {"a": unit(1), "b": unit(0, 1), "b2": unit(0, 1, 0.1), "c": unit(0, 0, 1), "q": unit(0, 0, 0, 1)}


def _setup(con, fye="0131"):
    con.execute("INSERT INTO companies VALUES ('WMT', 1, 'Walmart', ?)", [fye])
    _filing(con, "K1", "10-K", date(2025, 3, 14), date(2025, 1, 31))
    _filing(con, "Q3", "10-Q", date(2025, 12, 3), date(2025, 10, 31))
    _filing(con, "K2", "10-K", date(2026, 3, 13), date(2026, 1, 31))
    _section(con, "K1", "1A", ["a", "b"], VECS)
    _section(con, "Q3", "II-1A", ["q"], VECS)
    _section(con, "K2", "1A", ["a", "b2", "c"], VECS)


def test_compares_same_form_only_and_baseline(con):
    _setup(con)
    counts = diff(con, ["WMT"], threshold=0.9, spec=SPEC)
    assert counts == {"diffed": 1, "baseline": 2}
    prevs = {r[0] for r in con.execute("SELECT DISTINCT prev_accession FROM chunk_diffs").fetchall()}
    assert prevs == {"K1"}  # K2 compared with K1, never with the 10-Q in between
    note = con.execute("SELECT note FROM pipeline_runs WHERE stage='diff'").fetchone()[0]
    assert "baseline WMT 10-K K1 1A" in note


def test_diff_idempotent(con):
    _setup(con)
    diff(con, ["WMT"], threshold=0.9, spec=SPEC)
    first = db.table_rows(con, "chunk_diffs")
    diff(con, ["WMT"], threshold=0.9, spec=SPEC)
    assert db.table_rows(con, "chunk_diffs") == first
    assert sorted(r[5] for r in first) == ["added", "modified", "unchanged"]


def _q_pair(con, fye, q3_report, q1_report):
    con.execute("INSERT INTO companies VALUES ('WMT', 1, 'x', ?)", [fye])
    _filing(con, "PQ3", "10-Q", date(2025, 12, 1), q3_report)
    _filing(con, "NQ1", "10-Q", date(2026, 6, 1), q1_report)
    _section(con, "PQ3", "I-2", ["a"], VECS)
    _section(con, "NQ1", "I-2", ["a", "c"], VECS)


def _tags(con):
    return {r[0] for r in con.execute("SELECT q1_vs_prior_q3 FROM chunk_diffs").fetchall()}


def test_q1_tag_walmart_like(con):
    _q_pair(con, "0131", date(2025, 10, 31), date(2026, 4, 30))
    diff(con, ["WMT"], threshold=0.9, spec=SPEC)
    assert _tags(con) == {True}


def test_q1_tag_kroger_like_16_week_q1(con):
    _q_pair(con, "0131", date(2025, 11, 8), date(2026, 5, 23))  # 16-week Q1 ends late May
    diff(con, ["WMT"], threshold=0.9, spec=SPEC)
    assert _tags(con) == {True}


def test_q2_not_tagged(con):
    _q_pair(con, "0131", date(2026, 4, 30), date(2026, 7, 31))
    diff(con, ["WMT"], threshold=0.9, spec=SPEC)
    assert _tags(con) == {False}


def test_report_has_sections_citations_and_disclaimer(con):
    _setup(con)
    diff(con, ["WMT"], threshold=0.9, spec=SPEC)
    md = render_report(con, "K2")
    assert "| 1 | 1 | 1 | 0 |" in md
    assert "### Added (1)" in md and "### Modified (1)" in md
    assert "[K2, 1A, para 2](https://www.sec.gov/" in md
    assert "Before: b ([K1, 1A, para 1]" in md
    assert md.rstrip().endswith(DISCLAIMER)

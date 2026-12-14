"""Metric definitions on a tiny hand-built database."""

from datetime import date

from fd.metrics import parse_coverage, reembed_savings


def test_parse_coverage_counts_ok_reference_and_requires_all_items(con):
    rows = [("A1", "10-K"), ("A2", "10-K"), ("Q1", "10-Q")]
    for acc, form in rows:
        con.execute(
            "INSERT INTO filings (cik, ticker, form, accession, raw_path) VALUES ('1','WMT',?,?,'x')", [form, acc]
        )
    con.execute("INSERT INTO sections VALUES ('A1','1A','t',1,'ok',0), ('A1','7','t',1,'ok',0)")
    con.execute("INSERT INTO sections VALUES ('A2','1A','t',1,'ok',0)")  # item 7 missing -> not covered
    con.execute("INSERT INTO sections VALUES ('Q1','I-2','t',1,'ok',0), ('Q1','II-1A','t',1,'ok_reference',0)")
    assert parse_coverage(con) == [("ALL", 2, 3, 0.6667)]


def test_reembed_savings_per_company_definition(con):
    con.execute(
        "INSERT INTO filings (cik, ticker, form, accession, filed_date) VALUES "
        "('1','WMT','10-K','W1',?), ('1','WMT','10-K','W2',?), ('2','TGT','10-K','T1',?)",
        [date(2024, 1, 1), date(2025, 1, 1), date(2025, 6, 1)],
    )
    con.execute(
        "INSERT INTO chunks VALUES ('W1','1A',0,'a','',1), ('W1','1A',1,'b','',1), "
        "('W2','1A',0,'a','',1), ('W2','1A',1,'c','',1), ('T1','1A',0,'a','',1)"
    )
    s = reembed_savings(con)
    assert s["filings_measured"] == 1  # only W2 (T1 is TGT's first filing; WMT's 'a' doesn't count for TGT)
    assert s["mean_per_filing"] == 0.5
    assert s["overall_share"] == round(1 - 3 / 5, 4)

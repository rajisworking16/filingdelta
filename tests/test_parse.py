"""Parser: html_to_text + Item boundary finder, on real trimmed WMT fixtures and synthetic cases."""

import gzip

from fd import db
from fd.parse.html_to_text import TABLE_MARKER, html_to_lines
from fd.parse.items import extract_sections, find_headings
from fd.parse.stage import parse
from tests.conftest import FIXTURES


def _sections(name, form):
    lines = html_to_lines((FIXTURES / name).read_bytes())
    return {s.item: s for s in extract_sections(lines, form)}


# --- real WMT 10-K (trimmed, accession 0000104169-26-000055) ---


def test_10k_risk_factors_start_and_end():
    s = _sections("wmt_10k.html", "10-K")["1A"]
    assert s.status == "ok"
    assert s.text.startswith("The risks described below could, in ways we may or may not be able to accurately predict")
    assert s.text.endswith("associate morale or customer or shareholder support.")
    assert "UNRESOLVED STAFF COMMENTS" not in s.text.upper()  # ends at 1B, not 2
    assert "CYBERSECURITY" not in s.text.upper()


def test_10k_toc_not_selected():
    lines = html_to_lines((FIXTURES / "wmt_10k.html").read_bytes())
    toc_1a = [h for h in find_headings(lines) if h.item == "1A"]
    assert len(toc_1a) >= 2  # TOC entry + real heading both seen...
    s = _sections("wmt_10k.html", "10-K")["1A"]
    assert len(s.text) > 1000  # ...and the long real section won, not the ~0-char TOC span
    assert "Unresolved Staff Comments 27" not in s.text


def test_10k_mdna_start_end_and_table_dropped():
    s = _sections("wmt_10k.html", "10-K")["7"]
    assert s.status == "ok"
    assert s.text.startswith(
        "Overview\nThis discussion, which presents our results for the fiscal years ended January 31, 2026"
    )
    assert s.text.endswith("interpretation and application of complex tax laws.")
    assert s.tables_dropped == 1
    assert TABLE_MARKER not in s.text
    assert "QUANTITATIVE AND QUALITATIVE" not in s.text.upper()  # stops at 7A


# --- real WMT 10-Q (trimmed, accession 0000104169-26-000174) ---


def test_10q_part1_item2_is_mdna_not_part2_item2():
    s = _sections("wmt_10q.html", "10-Q")["I-2"]
    assert s.status == "ok"
    assert s.text.startswith("Overview\nThis discussion, which presents Walmart Inc.")
    assert s.text.endswith("upon their final resolution.")
    assert "Unregistered Sales" not in s.text
    assert "repurchase" not in s.text.lower()[:500]


def test_10q_part2_item1a_is_ok_reference():
    s = _sections("wmt_10q.html", "10-Q")["II-1A"]
    assert s.status == "ok_reference"
    assert s.text.startswith("In addition to the other information set forth in this report")
    assert "Annual Report on Form 10-K" in s.text


# --- broken filing ---


def test_broken_filing_items_not_found():
    secs = _sections("broken_no_items.html", "10-K")
    assert {s.reason for s in secs.values()} == {"item_not_found"}


# --- synthetic edge cases ---


def _html(body: str) -> bytes:
    return f"<html><body>{body}</body></html>".encode()


LONG = "<p>" + "Real paragraph text about the business and its risks. " * 40 + "</p>"


def test_hidden_and_ixheader_removed():
    lines = html_to_lines(
        _html(
            '<ix:header><p>HIDDEN XBRL</p></ix:header><div style="display: none">SECRET</div>'
            "<p>Visible</p><script>x=1</script>"
        )
    )
    assert lines == ["Visible"]


def test_page_numbers_and_toc_lines_dropped():
    assert html_to_lines(_html("<p>12</p><p>Table of Contents</p><p>Body text.</p>")) == ["Body text."]


def test_running_page_footers_dropped():
    html = _html(
        "<p>TARGET CORPORATION 2025 Form 10-K 14</p><p>Fiscal 2025 Form 10-K 11</p>"
        "<p>Walmart Inc. | 2026 Form 10-K | 25</p><p>See our Form 10-K for the year ended January 31, 2026.</p>"
    )
    assert html_to_lines(html) == ["See our Form 10-K for the year ended January 31, 2026."]


def test_sentence_mentioning_item_is_not_a_heading():
    body = (
        "<p>ITEM 7. MANAGEMENT'S DISCUSSION</p>"
        + LONG
        + "<p>Item 7, we discuss segment results as noted.</p>"
        + "<p>as discussed in Item 1A of this report.</p>"
        + LONG
        + "<p>ITEM 7A. MARKET RISK</p><p>x</p>"
    )
    s = {x.item: x for x in extract_sections(html_to_lines(_html(body)), "10-K")}["7"]
    assert "Item 7, we discuss" in s.text and "as discussed in Item 1A" in s.text


def test_1a_ends_at_1c_when_no_1b():
    body = (
        "<p>Item 1A. Risk Factors</p>"
        + LONG
        + "<p>Item 1C. Cybersecurity</p><p>Cyber text.</p><p>Item 2. Properties</p>"
    )
    s = {x.item: x for x in extract_sections(html_to_lines(_html(body)), "10-K")}["1A"]
    assert "Cyber text" not in s.text


def test_heading_split_across_two_lines():
    body = "<p>ITEM 1A.</p><p>RISK FACTORS</p>" + LONG + "<p>ITEM 1B.</p><p>UNRESOLVED STAFF COMMENTS</p>"
    s = {x.item: x for x in extract_sections(html_to_lines(_html(body)), "10-K")}["1A"]
    assert s.status == "ok" and s.text.startswith("Real paragraph text")


def test_nbsp_and_dash_variants():
    body = "<p>Item 1A — Risk Factors</p>" + LONG + "<p>ITEM 2: PROPERTIES</p>"
    s = {x.item: x for x in extract_sections(html_to_lines(_html(body)), "10-K")}["1A"]
    assert s.status == "ok"


def test_incorporated_by_reference_quarantined():
    body = (
        "<p>Item 7. Management's Discussion and Analysis</p><p>The information required by this item is "
        "incorporated herein by reference to Exhibit 13 of this report.</p><p>Item 7A. Market Risk</p>"
    )
    s = {x.item: x for x in extract_sections(html_to_lines(_html(body)), "10-K")}["7"]
    assert (s.status, s.reason) == ("quarantined", "incorporated_by_reference")


def test_short_without_reference_is_item_empty():
    body = "<p>Item 1A. Risk Factors</p><p>Short.</p><p>Item 2. Properties</p>"
    s = {x.item: x for x in extract_sections(html_to_lines(_html(body)), "10-K")}["1A"]
    assert (s.status, s.reason) == ("quarantined", "item_empty")


def test_10q_parts_by_backwards_numbering_without_part_headings():
    body = (
        "<p>Item 1. Financial Statements</p><p>fs</p><p>Item 2. Management's Discussion</p>"
        + LONG
        + "<p>Item 3. Market Risk</p><p>mr</p><p>Item 1. Legal Proceedings</p><p>lp</p>"
        "<p>Item 1A. Risk Factors</p><p>There have been no material changes to our risk factors in our Annual "
        "Report.</p><p>Item 2. Unregistered Sales of Equity Securities</p><p>buybacks</p>"
    )
    secs = {x.item: x for x in extract_sections(html_to_lines(_html(body)), "10-Q")}
    assert secs["I-2"].text.startswith("Real paragraph text")
    assert secs["II-1A"].status == "ok_reference"


# --- stage: idempotency + quarantine, via the database ---


def _load_fixture_filings(con, tmp_path):
    rows = [
        ("wmt_10k.html", "10-K", "A-10K"),
        ("wmt_10q.html", "10-Q", "A-10Q"),
        ("broken_no_items.html", "10-K", "A-BAD"),
    ]
    for name, form, acc in rows:
        p = tmp_path / f"{acc}.html.gz"
        p.write_bytes(gzip.compress((FIXTURES / name).read_bytes()))
        con.execute(
            "INSERT INTO filings (cik, ticker, form, accession, raw_path) VALUES ('0000104169','WMT',?,?,?)",
            [form, acc, str(p)],
        )


def test_parse_stage_idempotent_and_quarantines(con, tmp_path):
    _load_fixture_filings(con, tmp_path)
    parse(con, ["WMT"])
    first = (db.table_rows(con, "sections"), db.table_rows(con, "quarantine", exclude=("created_at",)))
    parse(con, ["WMT"])
    second = (db.table_rows(con, "sections"), db.table_rows(con, "quarantine", exclude=("created_at",)))
    assert first == second
    q = con.execute("SELECT accession, item, reason FROM quarantine ORDER BY item").fetchall()
    assert q == [("A-BAD", "1A", "item_not_found"), ("A-BAD", "7", "item_not_found")]
    statuses = dict(con.execute("SELECT accession || ':' || item, parse_status FROM sections").fetchall())
    assert statuses == {"A-10K:1A": "ok", "A-10K:7": "ok", "A-10Q:I-2": "ok", "A-10Q:II-1A": "ok_reference"}


def test_reference_to_form_10k_is_ok_reference():
    body = (
        "<p>PART II. OTHER INFORMATION</p><p>Item 1A. Risk Factors</p><p>In addition to the other information set forth"
        " in this report, you should carefully consider the risk factors discussed in Part I, Item 1A, Risk Factors of"
        " our Form 10-K for the fiscal year ended January 31, 2026.</p><p>Item 2. Unregistered Sales</p>"
    )
    lines = html_to_lines(_html("<p>PART I</p><p>Item 2. MD&amp;A</p>" + LONG + "<p>Item 3. Market Risk</p>" + body))
    assert {x.item: x for x in extract_sections(lines, "10-Q")}["II-1A"].status == "ok_reference"

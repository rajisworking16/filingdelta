"""fd/fiscal.py: fiscal quarters from report date + fiscal year end, never calendar month."""

from datetime import date

import pytest

from fd.fiscal import fiscal_period, fiscal_quarter


@pytest.mark.parametrize(
    "report, fye, expected",
    [
        (date(2026, 4, 30), "0131", ("FY2027", "Q1")),  # Jan 31 year end, quarter ending ~Apr 30
        (date(2026, 5, 2), "0131", ("FY2027", "Q1")),  # 52/53-week drift: year ended in early February
        (date(2026, 5, 3), "0201", ("FY2027", "Q1")),  # year end itself in early February
        (date(2026, 5, 23), "0131", ("FY2027", "Q1")),  # Kroger-like 16-week Q1 ending late May: Q1 not Q2
        (date(2026, 2, 15), "0831", ("FY2026", "Q2")),  # Aug 31 year end, quarter ending mid-February: Q2
        (date(2025, 11, 23), "0831", ("FY2026", "Q1")),  # Costco-like 12-week Q1
        (date(2026, 5, 10), "0831", ("FY2026", "Q3")),
        (date(2026, 7, 31), "0131", ("FY2027", "Q2")),
        (date(2026, 10, 31), "0131", ("FY2027", "Q3")),
        (date(2026, 1, 31), "0131", ("FY2026", "Q4")),  # 10-K period end
        (date(2026, 2, 1), "0131", ("FY2026", "Q4")),  # 53-week year ending a day late
        (date(2026, 3, 31), "1231", ("FY2026", "Q1")),  # calendar-year company (AMZN)
        (date(2025, 12, 31), "1231", ("FY2025", "Q4")),
    ],
)
def test_synthetic_cases(report, fye, expected):
    assert fiscal_quarter(report, fye) == expected


def test_kroger_like_quarters_in_order():
    fye = "0131"  # Kroger: 16-week Q1 then three 12-week quarters
    assert fiscal_quarter(date(2026, 5, 23), fye)[1] == "Q1"
    assert fiscal_quarter(date(2026, 8, 15), fye)[1] == "Q2"
    assert fiscal_quarter(date(2026, 11, 7), fye)[1] == "Q3"


def test_bad_fye_rejected():
    with pytest.raises(ValueError):
        fiscal_quarter(date(2026, 1, 1), "131")


def test_fiscal_period_none_when_missing():
    assert fiscal_period(None, "0131") is None
    assert fiscal_period(date(2026, 4, 30), None) is None
    assert fiscal_period(date(2026, 4, 30), "0131") == "FY2027 Q1"


# Real-data cases. Inputs are reportDate + fiscalYearEnd from SEC submissions JSON (stored in
# the filings/companies tables); expected quarters were checked against each filing's cover
# page ("For the quarterly period ended ...") and its year-to-date column headings
# ("three/six/nine months ended ...") in the cached raw document. Fixed here so the test
# runs offline.
REAL_CASES = [
    # ticker, accession, fiscalYearEnd, reportDate, expected, evidence
    (
        "WMT",
        "0000104169-25-000191",
        "0131",
        date(2025, 10, 31),
        ("FY2026", "Q3"),
        "cover: quarterly period ended October 31, 2025; 'nine months ended'; 'third quarter of fiscal 2026'",
    ),
    (
        "WMT",
        "0000104169-26-000102",
        "0131",
        date(2026, 4, 30),
        ("FY2027", "Q1"),
        "cover: quarterly period ended April 30, 2026; only 'three months ended'",
    ),
    (
        "WMT",
        "0000104169-26-000154",
        "0131",
        date(2026, 7, 31),
        ("FY2027", "Q2"),
        "cover: quarterly period ended July 31, 2026; 'six months ended'",
    ),
    (
        "WMT",
        "0000104169-26-000174",
        "0131",
        date(2026, 10, 31),
        ("FY2027", "Q3"),
        "cover: quarterly period ended October 31, 2026; 'nine months ended'",
    ),
]


@pytest.mark.parametrize("ticker, accession, fye, report, expected, evidence", REAL_CASES)
def test_real_filings(ticker, accession, fye, report, expected, evidence):
    assert fiscal_quarter(report, fye) == expected, f"{ticker} {accession}: {evidence}"

"""Fiscal year and quarter from a period-end date and the company's fiscal year end.

Retailers' fiscal years don't follow the calendar: Walmart's ends Jan 31, Costco's around
Aug 31, and most use 52/53-week years, so the actual year end drifts a few days around the
nominal date the SEC reports as `fiscalYearEnd` ("MMDD"). Kroger's first quarter is 16 weeks.

So we never use the calendar month. We find the last nominal fiscal year end before the
report date and bucket the elapsed days:

    Q1 <= 140 days  (13-week Q1 ~91 days, Kroger's 16-week Q1 ~112, plus drift)
    Q2 <= 230 days  (~182, Kroger ~196, Costco ~168)
    Q3 <= 320 days  (~273, Kroger ~280, Costco ~252)
    Q4 otherwise    (the 10-K period)

A report date within DRIFT_DAYS after a nominal year end counts as that year end
(a 53-week year ending Feb 3 when the nominal end is Jan 31).

Fiscal year label: "FY" + the calendar year in which the fiscal year ENDS (nominally).
Walmart's year ending Jan 31, 2027 is "FY2027". Some companies name years by the year
they start in; we use one rule for all ten so labels are comparable.
"""

from __future__ import annotations

import calendar
from datetime import date

DRIFT_DAYS = 20
Q_BOUNDS = [(140, "Q1"), (230, "Q2"), (320, "Q3")]


def _nominal_fye(year: int, mmdd: str) -> date:
    month, day = int(mmdd[:2]), int(mmdd[2:])
    day = min(day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def fiscal_quarter(report_date: date, fiscal_year_end_mmdd: str) -> tuple[str, str]:
    """Return (fiscal year label, quarter), e.g. ("FY2027", "Q1")."""
    if len(fiscal_year_end_mmdd) != 4 or not fiscal_year_end_mmdd.isdigit():
        raise ValueError(f"fiscal_year_end must be MMDD, got {fiscal_year_end_mmdd!r}")
    candidates = [_nominal_fye(y, fiscal_year_end_mmdd) for y in range(report_date.year - 2, report_date.year + 1)]
    # Last nominal year end that is more than DRIFT_DAYS before the report date.
    prev = max(d for d in candidates if (report_date - d).days > DRIFT_DAYS)
    elapsed = (report_date - prev).days
    fy_end = _nominal_fye(prev.year + 1, fiscal_year_end_mmdd)
    label = f"FY{fy_end.year}"
    for bound, q in Q_BOUNDS:
        if elapsed <= bound:
            return label, q
    return label, "Q4"


def fiscal_period(report_date: date | None, fiscal_year_end_mmdd: str | None) -> str | None:
    """'FY2027 Q1' style string for the filings table, or None if inputs are missing."""
    if report_date is None or not fiscal_year_end_mmdd:
        return None
    fy, q = fiscal_quarter(report_date, fiscal_year_end_mmdd)
    return f"{fy} {q}"

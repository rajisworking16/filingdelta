"""Filing HTML -> one line of text per block element.

Modern filings are inline XBRL: HTML with hidden machine-readable parts. We remove
`ix:header`, `script`, `style` and anything styled `display:none` before extracting text.

Data tables are excluded in v1: MD&A tables flatten into number soup that pollutes chunks
and retrieval. Each removed table leaves a TABLE_MARKER line so the section finder can count
how many tables each section lost (a stated limitation, not a hidden one).

Layout tables are kept as text, one line per row. Many filers (WMT included) put Item
headings ("ITEM 1A." | "RISK FACTORS") and the table of contents inside tables, so
dropping every table would drop the headings. A table counts as layout when it has at
most one non-empty row, or when any row reads like an Item/Part heading.

Lines that are only a page number or "Table of Contents", and running page footers like
"TARGET CORPORATION 2025 Form 10-K 14", are dropped.
"""

from __future__ import annotations

import re
import warnings

from bs4 import BeautifulSoup, NavigableString, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

TABLE_MARKER = "\u0000TABLE\u0000"
BLOCK_TAGS = ["p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "section", "article", "body"]
HIDDEN_STYLE = re.compile(r"display\s*:\s*none", re.I)
PAGE_NOISE = re.compile(
    r"^(?:\d{1,3}|[ivxlc]{1,6}|page \d+(?: of \d+)?|table of contents|\(?back to (?:index|contents|top)\)?)$",
    re.I,
)
# Running page headers/footers: a short line naming the form and ending in a page number,
# e.g. "TARGET CORPORATION 2025 Form 10-K 14", "Fiscal 2025 Form 10-K 11", "Walmart Inc. | 2026 Form 10-K | 25".
PAGE_FOOTER = re.compile(r"^(?=.{0,90}$).*\bform 10-[kq]\b.*?\b\d{1,3}$", re.I)
HEADING_ROW = re.compile(r"^(?:item|part)\s*[0-9ivx]", re.I)
WS = re.compile(r"[ \t\r\f\v    ​]+")


def _row_texts(table) -> list[str]:
    rows = []
    for tr in table.find_all("tr"):
        cells = [WS.sub(" ", td.get_text("")).strip() for td in tr.find_all(["td", "th"])]
        text = " ".join(c for c in cells if c)
        if text:
            rows.append(text)
    return rows


def _table_replacement(table) -> str:
    """Layout table -> its rows as lines; data table -> a TABLE_MARKER line."""
    rows = _row_texts(table)
    if len(rows) <= 1 or any(HEADING_ROW.match(r) for r in rows):
        return "\n" + "\n".join(rows) + "\n"
    return f"\n{TABLE_MARKER}\n"


def html_to_lines(html: bytes | str) -> list[str]:
    """Convert filing HTML to a list of non-empty text lines (one per block)."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["ix:header", "script", "style", "head", "title"]):
        tag.decompose()
    for tag in soup.find_all(style=HIDDEN_STYLE):
        tag.decompose()
    for table in soup.find_all("table"):
        if table.find_parent("table") is None:
            table.replace_with(NavigableString(_table_replacement(table)))
    for tag in soup.find_all(BLOCK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    text = soup.get_text("")
    lines = []
    for raw in text.split("\n"):
        line = WS.sub(" ", raw).strip()
        if not line or PAGE_NOISE.match(line) or PAGE_FOOTER.match(line):
            continue
        lines.append(line)
    return lines

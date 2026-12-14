"""Build trimmed WMT fixture filings for parser tests from the local raw cache.

Keeps the cover page start, the table of contents, every Item/Part heading block with the
3 blocks after it and the 2 blocks before it (so section start AND end text are tested),
and one data table inside MD&A. Drops the large hidden XBRL header. The output is a real
SEC document, trimmed; public data, safe to commit (CLAUDE.md rule 9).

Usage: .venv/bin/python scripts/make_fixtures.py
"""

from __future__ import annotations

import re
from pathlib import Path

from bs4 import BeautifulSoup

from fd import db
from fd.fetch import read_raw
from fd.parse.html_to_text import HIDDEN_STYLE, html_to_lines
from fd.parse.items import ITEM_HEADING, PART_HEADING

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
SOURCES = {"wmt_10k.html": "0000104169-26-000055", "wmt_10q.html": "0000104169-26-000174"}


def is_heading_block(tag) -> bool:
    for line in html_to_lines(str(tag)):
        if PART_HEADING.match(line) or (ITEM_HEADING.match(line) and len(line) < 200):
            return True
    return False


def trim(html: bytes) -> str:
    soup = BeautifulSoup(html, "lxml")
    kids = [k for k in soup.body.children if getattr(k, "name", None)]
    keep: set[int] = set(range(min(12, len(kids))))
    table_kept = False
    in_mdna = False
    for i, k in enumerate(kids):
        if k.find(style=HIDDEN_STYLE) is not None and k.find("ix:header") is not None:
            continue
        if is_heading_block(k):
            keep.update(range(max(0, i - 2), min(len(kids), i + 4)))
            text = k.get_text(" ")
            in_mdna = bool(re.search(r"discussion\s+and\s+analysis", text, re.I)) or (in_mdna and "ITEM" not in text)
        elif in_mdna and not table_kept and k.find("table") is not None and len(k.find_all("tr")) > 3:
            keep.add(i)
            table_kept = True
    for i, k in enumerate(kids):
        if i not in keep or (k.find("ix:header") is not None):
            k.decompose()
    return str(soup)


def main() -> None:
    con = db.connect()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, acc in SOURCES.items():
        raw = con.execute("SELECT raw_path FROM filings WHERE accession = ?", [acc]).fetchone()[0]
        html = trim(read_raw(raw))
        (OUT / name).write_text(f"<!-- trimmed from SEC accession {acc} by scripts/make_fixtures.py -->\n{html}")
        print(name, len(html) // 1024, "KB")


if __name__ == "__main__":
    main()

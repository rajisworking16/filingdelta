"""Find Item sections in a filing's text lines (rules-based).

Target items (fd/config.py TARGET_ITEMS):
    10-K  "1A" Risk Factors (ends at 1B, 1C or 2), "7" MD&A (ends at 7A or 8)
    10-Q  "I-2" Part I Item 2 MD&A (ends at Part I Item 3)
          "II-1A" Part II Item 1A Risk Factors (ends at Part II Item 2)

How it works:
1. Every line that looks like an Item heading ("Item 1A.", "ITEM 1A:", "Item 1A -",
   "Item 1.Financial") or a Part heading ("PART II", "Part II. Other Information") is a
   heading. Headings are anchored to the start of a line and must be short, so a sentence
   like "as discussed in Item 7" or "Item 7, we discuss..." is not a heading.
2. Each Item heading gets a Part: the last Part heading above it, or, when a filing has no
   Part headings, a switch whenever item numbers jump backwards (Part I items 1-4 are
   followed by Part II items 1-6).
3. A section runs from its heading to the next heading of any kind.
4. The table-of-contents trap: "Item 1A. Risk Factors" appears in the TOC and at the real
   section. The TOC copy is followed almost immediately by the next heading, the real one
   by tens of thousands of characters. We pick the occurrence with the longest span.

Statuses: ok | ok_reference (short, but says "no material changes" / refers to the
10-K; common for 10-Q Part II Item 1A) | quarantined with a reason code:
item_not_found, item_empty, incorporated_by_reference.

Parse coverage = share of fetched filings where every target Item for that form ended
with status ok or ok_reference. ok_reference is also reported as its own count.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fd import config
from fd.parse.html_to_text import TABLE_MARKER

ITEM_HEADING = re.compile(
    r"^item\s*(?P<num>\d{1,2})(?P<letter>[a-c])?(?![0-9a-z])\s*(?P<sep>[.:\-–—|])?\s*(?P<title>.*)$", re.I
)
PART_HEADING = re.compile(r"^part\s+(?P<part>iv|i{1,3})\b\s*[.:\-–—]?\s*(?P<title>[^,]*)$", re.I)
MAX_HEADING_CHARS = 200
MAX_PART_HEADING_CHARS = 60

REFERENCE_PHRASES = re.compile(
    r"no material changes?|have not been any material changes|not materially changed|"
    r"there were no material|refer to .{0,80}annual report|discussed in .{0,80}annual report|"
    r"set forth in .{0,80}annual report|described in .{0,80}annual report|in our (?:most recent )?annual report|"
    r"(?:discussed|described|disclosed|set forth|included) in .{0,120}form 10-k",
    re.I | re.S,
)
EXHIBIT_REFERENCE = re.compile(
    r"incorporated (?:herein )?by reference.{0,200}(?:exhibit\s*13|annual report to (?:share|stock)holders)",
    re.I | re.S,
)


@dataclass
class Heading:
    line_no: int
    kind: str  # "item" or "part"
    part: str | None  # "I", "II", ... for items, after assignment
    item: str | None  # "1A", "7", ...
    title: str


@dataclass
class SectionResult:
    item: str
    status: str  # ok | ok_reference | quarantined
    text: str = ""
    tables_dropped: int = 0
    reason: str | None = None
    detail: str = ""

    @property
    def char_count(self) -> int:
        return len(self.text)


def _item_key(item: str) -> tuple[int, str]:
    m = re.match(r"(\d+)([A-C]?)", item)
    return int(m.group(1)), m.group(2)


def find_headings(lines: list[str]) -> list[Heading]:
    """Classify heading lines and assign each Item heading to a Part."""
    heads: list[Heading] = []
    part: str | None = None
    last_key: tuple[int, str] | None = None
    for i, line in enumerate(lines):
        if len(line) <= MAX_PART_HEADING_CHARS and (pm := PART_HEADING.match(line)):
            part = pm.group("part").upper()
            last_key = None
            heads.append(Heading(i, "part", part, None, pm.group("title").strip()))
            continue
        if len(line) > MAX_HEADING_CHARS:
            continue
        m = ITEM_HEADING.match(line)
        if not m:
            continue
        title = m.group("title").strip()
        if title[:1] in {",", ";", "("} or title[:1].islower():
            continue  # "Item 7, we discuss..." / "Item 2 of ..." are sentences, not headings
        item = m.group("num") + (m.group("letter") or "").upper()
        key = _item_key(item)
        if last_key is not None and key < last_key:  # numbers jumped back without a Part heading
            part = "II" if part in (None, "I") else "I"
        last_key = key
        heads.append(Heading(i, "item", part or "I", item, title))
    return heads


def _target_matches(head: Heading, target: str, form: str) -> bool:
    if head.kind != "item":
        return False
    if form == "10-Q":
        want_part, want_item = target.split("-")
        return head.part == want_part and head.item == want_item
    return head.item == target


def _section_text(lines: list[str], start: int, end: int, head: Heading) -> tuple[str, int]:
    body = lines[start + 1 : end]
    # Heading split across two lines: "ITEM 1A." then "RISK FACTORS".
    if not head.title and body and len(body[0]) < 100 and body[0] != TABLE_MARKER and not body[0].endswith("."):
        body = body[1:]
    tables = sum(1 for b in body if b == TABLE_MARKER)
    text = "\n".join(b for b in body if b != TABLE_MARKER)
    return text, tables


def extract_item(lines: list[str], heads: list[Heading], target: str, form: str) -> SectionResult:
    """Find one target item; pick the candidate with the longest span (TOC trap)."""
    best: tuple[int, str, int] | None = None
    for idx, h in enumerate(heads):
        if not _target_matches(h, target, form):
            continue
        end = heads[idx + 1].line_no if idx + 1 < len(heads) else len(lines)
        text, tables = _section_text(lines, h.line_no, end, h)
        if best is None or len(text) > len(best[1]):
            best = (h.line_no, text, tables)
    if best is None:
        # No heading anywhere, table of contents included: the filer omitted the item.
        return SectionResult(
            target,
            "quarantined",
            reason="item_not_found",
            detail=f"no heading for {form} item {target} in the body or the table of contents (item omitted by filer?)",
        )
    _, text, tables = best
    if not text.strip():
        return SectionResult(
            target,
            "quarantined",
            tables_dropped=tables,
            reason="item_empty",
            detail="heading found but no text before the next heading",
        )
    if len(text) < config.MIN_SECTION_CHARS:
        if EXHIBIT_REFERENCE.search(text):
            return SectionResult(
                target,
                "quarantined",
                text=text,
                tables_dropped=tables,
                reason="incorporated_by_reference",
                detail=text[:300],
            )
        if REFERENCE_PHRASES.search(text):
            return SectionResult(target, "ok_reference", text=text, tables_dropped=tables)
        return SectionResult(
            target,
            "quarantined",
            text=text,
            tables_dropped=tables,
            reason="item_empty",
            detail=f"only {len(text)} chars and no reference language: {text[:200]}",
        )
    return SectionResult(target, "ok", text=text, tables_dropped=tables)


def extract_sections(lines: list[str], form: str) -> list[SectionResult]:
    heads = find_headings(lines)
    return [extract_item(lines, heads, t, form) for t in config.TARGET_ITEMS[form]]

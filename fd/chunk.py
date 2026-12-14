"""Chunk: split each section into paragraphs with content-hash ids.

Steps per section:
1. Paragraphs = the block lines from parsing (one line per HTML block). A paragraph cut by a
   page break comes out as two lines; we re-join a line that starts lowercase, or that follows
   a long line with no closing punctuation ("...omni-" + "channel retailing is ...").
2. Normalize each: Unicode NFKC, curly quotes and dashes to ASCII, collapse whitespace,
   strip. Case is KEPT (lowercasing would merge paragraphs that differ only in a defined term).
3. Short lines (< SHORT_LINE_WORDS words, typically bold risk-factor headings) merge into
   the following paragraph, so a heading travels with its body. Trailing short lines merge
   into the previous paragraph. In Risk Factors items only, a LONG risk heading (one sentence
   of up to RISK_HEADING_MAX_WORDS words, ending in a period, saying something "could/may ...
   adversely affect ...") also merges into the following paragraph. WMT, HD and LOW write
   headings of 25 to 60 words; without this rule they became heading-only chunks
   (chunking review, docs/CHUNKING_REVIEW.md).
4. Paragraphs over CHUNK_WORD_CAP words are split at sentence boundaries, so no chunk can
   exceed nomic-embed-text's 2048-token context (300 words is ~400 tokens).
5. chunk_id = sha256(normalized text). Same text -> same id in every filing, which is how
   unchanged paragraphs are detected for free. Never Python's hash(): it changes per run.

FROZEN once golden items are verified: changing normalization or the cap changes ids
(see docs/BUILD_GUIDE.md Step 3 and the `stale` check in fd/evals).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

import duckdb

from fd import config
from fd.runs import stage_run

ASCII_MAP = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
        "′": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "‟": '"',
        "″": '"',
        "‐": "-",
        "‑": "-",
        "‒": "-",
        "–": "-",
        "—": "-",
        "―": "-",
        "−": "-",
        " ": " ",
        "​": "",
    }
)
WS = re.compile(r"\s+")
SENTENCE_END = re.compile(r"(?<=[.!?;])[\"')\]]*\s+(?=[A-Z0-9\"'(\[•])")
# Words that end with a period but don't end a sentence ("U.S. Environmental Protection Agency").
ABBREVIATIONS = {
    "inc",
    "co",
    "corp",
    "ltd",
    "llc",
    "no",
    "nos",
    "vs",
    "etc",
    "e.g",
    "i.e",
    "mr",
    "mrs",
    "ms",
    "dr",
    "st",
    "jr",
    "sr",
    "approx",
    "dept",
    "est",
    "fig",
    "jan",
    "feb",
    "mar",
    "apr",
    "jun",
    "jul",
    "aug",
    "sep",
    "sept",
    "oct",
    "nov",
    "dec",
    "u.s",
    "u.k",
    "s.a",
    "n.a",
    "p.m",
    "a.m",
}
INITIALS = re.compile(r"(?:[A-Za-z]\.)*[A-Za-z]$")  # "U.S", "N.A", single initials like "J"


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(ASCII_MAP)
    return WS.sub(" ", text).strip()


def chunk_id(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def n_words(text: str) -> int:
    return len(text.split())


def join_continuations(paragraphs: list[str], min_words: int = config.SHORT_LINE_WORDS) -> list[str]:
    """Re-join paragraphs split by page breaks."""
    out: list[str] = []
    for p in paragraphs:
        if out:
            prev = out[-1]
            continues = p[:1].islower() or (prev[-1:].isalpha() or prev[-1:] in ",-") and n_words(prev) >= min_words
            if continues:
                out[-1] = prev + p if prev.endswith("-") and p[:1].islower() else prev + " " + p
                continue
        out.append(p)
    return out


# A risk heading names a risk and its consequence in one sentence: "X could adversely affect Y."
RISK_HEADING = re.compile(
    r"\b(?:could|may|might|can|would)\b.*\b(?:adversely|negatively|materially|harm|affect|impact|disrupt|reduce|"
    r"result|subject|loss|losses|damage)",
    re.I,
)
RISK_ITEMS = {"1A", "II-1A"}


def is_long_risk_heading(paragraph: str, max_words: int = config.RISK_HEADING_MAX_WORDS) -> bool:
    """One sentence, ending in a period, short enough to be a heading, phrased like a risk."""
    return (
        n_words(paragraph) <= max_words
        and paragraph.endswith(".")
        and len(split_sentences(paragraph)) == 1
        and bool(RISK_HEADING.search(paragraph))
    )


def merge_short(
    paragraphs: list[str], min_words: int = config.SHORT_LINE_WORDS, risk_headings: bool = False
) -> list[str]:
    """Merge short lines (and, if risk_headings, long risk headings) into the next paragraph.

    Trailing held lines merge into the previous paragraph.
    """
    out: list[str] = []
    pending: list[str] = []
    for p in paragraphs:
        pending.append(p)
        if risk_headings and is_long_risk_heading(p):
            continue
        if n_words(p) >= min_words:
            out.append(" ".join(pending))
            pending = []
    if pending:
        if out:
            out[-1] = out[-1] + " " + " ".join(pending)
        else:
            out.append(" ".join(pending))
    return out


def split_sentences(paragraph: str) -> list[str]:
    """Split at sentence ends, but not after abbreviations or initials ("U.S.", "Inc.", "No.")."""
    parts: list[str] = []
    start = 0
    for m in SENTENCE_END.finditer(paragraph):
        before = paragraph[start : m.start()]
        last_word = before.rsplit(" ", 1)[-1].rstrip(".\"')]").lower()
        if before.endswith(".") and (last_word in ABBREVIATIONS or INITIALS.fullmatch(last_word)):
            continue
        parts.append(paragraph[start : m.start()].strip())
        start = m.end()
    parts.append(paragraph[start:].strip())
    return [p for p in parts if p]


def split_long(paragraph: str, cap: int = config.CHUNK_WORD_CAP) -> list[str]:
    """Split a paragraph over `cap` words at sentence boundaries; hard-split any giant sentence."""
    if n_words(paragraph) <= cap:
        return [paragraph]
    sentences: list[str] = []
    units: list[str] = []
    for s in split_sentences(paragraph):
        # A giant sentence (long lists) is split at semicolons before falling back to a word cut.
        units.extend(re.split(r"(?<=;) ", s) if n_words(s) > cap else [s])
    for s in units:
        words = s.split()
        while len(words) > cap:
            sentences.append(" ".join(words[:cap]))
            words = words[cap:]
        if words:
            sentences.append(" ".join(words))
    pieces: list[str] = []
    cur: list[str] = []
    cur_words = 0
    for s in sentences:
        w = n_words(s)
        if cur and cur_words + w > cap:
            pieces.append(" ".join(cur))
            cur, cur_words = [], 0
        cur.append(s)
        cur_words += w
    if cur:
        pieces.append(" ".join(cur))
    return pieces


def chunk_text(section_text: str, item: str | None = None) -> list[str]:
    """Section text -> list of normalized chunk texts, in order. `item` turns on risk-heading merging."""
    paras = [normalize(line) for line in section_text.split("\n")]
    paras = [p for p in paras if p]
    out: list[str] = []
    for p in merge_short(join_continuations(paras), risk_headings=item in RISK_ITEMS):
        out.extend(split_long(p))
    return out


def chunk(con: duckdb.DuckDBPyConnection, tickers: list[str], forms: list[str] | None = None) -> dict:
    """Chunk every ok / ok_reference section for these tickers. Replaces existing rows (idempotent)."""
    rows = con.execute(
        "SELECT s.accession, s.item, s.text FROM sections s JOIN filings f USING (accession) "
        "WHERE s.parse_status IN ('ok', 'ok_reference') AND list_contains(?, f.ticker) "
        "AND (? IS NULL OR list_contains(?, f.form)) ORDER BY s.accession, s.item",
        [tickers, forms, forms],
    ).fetchall()
    counts = {"sections": len(rows), "chunks": 0}
    with stage_run(con, "chunk") as run:
        run.rows_in = len(rows)
        for accession, item, text in rows:
            con.execute("DELETE FROM chunks WHERE accession = ? AND item = ?", [accession, item])
            pieces = chunk_text(text, item)
            con.executemany(
                "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?)",
                [[accession, item, i, chunk_id(t), t, n_words(t)] for i, t in enumerate(pieces)],
            )
            counts["chunks"] += len(pieces)
        run.rows_out = counts["chunks"]
    return counts

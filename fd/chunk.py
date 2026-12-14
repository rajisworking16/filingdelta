"""Chunk: split each section into paragraphs with content-hash ids.

Steps per section:
1. Paragraphs = the block lines from parsing (one line per HTML block).
2. Normalize each: Unicode NFKC, curly quotes and dashes to ASCII, collapse whitespace,
   strip. Case is KEPT (lowercasing would merge paragraphs that differ only in a defined term).
3. Short lines (< SHORT_LINE_WORDS words, typically bold risk-factor headings) merge into
   the following paragraph, so a heading travels with its body. Trailing short lines merge
   into the previous paragraph.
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


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(ASCII_MAP)
    return WS.sub(" ", text).strip()


def chunk_id(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def n_words(text: str) -> int:
    return len(text.split())


def merge_short(paragraphs: list[str], min_words: int = config.SHORT_LINE_WORDS) -> list[str]:
    """Merge short lines into the next paragraph; trailing short lines into the previous one."""
    out: list[str] = []
    pending: list[str] = []
    for p in paragraphs:
        pending.append(p)
        if n_words(p) >= min_words:
            out.append(" ".join(pending))
            pending = []
    if pending:
        if out:
            out[-1] = out[-1] + " " + " ".join(pending)
        else:
            out.append(" ".join(pending))
    return out


def split_long(paragraph: str, cap: int = config.CHUNK_WORD_CAP) -> list[str]:
    """Split a paragraph over `cap` words at sentence boundaries; hard-split any giant sentence."""
    if n_words(paragraph) <= cap:
        return [paragraph]
    sentences: list[str] = []
    for s in SENTENCE_END.split(paragraph):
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


def chunk_text(section_text: str) -> list[str]:
    """Section text -> list of normalized chunk texts, in order."""
    paras = [normalize(line) for line in section_text.split("\n")]
    paras = [p for p in paras if p]
    out: list[str] = []
    for p in merge_short(paras):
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
            pieces = chunk_text(text)
            con.executemany(
                "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?)",
                [[accession, item, i, chunk_id(t), t, n_words(t)] for i, t in enumerate(pieces)],
            )
            counts["chunks"] += len(pieces)
        run.rows_out = counts["chunks"]
    return counts

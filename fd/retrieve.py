"""Retrieve: cosine search over stored chunk vectors in DuckDB (brute force, no index).

The question is embedded with the `search_query: ` prefix and compared with every stored
document vector using array_cosine_similarity. Tens of thousands of chunks take well under
a second, so no vector index is needed.

Rule-based query planning (no LLM, every decision logged in the returned plan):
- Ticker filter: company names from config.TICKER_ALIASES (case-insensitive) or tickers
  written in UPPERCASE.
- Form: "10-Q"/"quarterly report" -> 10-Q, "10-K"/"annual" -> 10-K, else no filter (a change
  question defaults to 10-K, whose year-over-year diff is what "compared to last year" means).
- Query text: company names and form words become filters above, so they're stripped from
  the text we embed (otherwise "Best Buy ... latest 10-K" makes every Best Buy paragraph look
  similar and drowns the topic words).
- Change questions ("added", "new risk", "removed", "changed", "compared to last year"):
  restricted to chunk_diffs rows with status added/modified/removed for the latest filing of
  that form for the company. Removed paragraphs are searched in the previous filing's text.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

import duckdb

from fd import config, llm

CHANGE_WORDS = re.compile(
    r"\b(added|adds?|new risks?|newly|removed|remove[sd]?|dropped|deleted|changed?|changes|differ\w*|"
    r"compared (?:to|with) (?:last|the prior|the previous) (?:year|filing|quarter)|"
    r"year over year|what's new|what is new)\b",
    re.I,
)
Q_WORDS = re.compile(r"\b(10-?q|quarterly reports?)\b", re.I)  # not bare "quarter": 10-Ks give quarterly guidance
K_WORDS = re.compile(r"\b(10-?k|annual)\b", re.I)
CHANGE_STATUSES = ["added", "modified", "removed"]


@dataclass
class Plan:
    tickers: list[str] = field(default_factory=list)
    form: str | None = None
    change_mode: bool = False
    accessions: list[str] = field(default_factory=list)
    log: list[str] = field(default_factory=list)


@dataclass
class Hit:
    accession: str
    item: str
    para_idx: int
    chunk_id: str
    text: str
    score: float
    ticker: str
    form: str
    filed_date: str
    url: str
    status: str | None = None


def detect_tickers(question: str) -> list[str]:
    found = []
    for ticker, names in config.TICKER_ALIASES.items():
        name_hit = any(re.search(rf"(?<![\w']){re.escape(n)}(?![\w])", question, re.I) for n in names)
        if name_hit or re.search(rf"\b{ticker}\b", question):
            found.append(ticker)
    return found


FILTER_WORDS = re.compile(
    r"\b(?:in|from) (?:its|their|the) (?:latest |most recent |newest )?(?:10-?[kq]|annual report|quarterly report)\b|"
    r"\b(?:(?:its|their|the) )?(?:latest|most recent|newest)\b|\b10-?[kq]s?\b|\bannual reports?\b|"
    r"\bquarterly reports?\b",
    re.I,
)


def query_text(question: str) -> str:
    """The text to embed: the question minus company names and form words (already filters)."""
    text = question
    for names in config.TICKER_ALIASES.values():
        for n in sorted(names, key=len, reverse=True):
            text = re.sub(rf"(?<![\w']){re.escape(n)}(?:'s|\u2019s)?(?![\w])", " ", text, flags=re.I)
    text = re.sub(rf"\b(?:{'|'.join(config.COMPANIES)})\b", " ", text)
    text = FILTER_WORDS.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or question


def plan_query(
    con: duckdb.DuckDBPyConnection,
    question: str,
    ticker: str | None = None,
    form: str | None = None,
    change_mode: bool | None = None,
) -> Plan:
    plan = Plan()
    plan.tickers = [ticker.upper()] if ticker else detect_tickers(question)
    plan.log.append(f"tickers={plan.tickers or 'all'} ({'given' if ticker else 'detected by alias rules'})")
    if form:
        plan.form = form
    elif Q_WORDS.search(question):
        plan.form = "10-Q"
    elif K_WORDS.search(question):
        plan.form = "10-K"
    plan.change_mode = bool(CHANGE_WORDS.search(question)) if change_mode is None else change_mode
    if plan.change_mode:
        plan.form = plan.form or "10-K"
        tickers = plan.tickers or list(config.COMPANIES)
        for t in tickers:
            row = con.execute(
                "SELECT f.accession FROM filings f WHERE f.ticker = ? AND f.form = ? AND EXISTS "
                "(SELECT 1 FROM chunk_diffs d WHERE d.accession = f.accession) ORDER BY f.filed_date DESC LIMIT 1",
                [t, plan.form],
            ).fetchone()
            if row:
                plan.accessions.append(row[0])
        plan.log.append(f"change question: restricted to {CHANGE_STATUSES} in latest {plan.form} {plan.accessions}")
    plan.log.append(f"form={plan.form or 'any'}")
    return plan


def search(
    con: duckdb.DuckDBPyConnection,
    question: str,
    k: int = config.TOP_K,
    ticker: str | None = None,
    form: str | None = None,
    accession: str | None = None,
    statuses: list[str] | None = None,
    plan: Plan | None = None,
    embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
) -> list[Hit]:
    """Top-k chunks by cosine similarity, honouring the plan's filters."""
    plan = plan or plan_query(con, question, ticker, form)
    embed_fn = embed_fn or (lambda texts: llm.embed(texts, kind="query"))
    qvec = embed_fn([query_text(question)])[0]
    spec = config.embed_spec("search_document")
    tickers = plan.tickers or None
    if plan.change_mode or statuses:
        sts = statuses or CHANGE_STATUSES
        accs = [accession] if accession else plan.accessions
        sql = f"""
            WITH cand AS (
              SELECT d.status, CASE WHEN d.status = 'removed' THEN d.prev_accession ELSE d.accession END AS src,
                     d.item, d.para_idx
              FROM chunk_diffs d WHERE list_contains(?, d.accession) AND list_contains(?, d.status))
            SELECT c.accession, c.item, c.para_idx, c.chunk_id, c.text,
                   array_cosine_similarity(e.vector, ?::FLOAT[{config.EMBED_DIM}]) AS score,
                   f.ticker, f.form, f.filed_date::VARCHAR, f.url, cand.status
            FROM cand JOIN chunks c ON c.accession = cand.src AND c.item = cand.item AND c.para_idx = cand.para_idx
            JOIN embeddings e ON e.chunk_id = c.chunk_id AND e.embed_spec = ?
            JOIN filings f ON f.accession = c.accession
            ORDER BY score DESC, c.accession, c.item, c.para_idx LIMIT ?"""
        rows = con.execute(sql, [accs, sts, qvec, spec, k]).fetchall()
    else:
        sql = f"""
            SELECT c.accession, c.item, c.para_idx, c.chunk_id, c.text,
                   array_cosine_similarity(e.vector, ?::FLOAT[{config.EMBED_DIM}]) AS score,
                   f.ticker, f.form, f.filed_date::VARCHAR, f.url, NULL
            FROM chunks c
            JOIN embeddings e ON e.chunk_id = c.chunk_id AND e.embed_spec = ?
            JOIN filings f USING (accession)
            WHERE (? IS NULL OR list_contains(?, f.ticker)) AND (? IS NULL OR f.form = ?)
              AND (? IS NULL OR c.accession = ?)
            ORDER BY score DESC, c.accession, c.item, c.para_idx LIMIT ?"""
        rows = con.execute(
            sql, [qvec, spec, tickers, tickers, plan.form, plan.form, accession, accession, k]
        ).fetchall()
    return [Hit(*r) for r in rows]

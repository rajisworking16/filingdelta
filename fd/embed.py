"""Embed: vectors for chunks that aren't in the cache yet.

The cache is the `embeddings` table keyed on (chunk_id, embed_spec), where embed_spec is
"model|prefix kind|version" (fd/config.py embed_spec()). A paragraph repeated across
filings has one chunk_id, so it's embedded once. Changing the model or prefix changes the
spec, and every chunk becomes a miss (old vectors are never reused for a new spec).

We select distinct chunk_ids with no row for the current spec (an anti-join), embed only
those in batches, and insert each batch as it finishes (an interrupted run keeps its work).
pipeline_runs: rows_in = distinct chunk_ids considered, rows_out = newly embedded.

Re-embed savings (definition, used by fd/metrics.py; don't let it drift):
  For each filing after a company's first filing of that form, the share of its chunks whose
  chunk_id already appeared in an earlier filing (by filed_date) of the same company.
  Reported as the mean across those filings, plus the overall share:
  1 - distinct chunk_ids / total chunk rows.
  Computed from the chunks table by query, not from embed timings, so it doesn't depend on
  run order. Identical boilerplate across *different* companies is excluded by the
  per-company definition.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import duckdb

from fd import config, llm
from fd.runs import stage_run

EmbedFn = Callable[[list[str]], list[list[float]]]


def _default_embed(texts: list[str]) -> list[list[float]]:
    return llm.embed(texts, kind="document")


def missing_chunks(
    con: duckdb.DuckDBPyConnection, spec: str, tickers: list[str] | None = None
) -> list[tuple[str, str]]:
    """(chunk_id, text) for chunks with no vector under this spec. Anti-join on (chunk_id, spec)."""
    return con.execute(
        """SELECT c.chunk_id, any_value(c.text) FROM chunks c
           JOIN filings f USING (accession)
           LEFT JOIN embeddings e ON e.chunk_id = c.chunk_id AND e.embed_spec = ?
           WHERE e.chunk_id IS NULL AND (? IS NULL OR list_contains(?, f.ticker))
           GROUP BY c.chunk_id ORDER BY c.chunk_id""",
        [spec, tickers, tickers],
    ).fetchall()


def embed(
    con: duckdb.DuckDBPyConnection,
    tickers: list[str] | None = None,
    embed_fn: EmbedFn | None = None,
    spec: str | None = None,
    batch_size: int = config.EMBED_BATCH,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    """Embed cache misses. Returns {'considered': n_distinct, 'embedded': n_new}."""
    spec = spec or config.embed_spec("search_document")
    embed_fn = embed_fn or _default_embed
    considered = con.execute(
        "SELECT count(DISTINCT chunk_id) FROM chunks JOIN filings f USING (accession) "
        "WHERE ? IS NULL OR list_contains(?, f.ticker)",
        [tickers, tickers],
    ).fetchone()[0]
    todo = missing_chunks(con, spec, tickers)
    with stage_run(con, "embed") as run:
        run.rows_in = considered
        run.note(f"spec={spec}")
        done = 0
        for start in range(0, len(todo), batch_size):
            batch = todo[start : start + batch_size]
            vectors = embed_fn([t for _, t in batch])
            now = datetime.now()
            con.executemany(
                f"INSERT INTO embeddings VALUES (?, ?, ?::FLOAT[{config.EMBED_DIM}], ?)",
                [[cid, spec, vec, now] for (cid, _), vec in zip(batch, vectors, strict=True)],
            )
            done += len(batch)
            run.rows_out = done
            if progress:
                progress(done, len(todo))
    return {"considered": considered, "embedded": done}
